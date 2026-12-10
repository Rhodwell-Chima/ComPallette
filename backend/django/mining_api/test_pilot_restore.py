"""Refusal checks plus real PostgreSQL fixture/snapshot/application tests.

No test starts services. The parent supplies Django's disposable test database.
"""
import io
import json
import tempfile
from pathlib import Path
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from .management.commands import verify_pilot_restore as restore
from .models import (AssetCustody, DeviceAssignment, FacilityLayout, IngestedEvent,
                     MeasurementReading, Node, Organisation, Personnel, SafetyAlert, Site)


INSTALLATION = '22222222-2222-4222-8222-222222222222'


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION,
                   COMPALLETTE_ALLOW_LEGACY_EVENTS=False,
                   COMPALLETTE_DEVICE_KEY_DIR='/recovery/enrollment')
class RestoreGuardTests(SimpleTestCase):
    def refused(self, *, stage='prepare', config=None, vendor='postgresql', expected=INSTALLATION,
                opt_in='1', output='/results/unit.json', **changes):
        database = Mock(vendor=vendor, settings_dict=config or restore.DATABASES['source'].copy())
        environment = {} if opt_in is None else {'COMPALLETTE_PILOT_F_VERIFICATION': opt_in}
        with (patch.object(restore, 'connection', database),
              patch.dict(restore.os.environ, environment, clear=True),
              override_settings(**changes),
              patch.object(restore, 'check_paths') as filesystem,
              patch.object(restore, 'connected_guard') as connect,
              patch.object(restore, 'prepare_fixture') as fixture,
              self.assertRaises(CommandError)):
            restore.Command().handle(stage=stage, expected_installation=expected, output=output)
        filesystem.assert_not_called()
        connect.assert_not_called()
        fixture.assert_not_called()
        database.ensure_connection.assert_not_called()
        database.cursor.assert_not_called()

    def test_wrong_or_missing_connection_component_refuses_before_io(self):
        for key in restore.DATABASES['source']:
            for value in ('operational', None):
                with self.subTest(key=key, value=value):
                    self.refused(config={**restore.DATABASES['source'], key: value})

    def test_wrong_engine_or_missing_opt_in_refuses_before_io(self):
        self.refused(vendor='sqlite')
        for value in (None, '', '0', 'true'):
            with self.subTest(value=value):
                self.refused(opt_in=value)

    def test_invalid_mismatched_and_noncanonical_installation_refuse_before_io(self):
        for value in ('', None, 'invalid', '33333333-3333-4333-8333-333333333333',
                      INSTALLATION.replace('-', '')):
            with self.subTest(value=value):
                self.refused(expected=value)
        self.refused(COMPALLETTE_INSTALLATION_ID='unconfigured')

    def test_wrong_enrollment_legacy_and_output_escape_refuse_before_io(self):
        self.refused(COMPALLETTE_ALLOW_LEGACY_EVENTS=True)
        for value in ('', '/run/device-keys', '/recovery/enrollment/'):
            self.refused(COMPALLETTE_DEVICE_KEY_DIR=value)
        for value in ('relative.json', '/recovery/report.json', '/results/../recovery/report.json',
                      '/results/sub/report.json', '/results/report.txt'):
            with self.subTest(output=value):
                self.refused(output=value)

    def test_mutating_stages_cannot_cross_source_target_boundary(self):
        for stage in ('compare', 'smoke'):
            self.refused(stage=stage)
        self.refused(stage='prepare', config=restore.DATABASES['target'].copy())

    def test_snapshot_allows_either_exact_context_without_connecting(self):
        for role, config in restore.DATABASES.items():
            database = Mock(vendor='postgresql', settings_dict=config.copy())
            with (patch.object(restore, 'connection', database),
                  patch.dict(restore.os.environ, {'COMPALLETTE_PILOT_F_VERIFICATION': '1'}, clear=True)):
                self.assertEqual(restore.guard('snapshot', INSTALLATION, '/results/snapshot.json'), role)
            database.ensure_connection.assert_not_called()

    def test_system_checks_disabled_to_preserve_guard_order(self):
        self.assertEqual(restore.Command.requires_system_checks, [])


class RestorePrivateArtifactTests(SimpleTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        root_patch = patch.object(restore, 'RECOVERY', self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)

    def test_private_write_is_exclusive_and_does_not_replace_material(self):
        path = self.root / 'fixture.json'
        restore.private_write(path, {'password': 'synthetic-private-only'})
        original = path.read_bytes()
        with self.assertRaises(FileExistsError):
            restore.private_write(path, {'password': 'replacement'})
        self.assertEqual(path.read_bytes(), original)

    def test_private_write_refuses_paths_outside_private_mount(self):
        with self.assertRaises(CommandError):
            restore.private_write(self.root / 'nested' / 'fixture.json', {})

    def test_difference_report_names_changed_sections_without_private_values(self):
        baseline = {'tables': {'auth_user': {'rows': 1, 'digest': 'private-baseline-digest'}},
                    'sequences': {'sequence': {'state': [1, True]}}}
        changed = {'tables': {'auth_user': {'rows': 1, 'digest': 'private-target-digest'}},
                   'sequences': {'sequence': {'state': [2, True]}}}
        result = restore.differences(baseline, changed)
        self.assertEqual(result, ['sequences.sequence', 'tables.auth_user'])
        self.assertNotIn('private-', json.dumps(result))


@skipUnless(connection.vendor == 'postgresql', 'Real PostgreSQL required; no SQLite substitute.')
@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION, COMPALLETTE_ALLOW_LEGACY_EVENTS=False)
class RestorePostgreSQLTests(TransactionTestCase):
    def setUp(self):
        require_version = 160000 <= connection.pg_version < 170000
        self.assertTrue(require_version, 'F2 verification requires PostgreSQL 16.')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / 'private'
        self.results = Path(directory.name) / 'results'
        self.root.mkdir()
        self.results.mkdir()
        for patcher in (patch.object(restore, 'RECOVERY', self.root),
                        patch.object(restore, 'RESULTS', self.results),
                        override_settings(COMPALLETTE_DEVICE_KEY_DIR=str(self.root / 'enrollment'),
                                          ALLOWED_HOSTS=['testserver'])):
            patcher.enable() if hasattr(patcher, 'enable') else patcher.start()
            self.addCleanup(patcher.disable if hasattr(patcher, 'disable') else patcher.stop)
        org, _ = Organisation.objects.get_or_create(slug='compallette-operations', defaults={'name': 'ComPallette Operations'})
        site, _ = Site.objects.get_or_create(organisation=org, code='MINING-PILOT', defaults={'name': 'Mining Pilot Site'})
        FacilityLayout.objects.get_or_create(site=site)

    def fixture(self):
        fixture = restore.prepare_fixture()
        restore.private_write(self.root / 'fixture.json', fixture)
        baseline = restore.snapshot()
        restore.private_write(self.root / 'baseline.json', baseline)
        return fixture, baseline

    def check_snapshot(self, definition):
        return {'catalog': {'constraints': [[
            'mining_api_workerhealth', 'worker_health_fixed_roles', 'c', True,
            definition, False, False]]}}

    def test_postgresql_normalizes_array_cast_roundtrip_without_rewriting_raw_snapshots(self):
        expected = self.check_snapshot("CHECK (((role)::text = ANY ((ARRAY['mqtt'::character varying, "
                                       "'watchdog'::character varying])::text[])))")
        actual = self.check_snapshot("CHECK (((role)::text = ANY (ARRAY[('mqtt'::character varying)::text, "
                                     "('watchdog'::character varying)::text])))")
        original_expected, original_actual = restore.canonical(expected), restore.canonical(actual)
        self.assertEqual(restore.differences(expected, actual), ['catalog.constraints'])
        self.assertEqual(restore.comparison_differences(expected, actual), [])
        self.assertEqual(restore.canonical(expected), original_expected)
        self.assertEqual(restore.canonical(actual), original_actual)

    def test_postgresql_check_normalization_rejects_different_allowed_role(self):
        expected = self.check_snapshot("CHECK (role::text = ANY (ARRAY['mqtt'::text,'watchdog'::text]))")
        actual = self.check_snapshot("CHECK (role::text = ANY (ARRAY['mqtt'::text,'unexpected'::text]))")
        self.assertEqual(restore.comparison_differences(expected, actual), ['catalog.constraints'])

    def test_check_normalization_preserves_validation_deferral_and_no_inherit(self):
        expected = self.check_snapshot("CHECK (role::text = ANY (ARRAY['mqtt'::text,'watchdog'::text]))")
        for index in (3, 5, 6):
            with self.subTest(flag=index):
                actual = json.loads(restore.canonical(expected))
                row = actual['catalog']['constraints'][0]
                row[index] = not row[index]
                self.assertEqual(restore.comparison_differences(expected, actual), ['catalog.constraints'])
        actual = json.loads(restore.canonical(expected))
        actual['catalog']['constraints'][0][4] += ' NO INHERIT'
        self.assertEqual(restore.comparison_differences(expected, actual), ['catalog.constraints'])

    def test_non_check_constraint_definitions_remain_exact(self):
        expected = {'catalog': {'constraints': [['table', 'key', 'u', True,
                                                  'UNIQUE (first_column)', False, False]]}}
        actual = json.loads(restore.canonical(expected))
        actual['catalog']['constraints'][0][4] = 'UNIQUE (different_column)'
        self.assertEqual(restore.comparison_differences(expected, actual), ['catalog.constraints'])

    def test_real_ingestion_fixture_has_expected_channels_relationships_and_exact_snapshot(self):
        _, baseline = self.fixture()
        self.assertEqual(IngestedEvent.objects.count(), 13)
        self.assertEqual(MeasurementReading.objects.count(), 24)
        self.assertEqual(SafetyAlert.objects.count(), 2)
        self.assertEqual(DeviceAssignment.objects.filter(ended_at=None).count(), 2)
        self.assertEqual(AssetCustody.objects.filter(ended_at=None).count(), 1)
        self.assertEqual(len(baseline['enrollment']), 4)
        self.assertIn('auth_user_groups', baseline['tables'])
        self.assertEqual(baseline['tables']['auth_user_groups']['rows'], 0)
        self.assertTrue(any(name.startswith('mining_api') for name in baseline['sequences']))
        self.assertEqual(restore.compare_baseline(), baseline)

    def test_changed_row_is_detected_without_disclosing_its_value(self):
        self.fixture()
        Personnel.objects.filter(identifier='F2-PERSON').update(display_name='synthetic changed private row')
        with self.assertRaises(CommandError) as caught:
            restore.compare_baseline()
        self.assertIn('tables.mining_api_personnel', str(caught.exception))
        self.assertNotIn('synthetic changed', str(caught.exception))

    def test_consumed_sequence_without_new_row_is_detected(self):
        _, baseline = self.fixture()
        name = next(name for name in baseline['sequences'] if name.startswith('mining_api_ingestedevent_'))
        with connection.cursor() as cursor:
            cursor.execute('SELECT nextval(%s::regclass)', ['public.' + connection.ops.quote_name(name)])
        with self.assertRaises(CommandError) as caught:
            restore.compare_baseline()
        self.assertIn('sequences.' + name, str(caught.exception))

    def test_prepare_failure_rolls_back_all_fixture_models(self):
        output = self.results / 'failed-prepare.json'
        command = restore.Command(stdout=io.StringIO(), stderr=io.StringIO())
        with (patch.object(restore, 'guard', return_value='source'),
              patch.object(restore, 'connected_guard'),
              patch.object(restore, 'snapshot', side_effect=RuntimeError('private details must not escape'))):
            with self.assertRaises(CommandError):
                command.handle(stage='prepare', expected_installation=INSTALLATION, output=str(output))
        self.assertFalse(Node.objects.exists())
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(IngestedEvent.objects.exists())
        report = output.read_text()
        self.assertFalse(json.loads(report)['passed'])
        self.assertNotIn('private details', report)

    def test_real_https_csrf_login_replay_conflict_missing_key_and_new_event(self):
        fixture, baseline = self.fixture()
        before_keys = {path.name: path.read_bytes() for path in (self.root / 'enrollment').iterdir()}
        checks = restore.smoke(fixture)
        self.assertTrue(all(checks.values()))
        self.assertEqual(IngestedEvent.objects.count(), 14)
        self.assertEqual(SafetyAlert.objects.count(), 3)
        self.assertEqual({path.name: path.read_bytes() for path in (self.root / 'enrollment').iterdir()}, before_keys)
        self.assertTrue(restore.differences(baseline, restore.snapshot()))

    def test_smoke_stage_refuses_changed_target_before_any_login_or_ingestion(self):
        self.fixture()
        Personnel.objects.filter(identifier='F2-PERSON').update(display_name='changed fixture')
        command = restore.Command(stdout=io.StringIO(), stderr=io.StringIO())
        with (patch.object(restore, 'guard', return_value='target'),
              patch.object(restore, 'connected_guard'), patch.object(restore, 'smoke') as smoke):
            with self.assertRaises(CommandError):
                command.handle(stage='smoke', expected_installation=INSTALLATION,
                               output=str(self.results / 'refused-smoke.json'))
        smoke.assert_not_called()

    def test_unexpected_smoke_failure_rolls_back_rows_but_not_sequence_allocations(self):
        fixture, baseline = self.fixture()
        with patch.object(restore, 'make_frame', side_effect=RuntimeError('intentional harness failure')):
            with self.assertRaises(RuntimeError):
                restore.smoke(fixture)
        after = restore.snapshot()
        self.assertEqual(after['tables'], baseline['tables'])
        self.assertEqual(after['enrollment'], baseline['enrollment'])
        # Login recovery/rejection inserts allocated IDs before rollback. Do
        # not assert that PostgreSQL sequence state is transactionally restored.
        self.assertNotEqual(after['sequences'], baseline['sequences'])
