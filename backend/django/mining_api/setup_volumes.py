"""Seed the fixed Linux setup volumes from a private local input pipe."""

from base64 import b64decode
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import NamedTemporaryFile


ROOT = Path('/run/setup')
OWNERS = {'keys': 10001, 'staging': 10001, 'https': 101, 'broker': 1883,
          'broker-tls': 1883, 'worker': 10001}
SEED = {'https/fullchain.pem', 'https/privkey.pem', 'broker/mosquitto.conf', 'broker/acl',
        'broker-tls/ca.crt', 'broker-tls/server.crt', 'broker-tls/server.key',
        'worker/mqtt-worker-password', 'worker/ca.crt', 'broker/passwords'}


def seed(payload, root=ROOT):
    action, files = payload['action'], payload['files']
    expected = SEED if action == 'initialize' else {'broker/passwords'} if action == 'broker' else set()
    if not expected or set(files) != expected:
        raise ValueError('Invalid setup volume request.')
    contents = {name: b64decode(value, validate=True) for name, value in files.items()}
    if any(not value or len(value) > 262144 for value in contents.values()):
        raise ValueError('Invalid setup file size.')
    passwords = contents['broker/passwords'].splitlines()
    if not all(re.fullmatch(rb'[A-Za-z0-9_-]{1,23}:\$[A-Za-z0-9+/=$.-]+', row) for row in passwords):
        raise ValueError('Invalid Mosquitto password file.')

    for name, owner in OWNERS.items():
        path = root / name
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError('Invalid setup volume.')
        os.chmod(path, 0o700)
        os.chown(path, owner, owner)

    for name, value in contents.items():
        path = root / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError('Invalid existing setup file.')
        if path.exists() and action == 'initialize':
            # A retry can already have added the registered gateway hash.
            if name == 'broker/passwords' and contents[name].splitlines()[0] in path.read_bytes().splitlines():
                continue
            if path.read_bytes() != value:
                raise ValueError('Existing setup file differs from the prepared data.')
            continue
        if action == 'broker':
            previous = path.read_bytes().splitlines()
            # Replace/add only one gateway entry and keep the ingestion identity.
            before = {row.split(b':', 1)[0]: row for row in previous}
            after = {row.split(b':', 1)[0]: row for row in passwords}
            if (before.get(b'compallette-ingestion') != after.get(b'compallette-ingestion')
                    or not before.keys() <= after.keys() or len(passwords) != len(after)
                    or sum(before.get(key) != value for key, value in after.items()) > 1):
                raise ValueError('Existing broker identities must be preserved.')
        owner = OWNERS[path.parent.name]
        pending = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as output:
                pending = Path(output.name)
                output.write(value)
                output.flush()
                os.fsync(output.fileno())
                os.fchown(output.fileno(), owner, owner)
            pending.replace(path)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        seed(json.loads(sys.stdin.read(4 * 1024 * 1024)))
    except (KeyError, OSError, TypeError, ValueError):
        sys.exit('Setup volumes could not be initialized safely.')
