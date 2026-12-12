"""Release and site inputs for a prepared setup kit."""

import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import socket
import ssl
import struct
import time


class SetupError(Exception):
    """A diagnostic safe to display and export."""


CHIPS = {'esp32': 0x1000, 'esp32s3': 0}
FLASH_BYTES = 4 * 1024 * 1024
FS_OFFSET = 0x310000
FS_BYTES = 0xE0000
HOSTNAME = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9.-]{0,47}[A-Za-z0-9])?')
NODE_ID = re.compile(r'[A-Za-z0-9_-]{1,23}')


def require(condition, message):
    if not condition:
        raise SetupError(message)


def flash_parts(table):
    """Validate the release partition table against the supported huge_app layout."""
    parts = {}
    for index in range(0, len(table) - 31, 32):
        entry = table[index:index + 32]
        if entry.startswith(b'\xeb\xeb'):
            require(entry[:16] == b'\xeb\xeb' + b'\xff' * 14 and
                    hashlib.md5(table[:index], usedforsecurity=False).digest() == entry[16:],
                    'Invalid firmware partition checksum.')
            break
        magic, kind, subtype, address, size, name, flags = struct.unpack('<HBBII16sI', entry)
        require(magic == 0x50AA and flags == 0 and name not in parts, 'Unsupported firmware partition table.')
        parts[name] = (kind, subtype, address, size)
    else:
        raise SetupError('The firmware partition checksum is missing.')
    expected = {
        'nvs': (1, 2, 0x9000, 0x5000), 'otadata': (1, 0, 0xE000, 0x2000),
        'app0': (0, 16, 0x10000, 0x300000), 'spiffs': (1, 0x82, FS_OFFSET, FS_BYTES),
        'coredump': (1, 3, 0x3F0000, 0x10000),
    }
    require({name.rstrip(b'\0').decode('ascii'): entry for name, entry in parts.items()} == expected,
            'This partition layout needs manual setup.')


def contained(root, filename):
    file = (root / filename).resolve()
    require(file.is_relative_to(root) and file.is_file(), 'A required kit file is missing or outside the kit.')
    return file


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_certificate(server, client, hostname):
    """Exercise chain, hostname, and validity checks before binding real ports."""
    client_input, client_output = ssl.MemoryBIO(), ssl.MemoryBIO()
    server_input, server_output = ssl.MemoryBIO(), ssl.MemoryBIO()
    local_client = client.wrap_bio(client_input, client_output, server_hostname=hostname)
    local_server = server.wrap_bio(server_input, server_output, server_side=True)
    connected = [False, False]
    for _ in range(8):
        for index, peer in enumerate((local_client, local_server)):
            if not connected[index]:
                try:
                    peer.do_handshake()
                except ssl.SSLWantReadError:
                    pass
                else:
                    connected[index] = True
        server_input.write(client_output.read())
        client_input.write(server_output.read())
        if all(connected):
            return
    raise SetupError('Could not verify the staged certificate chain.')


class Kit:
    def __init__(self, root, profile_path, *, host=None, native_tools=False):
        from .platforms import current

        self.host = host or current()
        self.root = root.resolve()
        try:
            release = self.root / 'release.json'
            manifest = json.loads(release.read_text(encoding='utf-8-sig'))
            self.release_digest = sha256_file(release)
            require(manifest['schema'] in (1, 2) and re.fullmatch(r'[0-9a-f]{12,64}', manifest['revision']),
                    'Unsupported release manifest.')
            target = manifest.get('platform', 'windows') if manifest['schema'] == 1 else manifest['platform']
            require(target == self.host.NAME and manifest.get('architecture', 'x86_64') == 'x86_64'
                    and platform.machine().lower() in ('x86_64', 'amd64'),
                    'Choose a kit built for this operating system and x86-64 architecture.')
            self.revision = manifest['revision']
            self.files = {}
            for filename, digest in manifest['files'].items():
                file = contained(self.root, filename)
                require(sha256_file(file) == digest, 'A kit file failed its release integrity check.')
                self.files[filename] = file
            names = ('esptool', 'espefuse', 'mklittlefs', 'mosquitto_passwd')
            if native_tools:
                require(self.host.NAME == 'linux', 'Native tool lookup is available on Linux.')
                found = {name: shutil.which(name) for name in names}
                require(all(found.values()), 'Install the native setup tools or use the Linux release launcher.')
                self.tools = {name: Path(path).resolve() for name, path in found.items()}
            else:
                self.tools = {name: self.files[f'bin/{name}{self.host.TOOL_SUFFIX}'] for name in names}
            self.images = manifest['images']
            tags = {f'compallette-{name}:{self.revision}' for name in ('django', 'cockpit', 'setup-postgres', 'setup-mosquitto')}
            require(set(self.images) == tags and all(re.fullmatch(r'sha256:[a-f0-9]{64}', value)
                                                    for value in self.images.values()), 'Missing pinned Docker images.')
            self.image_config_ids = manifest.get('image_config_ids', {})
            if self.image_config_ids:
                require(set(self.image_config_ids) == tags and all(re.fullmatch(r'sha256:[a-f0-9]{64}', value)
                                                                  for value in self.image_config_ids.values()),
                        'Invalid pinned Docker image config IDs.')
            self.firmware = {}
            for chip, boot_address in CHIPS.items():
                directory = f'firmware/{chip}'
                partitions = self.files[f'{directory}/partitions.bin']
                flash_parts(partitions.read_bytes())
                spans = [(boot_address, self.files[f'{directory}/bootloader.bin']), (0x8000, partitions),
                         (0xE000, self.files[f'{directory}/boot_app0.bin']),
                         (0x10000, self.files[f'{directory}/application.bin'])]
                limits = [0x8000, 0x9000, 0x10000, FS_OFFSET]
                require(all(0 < path.stat().st_size <= limit - offset
                            for (offset, path), limit in zip(spans, limits)), 'Firmware regions overlap.')
                self.firmware[chip] = spans

            path = profile_path.resolve()
            self.profile = json.loads(path.read_text(encoding='utf-8-sig'))
            self.certs = {name: contained(path.parent, self.profile['certificates'][name]) for name in
                          ('https_cert', 'https_key', 'https_ca', 'mqtt_cert', 'mqtt_key', 'mqtt_ca')}
            fingerprint = ''.join(sha256_file(item) for item in (path, *self.certs.values()))
            self.profile_digest = hashlib.sha256(fingerprint.encode('ascii')).hexdigest()
            p = self.profile
            require(all(HOSTNAME.fullmatch(p[field]) for field in ('hostname', 'ntp_host')),
                    'Enter valid LAN and time-server hostnames.')
            require(re.fullmatch(r'[A-Z0-9_-]{1,23}', p['site_code']) and 1 <= len(p['site_name']) <= 80,
                    'The site profile has an invalid name or code.')
            require(NODE_ID.fullmatch(p['gateway_id']) and 1 <= len(p['gateway_zone'].encode()) <= 23,
                    'The gateway ID or zone is invalid.')
            require(type(p['channel']) is int and 1 <= p['channel'] <= 13 and
                    all(1 <= len(p[field].encode()) <= 31 and p[field].isprintable()
                        for field in ('mesh_ssid', 'wifi_ssid')), 'The site profile has an invalid Wi-Fi network.')
            require(p['gateway_zone'] in {zone['code'] for zone in p['zones']} and
                    all(NODE_ID.fullmatch(zone['code']) and 1 <= len(zone['name']) <= 120 for zone in p['zones']),
                    'The site profile has an invalid zone list.')
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
            raise SetupError('The release manifest or site profile is incomplete or invalid.') from error

    def network_check(self):
        try:
            socket.getaddrinfo(self.profile['hostname'], None, socket.AF_INET)
            expected_names = {'https': {self.profile['hostname']}, 'mqtt': {self.profile['hostname'], 'mqtt'}}
            for service, names in expected_names.items():
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(self.certs[f'{service}_cert'], self.certs[f'{service}_key'])
                trust = ssl.create_default_context(cafile=self.certs[f'{service}_ca'])
                trust.hostname_checks_common_name = False
                for name in names:
                    verify_certificate(context, trust, name)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ntp:
                ntp.settimeout(2)
                ntp.connect((self.profile['ntp_host'], 123))
                stamp = struct.pack('!Q', int((time.time() + 2208988800) * 2**32))
                ntp.send(b'\x23' + b'\0' * 39 + stamp)
                reply = ntp.recv(512)
                require(len(reply) >= 48 and reply[0] & 7 == 4 and reply[0] >> 6 != 3 and
                        1 <= reply[1] <= 15 and reply[24:32] == stamp, 'The local time server did not return a usable response.')
                seconds = struct.unpack_from('!I', reply, 40)[0] - 2208988800
                require(abs(seconds - time.time()) <= 300, 'The site PC and local time server disagree. Check their clocks.')
        except (OSError, ValueError) as error:
            raise SetupError('Check the prepared LAN name, certificates, and local time server.') from error
