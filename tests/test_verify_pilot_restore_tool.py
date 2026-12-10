import copy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import verify_pilot_restore as restore


class RestoreToolSafetyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        # These tests must never contact Docker, even if a guard regresses.
        docker = patch.object(restore.subprocess, 'run', side_effect=AssertionError('Docker is forbidden in unit tests'))
        docker.start()
        self.addCleanup(docker.stop)
        git = patch.object(restore.subprocess, 'check_output', side_effect=AssertionError('External commands are forbidden'))
        git.start()
        self.addCleanup(git.stop)
        self.lab = self.root / 'lab'
        self.work = self.lab / 'recovery'
        for name, value in (('ROOT', self.root / 'repository'), ('LAB', self.lab), ('WORK', self.work)):
            location = patch.object(restore, name, value)
            location.start()
            self.addCleanup(location.stop)

    def archive(self, members):
        path = self.root / 'config.tar.gz'
        with tarfile.open(path, 'w:gz') as archive:
            for name, contents, kind in members:
                member = tarfile.TarInfo(name)
                member.type = kind
                if kind == tarfile.REGTYPE:
                    member.size = len(contents)
                    archive.addfile(member, io.BytesIO(contents))
                else:
                    member.linkname = '../outside'
                    archive.addfile(member)
        return path

    def digest(self, contents):
        return hashlib.sha256(contents).hexdigest()

    def test_checksum_mismatch_refuses_before_creating_destination(self):
        path = self.archive([('runtime.env', b'synthetic=true', tarfile.REGTYPE)])
        destination = self.root / 'restored'
        with self.assertRaisesRegex(restore.ChecksumMismatch, 'checksum mismatch'):
            restore.extract_verified(path, destination, '0' * 64, {})
        self.assertFalse(destination.exists())

    def test_extracts_nested_files_only_after_archive_and_file_verification(self):
        contents = b'synthetic-only'
        path = self.archive([('enrollment/device.json', contents, tarfile.REGTYPE)])
        destination = self.root / 'restored'
        restore.extract_verified(path, destination, restore.sha(path),
                                 {'enrollment/device.json': self.digest(contents)})
        self.assertEqual((destination / 'enrollment/device.json').read_bytes(), contents)

    def test_parent_traversal_and_absolute_paths_cannot_escape_even_if_in_inventory(self):
        for index, name in enumerate(('../outside', str(self.root / 'outside'))):
            with self.subTest(name=name):
                path = self.archive([(name, b'synthetic', tarfile.REGTYPE)])
                with self.assertRaisesRegex(RuntimeError, 'escaping archive member'):
                    restore.extract_verified(path, self.root / f'restored-{index}', restore.sha(path),
                                             {name: self.digest(b'synthetic')})
                self.assertFalse((self.root / 'outside').exists())

    def test_links_cannot_write_outside_destination(self):
        for index, kind in enumerate((tarfile.SYMTYPE, tarfile.LNKTYPE)):
            with self.subTest(kind=kind):
                path = self.archive([('link', b'', kind)])
                with self.assertRaisesRegex(RuntimeError, 'linked or escaping'):
                    restore.extract_verified(path, self.root / f'restored-{index}', restore.sha(path),
                                             {'link': self.digest(b'')})
                self.assertFalse((self.root / 'outside').exists())

    def test_duplicate_members_are_refused_without_overwriting_first_file(self):
        path = self.archive([('config', b'first', tarfile.REGTYPE), ('config', b'second', tarfile.REGTYPE)])
        destination = self.root / 'restored'
        with self.assertRaisesRegex(RuntimeError, 'duplicate'):
            restore.extract_verified(path, destination, restore.sha(path), {'config': self.digest(b'first')})
        self.assertEqual((destination / 'config').read_bytes(), b'first')

    def test_missing_unexpected_and_digest_mismatched_files_are_refused(self):
        path = self.archive([('config', b'synthetic', tarfile.REGTYPE)])
        inventories = (
            {'config': self.digest(b'synthetic'), 'missing': self.digest(b'')},
            {},
            {'config': self.digest(b'different')},
        )
        for index, inventory in enumerate(inventories):
            with self.subTest(inventory=index), self.assertRaises(RuntimeError):
                restore.extract_verified(path, self.root / f'restored-{index}', restore.sha(path), inventory)

    def test_existing_destination_is_never_overwritten(self):
        path = self.archive([('config', b'replacement', tarfile.REGTYPE)])
        destination = self.root / 'restored'
        destination.mkdir()
        (destination / 'config').write_bytes(b'original')
        with self.assertRaises(FileExistsError):
            restore.extract_verified(path, destination, restore.sha(path), {'config': self.digest(b'replacement')})
        self.assertEqual((destination / 'config').read_bytes(), b'original')

    def container(self):
        return {
            'Id': 'exact-lab-id', 'Config': {'Labels': {'compallete.verification': 'goal-f'}},
            'State': {'Running': True},
            'NetworkSettings': {'Networks': {restore.NETWORK: {}}, 'Ports': {'5432/tcp': None}},
        }

    def test_container_guard_requires_exact_identity_label_running_state_and_isolation(self):
        good = self.container()
        with patch.object(restore, 'run', return_value=json.dumps([good])):
            self.assertEqual(restore.checked_container(restore.SOURCE, 'exact-lab-id'), good)
        variants = []
        for section, key, value in (
            (None, 'Id', 'different-id'),
            ('Config', 'Labels', {'compallete.verification': 'other'}),
            ('State', 'Running', False),
            ('NetworkSettings', 'Networks', {restore.NETWORK: {}, 'operational': {}}),
            ('NetworkSettings', 'Ports', {'5432/tcp': [{'HostPort': '5432'}]}),
        ):
            item = copy.deepcopy(good)
            (item if section is None else item[section])[key] = value
            variants.append(item)
        for item in variants:
            with self.subTest(item=item):
                with patch.object(restore, 'run', return_value=json.dumps([item])):
                    with self.assertRaisesRegex(RuntimeError, 'identity/isolation mismatch'):
                        restore.checked_container(restore.SOURCE, 'exact-lab-id')

    def test_source_guard_refuses_replaced_or_nonprivate_network(self):
        context = {'container': 'exact-lab-id', 'network': 'exact-network-id'}
        for network in ({'Id': 'other-network', 'Internal': True},
                        {'Id': 'exact-network-id', 'Internal': False}):
            with self.subTest(network=network):
                with patch.object(restore, 'json_read', return_value=context), \
                     patch.object(restore, 'checked_container'), \
                     patch.object(restore, 'run', return_value=json.dumps([network])):
                    with self.assertRaisesRegex(RuntimeError, 'exact private verification network'):
                        restore.source_guard()

    def test_occupied_target_refuses_without_reset_or_database_mutations(self):
        with patch.object(restore, 'target_guard'), patch.object(restore, 'sql', return_value='1') as sql:
            with self.assertRaisesRegex(restore.OccupiedTarget, 'occupied'):
                restore.target_empty()
        sql.assert_called_once()
        self.assertEqual(sql.call_args.args[:2], (restore.TARGET, restore.TARGET_DB))
        self.assertTrue(sql.call_args.args[2].startswith('SELECT count(*)'))

    def test_failed_target_identity_prevents_even_the_occupancy_query(self):
        with patch.object(restore, 'target_guard', side_effect=RuntimeError('wrong identity')), \
             patch.object(restore, 'sql') as sql:
            with self.assertRaisesRegex(RuntimeError, 'wrong identity'):
                restore.target_empty()
        sql.assert_not_called()

    def application_environment(self, target=False):
        return {
            'DB_HOST': restore.TARGET if target else restore.SOURCE,
            'DB_NAME': restore.TARGET_DB if target else restore.SOURCE_DB,
            'DB_USER': 'pilot_f', 'DB_PORT': '5432',
            'COMPALLETTE_PILOT_F_VERIFICATION': '1', 'COMPALLETTE_ALLOW_LEGACY_EVENTS': '0',
            'COMPALLETTE_DEVICE_KEY_DIR': '/recovery/enrollment',
            'COMPALLETTE_INSTALLATION_ID': 'synthetic-installation',
            'PYTHONPATH': '/workspace/backend/django', 'DJANGO_SETTINGS_MODULE': 'compallette.settings',
        }

    def prepare_application_files(self):
        self.work.mkdir(parents=True)
        restore.write_json(self.lab / 'context.json', {'installation_id': 'synthetic-installation'})
        private = self.work / 'source-private'
        private.mkdir()
        self.source_env = private / 'runtime.env'
        self.target_env = self.work / 'target.env'
        restore.save_environment(self.source_env, self.application_environment())
        restore.save_environment(self.target_env, self.application_environment(target=True))

    def test_stale_environment_is_refused_before_source_freezing_or_application_launch(self):
        self.prepare_application_files()
        changes = {
            'DB_HOST': 'old-cluster', 'DB_NAME': 'old-database', 'DB_USER': 'restore_operator',
            'DB_PORT': '5433', 'COMPALLETTE_PILOT_F_VERIFICATION': '0',
            'COMPALLETTE_ALLOW_LEGACY_EVENTS': '1', 'COMPALLETTE_DEVICE_KEY_DIR': '/old/keys',
            'COMPALLETTE_INSTALLATION_ID': 'old-installation', 'PYTHONPATH': '/old/source',
            'DJANGO_SETTINGS_MODULE': 'old.settings',
        }
        for target in (False, True):
            path = self.target_env if target else self.source_env
            for key, value in changes.items():
                with self.subTest(target=target, key=key):
                    values = {**self.application_environment(target), key: value}
                    path.write_text(''.join(f'{name}={item}\n' for name, item in values.items()), encoding='utf-8')
                    with patch.object(restore, 'source_guard'), patch.object(restore, 'target_guard'), \
                         patch.object(restore, 'frozen_source') as frozen, \
                         patch.object(restore.subprocess, 'run') as execute:
                        with self.assertRaisesRegex(RuntimeError, 'environment|settings module'):
                            restore.application('compare' if target else 'prepare', target=target)
                    frozen.assert_not_called()
                    execute.assert_not_called()
                    self.assertFalse((self.work / ('compare-console.log' if target else 'prepare-console.log')).exists())

    def test_existing_stage_log_refuses_before_launch_and_preserves_content(self):
        self.prepare_application_files()
        logfile = self.work / 'prepare-console.log'
        logfile.write_text('retained evidence', encoding='utf-8')
        with patch.object(restore, 'source_guard'), patch.object(restore, 'frozen_source') as frozen, \
             patch.object(restore.subprocess, 'run') as execute:
            with self.assertRaisesRegex(RuntimeError, 'Stage log exists'):
                restore.application('prepare')
        execute.assert_not_called()
        frozen.assert_not_called()
        self.assertEqual(logfile.read_text(encoding='utf-8'), 'retained evidence')

    def test_private_markers_are_never_persisted_from_success_or_failure_output(self):
        self.prepare_application_files()
        code = self.work / 'source-code'
        for exit_status, stage in ((0, 'compare'), (1, 'prepare')):
            with self.subTest(exit_status=exit_status):
                result = SimpleNamespace(returncode=exit_status,
                                         stdout='synthetic-private-stdout-\u2603', stderr='synthetic-private-stderr')

                def launch(arguments, **kwargs):
                    self.assertTrue((self.work / f'{stage}-console.log').exists())
                    mounts = [arguments[index + 1] for index, argument in enumerate(arguments) if argument == '--mount']
                    self.assertIn(f'type=bind,source={code},target=/workspace,readonly', mounts)
                    self.assertNotIn(f'type=bind,source={restore.ROOT},target=/workspace,readonly', mounts)
                    if exit_status == 0:
                        restore.write_json(self.work / f'{stage}.json', {'passed': True})
                    return result

                with patch.object(restore, 'source_guard'), patch.object(restore, 'target_guard'), \
                     patch.object(restore, 'frozen_source', return_value=code), \
                     patch.object(restore.subprocess, 'run', side_effect=launch):
                    if exit_status:
                        with self.assertRaisesRegex(RuntimeError, 'verifier prepare failed'):
                            restore.application(stage)
                    else:
                        self.assertEqual(restore.application(stage, target=True), {'passed': True})
                text = (self.work / f'{stage}-console.log').read_text(encoding='utf-8')
                self.assertNotIn('synthetic-private', text)
                self.assertEqual(json.loads(text), {
                    'exit_status': exit_status, 'stdout_bytes': len(result.stdout.encode()),
                    'stderr_bytes': len(result.stderr.encode()),
                    'output_sha256': self.digest((result.stdout + result.stderr).encode()),
                    'frozen_code_revision': 'initial',
                })

    def test_revisioned_snapshots_preserve_initial_source_and_detect_tampering(self):
        self.work.mkdir(parents=True)
        source = restore.ROOT / 'backend/django/manage.py'
        source.parent.mkdir(parents=True)
        source.write_bytes(b'# synthetic initial source\n')
        tracked = b'backend/django/manage.py\0'
        with patch.object(restore.subprocess, 'check_output', return_value=tracked):
            initial = restore.frozen_source()
            initial_manifest = (self.work / 'source-manifest.json').read_bytes()
            source.write_bytes(b'# synthetic checker revision\n')
            revised = restore.frozen_source('check-fix_1')
        self.assertEqual(initial, self.work / 'source-code')
        self.assertEqual(revised, self.work / 'source-code-check-fix_1')
        self.assertEqual((initial / 'backend/django/manage.py').read_bytes(), b'# synthetic initial source\n')
        self.assertEqual((revised / 'backend/django/manage.py').read_bytes(), b'# synthetic checker revision\n')
        self.assertEqual((self.work / 'source-manifest.json').read_bytes(), initial_manifest)
        self.assertTrue((self.work / 'source-manifest-check-fix_1.json').is_file())
        self.assertEqual(restore.frozen_source('initial'), initial)
        (revised / 'backend/django/manage.py').write_bytes(b'# synthetic tampering\n')
        with self.assertRaisesRegex(RuntimeError, 'source mismatch'):
            restore.frozen_source('check-fix_1')
        self.assertEqual(restore.frozen_source('initial'), initial)

    def test_revision_labels_refuse_path_escape_and_unbounded_names_before_io(self):
        for revision in ('', '..', '../escape', '/absolute', 'a/b', 'a\\b', 'a' * 33, 'bad.label'):
            with self.subTest(revision=revision):
                with self.assertRaisesRegex(RuntimeError, 'revision label'):
                    restore.frozen_source(revision)
        self.assertFalse(self.work.exists())

    def test_fresh_output_names_select_revision_and_keep_previous_stage_evidence(self):
        self.prepare_application_files()
        reports = {}
        with patch.object(restore, 'source_guard'), patch.object(restore, 'target_guard'), \
             patch.object(restore, 'frozen_source', return_value=self.work / 'source-code-checkfix') as frozen:
            for output in ('compare-checkfix-1.json', 'compare-checkfix-2.json'):
                def launch(arguments, **kwargs):
                    self.assertEqual(arguments[-2:], ['--output', '/results/' + output])
                    self.assertTrue((self.work / f'{Path(output).stem}-console.log').exists())
                    restore.write_json(self.work / output, {'passed': True})
                    return SimpleNamespace(returncode=0, stdout='', stderr='')

                with patch.object(restore.subprocess, 'run', side_effect=launch):
                    self.assertEqual(restore.application('compare', target=True, output=output,
                                                        code_revision='checkfix'), {'passed': True})
                reports[output] = (self.work / output).read_bytes()
                log = json.loads((self.work / f'{Path(output).stem}-console.log').read_text(encoding='utf-8'))
                self.assertEqual(log['frozen_code_revision'], 'checkfix')
            self.assertEqual(frozen.call_count, 2)
            frozen.assert_called_with('checkfix')
            with patch.object(restore.subprocess, 'run') as execute:
                with self.assertRaisesRegex(RuntimeError, 'Evidence output exists'):
                    restore.application('compare', target=True, output='compare-checkfix-1.json',
                                        code_revision='checkfix')
            execute.assert_not_called()
        self.assertFalse((self.work / 'compare-console.log').exists())
        for output, before in reports.items():
            self.assertEqual((self.work / output).read_bytes(), before)

    def test_custom_output_log_alone_prevents_reexecution(self):
        self.prepare_application_files()
        logfile = self.work / 'compare-retry-console.log'
        logfile.write_text('retained synthetic evidence', encoding='utf-8')
        with patch.object(restore, 'source_guard'), patch.object(restore, 'target_guard'), \
             patch.object(restore, 'frozen_source') as frozen, patch.object(restore.subprocess, 'run') as execute:
            with self.assertRaisesRegex(RuntimeError, 'Stage log exists'):
                restore.application('compare', target=True, output='compare-retry.json', code_revision='checkfix')
        frozen.assert_not_called()
        execute.assert_not_called()
        self.assertEqual(logfile.read_text(encoding='utf-8'), 'retained synthetic evidence')

    def test_output_names_refuse_paths_and_unbounded_basenames_before_launch(self):
        self.prepare_application_files()
        for output in ('../escape.json', str(self.root / 'absolute.json'), 'nested/result.json',
                       'nested\\result.json', '.hidden.json', 'a' * 82 + '.json', 'result.txt'):
            with self.subTest(output=output):
                with patch.object(restore, 'source_guard'), patch.object(restore, 'frozen_source') as frozen, \
                     patch.object(restore.subprocess, 'run') as execute:
                    with self.assertRaisesRegex(RuntimeError, 'bounded evidence basename'):
                        restore.application('prepare', output=output)
                frozen.assert_not_called()
                execute.assert_not_called()

    def test_zero_exit_without_explicit_pass_is_refused(self):
        self.prepare_application_files()
        for index, report in enumerate(({}, {'passed': False}, {'passed': 'true'}, {'status': 'PASS'})):
            with self.subTest(report=report):
                stage = f'check-{index}'

                def launch(arguments, **kwargs):
                    restore.write_json(self.work / f'{stage}.json', report)
                    return SimpleNamespace(returncode=0, stdout='', stderr='')

                with patch.object(restore, 'source_guard'), patch.object(restore, 'frozen_source'), \
                     patch.object(restore.subprocess, 'run', side_effect=launch):
                    with self.assertRaisesRegex(RuntimeError, 'did not explicitly pass'):
                        restore.application(stage)

    def test_invalid_target_count_and_sql_errors_are_not_occupied_target_refusals(self):
        for response in ('', 'not-a-count', '-1', '0\n1'):
            with self.subTest(response=response):
                with patch.object(restore, 'target_guard'), patch.object(restore, 'sql', return_value=response):
                    with self.assertRaises(RuntimeError) as raised:
                        restore.target_empty()
                self.assertNotIsInstance(raised.exception, restore.OccupiedTarget)
        failure = RuntimeError('synthetic SQL failure')
        with patch.object(restore, 'target_guard'), patch.object(restore, 'sql', side_effect=failure):
            with self.assertRaises(RuntimeError) as raised:
                restore.target_empty()
        self.assertIs(raised.exception, failure)

    def test_restore_does_not_record_nonoccupancy_runtime_failure_as_success(self):
        self.work.mkdir(parents=True)
        manifest = {'database_dump': {'sha256': 'synthetic-dump-digest'},
                    'external_backup': {'sha256': 'synthetic-archive-digest', 'files': {}}}
        restore.write_json(self.work / 'backup.json', manifest)
        missing_role = SimpleNamespace(returncode=1, stdout='', stderr='role "pilot_f" does not exist')
        failure = RuntimeError('synthetic identity failure after restore')
        with patch.object(restore, 'source_guard'), \
             patch.object(restore, 'sha', return_value='synthetic-dump-digest'), \
             patch.object(restore, 'extract_verified', side_effect=[restore.ChecksumMismatch('synthetic'), None]), \
             patch.object(restore, 'environment', return_value={'DB_PASSWORD': 'a' * 43}), \
             patch.object(restore, 'save_environment'), patch.object(restore, 'run', return_value='synthetic-target-id'), \
             patch.object(restore, 'sql'), \
             patch.object(restore, 'target_empty', side_effect=[None, None, None, failure]), \
             patch.object(restore.subprocess, 'run', side_effect=[SimpleNamespace(returncode=0), missing_role,
                          SimpleNamespace(returncode=0, stdout='', stderr='')]):
            with self.assertRaises(RuntimeError) as raised:
                restore.restore()
        self.assertIs(raised.exception, failure)
        self.assertFalse((self.work / 'restore.json').exists())

    def test_restore_does_not_mislabel_other_extraction_errors_as_checksum_refusal(self):
        self.work.mkdir(parents=True)
        restore.write_json(self.work / 'backup.json', {
            'database_dump': {'sha256': 'synthetic-dump-digest'},
            'external_backup': {'sha256': 'synthetic-archive-digest', 'files': {}},
        })
        failure = RuntimeError('synthetic unrelated extraction failure')
        with patch.object(restore, 'source_guard'), \
             patch.object(restore, 'sha', return_value='synthetic-dump-digest'), \
             patch.object(restore, 'extract_verified', side_effect=failure), \
             patch.object(restore, 'run') as execute:
            with self.assertRaises(RuntimeError) as raised:
                restore.restore()
        self.assertIs(raised.exception, failure)
        execute.assert_not_called()
        self.assertFalse((self.work / 'restore.json').exists())


if __name__ == '__main__':
    unittest.main()
