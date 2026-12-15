"""Local-only, file-based gateway enrollment. No secret is returned on stdout."""
import io
import hashlib
import hmac
import ipaddress
import json
import re
import sys
from pathlib import Path
from uuid import UUID

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.hashers import check_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import PermissionDenied

from mining_api.access import enforce, operator_capabilities, permitted_sites
from mining_api.device_trust import device_key, ensure_device_key
from mining_api.installation import installation_id
from mining_api.models import GatewayRegistration, Node
from mining_api.operations import audit
from .provision_device_trust import create_private_file

EXPORT = Path('/run/gateway-export')
CA_DIRECTORY = Path('/run/site-ca')


class Refused(Exception):
    """Only fixed, operator-safe messages can reach the desktop."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def read_export(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 4096,
            'Missing or unsafe export. Recover the original files before retrying.')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError:
        raise Refused('Incomplete export. Preserve the files for administrator recovery.') from None
    require(isinstance(data, dict), 'Invalid export. Preserve the files for administrator recovery.')
    return data


def check_binding(site, hardware, node_id, *, lock=False):
    nodes = Node.objects.select_for_update() if lock else Node.objects
    node = nodes.filter(hardware_id=hardware).first()
    if node is None:
        require(not nodes.filter(pk=node_id).exists(),
                'Gateway ID already reserved or missing a chip binding. Choose a new ID.')
        require(not nodes.filter(retired_hardware_id=hardware).exists(),
                'Previously retired hardware requires administrator review.')
        return None
    require(node.site_id == site.pk and node.organisation_id == site.organisation_id,
            'Hardware belongs to another site or organisation.')
    require(node.role == 'GATEWAY' and not node.archived and not node.is_simulated,
            'Hardware belongs to another role, a simulation or an archived record.')
    registrations = GatewayRegistration.objects
    if lock:
        registrations = registrations.select_for_update()
    gateway = registrations.filter(node=node, site=site).first()
    require(gateway and gateway.active, 'Gateway registration revoked or missing. Contact an administrator.')
    require(not gateway.credentials_installed and not node.commissioned,
            'Gateway already commissioned or activated. No credentials will be replaced.')
    require(gateway.credential_version == 1, 'Rotated credentials require manual file enrollment.')
    require(node.pk == node_id, 'This chip has a different registered Gateway ID. Refresh the device.')
    return gateway


def check_key(hardware, site, gateway):
    require(settings.COMPALLETTE_DEVICE_KEY_DIR, 'Device key storage is not configured.')
    root = Path(settings.COMPALLETTE_DEVICE_KEY_DIR)
    require(root.is_dir(), 'Device key storage is unavailable.')
    path = root / f'{hardware}.json'
    marker = root / f'.{hardware}.retiring'
    require(not marker.exists() and not marker.is_symlink(), 'Device maintenance is in progress.')
    if path.exists() or path.is_symlink():
        require(gateway, 'A device key exists without a matching registration. Contact an administrator.')
        return device_key(hardware, site.pk)
    require(not gateway or gateway.credential_hash == '!', 'Original device key missing. Recovery required.')
    return None


def verify_files(gateway, key, context, ntp, *, write=False, actor=None):
    """The protected mount holds exactly one operation. Never replace an existing file."""
    trust = EXPORT / 'device-trust.json'
    bundle = EXPORT / 'gateway-credentials.json'
    expected = dict(context, key=key.hex(), ntp_host=ntp)
    prepared = gateway.credential_hash != '!'
    if write and not prepared and not trust.exists():
        create_private_file(trust, expected)
    require(read_export(trust) == expected, 'Device export differs from this enrollment. Preserve the original.')
    if write and not prepared:
        require(not bundle.exists() and not bundle.is_symlink(),
                'An unconfirmed gateway export exists. Administrator recovery required.')
        call_command('provision_gateway_credentials', 'prepare', gateway=gateway.pk,
                     actor=actor.get_username(), directory=str(EXPORT), stdout=io.StringIO())
        gateway.refresh_from_db()
    data = read_export(bundle)
    credential = data.pop('credential', None)
    require(data == dict(context, node_id=gateway.node_id, credential_version=1)
            and isinstance(credential, str) and re.fullmatch(r'[A-Za-z0-9_-]{32,63}', credential)
            and check_password(credential, gateway.credential_hash),
            'Gateway export does not match the registration. Recover the original files.')


def site_certificates():
    """Derive only public trust anchors from the site's deployed certificate chains."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    from cryptography.x509.verification import PolicyBuilder, Store, VerificationError

    def load(name):
        path = CA_DIRECTORY / name
        require(path.is_file() and path.stat().st_size <= 65536, 'Missing or oversized server certificate.')
        return x509.load_pem_x509_certificates(path.read_bytes())

    try:
        mqtt = load('mqtt-server.pem')
        mqtt_root, = load('mqtt-root.pem')
        web = load('https-chain.pem')
        require(len(web) >= 2, 'HTTPS fullchain.pem must include the site root CA.')
        roots = {'mqtt': mqtt_root, 'http': web[-1]}
        for root in roots.values():
            require(root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca,
                    'A configured trust anchor is not a CA.')
            root.verify_directly_issued_by(root)
        for host in settings.ALLOWED_HOSTS:
            if host in ('*', 'localhost', '127.0.0.1', '::1') or host.startswith('.'):
                continue
            try:
                subject = x509.IPAddress(ipaddress.ip_address(host))
            except ValueError:
                subject = x509.DNSName(host)
            try:
                for slot, chain in [('mqtt', mqtt), ('http', web[:-1])]:
                    verifier = PolicyBuilder().store(Store([roots[slot]])).build_server_verifier(subject)
                    verifier.verify(chain[0], chain[1:])
            except VerificationError:
                continue
            pem = {slot: root.public_bytes(Encoding.PEM).decode('ascii') for slot, root in roots.items()}
            require(all(len(data) <= 4096 for data in pem.values()), 'A root CA exceeds the USB limit of 4096 bytes.')
            return host, pem
    except Refused:
        raise
    except Exception:
        raise Refused('Could not validate the MQTT or HTTPS certificate files. Check the configured CA chains.') from None
    raise Refused('Check certificate validity dates, CA chains and the shared server hostname in ALLOWED_HOSTS.')


def certificates(request, actor, site):
    hardware, node_id = request['hardware'], request['node_id']
    gateway = GatewayRegistration.objects.filter(
        site=site, active=True, node_id=node_id, node__hardware_id=hardware, node__site=site,
        node__organisation_id=site.organisation_id, node__role='GATEWAY',
        node__is_simulated=False, node__archived=False,
    ).first()
    require(gateway, 'No active gateway matches this chip, node and site.')
    status = request['status']
    require(status['hardware'] == hardware and status['site'] == site.pk
            and re.fullmatch('[0-9a-f]{32}', status['challenge'])
            and all(re.fullmatch('[0-9a-f]{64}|missing|unreadable', status[k]) for k in ('mqtt', 'http')),
            'Gateway USB identity or site mismatch.')
    key = device_key(hardware, site.pk)

    def signature(domain, hashes):
        body = '|'.join([domain, str(installation_id()), str(site.pk), hardware, node_id,
                         status['challenge'], hashes['mqtt'], hashes['http']])
        return hmac.new(key, body.encode('ascii'), hashlib.sha256).hexdigest()

    require(hmac.compare_digest(signature('CA-READ1', status), status['proof']),
            'The gateway proof failed. Check the selected installation and enrollment key.')
    host, pem = site_certificates()
    hashes = {name: hashlib.sha256(data.encode('ascii')).hexdigest() for name, data in pem.items()}
    result = {'hostname': host, 'hashes': hashes}
    if request.get('authorize') is True:
        require(request.get('expected') == hashes, 'The site certificates changed. Refresh before installing.')
        result.update(pem=pem, signature=signature('CA-WRITE1', hashes))
        audit(actor, site, 'GATEWAY_CA_AUTHORIZED', gateway.node, hashes)
    return result


class Command(BaseCommand):
    help = 'Inspect or prepare a gateway for the local Windows enrollment assistant.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=('session', 'inspect', 'prepare', 'certificates'))

    def handle(self, *args, **options):
        try:
            request = json.loads(sys.stdin.read(16385))
            actor = authenticate(username=request['username'], password=request['password'])
            require(actor, 'Sign-in failed. Check your username and password.')
            sites = permitted_sites(actor)
            installation = str(installation_id())
            if options['action'] == 'session':
                available = [{'id': site.pk, 'name': site.name} for site in sites.order_by('name', 'pk')
                             if 'manage_devices' in operator_capabilities(actor, site)]
                require(available, 'This account cannot manage devices at any active site.')
                result = {'sites': available, 'installation': installation}
            else:
                site = sites.filter(pk=request['site']).first()
                require(site and request['installation'] == installation, 'Site or installation changed. Sign in again.')
                enforce(actor, 'manage_devices', site)
                if options['action'] == 'certificates':
                    result = certificates(request, actor, site)
                else:
                    result = self.enroll(request, actor, site, options['action'] == 'prepare')
        except Refused as exc:
            result = {'error': str(exc)}
        except PermissionDenied:
            result = {'error': 'Site permission or stored device key verification failed.'}
        except (CommandError, OSError):
            result = {'error': 'Check protected storage and enrollment files. Existing files were not replaced.'}
        except Exception:
            raise CommandError('Enrollment failed. Refresh the registration and check deployment health.') from None
        self.stdout.write(json.dumps(result))

    def enroll(self, request, actor, site, prepare):
        hardware, node_id, ntp = request['hardware'], request['node_id'], request['ntp_host']
        require(re.fullmatch(r'[0-9A-F]{6}', hardware), 'Invalid hardware ID.')
        if not prepare and request.get('suggest') is True:
            # Only offer the name of a matching registration within the authorized site.
            existing = GatewayRegistration.objects.filter(
                site=site, node__site=site, node__hardware_id=hardware, active=True,
                node__role='GATEWAY', node__is_simulated=False, node__archived=False,
            ).values_list('node_id', flat=True).first()
            if existing and existing != node_id:
                return {'suggested_id': existing}
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,23}', node_id),
                'Use 1–23 letters, digits, hyphens or underscores for the Gateway ID.')
        require(re.fullmatch(r'[A-Za-z0-9.:-]{1,253}', ntp), 'Enter a valid NTP hostname or address.')
        operation = str(UUID(request['operation']))
        context = dict(hardware_id=hardware, site_id=site.pk, installation_id=request['installation'])
        summary = dict(context, gateway_id=node_id, operation=operation, credential_version=1,
                       status='credentials_prepared')
        manifest = EXPORT / 'enrollment-summary.json'
        if manifest.exists() or manifest.is_symlink():
            require(read_export(manifest) == summary, 'Export belongs to another enrollment.')
        if prepare:
            require(EXPORT.is_dir() and not EXPORT.is_symlink(), 'Protected export folder missing.')

        # Commit the registration before creating files. An interrupted write then
        # leaves a matching pending registration, never an orphaned new key.
        with transaction.atomic():
            if prepare:
                type(site).objects.select_for_update().get(pk=site.pk, active=True)
            gateway = check_binding(site, hardware, node_id, lock=prepare)
            key = check_key(hardware, site, gateway)
            if gateway and gateway.credential_hash != '!':
                verify_files(gateway, key, context, ntp)
                state = 'verified'
            else:
                require(not manifest.exists() and not (EXPORT / 'gateway-credentials.json').exists(),
                        'An unconfirmed export exists. Preserve it for administrator recovery.')
                if (EXPORT / 'device-trust.json').exists():
                    require(key and read_export(EXPORT / 'device-trust.json') ==
                            dict(context, key=key.hex(), ntp_host=ntp),
                            'Existing device export does not match this request.')
                state = 'pending' if gateway else 'new'
            if not prepare:
                return {'state': state}
            require(state == request['reviewed'] or state == 'verified',
                    'Registration changed since review. Refresh the device.')
            if not gateway:
                node = Node.objects.create(node_id=node_id, hardware_id=hardware, site=site,
                                           organisation=site.organisation, role='GATEWAY', status='OFFLINE',
                                           commissioned=False, is_simulated=False)
                gateway = GatewayRegistration.objects.create(node=node, site=site, credential_hash='!')
                audit(actor, site, 'GATEWAY_CREDENTIAL', node, {'action': 'register', 'operation': operation})

        with transaction.atomic():
            gateway = check_binding(site, hardware, node_id, lock=True)
            require(gateway, 'Registration changed. Refresh the device.')
            key = check_key(hardware, site, gateway) or ensure_device_key(hardware, site.pk)
            verify_files(gateway, key, context, ntp, write=True, actor=actor)
            if not manifest.exists():
                create_private_file(manifest, summary)
            require(read_export(manifest) == summary, 'Export summary failed verification.')
        return {'state': 'verified', 'registration': gateway.pk, 'summary': summary}
