"""Host-only probe contract tests; no real Django, database or Docker execution."""
import builtins
import contextlib
import getpass
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from tools import verify_pilot_bootstrap as probe


class BootstrapToolSafetyTests(unittest.TestCase):
    installation = '8f6d3a2c-9b70-4c51-8a23-ef107bd99231'
    environment = {
        'DB_HOST': 'compallete-pilot-f-db', 'DB_NAME': 'compallete_pilot_f_bootstrap',
        'DB_USER': 'pilot_f', 'DB_PORT': '5432', 'COMPALLETTE_PILOT_F_VERIFICATION': '1',
        'COMPALLETTE_ALLOW_LEGACY_EVENTS': '0',
        'COMPALLETTE_INSTALLATION_ID': installation,
    }

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.results = self.root / 'results'
        self.results.mkdir()
        self.output = self.results / 'bootstrap.json'
        self.private = self.results / 'bootstrap-private.json'
        self.console = io.StringIO()
        self.django_imports = []
        self.commands = []
        self.fixture = False
        self.password = 'synthetic-unit-test-password-only'
        self.fail_bootstrap = False
        self.refuse_occupied = True
        self.fail_readiness = False

        # All launch and network paths are forbidden even if a guard regresses.
        for owner, name in ((subprocess, 'run'), (subprocess, 'Popen'),
                            (os, 'system'), (socket, 'socket')):
            self.start(patch.object(owner, name, side_effect=AssertionError('External I/O forbidden')))
        self.start(patch.dict(os.environ, self.environment, clear=True))
        self.start(patch.object(sys, 'argv', ['verify_pilot_bootstrap.py',
                                            '--expected-installation', self.installation,
                                            '--output', '/results/bootstrap.json']))
        self.start(patch.object(probe, 'Path', side_effect=self.host_path))
        self.start(patch.object(probe.secrets, 'token_urlsafe', return_value=self.password))
        self.install_fake_django()
        original_import = builtins.__import__

        def importing(name, *args, **kwargs):
            if name == 'django' or name.startswith('django.'):
                self.django_imports.append(name)
            return original_import(name, *args, **kwargs)

        self.start(patch('builtins.__import__', side_effect=importing))

    def start(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def host_path(self, value):
        # Keep the probe's Linux path contract, using only temporary host files.
        value = str(value)
        if value == '/results' or value.startswith('/results/'):
            return self.results / value[len('/results/'):]
        if value == '/tmp/pilot-f-bootstrap-keys':
            return self.root / 'keys'
        return Path(value)

    def install_fake_django(self):
        self.settings = SimpleNamespace(
            COMPALLETTE_INSTALLATION_ID=self.installation,
            COMPALLETTE_BUILD_REVISION='synthetic-reviewed-source',
            COMPALLETTE_DEVICE_KEY_DIR='unused-before-guards',
        )
        self.connection = MagicMock(vendor='postgresql', pg_version=160005)
        self.connection.settings_dict = {key: self.environment['DB_' + key]
                                         for key in ('HOST', 'NAME', 'USER', 'PORT')}
        self.connection.cursor.return_value.__enter__.return_value.fetchone.return_value = (
            'compallete_pilot_f_bootstrap', 'pilot_f')
        self.executor = MagicMock()
        self.executor.migration_plan.return_value = []
        self.migration_executor = MagicMock(return_value=self.executor)
        self.models = {}
        for name in ('Organisation', 'Site', 'FacilityLayout', 'Node', 'DeliveryReceipt'):
            model = MagicMock()
            model._meta = SimpleNamespace(model_name=name.lower(), label='mining_api.' + name)
            model.objects.exists.return_value = False
            model.objects.count.return_value = int(name in ('Organisation', 'Site', 'FacilityLayout'))
            self.models[name] = model
        self.models['Site'].objects.filter.return_value.exists.return_value = True
        self.models['FacilityLayout'].objects.get.return_value.geometry = {'version': 1, 'features': []}
        self.models['Node'].objects.exists.side_effect = lambda: self.fixture
        self.models['Node'].objects.create.side_effect = self.create_node
        self.user = SimpleNamespace(is_active=True, is_staff=True, is_superuser=True,
                                    check_password=lambda value: value == self.password)
        self.users = MagicMock()
        self.users.objects.exists.return_value = False
        self.users.objects.count.return_value = 1
        self.users.objects.get.return_value = self.user
        self.apps = MagicMock()
        self.apps.get_app_config.return_value.get_models.return_value = list(self.models.values())
        self.setup = MagicMock()

        class CommandError(Exception):
            pass

        self.command_error = CommandError
        exports = {
            'django': {'setup': self.setup},
            'django.apps': {'apps': self.apps},
            'django.conf': {'settings': self.settings},
            'django.contrib': {},
            'django.contrib.auth': {'get_user_model': lambda: self.users},
            'django.core': {},
            'django.core.management': {'call_command': self.call_command},
            'django.core.management.base': {'CommandError': CommandError},
            'django.db': {'connection': self.connection,
                          'transaction': SimpleNamespace(atomic=self.atomic)},
            'django.db.migrations': {},
            'django.db.migrations.executor': {'MigrationExecutor': self.migration_executor},
            'mining_api': {},
            'mining_api.models': self.models,
        }
        modules = {}
        for name, attributes in exports.items():
            module = ModuleType(name)
            module.__dict__.update(attributes)
            modules[name] = module
        self.start(patch.dict(sys.modules, modules))

    @contextlib.contextmanager
    def atomic(self):
        try:
            yield
        finally:
            self.fixture = False

    def create_node(self, **kwargs):
        self.fixture = True

    def call_command(self, name, **kwargs):
        self.commands.append(name)
        if name == 'bootstrap_pilot':
            if self.fixture:
                if self.refuse_occupied:
                    raise self.command_error('Database contains operational data.')
                return
            if self.fail_bootstrap:
                raise self.command_error('Synthetic administrator creation failure')
            self.assertTrue(sys.stdin.isatty(), 'Django must reach interactive prompts instead of skipping them')
            self.assertEqual(input('Username: '), 'pilot-f-bootstrap')
            self.assertEqual(input('Email address: '), 'bootstrap@example.test')
            self.assertEqual(getpass.getpass('Password: '), self.password)
            self.assertEqual(getpass.getpass('Password (again): '), self.password)
            # Simulate noisy command output to verify it stays out of metadata.
            print(self.password)
            print(self.password, file=sys.stderr)
        elif name == 'check_deployment_readiness':
            if self.fail_readiness:
                raise self.command_error('Synthetic readiness failure')
            kwargs['stdout'].write(json.dumps({'ready': True}))
        else:
            self.fail('Unexpected management command')

    def run_probe(self):
        with contextlib.redirect_stdout(self.console), contextlib.redirect_stderr(self.console):
            probe.main()

    def assert_no_mutation(self):
        self.assertEqual(self.commands, [])
        self.models['Node'].objects.create.assert_not_called()
        self.assertFalse((self.root / 'keys').exists())
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())

    def test_each_environment_guard_refuses_before_django_import(self):
        for key in self.environment:
            for value in (None, 'wrong-context'):
                with self.subTest(key=key, value=value), patch.dict(os.environ, {}, clear=False):
                    if value is None:
                        os.environ.pop(key)
                    else:
                        os.environ[key] = value
                    with self.assertRaises((RuntimeError, ValueError)):
                        self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.setup.assert_not_called()
        self.assert_no_mutation()

    def test_invalid_expected_uuid_refuses_before_django_import(self):
        sys.argv[2] = 'not-a-uuid'
        with self.assertRaises(ValueError):
            self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_unbounded_or_unrelated_database_name_refuses_before_django_import(self):
        original = list(sys.argv)
        for name in ('operational', 'compallete_pilot_f_bootstrap_',
                     'compallete_pilot_f_bootstrap_BAD', 'compallete_pilot_f_bootstrap_' + 'a' * 17):
            with self.subTest(name=name):
                sys.argv[:] = original + ['--database', name]
                with self.assertRaisesRegex(RuntimeError, 'bounded disposable bootstrap'):
                    self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_separate_named_fresh_database_requires_matching_loaded_and_connected_context(self):
        name = 'compallete_pilot_f_bootstrap_tty20261206'
        sys.argv.extend(['--database', name])
        os.environ['DB_NAME'] = name
        self.connection.settings_dict['NAME'] = name
        self.connection.cursor.return_value.__enter__.return_value.fetchone.return_value = (name, 'pilot_f')
        self.run_probe()
        self.assertEqual(json.loads(self.output.read_text(encoding='utf-8'))['database'], name)

    def test_inherited_settings_module_refuses_before_django_import(self):
        for value in ('operational.settings', ''):
            with self.subTest(value=value), patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': value}):
                with self.assertRaisesRegex(RuntimeError, 'settings module'):
                    self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_wrong_output_location_suffix_and_private_collision_refuse_before_django_import(self):
        for value in ('/elsewhere/result.json', '/results/nested/result.json',
                      '/results/../escape.json', '/results/report.txt',
                      '/results/bootstrap-private.json'):
            with self.subTest(value=value):
                sys.argv[-1] = value
                with self.assertRaisesRegex(RuntimeError, 'fresh bounded result path'):
                    self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_existing_result_or_private_file_is_preserved_before_django_import(self):
        for path in (self.output, self.private):
            with self.subTest(name=path.name):
                path.write_text('retained synthetic evidence', encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'fresh bounded result path'):
                    self.run_probe()
                self.assertEqual(path.read_text(encoding='utf-8'), 'retained synthetic evidence')
                path.unlink()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_missing_results_directory_refuses_before_django_import(self):
        self.results.rmdir()
        with self.assertRaisesRegex(RuntimeError, 'fresh bounded result path'):
            self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_dangling_output_private_or_parent_symlink_refuses_before_django_import(self):
        # Simulate symlink metadata on Windows without requiring symlink privileges.
        for link in (self.output, self.private, self.results):
            with self.subTest(name=link.name), patch.object(Path, 'is_symlink', lambda path: path == link):
                with self.assertRaisesRegex(RuntimeError, 'fresh bounded result path'):
                    self.run_probe()
        self.assertEqual(self.django_imports, [])
        self.assert_no_mutation()

    def test_loaded_database_or_installation_mismatch_refuses_before_database_access(self):
        for key in ('HOST', 'NAME', 'USER', 'PORT'):
            with self.subTest(key=key), patch.dict(self.connection.settings_dict, {key: 'stale'}):
                with self.assertRaisesRegex(RuntimeError, 'Loaded database context mismatch'):
                    self.run_probe()
        self.settings.COMPALLETTE_INSTALLATION_ID = 'stale'
        with self.assertRaisesRegex(RuntimeError, 'Loaded lab installation mismatch'):
            self.run_probe()
        self.connection.cursor.assert_not_called()
        self.migration_executor.assert_not_called()
        self.assert_no_mutation()

    def test_database_vendor_version_identity_and_pending_migrations_refuse_before_writes(self):
        for vendor, version in (('sqlite', 160005), ('postgresql', 159999), ('postgresql', 170000)):
            with self.subTest(vendor=vendor, version=version):
                self.connection.vendor, self.connection.pg_version = vendor, version
                with self.assertRaisesRegex(RuntimeError, 'PostgreSQL16 required'):
                    self.run_probe()
        self.connection.vendor, self.connection.pg_version = 'postgresql', 160000
        cursor = self.connection.cursor.return_value.__enter__.return_value
        for identity in (('wrong-db', 'pilot_f'), ('compallete_pilot_f_bootstrap', 'wrong-user')):
            cursor.fetchone.return_value = identity
            with self.subTest(identity=identity), self.assertRaisesRegex(RuntimeError, 'Connected context mismatch'):
                self.run_probe()
        cursor.fetchone.return_value = ('compallete_pilot_f_bootstrap', 'pilot_f')
        self.executor.migration_plan.return_value = [('pending', False)]
        with self.assertRaisesRegex(RuntimeError, 'Migrate the disposable target separately'):
            self.run_probe()
        for call in cursor.execute.call_args_list:
            self.assertEqual(call.args, ('SELECT current_database(),current_user',))
        self.assert_no_mutation()

    def test_existing_administrator_and_models_outside_bootstrap_six_refuse_before_writes(self):
        for manager in (self.users.objects, self.models['DeliveryReceipt'].objects):
            with self.subTest(manager=manager):
                manager.exists.return_value = True
                with self.assertRaisesRegex(RuntimeError, 'inventory is not empty; never reset'):
                    self.run_probe()
                manager.exists.return_value = False
        self.assert_no_mutation()

    def test_unexpected_seed_counts_or_identity_refuse_before_writes(self):
        for name in ('Organisation', 'Site', 'FacilityLayout'):
            manager = self.models[name].objects
            for count in (0, 2):
                with self.subTest(model=name, count=count):
                    manager.count.return_value = count
                    with self.assertRaisesRegex(RuntimeError, 'Unexpected migration seed context'):
                        self.run_probe()
            manager.count.return_value = 1
        self.models['Site'].objects.filter.return_value.exists.return_value = False
        with self.assertRaisesRegex(RuntimeError, 'Unexpected migration seed context'):
            self.run_probe()
        self.assert_no_mutation()

    def test_success_contract_rollback_and_credential_separation(self):
        real_open = os.open
        with patch.object(probe.os, 'open', wraps=real_open) as private_open:
            self.run_probe()
        private_open.assert_called_once_with(self.private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        report_text = self.output.read_text(encoding='utf-8')
        report = json.loads(report_text)
        self.assertEqual(report['status'], 'PASS')
        self.assertTrue(report['occupied_bootstrap_refused'])
        self.assertEqual(report['manual_operator_training'], 'NOT RUN')
        self.assertFalse(report['deployment_cutover_or_hardware_actions'])
        self.assertFalse(self.fixture)
        self.assertEqual(self.commands, ['bootstrap_pilot', 'bootstrap_pilot', 'check_deployment_readiness'])
        self.assertNotIn(self.password, report_text + self.console.getvalue())
        self.assertEqual(json.loads(self.private.read_text(encoding='utf-8')),
                         {'username': 'pilot-f-bootstrap', 'password': self.password})
        if os.name == 'posix':
            self.assertEqual(self.private.stat().st_mode & 0o777, 0o600)

    def test_administrator_creation_failure_never_emits_pass_or_private_credential(self):
        self.fail_bootstrap = True
        with self.assertRaisesRegex(self.command_error, 'administrator creation failure'):
            self.run_probe()
        self.assertEqual(self.commands, ['bootstrap_pilot'])
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())

    def test_invalid_administrator_is_not_a_bootstrap_pass(self):
        self.user.is_superuser = False
        with self.assertRaisesRegex(RuntimeError, 'administrator validation failed'):
            self.run_probe()
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())

    def test_fabricated_entities_or_layout_prevent_negative_fixture_and_pass(self):
        self.models['DeliveryReceipt'].objects.count.return_value = 1
        with self.assertRaisesRegex(RuntimeError, 'fabricated operational entities'):
            self.run_probe()
        self.models['Node'].objects.create.assert_not_called()
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())

    def test_nonempty_layout_is_not_a_bootstrap_pass(self):
        self.models['FacilityLayout'].objects.get.return_value.geometry['features'] = [{'id': 'synthetic'}]
        with self.assertRaisesRegex(RuntimeError, 'fabricated layout features'):
            self.run_probe()
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())

    def test_missing_occupied_refusal_rolls_back_fixture_and_emits_no_pass(self):
        self.refuse_occupied = False
        with self.assertRaisesRegex(RuntimeError, 'did not refuse before administrator mutation'):
            self.run_probe()
        self.assertFalse(self.fixture)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())
        self.assertNotIn('check_deployment_readiness', self.commands)

    def test_readiness_failure_emits_no_pass_or_private_credential(self):
        self.fail_readiness = True
        with self.assertRaisesRegex(self.command_error, 'readiness failure'):
            self.run_probe()
        self.assertFalse(self.fixture)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.private.exists())


if __name__ == '__main__':
    unittest.main()
