"""Goal F4 disposable bootstrap probe, executed inside the backend image only.

This script cannot create/drop databases, enroll devices, deploy or cut over.
The parent must create/migrate the exact fresh lab database separately.
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import uuid
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-installation', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--database', default='compallete_pilot_f_bootstrap',
                        help='Exact disposable bootstrap database; optional bounded suffix preserves failed attempts.')
    args = parser.parse_args()
    if not re.fullmatch(r'compallete_pilot_f_bootstrap(?:_[a-z0-9]{1,16})?', args.database):
        raise RuntimeError('Use only a bounded disposable bootstrap database name.')
    expected = {'DB_HOST': 'compallete-pilot-f-db', 'DB_NAME': args.database,
                'DB_USER': 'pilot_f', 'DB_PORT': '5432', 'COMPALLETTE_PILOT_F_VERIFICATION': '1',
                'COMPALLETTE_ALLOW_LEGACY_EVENTS': '0'}
    if any(os.environ.get(key) != value for key, value in expected.items()):
        raise RuntimeError('Exact disposable bootstrap context required.')
    if str(uuid.UUID(args.expected_installation)) != os.environ.get('COMPALLETTE_INSTALLATION_ID'):
        raise RuntimeError('Explicit lab installation mismatch.')
    if os.environ.get('DJANGO_SETTINGS_MODULE', 'compallette.settings') != 'compallette.settings':
        raise RuntimeError('Exact disposable Django settings module required.')
    output = Path(args.output)
    private = output.with_name('bootstrap-private.json')
    if (output.parent != Path('/results') or not output.parent.is_dir() or output.parent.is_symlink() or
            output == private or output.suffix != '.json' or output.exists() or output.is_symlink() or
            private.exists() or private.is_symlink()):
        raise RuntimeError('Use a fresh bounded result path in /results.')
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'compallette.settings')
    import django
    django.setup()
    from django.apps import apps
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.core.management.base import CommandError
    from django.db import connection, transaction
    from django.db.migrations.executor import MigrationExecutor
    from mining_api.models import FacilityLayout, Node, Organisation, Site

    if any(connection.settings_dict.get(key) != expected['DB_' + key]
           for key in ('HOST', 'NAME', 'USER', 'PORT')):
        raise RuntimeError('Loaded database context mismatch.')
    if str(settings.COMPALLETTE_INSTALLATION_ID) != str(uuid.UUID(args.expected_installation)):
        raise RuntimeError('Loaded lab installation mismatch.')
    if connection.vendor != 'postgresql' or not 160000 <= connection.pg_version < 170000:
        raise RuntimeError('PostgreSQL16 required.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(),current_user')
        if cursor.fetchone() != (args.database, 'pilot_f'):
            raise RuntimeError('Connected context mismatch.')
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        raise RuntimeError('Migrate the disposable target separately first.')
    models = list(apps.get_app_config('mining_api').get_models())
    allowed = {'organisation', 'site', 'facilitylayout'}
    if get_user_model().objects.exists() or any(
            model.objects.exists() for model in models if model._meta.model_name not in allowed):
        raise RuntimeError('Comprehensive bootstrap inventory is not empty; never reset it.')
    if (Organisation.objects.count()!=1 or Site.objects.count()!=1 or FacilityLayout.objects.count()!=1
            or not Site.objects.filter(code='MINING-PILOT', organisation__slug='compallette-operations').exists()):
        raise RuntimeError('Unexpected migration seed context.')
    key_directory = Path('/tmp/pilot-f-bootstrap-keys')
    key_directory.mkdir(mode=0o700)
    settings.COMPALLETTE_DEVICE_KEY_DIR = str(key_directory)
    password = secrets.token_urlsafe(32)
    username = 'pilot-f-bootstrap'

    def answer(prompt):
        if 'username' in prompt.lower():
            return username
        if 'email' in prompt.lower():
            return 'bootstrap@example.test'
        raise RuntimeError('Unexpected interactive prompt; no automatic bypass.')

    captured = io.StringIO()
    class SimulatedTerminal(io.StringIO):
        def isatty(self):
            return True

    # Only operator input is simulated; actual Django commands, validators,
    # password hashing and database writes execute. Django requires a terminal
    # before prompting; this port prevents a silent non-TTY skip in the lab.
    # Never echo the password or bypass password validation.
    with (patch('builtins.input', side_effect=answer), patch('getpass.getpass', return_value=password),
          patch('sys.stdin', new=SimulatedTerminal()),
          contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured)):
        call_command('bootstrap_pilot')
    user = get_user_model().objects.get(username=username)
    if not (user.is_active and user.is_staff and user.is_superuser and user.check_password(password)):
        raise RuntimeError('Created administrator validation failed.')
    site = Site.objects.get(code='PILOT')
    counts = {model._meta.label: model.objects.count() for model in models}
    if Site.objects.count()!=1 or any(
            count for name,count in counts.items() if name.split('.')[-1].lower() not in allowed):
        raise RuntimeError('Bootstrap fabricated operational entities.')
    layout = FacilityLayout.objects.get(site=site)
    if layout.geometry.get('features'):
        raise RuntimeError('Bootstrap contains fabricated layout features.')

    class ExpectedRollback(Exception):
        pass

    refused = False
    try:
        with transaction.atomic():
            Node.objects.create(node_id='F-BOOTSTRAP-REFUSAL', is_simulated=True)
            try:
                with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                    call_command('bootstrap_pilot')
            except CommandError as error:
                refused = 'operational data' in str(error)
            if not refused or get_user_model().objects.count()!=1:
                raise RuntimeError('Occupied bootstrap did not refuse before administrator mutation.')
            raise ExpectedRollback()
    except ExpectedRollback:
        pass
    if Node.objects.exists():
        raise RuntimeError('Negative lab fixture escaped rollback.')
    readiness = io.StringIO()
    call_command('check_deployment_readiness', stdout=readiness)
    result = {'task': 'F4', 'status': 'PASS', 'scope': 'Actual Django/PostgreSQL bootstrap with simulated input',
              'installation_id': args.expected_installation, 'source_revision': settings.COMPALLETTE_BUILD_REVISION,
              'database': args.database, 'input_scope': 'Simulated terminal/input/getpass; actual Django commands and validators',
              'administrator_count': get_user_model().objects.count(), 'site_count': Site.objects.count(),
              'operational_counts': counts, 'empty_layout': True, 'occupied_bootstrap_refused': refused,
              'readiness': json.loads(readiness.getvalue()), 'manual_operator_training': 'NOT RUN',
              'deployment_cutover_or_hardware_actions': False}
    # Keep the synthetic credential out of shared result metadata.
    # Set owner-only permissions at creation, including when the process umask
    # permits shared reads. Exclusive creation also refuses a raced symlink.
    descriptor = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump({'username': username, 'password': password}, stream)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps({'task': 'F4', 'status': 'PASS', 'operational_entities_created': False}))


if __name__ == '__main__':
    main()
