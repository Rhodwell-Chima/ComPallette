"""Local Compose-only entry point for the setup wizard."""

import json
import os
import re
import sys
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from mining_api.access import enforce, permitted_sites
from mining_api.device_trust import ensure_device_key
from mining_api.installation import installation_id
from mining_api.models import (Asset, GatewayRegistration, IngestedEvent, Node, Organisation, Personnel,
                               SafetyAlert, Site, TelemetryRecord, Zone)
from .provision_device_trust import create_private_file


STAGING = Path('/run/setup-staging')


@transaction.atomic
def bootstrap(request):
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [73910521])
    users = get_user_model().objects
    if users.exists():
        return
    if any(model.objects.exists() for model in (Node, Personnel, Asset, SafetyAlert, TelemetryRecord, Zone)):
        raise CommandError('The database already contains an installation.')
    username, password = request['username'], request['password']
    account = get_user_model()(username=username)
    account.full_clean(exclude=['password'])
    validate_password(password, account)
    organisations = Organisation.objects.all()
    org = organisations.filter(slug='compallette-operations').first()
    sites = Site.objects.all()
    site = sites.filter(organisation=org, code='MINING-PILOT', name='Mining Pilot Site').first()
    if organisations.exclude(pk=getattr(org, 'pk', None)).exists() or sites.exclude(pk=getattr(site, 'pk', None)).exists():
        raise CommandError('The database already contains an installation.')
    if org is None:
        org = Organisation.objects.create(slug='compallette-operations', name='ComPallette Operations')
    if site is None:
        site = Site(organisation=org)
    site.code, site.name, site.industry = request['site_code'], request['site_name'], 'GENERAL'
    site.full_clean()
    site.save()
    for zone in request.get('zones', []):
        item = Zone(site=site, code=zone['code'], name=zone['name'])
        item.full_clean()
        item.save()
    users.create_superuser(username=username, password=password)


class Command(BaseCommand):
    help = 'Run a single local setup operation using a JSON request on stdin.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['bootstrap', 'session', 'stage', 'stage-export', 'activate', 'evidence', 'cleanup'])

    def handle(self, *args, **options):
        try:
            request = json.loads(sys.stdin.read(32769))
            if options['action'] == 'bootstrap':
                bootstrap(request)
            actor = authenticate(username=request['username'], password=request['password'])
            if actor is None:
                raise CommandError('Administrator authentication failed.')
            site = permitted_sites(actor).get(code=request['site_code'])
            enforce(actor, 'manage_devices', site)
            result = {'site': site.pk, 'installation': str(installation_id())}
            if options['action'] == 'bootstrap':
                call_command('check_deployment_readiness', stdout=self.stderr)
            elif options['action'] != 'session':
                result.update(self.device_action(options['action'], request, actor, site))
        except ValidationError as error:
            raise CommandError('The administrator password or site details did not meet the setup requirements.') from error
        except CommandError:
            raise
        except Exception:
            # This entry point receives credentials and never prints request values.
            raise CommandError('The setup request was refused. Check the site, credentials and recorded equipment.') from None
        self.stdout.write(json.dumps(result))

    def device_action(self, action, request, actor, site):
        if action in ('stage-export', 'cleanup') and os.environ.get('COMPALLETTE_LOCAL_BUNDLE_PIPE') != '1':
            raise CommandError('Private bundle transfer is only available to the local setup service.')
        hardware = request['hardware']
        if not re.fullmatch(r'[0-9A-F]{6}', hardware):
            raise CommandError('Invalid device hardware identity.')
        gateway = GatewayRegistration.objects.select_related('node').get(
            pk=request['gateway'], site=site, active=True,
        )
        node_id = request['node_id']
        role = request['role']
        if role not in ('gateway', 'wearable', 'anchor'):
            raise CommandError('Invalid setup role.')
        is_gateway = role == 'gateway'
        if is_gateway and (gateway.node_id != node_id or gateway.node.hardware_id != hardware):
            raise CommandError('Gateway registration does not match the USB device.')

        if action == 'evidence':
            nonce = request['nonce']
            after = timezone.datetime.fromisoformat(request['after'])
            if not re.fullmatch(r'[0-9a-fA-F]{32}', nonce) or timezone.is_naive(after):
                raise CommandError('Invalid boot evidence request.')
            events = IngestedEvent.objects.filter(
                gateway=gateway, site=site, node_id=node_id, node__hardware_id=hardware,
                boot_nonce=nonce, authenticated=True, body_digest__isnull=False, received_at__gte=after,
                event_type__in=['HEARTBEAT', 'TELEMETRY'],
            ).exclude(body_digest='')
            deadline = monotonic() + 19
            while gateway.credentials_installed:
                if events.exists():
                    return {'verified': True}
                if monotonic() >= deadline:
                    break
                sleep(0.5)
            return {'verified': False}

        directory = STAGING / str(UUID(request['run_id']))
        if action == 'cleanup' and not directory.exists() and not directory.is_symlink():
            return {'cleaned': True}
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise CommandError('Invalid staging directory.')
        gateway_bundle = directory / 'gateway-credentials.json'
        trust_file = directory / 'device-trust.json'
        if action == 'cleanup':
            if not any(directory.iterdir()):
                directory.rmdir()
                return {'cleaned': True}
            if trust_file.is_symlink():
                raise CommandError('Invalid staging directory.')
            trust = json.loads(trust_file.read_text(encoding='utf-8'))
            if (trust.get('hardware_id'), trust.get('site_id'), trust.get('installation_id')) != (
                    hardware, site.pk, str(installation_id())):
                raise CommandError('Prepared enrollment belongs to a different setup run.')
            gateway_bundle.unlink(missing_ok=True)
            trust_file.unlink()
            directory.rmdir()
            return {'cleaned': True}
        if action == 'activate':
            if not is_gateway:
                raise CommandError('Only a gateway can be activated.')
            if not gateway.credentials_installed:
                call_command('provision_gateway_credentials', 'activate', gateway=gateway.pk,
                             actor=actor.get_username(), directory=str(directory), broker_host='mqtt',
                             ca_file='/run/setup-ca/ca.crt', stdout=self.stderr)
            return {'active': True}

        if not is_gateway and (not gateway.credentials_installed or Node.objects.filter(hardware_id=hardware).exists()):
            raise CommandError('Select an active gateway and a new device.')
        key = ensure_device_key(hardware, site.pk)
        trust = {'installation_id': str(installation_id()), 'site_id': site.pk, 'hardware_id': hardware,
                 'key': key.hex(), 'ntp_host': request['ntp_host']}
        if not trust_file.exists():
            create_private_file(trust_file, trust)
        elif trust_file.is_symlink() or json.loads(trust_file.read_text(encoding='utf-8')) != trust:
            raise CommandError('Prepared enrollment belongs to a different setup run.')
        if is_gateway and not gateway_bundle.exists():
            call_command('provision_gateway_credentials', 'prepare', gateway=gateway.pk, actor=actor.get_username(),
                         directory=str(directory), stdout=self.stderr)
        if action == 'stage-export':
            bundles = {'device-trust.json': trust}
            if is_gateway:
                if gateway_bundle.is_symlink():
                    raise CommandError('Invalid gateway staging file.')
                bundles['gateway-credentials.json'] = json.loads(gateway_bundle.read_text(encoding='utf-8'))
            return {'staged': True, 'bundles': bundles}
        return {'staged': True}
