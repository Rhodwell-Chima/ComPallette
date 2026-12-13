"""Guarded Goal F2 lab orchestration. Never connects to operational resources.

Run stages in order: setup, prepare, backup, restore, verify. All material is
synthetic and stays below ignored build/goal-f/recovery. No overwrite/reset path.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tarfile
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / 'build' / 'goal-f'
WORK = LAB / 'recovery'
SOURCE = 'compallete-pilot-f-db'
TARGET = 'compallete-pilot-f-restore-db'
NETWORK = 'compallete-pilot-f-verification'
SOURCE_DB = 'compallete_pilot_f_recovery_source'
TARGET_DB = 'compallete_pilot_f_recovery_target'
POSTGRES = 'postgres@sha256:721873c34ceb9f8d8fc265984940dc982404c105f19ad51be9fdc5970a6080ea'
TEST_IMAGE = 'compallete-platform-test:latest'


class OccupiedTarget(RuntimeError):
    pass


class ChecksumMismatch(RuntimeError):
    pass


def process_evidence(result):
    """Never persist arbitrary child stdout/stderr, even in private lab logs."""
    return {'exit_status': result.returncode,
            'stdout_bytes': len(result.stdout.encode()), 'stderr_bytes': len(result.stderr.encode()),
            'output_sha256': hashlib.sha256((result.stdout + result.stderr).encode()).hexdigest()}


def frozen_source(revision='initial'):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,32}', revision):
        raise RuntimeError('Invalid frozen source revision label.')
    suffix = '' if revision == 'initial' else '-' + revision
    destination = WORK / ('source-code' + suffix)
    manifest_path = WORK / ('source-manifest' + suffix + '.json')
    if destination.exists():
        inventory = json_read(manifest_path)
        if any(sha(destination / name) != value for name, value in inventory.items()):
            raise RuntimeError('Frozen application source mismatch.')
        return destination
    names = subprocess.check_output(['git', 'ls-files', '-z', 'backend/django', 'tests/fixtures'], cwd=ROOT).decode().split('\0')
    names += [p.relative_to(ROOT).as_posix() for pattern in ('mining_api/*.py', 'mining_api/migrations/*.py',
        'mining_api/management/commands/*.py') for p in (ROOT / 'backend/django').glob(pattern)]
    allowed = [name for name in sorted(set(names)) if name and
        (Path(name).suffix in ('.py', '.html') or name.startswith('tests/fixtures/') or
         Path(name).name in ('requirements.txt', 'requirements.lock'))]
    destination.mkdir(mode=0o700)
    inventory = {}
    for name in allowed:
        source = ROOT / name
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT.resolve()):
            raise RuntimeError('Linked or escaping code source refused.')
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as output, source.open('rb') as stream:
            shutil.copyfileobj(stream, output)
        inventory[name] = sha(target)
    write_json(manifest_path, inventory)
    return destination


def validate_application_environment(path, *, target):
    values = environment(path)
    context = json_read(LAB / 'context.json')
    expected = {'DB_HOST': TARGET if target else SOURCE, 'DB_NAME': TARGET_DB if target else SOURCE_DB,
        'DB_USER': 'pilot_f', 'DB_PORT': '5432', 'COMPALLETTE_PILOT_F_VERIFICATION': '1',
        'COMPALLETTE_ALLOW_LEGACY_EVENTS': '0', 'COMPALLETTE_DEVICE_KEY_DIR': '/recovery/enrollment',
        'COMPALLETTE_INSTALLATION_ID': context['installation_id'], 'PYTHONPATH': '/workspace/backend/django'}
    if any(values.get(key) != value for key, value in expected.items()):
        raise RuntimeError('Application environment does not match the exact isolated recovery context.')
    if values.get('DJANGO_SETTINGS_MODULE', 'compallette.settings') != 'compallette.settings':
        raise RuntimeError('Unexpected application settings module.')


def run(arguments, *, data=None, expected=0):
    result = subprocess.run(['docker', *arguments], input=data, capture_output=True,
                            encoding='utf-8', timeout=300)
    if result.returncode != expected:
        # No raw input, inspect environments or password-bearing command text.
        raise RuntimeError(f'Fixture Docker operation failed (exit={result.returncode}); inspect retained lab logs.')
    return result.stdout.strip()


def json_read(path):
    data = Path(path).read_bytes()
    return json.loads(data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'))


def write_json(path, data):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            value.update(block)
    return value.hexdigest()


def environment(path):
    return dict(line.split('=', 1) for line in Path(path).read_text(encoding='utf-8-sig').splitlines()
                if line and not line.startswith('#'))


def save_environment(path, values):
    with Path(path).open('x', encoding='utf-8') as stream:
        stream.write(''.join(f'{key}={value}\n' for key, value in values.items()))
    os.chmod(path, 0o600)


def checked_container(name, expected_id):
    item = json.loads(run(['inspect', name]))[0]
    if (item['Id'] != expected_id or item['Config']['Labels'].get('compallete.verification') != 'goal-f'
            or not item['State']['Running'] or set(item['NetworkSettings']['Networks']) != {NETWORK}
            or any(item['NetworkSettings']['Ports'].values())):
        raise RuntimeError('Disposable container identity/isolation mismatch; no operation permitted.')
    return item


def source_guard():
    context = json_read(LAB / 'resource-identities.json')
    checked_container(SOURCE, context['container'])
    network = json.loads(run(['network', 'inspect', NETWORK]))[0]
    if network['Id'] != context['network'] or not network['Internal']:
        raise RuntimeError('Expected exact private verification network.')


def target_guard():
    context = json_read(WORK / 'target-identity.json')
    checked_container(TARGET, context['container'])


def sql(container, database, text, *, user):
    return run(['exec', '-i', container, 'psql', '-X', '-U', user, '-d', database,
                '-v', 'ON_ERROR_STOP=1', '-At'], data=text)


def target_empty():
    target_guard()
    count = sql(TARGET, TARGET_DB,
        "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';", user='restore_operator')
    if not count.isdecimal():
        raise RuntimeError('Invalid target emptiness response.')
    if int(count) > 0:
        raise OccupiedTarget('Restore target is occupied; never clean/overwrite it.')


def application(stage, *, target=False, output=None, code_revision='initial'):
    source_guard()
    if target:
        target_guard()
    private = WORK / ('restored-private' if target else 'source-private')
    envfile = WORK / 'target.env' if target else private / 'runtime.env'
    validate_application_environment(envfile, target=target)
    output = output or f'{stage}.json'
    if (WORK / output).exists():
        raise RuntimeError('Evidence output exists; preserve it instead of overwriting.')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}\.json', output):
        raise RuntimeError('Use a bounded evidence basename, not a path.')
    logfile = WORK / f'{Path(output).stem}-console.log'
    if logfile.exists():
        raise RuntimeError('Stage log exists; preserve it before a separately named retry.')
    code = frozen_source(code_revision)
    args = ['run', '--rm', '--label', 'compallete.verification=goal-f', '--network', NETWORK,
            '--read-only', '--tmpfs', '/tmp:rw,exec',
            '--mount', f'type=bind,source={code},target=/workspace,readonly',
            '--mount', f'type=bind,source={private},target=/recovery',
            '--mount', f'type=bind,source={WORK},target=/results',
            '--env-file', str(envfile), '-w', '/workspace/backend/django', TEST_IMAGE,
            'python', 'manage.py', 'verify_pilot_restore', '--stage', stage,
            '--expected-installation', json_read(LAB / 'context.json')['installation_id'],
            '--output', '/results/' + output]
    with logfile.open('x', encoding='utf-8') as stream:
        result = subprocess.run(['docker', *args], capture_output=True, encoding='utf-8', timeout=300)
        json.dump({**process_evidence(result), 'frozen_code_revision': code_revision}, stream)
    if result.returncode:
        raise RuntimeError(f'Restore verifier {stage} failed; retained bounded lab log, no output overwritten.')
    report = json_read(WORK / output)
    if report.get('passed') is not True:
        raise RuntimeError('Application stage did not explicitly pass.')
    return report


def setup():
    source_guard()
    if WORK.exists():
        raise RuntimeError('Recovery directory already exists; use its next explicit stage, never reset it.')
    if run(['ps', '-a', '--filter', 'name=^/' + TARGET + '$', '--format', '{{.Names}}']):
        raise RuntimeError('Target container name occupied.')
    exists = sql(SOURCE, 'postgres',
        f"SELECT count(*) FROM pg_database WHERE datname='{SOURCE_DB}';", user='pilot_f')
    if exists != '0':
        raise RuntimeError('Source fixture database exists; nothing will be reset.')
    WORK.mkdir(mode=0o700)
    private = WORK / 'source-private'
    private.mkdir(mode=0o700)
    original = environment(LAB / 'fixture.env')
    values = {**original, 'DB_NAME': SOURCE_DB, 'COMPALLETTE_DEVICE_KEY_DIR': '/recovery/enrollment'}
    save_environment(private / 'runtime.env', values)
    save_environment(WORK / 'target-postgres.env', {
        'POSTGRES_USER': 'restore_operator', 'POSTGRES_PASSWORD': secrets.token_urlsafe(32),
        'POSTGRES_DB': 'postgres'})
    run(['exec', SOURCE, 'createdb', '-U', 'pilot_f', '--template=template0', SOURCE_DB])
    code = frozen_source()
    args = ['run', '--rm', '--network', NETWORK, '--read-only', '--tmpfs', '/tmp:rw,exec',
            '--mount', f'type=bind,source={code},target=/workspace,readonly',
            '--env-file', str(private / 'runtime.env'), '-w', '/workspace/backend/django',
            TEST_IMAGE, 'python', 'manage.py', 'migrate', '--noinput']
    result = subprocess.run(['docker', *args], capture_output=True, encoding='utf-8', timeout=300)
    (WORK / 'source-migrate.log').write_text(json.dumps(process_evidence(result))+'\n')
    if result.returncode:
        raise RuntimeError('Fresh fixture migration failed; source preserved.')
    write_json(WORK / 'setup.json', {'status': 'PASS', 'source_database': SOURCE_DB,
        'source_revision': original['COMPALLETTE_BUILD_REVISION'], 'installation_id': original['COMPALLETTE_INSTALLATION_ID'],
        'source_database_created_from': 'template0', 'operational_resources_targeted': False})


def backup():
    source_guard()
    private = WORK / 'source-private'
    if not (WORK / 'prepare.json').is_file() or (WORK / 'database.dump').exists():
        raise RuntimeError('Need a completed prepared source and fresh backup output.')
    # Representative external materials are synthetic, never operational paths.
    infra = private / 'infrastructure'
    infra.mkdir(mode=0o700)
    tls_manifest = {item['name']: item['sha256'] for item in
                    json_read(LAB.parent / 'goal-e-integration' / 'frozen-manifest.json')['files']}
    for name in ('server.crt', 'server.key'):
        source = LAB.parent / 'goal-e-integration' / name
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT.resolve() / 'build' / 'goal-e-integration'):
            raise RuntimeError('Linked or escaping synthetic TLS source refused.')
        if sha(source) != tls_manifest.get(name):
            raise RuntimeError('Synthetic TLS source differs from recorded Goal E fixture.')
        shutil.copyfile(source, infra / name)
    (infra / 'broker-worker-password').write_text(secrets.token_urlsafe(32))
    gateway = json_read(private / 'fixture.json')['gateway']['node_id']
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', gateway):
        raise RuntimeError('Unexpected synthetic gateway identity.')
    (infra / 'acl').write_text(f'user {gateway}\ntopic readwrite compallette/v1/gateways/{gateway}/#\n')
    for path in infra.iterdir():
        os.chmod(path, 0o600)
    if any(p.is_symlink() for p in private.rglob('*')):
        raise RuntimeError('Symlink in protected fixture; preserve for inspection.')
    inventory = {p.relative_to(private).as_posix(): sha(p) for p in private.rglob('*') if p.is_file()}
    token = uuid.uuid4().hex
    remote = f'/tmp/f2-{token}.dump'
    began = time.monotonic()
    run(['exec', SOURCE, 'pg_dump', '-U', 'pilot_f', '-d', SOURCE_DB, '--format=custom', '--file', remote])
    run(['cp', SOURCE + ':' + remote, str(WORK / 'database.dump')])
    with (WORK / 'database.dump').open('rb') as stream:
        if stream.read(5) != b'PGDMP':
            raise RuntimeError('Custom dump signature missing.')
    roles_remote = f'/tmp/f2-{token}-roles.sql'
    run(['exec', SOURCE, 'pg_dumpall', '-U', 'pilot_f', '--globals-only', '--no-role-passwords', '--file', roles_remote])
    run(['cp', SOURCE + ':' + roles_remote, str(WORK / 'roles-without-passwords.sql')])
    with tarfile.open(WORK / 'protected-config.tar.gz', mode='x:gz') as archive:
        for name in sorted(inventory):
            archive.add(private / name, arcname=name, recursive=False)
    if inventory != {p.relative_to(private).as_posix(): sha(p) for p in private.rglob('*') if p.is_file()}:
        raise RuntimeError('Protected material changed during backup.')
    for name in ('database.dump', 'protected-config.tar.gz', 'roles-without-passwords.sql'):
        os.chmod(WORK / name, 0o600)
    names = subprocess.check_output(['git', 'ls-files', '-z', 'backend/django'], cwd=ROOT).decode().split('\0')
    names += [p.relative_to(ROOT).as_posix() for pattern in ('mining_api/*.py', 'mining_api/migrations/*.py',
        'mining_api/management/commands/*.py') for p in (ROOT / 'backend/django').glob(pattern)]
    source_hashes = {name: sha(ROOT / name) for name in sorted(set(names)) if name and
        (Path(name).suffix in ('.py', '.html') or Path(name).name in
         ('Dockerfile', '.dockerignore', 'requirements.txt', 'requirements.lock'))}
    manifest = {'status': 'PASS', 'recorded_utc': datetime.now(timezone.utc).isoformat(),
        'source_sha256': source_hashes, 'orchestrator_sha256': sha(Path(__file__)),
        'test_image_identity': run(['image', 'inspect', TEST_IMAGE, '--format', '{{.Id}}']),
        'database_dump': {'format': 'CUSTOM', 'sha256': sha(WORK / 'database.dump'),
        'bytes': (WORK / 'database.dump').stat().st_size}, 'external_backup': {'sha256': sha(WORK / 'protected-config.tar.gz'),
        'bytes': (WORK / 'protected-config.tar.gz').stat().st_size, 'files': inventory},
        'globals': {'path': 'roles-without-passwords.sql', 'sha256': sha(WORK / 'roles-without-passwords.sql'),
                    'required_owner_role': 'pilot_f', 'role_passwords_included': False,
                    'automatic_globals_execution': False},
        'pg_dump_version': run(['exec', SOURCE, 'pg_dump', '--version']),
        'elapsed_seconds': round(time.monotonic()-began, 3),
        'source': json_read(WORK / 'setup.json'), 'writers': 'No application/worker/watchdog writers on this dedicated source fixture.',
        'external_evidence_scope': 'Matching fixture enrollment/runtime configuration plus representative synthetic broker/TLS material; F2 does not itself prove broker recovery.',
        'checksum_is_encryption': False}
    write_json(WORK / 'backup.json', manifest)


def extract_verified(archive_path, destination, expected, inventory):
    if sha(archive_path) != expected:
        raise ChecksumMismatch('Protected archive checksum mismatch.')
    destination.mkdir(mode=0o700)  # exclusive destination
    with tarfile.open(archive_path, 'r:gz') as archive:
        names = set()
        for member in archive.getmembers():
            name = member.name
            path = (destination / name).resolve()
            if (not member.isfile() or name not in inventory or name in names or
                    not path.is_relative_to(destination.resolve())):
                raise RuntimeError('Unexpected, duplicate, linked or escaping archive member.')
            names.add(name)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open('xb') as output, archive.extractfile(member) as source:
                shutil.copyfileobj(source, output)
            os.chmod(path, 0o600)
        if names != set(inventory):
            raise RuntimeError('Missing protected files.')
    if any(sha(destination / name) != value for name, value in inventory.items()):
        raise RuntimeError('Restored protected-file digest mismatch.')


def restore():
    source_guard()
    manifest = json_read(WORK / 'backup.json')
    if sha(WORK / 'database.dump') != manifest['database_dump']['sha256']:
        raise RuntimeError('Dump checksum mismatch; no restore attempted.')
    # Exercise actual checksum refusal before any extraction or database writes.
    corrupt = WORK / 'corrupt-config.tar.gz'
    with corrupt.open('xb') as stream:
        stream.write(b'not the protected archive')
    refused = False
    try:
        extract_verified(corrupt, WORK / 'must-not-exist', manifest['external_backup']['sha256'], manifest['external_backup']['files'])
    except ChecksumMismatch:
        refused = not (WORK / 'must-not-exist').exists()
    if not refused:
        raise RuntimeError('Checksum refusal test failed.')
    extract_verified(WORK / 'protected-config.tar.gz', WORK / 'restored-private',
        manifest['external_backup']['sha256'], manifest['external_backup']['files'])
    original = environment(WORK / 'restored-private' / 'runtime.env')
    save_environment(WORK / 'target.env', {**original, 'DB_HOST': TARGET, 'DB_NAME': TARGET_DB})
    target_id = run(['run', '-d', '--name', TARGET, '--label', 'compallete.verification=goal-f',
        '--network', NETWORK, '--memory', '512m', '--cpus', '1', '--shm-size', '128m',
        '--tmpfs', '/var/lib/postgresql/data:rw,size=268435456',
        '--env-file', str(WORK / 'target-postgres.env'), POSTGRES])
    write_json(WORK / 'target-identity.json', {'container': target_id})
    deadline = time.monotonic()+30
    while True:
        result = subprocess.run(['docker', 'exec', TARGET, 'pg_isready', '-U', 'restore_operator', '-d', 'postgres'], capture_output=True)
        if result.returncode == 0:
            break
        if time.monotonic()>deadline:
            raise RuntimeError('Fresh restore server not ready.')
        time.sleep(0.5)
    run(['exec', TARGET, 'createdb', '-U', 'restore_operator', '--template=template0', TARGET_DB])
    target_empty()
    remote = '/tmp/pilot-f-source.dump'
    run(['cp', str(WORK / 'database.dump'), TARGET + ':' + remote])
    args = ['exec', TARGET, 'pg_restore', '--exit-on-error', '--single-transaction',
            '-U', 'restore_operator', '--dbname', TARGET_DB, remote]
    began = time.monotonic()
    failed = subprocess.run(['docker', *args], capture_output=True, encoding='utf-8', timeout=120)
    (WORK / 'missing-role-restore.log').write_text(json.dumps(process_evidence(failed))+'\n')
    if failed.returncode == 0 or 'role "pilot_f" does not exist' not in failed.stderr:
        raise RuntimeError('Expected missing-owner-role refusal was not observed.')
    target_empty()  # single transaction must leave zero tables
    password = original['DB_PASSWORD']
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', password):
        raise RuntimeError('Unexpected synthetic fixture password format.')
    sql(TARGET, 'postgres', f"CREATE ROLE pilot_f LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '{password}';\n"
        f'ALTER DATABASE {TARGET_DB} OWNER TO pilot_f;', user='restore_operator')
    target_empty()
    result = subprocess.run(['docker', *args], capture_output=True, encoding='utf-8', timeout=120)
    (WORK / 'restore-console.log').write_text(json.dumps(process_evidence(result))+'\n')
    if result.returncode:
        raise RuntimeError('Strict transactional restoration failed; preserve the target.')
    occupied_refused = False
    try:
        target_empty()
    except OccupiedTarget:
        occupied_refused = True
    if not occupied_refused:
        raise RuntimeError('Occupied target was not refused.')
    write_json(WORK / 'restore.json', {'status': 'PASS', 'restore_seconds': round(time.monotonic()-began, 3),
        'missing_role_failed_and_rolled_back': True, 'occupied_target_refused': True,
        'corrupt_archive_refused_before_extraction': True, 'strict_restore_flags': ['--exit-on-error', '--single-transaction'],
        'target_started_empty_from': 'template0 in a fresh PostgreSQL cluster; no migrations/bootstrap before restore',
        'source_and_target_clusters_distinct': True, 'external_files_verified': len(manifest['external_backup']['files']),
        'target_owner_role': 'pilot_f (LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE)',
        'actual_comparison_and_application_smoke': 'PENDING separate verify stage; dump creation/restore exit alone is not recovery proof'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=('setup', 'prepare', 'backup', 'restore', 'verify', 'snapshot', 'compare', 'smoke'), required=True)
    parser.add_argument('--output-name')
    parser.add_argument('--code-revision', default='initial')
    parser.add_argument('--run', action='store_true')
    options = parser.parse_args()
    if not options.run:
        print('Prepared disposable-only stage; --run executes it. No operational path exists.')
        return
    if options.stage == 'setup':
        setup()
    elif options.stage == 'prepare':
        application('prepare')
    elif options.stage == 'backup':
        backup()
    elif options.stage == 'restore':
        restore()
    elif options.stage == 'verify':
        application('compare', target=True, code_revision=options.code_revision)
        application('smoke', target=True, code_revision=options.code_revision)
    else:
        application(options.stage, target=True, output=options.output_name, code_revision=options.code_revision)
    print(json.dumps({'stage': options.stage, 'status': 'PASS', 'artifacts': 'build/goal-f/recovery',
                      'operational_resources_targeted': False}))


if __name__ == '__main__':
    main()
