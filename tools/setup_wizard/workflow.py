"""Resumable orchestration for one site and one connected device at a time."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from time import monotonic, sleep
from uuid import uuid4

from .kit import FS_BYTES, NODE_ID, SetupError, require
from .server import save_json
from .usb import USB, build_image


def now():
    return datetime.now(timezone.utc).isoformat()


def wait_for(function, timeout, error):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if result := function():
            return result
        sleep(0.75)
    raise SetupError(error)


class Workflow:
    def __init__(self, server, usb: USB, report):
        self.server, self.usb, self.report = server, usb, report
        self.kit = server.kit
        self.started = monotonic()
        self.started_at = now()
        self.records = server.root / 'devices'
        self.record = self.records / f'{usb.hardware}.json'

    def checkpoint(self, **changes):
        self.run.update(changes)
        save_json(self.record, self.run)

    def run_setup(self, credentials, role, node_id, zone, wifi_password):
        profile = self.kit.profile
        is_gateway = role == 'gateway'
        require(role in ('gateway', 'wearable', 'anchor') and NODE_ID.fullmatch(node_id),
                'Enter a valid device ID using up to 23 letters, digits, hyphens, or underscores.')
        require(role != 'anchor' or zone in {item['code'] for item in profile['zones']}, 'Select an installation zone.')
        if is_gateway:
            require(8 <= len(wifi_password.encode()) <= 63 and wifi_password.isprintable(),
                    'Enter the gateway Wi-Fi password (8–63 bytes).')
        install = self.server.initialize() if is_gateway else self.server.load_installation()
        if not is_gateway:
            require((self.server.root / 'gateway-ready.json').is_file(), 'Verify the site gateway before adding a device.')
        self.records.mkdir(exist_ok=True)
        identity = {'installation': install['id'], 'release': self.kit.release_digest, 'chip': self.usb.chip,
                    'hardware': self.usb.hardware, 'role': role, 'node_id': node_id, 'zone': zone,
                    'operator': credentials['username']}
        if self.record.exists():
            self.run = json.loads(self.record.read_text(encoding='utf-8'))
            require(self.run['identity'] == identity, 'This device has a different recorded setup. Use its original selections or manual setup.')
        else:
            self.run = {'identity': identity, 'run_id': str(uuid4()), 'after': now()}
            self.checkpoint()
        stage = self.server.staging / self.run['run_id']
        stage.mkdir(exist_ok=True)

        self.report('Checking the USB device and starting the server…')
        with ThreadPoolExecutor(max_workers=2) as parallel:
            if is_gateway:
                database = parallel.submit(self.server.database)
            if not self.run.get('flash_started'):
                self.usb.inspect_blank(stage)
            if is_gateway:
                database.result()

        fields = {'site_name': profile['site_name'], 'zones': profile['zones']}
        auth = self.server.local('bootstrap', credentials, **fields) if is_gateway else self.server.local('session', credentials)
        site = auth['site']
        require(auth['installation'] == install['id'], 'Server installation ID does not match the wizard record.')
        if is_gateway:
            self.report('Starting the Cockpit and signing in…')
            self.server.web_services()
        self.server.cockpit.login(credentials['username'], credentials['password'], site)

        def records():
            return self.server.cockpit.request(f'/api/v1/gateways?site={site}')

        if is_gateway and not self.run.get('gateway'):
            result = self.server.cockpit.request('/api/v1/gateways', {
                'site': site, 'action': 'register', 'operation_id': self.run['run_id'],
                'node_id': node_id, 'hardware_id': self.usb.hardware,
            })
            self.checkpoint(gateway=result['gateway_id'])
        gateways = records()['gateways']
        gateway = next((item for item in gateways if item['active'] and
                        (item['id'] == self.run.get('gateway') if is_gateway else
                         item['node_id'] == profile['gateway_id'] and item['credentials_installed'])), None)
        require(gateway, 'The site gateway is unavailable. Set up and verify it first.')
        self.checkpoint(gateway=gateway['id'])
        local = {'gateway': gateway['id'], 'hardware': self.usb.hardware, 'role': role, 'node_id': node_id,
                 'run_id': self.run['run_id'], 'ntp_host': profile['ntp_host']}

        if not self.run.get('flash_started'):
            self.report('Preparing the device enrollment image…')
            self.server.host.stage_device(self.server, stage, credentials, local)
            build_image(self.kit, stage, role)

        with ThreadPoolExecutor(max_workers=2) as parallel:
            if is_gateway:
                broker = parallel.submit(self.server.broker, stage, gateway['credentials_installed'])
            self.prepare_flash(stage)
            if is_gateway:
                broker.result()
                if not gateway['credentials_installed']:
                    self.server.local('activate', credentials, **local)

        self.report('Applying USB network settings and waiting for the mesh…')
        network = {'role': {'wearable': 0, 'anchor': 1, 'gateway': 2}[role], 'channel': profile['channel'],
                   'mesh_ssid': profile['mesh_ssid'], 'mesh_password': install['mesh_password']}
        if is_gateway:
            network.update(device_id=node_id, zone=zone, ssid=profile['wifi_ssid'], password=wifi_password,
                           broker=self.server.broker_url,
                           retry_wifi=bool(self.run.get('network_attempted') and not self.run.get('ready')))
        self.usb.status(install['id'])
        self.checkpoint(network_attempted=True)
        self.usb.configure(install['id'], network)

        if not is_gateway:
            self.report('Waiting for discovery and signed commissioning…')
            self.commission(records, gateway['id'], role, node_id, site, zone)
        self.report('Waiting for fresh authenticated data from the device…')
        nonce = self.usb.status(install['id'])['nonce']

        def evidence():
            if monotonic() - self.started >= 120:
                self.report('Still verifying. Waiting for authenticated data from this device…')
            result = self.server.local('evidence', credentials, nonce=nonce, after=self.started_at, **local)
            return result['verified']

        wait_for(evidence, 65, 'No authenticated data arrived from this boot. Check network reachability and retry.')
        self.server.host.cleanup(self.server, credentials, local)
        self.checkpoint(ready=True, seconds=round(monotonic() - self.started, 2))
        if is_gateway:
            save_json(self.server.root / 'gateway-ready.json', {'hardware': self.usb.hardware, 'gateway': gateway['id']})
        for filename in ('littlefs.bin', 'device-trust.json', 'gateway-credentials.json'):
            (stage / filename).unlink(missing_ok=True)
        return self.run['seconds']

    def prepare_flash(self, stage):
        image = stage / 'littlefs.bin'
        if self.run.get('flashed'):
            # No flash commands on a device already booting its installed application.
            return
        require(image.is_file() and image.stat().st_size == FS_BYTES, 'The prepared enrollment image is missing. Use manual setup.')
        self.report('Writing and verifying the firmware and enrollment…')
        if self.run.get('flash_started'):
            try:
                self.usb.flash(image, verify_only=True)
            except SetupError:
                # Retry a write only if every byte is still erased. Preserve partial and unknown contents.
                self.usb.inspect_blank(stage)
                self.usb.flash(image)
        else:
            self.checkpoint(flash_started=True)
            self.usb.flash(image)
        self.checkpoint(flashed=True)

    def commission(self, records, gateway, role, node_id, site, zone):
        def command_record():
            return next((row for row in records()['commands'] if row['id'] == self.run['assignment']['operation_id']), None)

        if assignment := self.run.get('assignment'):
            prior = command_record()
            if prior and prior.get('can_retry_provisioning'):
                assignment = {'operation_id': str(uuid4()), 'retry_command_id': prior['id'],
                              'kind': 'PROVISION', 'gateway_id': gateway}
                self.checkpoint(assignment=assignment)
        else:
            discovery = wait_for(lambda: next((row for row in records()['discoveries'] if
                                 row['gateway_id'] == gateway and row['hardware_id'] == self.usb.hardware
                                 and row['provisionable'] and datetime.fromisoformat(row['last_seen'].replace('Z', '+00:00')) >=
                                 datetime.fromisoformat(self.run['after'])), None), 45,
                                 'The gateway has not discovered this device. Check the mesh channel and local time.')
            zone_id = None
            if role == 'anchor':
                zones = self.server.cockpit.request(f'/api/v1/sites/{site}/zones')['zones']
                zone_id = next((item['id'] for item in zones if item['code'] == zone and item.get('active', True)), None)
                require(zone_id, 'The selected anchor zone is unavailable at this site.')
            assignment = {'operation_id': str(uuid4()), 'kind': 'PROVISION', 'gateway_id': gateway,
                          'discovery_id': discovery['id'], 'expected_version': discovery['version'],
                          'node_id': node_id, 'role': role.upper(), 'zone_id': zone_id}
            self.checkpoint(assignment=assignment)

        if command_record() is None:
            self.server.cockpit.request('/api/v1/commands', assignment)

        def confirmed():
            row = command_record()
            if row and row['state'] in ('REJECTED', 'EXPIRED', 'CANCELLED'):
                raise SetupError('The commissioning request did not complete. Review the device and retry.')
            return row and row['state'] == 'DEVICE_CONFIRMED'

        wait_for(confirmed, 50, 'Waiting for the device to confirm its assignment. Retry to check this same request.')
