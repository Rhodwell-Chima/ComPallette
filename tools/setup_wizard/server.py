"""Installation-scoped Compose and authenticated Cockpit operations."""

import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import ssl
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from tools.install_gateway_broker_password import update_password_file
from .kit import SetupError, require
from .usb import execute


def save_json(path, value):
    pending = path.with_suffix('.pending')
    pending.write_text(json.dumps(value, indent=2), encoding='utf-8')
    pending.replace(path)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Cockpit:
    def __init__(self, kit):
        self.origin = f"https://{kit.profile['hostname']}"
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=kit.certs['https_ca'])),
                                   HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect())
        self.csrf = None

    def request(self, path, payload=None):
        headers = {'Accept': 'application/json', 'Referer': self.origin + '/'}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers.update({'Content-Type': 'application/json', 'Origin': self.origin, 'X-CSRFToken': self.csrf})
        try:
            with self.opener.open(Request(self.origin + path, data=data, headers=headers), timeout=4) as response:
                return json.load(response)
        except HTTPError as error:
            raise SetupError(f'The Cockpit refused the request (HTTP {error.code}). Check the credentials and site.') from error
        except (URLError, OSError, ValueError) as error:
            raise SetupError('Could not reach the Cockpit over verified HTTPS.') from error

    def login(self, username, password, site):
        self.csrf = self.request('/api/v1/auth/csrf')['csrfToken']
        response = self.request('/api/v1/auth/session', {'username': username, 'password': password})
        require(response.get('authenticated') and 'manage_devices' in response.get('site_capabilities', {}).get(str(site), []),
                'The account cannot manage devices at this site.')
        self.csrf = self.request('/api/v1/auth/csrf')['csrfToken']


class Server:
    def __init__(self, kit, root):
        self.kit, self.root = kit, root
        self.host = kit.host
        self.cockpit = Cockpit(kit)
        self.broker_url = f"mqtts://{kit.profile['hostname']}:8883"
        self.install_file = root / 'installation.json'
        self.env_file = root / 'compose.env'
        self.staging = root / 'staging'
        self.mqtt = root / 'mqtt'
        self.project = 'compallette-' + hashlib.sha256(str(root).lower().encode()).hexdigest()[:12]
        self.docker = self.host.docker_command()
        self.compose_program = self.host.compose_command(self.docker)
        self.command = [*self.compose_program, '--project-name', self.project, '--project-directory', kit.root,
                        '--env-file', self.env_file]
        overlays = ('docker-compose.yml', 'docker-compose.mqtt.yml', 'deploy/setup-wizard.compose.yml')
        if self.host.OVERLAY:
            overlays += (self.host.OVERLAY,)
        for compose in overlays:
            self.command.extend(['-f', kit.files[compose]])

    def preflight(self):
        mode = execute([*self.docker, 'info', '--format', '{{.OSType}}'], 'Start the local Docker engine in Linux container mode.')
        require(mode.strip() == 'linux', 'Start the local Docker engine in Linux container mode.')
        version = execute([*self.compose_program, 'version', '--short'], 'Install Docker Compose.')
        self.host.validate_compose(version)
        for tag, expected in self.kit.images.items():
            found = execute([*self.docker, 'image', 'inspect', '--format', '{{.Id}}', tag],
                            'A pinned Docker image is missing. Load the prepared kit first.').strip()
            require(found in (expected, self.kit.image_config_ids.get(tag)),
                    'A Docker image does not match the prepared release.')
        self.kit.network_check()
        self.bind_address = self.host.network_address(self.kit.profile['hostname'])
        if not self.install_file.exists():
            for port in (80, 443, 8883):
                try:
                    self.host.port_available(self.bind_address, port)
                except OSError as error:
                    raise SetupError(f'Port {port} is already in use on this PC.') from error

    def load_installation(self):
        require(self.install_file.is_file(), 'Set up and verify the gateway before adding another device.')
        if self.host.OVERLAY:
            self.host.protect(self.root)
        install = json.loads(self.install_file.read_text(encoding='utf-8'))
        require(install['release'] == self.kit.release_digest and install['profile'] == self.kit.profile_digest,
                'The install record belongs to a different site profile or release.')
        return install

    def initialize(self):
        if self.install_file.exists():
            install = self.load_installation()
        else:
            self.host.protect(self.root)
            install = {'id': str(uuid4()), 'profile': self.kit.profile_digest, 'revision': self.kit.revision,
                       'release': self.kit.release_digest,
                       'db_password': secrets.token_urlsafe(32), 'django_secret': secrets.token_urlsafe(48),
                       'worker_password': secrets.token_urlsafe(32), 'mesh_password': secrets.token_hex(12)}
            save_json(self.install_file, install)
        self.staging.mkdir(exist_ok=True, mode=0o700)
        self.host.storage_files(self, install['worker_password'])
        if not (self.mqtt / 'passwords').exists():
            update_password_file(self.mqtt / 'passwords', 'compallette-ingestion', install['worker_password'],
                                 self.kit.tools['mosquitto_passwd'], worker=True)
        values = {
            'SECRET_KEY': install['django_secret'], 'POSTGRES_PASSWORD': install['db_password'],
            'POSTGRES_DB': 'compallette', 'POSTGRES_USER': 'compallette', 'COMPALLETTE_INSTALLATION_ID': install['id'],
            'COMPALLETTE_BUILD_REVISION': install['revision'], 'ALLOWED_HOSTS': self.kit.profile['hostname'],
            'CSRF_TRUSTED_ORIGINS': self.cockpit.origin, 'COMPALLETTE_DEVICE_KEY_DIR': self.root / 'keys',
            'HTTPS_CERT_DIR': self.root / 'https', 'MQTT_SECRETS_DIR': self.mqtt,
            'COMPALLETTE_SETUP_ENV': self.env_file, 'COMPALLETTE_SETUP_STAGING': self.staging,
        }
        if self.host.OVERLAY:
            values['COMPALLETTE_SETUP_BIND'] = self.bind_address
        text = {key: value.as_posix() if isinstance(value, Path) else value for key, value in values.items()}
        require(all(not any(char in value for char in "'\n\r$") for value in text.values()),
                'The installer folder contains characters Docker Compose cannot use safely.')
        content = ''.join(f"{key}='{value}'\n" for key, value in text.items())
        if not self.env_file.exists():
            pending = self.env_file.with_suffix('.pending')
            pending.write_text(content, encoding='utf-8')
            pending.replace(self.env_file)
        require(self.env_file.read_text(encoding='utf-8') == content, 'The stored Compose configuration has changed. Use manual setup.')
        self.host.initialize_storage(self, install['worker_password'])
        return install

    def compose(self, *args, message, timeout=55, data=None):
        keys = {line.split('=', 1)[0] for line in self.env_file.read_text(encoding='utf-8').splitlines()}
        env = {key: value for key, value in os.environ.items()
               if key.upper() == 'DOCKER_CONFIG' or
               (key.upper() not in keys and not key.upper().startswith(('COMPOSE_', 'DOCKER_')))}
        return execute([*self.command, *args], message, timeout=timeout, input_data=data, env=env)

    def database(self):
        self.compose('up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '35', 'db',
                     message='PostgreSQL could not start. Check local Docker and disk space.')
        self.compose('--profile', 'setup-wizard', 'run', '--rm', '-T', '--no-deps', 'setup-wizard',
                     'python', 'manage.py', 'migrate', '--noinput', message='Database migration failed.', timeout=65)

    def local(self, action, credentials, **fields):
        arguments = dict(credentials, site_code=self.kit.profile['site_code'], **fields)
        output = self.compose('--profile', 'setup-wizard', 'run', '--rm', '-T', '--no-deps', 'setup-wizard',
                              'python', 'manage.py', 'setup_wizard', action,
                              message=f'The local server could not complete {action}. Check the site and operator credentials.',
                              data=json.dumps(arguments))
        return json.loads(output.strip().splitlines()[-1])

    def web_services(self):
        self.compose('up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '35',
                     'frontend', 'watchdog', message='Cockpit or watchdog did not become ready.')

    def broker(self, staging, gateway_ready):
        if not gateway_ready:
            bundle = json.loads((staging / 'gateway-credentials.json').read_text(encoding='utf-8'))
            running = self.compose('ps', '--status', 'running', '-q', 'mqtt', message='Could not inspect Mosquitto.')
            update_password_file(self.mqtt / 'passwords', bundle['node_id'], bundle['credential'],
                                 self.kit.tools['mosquitto_passwd'])
            self.host.publish_passwords(self)
            if running.strip():
                self.compose('up', '-d', '--no-build', '--pull', 'never', '--no-deps', '--force-recreate', 'mqtt',
                             message='Mosquitto could not reload the prepared credential.')
        self.compose('up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '35', 'mqtt-worker',
                     message='The MQTT worker or broker did not become ready.')
