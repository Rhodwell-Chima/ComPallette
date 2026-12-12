"""Linux desktop, serial, and local Docker Engine integration."""

from contextlib import contextmanager
from base64 import b64encode
import errno
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys


NAME = 'linux'
TOOL_SUFFIX = ''
OVERLAY = 'deploy/setup-wizard.linux.compose.yml'
APP_NAME = 'compallette-setup'
PYINSTALLER_OPTIONS = []


def release_dependencies(executable):
    return {}


def state_root():
    base = Path(os.environ.get('XDG_STATE_HOME', ''))
    if not base.is_absolute():
        base = Path.home() / '.local' / 'state'
    return base / 'compallette-setup'


def protect(path):
    from ..kit import require
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(),
            'The setup state directory must be a private directory owned by your account.')
    require(info.st_mode & 0o077 == 0, 'Restrict access to your setup state directory before continuing.')


@contextmanager
def application_lock():
    import fcntl
    from ..kit import SetupError, require
    require(os.geteuid() != 0, 'Open the wizard as the site operator, without sudo.')
    root = state_root()
    protect(root)
    previous = os.umask(0o077)
    if getattr(sys, 'frozen', False):
        # PyInstaller preserves the original value for subprocesses using system libraries.
        original = os.environ.pop('LD_LIBRARY_PATH_ORIG', None)
        if original is None:
            os.environ.pop('LD_LIBRARY_PATH', None)
        else:
            os.environ['LD_LIBRARY_PATH'] = original
    try:
        descriptor = os.open(root / 'wizard.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(descriptor, 'r+') as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise SetupError('The setup lock must be a private file owned by your account.')
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SetupError('Close the other setup wizard before starting another.') from error
            yield
    finally:
        os.umask(previous)


def docker_command():
    from ..kit import require
    from ..usb import execute
    context = execute(['docker', 'context', 'show'], 'Install Docker Engine and the Docker Compose plugin.').strip()
    require(re.fullmatch(r'[A-Za-z0-9_.-]+', context), 'Choose a local Docker context.')
    value = execute(['docker', 'context', 'inspect', context, '--format', '{{json .Endpoints.docker.Host}}'],
                    'Could not inspect the selected Docker context.')
    endpoint = json.loads(value)
    require(endpoint in ('unix:///var/run/docker.sock', 'unix:///run/docker.sock'),
            'Select the local Docker Engine context on /var/run/docker.sock.')
    command = ['docker', '--context', context]
    value = execute([*command, 'info', '--format', '{{json .SecurityOptions}}'],
                    'Start Docker Engine and ask your administrator to grant access to its local socket.')
    options = json.loads(value) or []
    require(not any('rootless' in item or 'name=userns' in item for item in options),
            'This Linux kit needs local Docker Engine without rootless or user-namespace remapping.')
    return command


def validate_compose(version):
    from ..kit import require
    match = re.match(r'v?(\d+)\.(\d+)\.(\d+)', version.strip())
    require(match and tuple(map(int, match.groups())) >= (2, 24, 4), 'Install Docker Compose 2.24.4 or newer.')


def compose_command(docker):
    from ..kit import SetupError
    from ..usb import execute
    try:
        execute([*docker, 'compose', 'version', '--short'], 'Docker Compose plugin is unavailable.')
    except SetupError:
        # Nix can provide Compose as a standalone binary. With Docker host/context
        # overrides removed, it uses the same validated system socket.
        return ['docker-compose']
    return [*docker, 'compose']


def network_address(hostname):
    from ..kit import require
    candidates = {entry[4][0] for entry in socket.getaddrinfo(hostname, None, socket.AF_INET)}
    local = []
    for address in sorted(candidates):
        if ipaddress.ip_address(address).is_loopback:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.bind((address, 0))
            except OSError:
                continue
        local.append(address)
    require(len(local) == 1, 'The site hostname must resolve to one LAN address on this Linux PC.')
    return local[0]


def port_available(address, port):
    # An unprivileged bind to ports 80/443 can fail even when the port is free.
    # A successful TCP connection catches active listeners; Docker checks socket
    # availability again when it actually publishes the port.
    for host in (address, '127.0.0.1'):
        with socket.socket() as probe:
            probe.settimeout(0.25)
            if probe.connect_ex((host, port)) == 0:
                raise OSError(errno.EADDRINUSE, 'port in use')


def device_path(port):
    for directory in ('/dev/serial/by-id', '/dev/serial/by-path'):
        matches = sorted(path for path in Path(directory).glob('*') if path.resolve() == Path(port.device).resolve())
        if len(matches) == 1:
            return str(matches[0])
    return port.device


def serial_options():
    return {'exclusive': True}


def serial_error(error):
    if getattr(error, 'errno', None) in (errno.EACCES, errno.EPERM):
        return 'Serial access denied. Ask your administrator for access to the device group, then sign out and back in.'
    if getattr(error, 'errno', None) in (errno.EBUSY, errno.EAGAIN):
        return 'The serial port is busy. Close Serial Monitor and other serial tools, then retry.'
    return None


def storage_files(server, worker_password):
    server.mqtt.mkdir(exist_ok=True, mode=0o700)


def seed(server, action, files):
    data = {'action': action, 'files': {name: b64encode(value).decode('ascii') for name, value in files.items()}}
    server.compose('--profile', 'setup-wizard', 'run', '--rm', '-T', '--no-deps', 'setup-volumes',
                   'python', '-m', 'mining_api.setup_volumes', data=json.dumps(data),
                   message='Could not prepare the Linux setup volumes. Check Docker and retry.')


def initialize_storage(server, worker_password):
    paths = {'https/fullchain.pem': 'https_cert', 'https/privkey.pem': 'https_key',
             'broker-tls/server.crt': 'mqtt_cert', 'broker-tls/server.key': 'mqtt_key',
             'broker-tls/ca.crt': 'mqtt_ca', 'worker/ca.crt': 'mqtt_ca'}
    files = {name: server.kit.certs[cert].read_bytes() for name, cert in paths.items()}
    files.update({'broker/mosquitto.conf': server.kit.files['deploy/mosquitto/mosquitto.conf'].read_bytes(),
                  'broker/acl': server.kit.files['deploy/mosquitto/acl.example'].read_bytes(),
                  'broker/passwords': (server.mqtt / 'passwords').read_bytes(),
                  'worker/mqtt-worker-password': worker_password.encode('ascii')})
    seed(server, 'initialize', files)


def publish_passwords(server):
    seed(server, 'broker', {'broker/passwords': (server.mqtt / 'passwords').read_bytes()})


def stage_device(server, directory, credentials, fields):
    from ..kit import require
    from ..server import save_json
    result = server.local('stage-export', credentials, **fields)
    bundles = result.get('bundles', {})
    expected = {'device-trust.json'}
    if fields['role'] == 'gateway':
        expected.add('gateway-credentials.json')
    require(set(bundles) == expected, 'The private enrollment bundle is incomplete.')
    for name, contents in bundles.items():
        save_json(directory / name, contents)


def cleanup(server, credentials, fields):
    server.local('cleanup', credentials, **fields)
