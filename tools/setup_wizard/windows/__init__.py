"""Windows application and Docker Desktop integration."""

from contextlib import contextmanager
import csv
import ctypes
import os
from pathlib import Path
import re
import shutil
import socket


NAME = 'windows'
TOOL_SUFFIX = '.exe'
OVERLAY = None
APP_NAME = 'ComPallete Setup'
PYINSTALLER_OPTIONS = ['--windowed']


def release_dependencies(executable):
    return {f'bin/{path.name}': path for path in executable.parent.glob('*.dll')}


def state_root():
    return Path(os.environ['LOCALAPPDATA']) / 'ComPallete Setup'


@contextmanager
def application_lock():
    from ..kit import SetupError
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    mutex = kernel.CreateMutexW(None, False, 'Local\\ComPalleteSetupWizard')
    try:
        if not mutex or ctypes.get_last_error() == 183:
            raise SetupError('Close the other setup wizard before starting another.')
        yield
    finally:
        if mutex:
            kernel.CloseHandle(mutex)


def protect(path):
    from ..kit import require
    from ..usb import execute
    path.mkdir(parents=True, exist_ok=True)
    identity = execute(['whoami', '/user', '/fo', 'csv', '/nh'], 'Could not verify the Windows account.')
    sid = next(csv.reader(identity.splitlines()))[1]
    require(re.fullmatch(r'S-1-[0-9-]+', sid), 'Could not verify the Windows account.')
    execute(['icacls', path, '/inheritance:r', '/grant:r', f'*{sid}:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F'],
            'Could not protect the installation folder.')


def docker_command():
    return ['docker', '--context', 'desktop-linux']


def validate_compose(version):
    return None


def compose_command(docker):
    return [*docker, 'compose']


def network_address(hostname):
    from ..kit import require
    addresses = {entry[4][0] for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    targets = {entry[4][0] for entry in socket.getaddrinfo(hostname, None, socket.AF_INET)}
    require(bool(addresses & targets), 'The site hostname must resolve to this Windows PC.')
    return '0.0.0.0'


def port_available(address, port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((address, port))


def device_path(port):
    return port.device


def serial_options():
    return {}


def serial_error(error):
    return None


def storage_files(server, worker_password):
    for directory in ('keys', 'mqtt/certs', 'https'):
        (server.root / directory).mkdir(parents=True, exist_ok=True)
    for name, destination in {'https_cert': 'https/fullchain.pem', 'https_key': 'https/privkey.pem',
                              'mqtt_cert': 'mqtt/certs/server.crt', 'mqtt_key': 'mqtt/certs/server.key',
                              'mqtt_ca': 'mqtt/certs/ca.crt'}.items():
        if not (server.root / destination).exists():
            shutil.copyfile(server.kit.certs[name], server.root / destination)
    if not (server.mqtt / 'acl').exists():
        shutil.copyfile(server.kit.files['deploy/mosquitto/acl.example'], server.mqtt / 'acl')
    if not (server.mqtt / 'worker-password').exists():
        (server.mqtt / 'worker-password').write_text(worker_password, encoding='ascii')


def initialize_storage(server, worker_password):
    return None


def publish_passwords(server):
    return None


def stage_device(server, directory, credentials, fields):
    server.local('stage', credentials, **fields)


def cleanup(server, credentials, fields):
    return None
