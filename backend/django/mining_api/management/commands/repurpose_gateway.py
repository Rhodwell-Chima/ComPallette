"""Audited, same-site wearable retirement. Never contacts a board or activates a broker."""
import hashlib
import json
import os
import re
import secrets
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from mining_api.access import enforce
from mining_api.device_trust import device_key, read_enrollment_key, retired_filename
from mining_api.installation import installation_id
from mining_api.models import (DeviceAssignment, DeviceCommand, GatewayRegistration, Node,
                               PlatformOperation, SafetyAlert, Site)
from mining_api.operations import audit, close_assignment
from .provision_device_trust import create_private_file


def require(condition, message):
    if not condition:
        raise CommandError(message)


def protected_json(path):
    require(path.is_file() and not path.is_symlink(), 'Expected a protected regular file.')
    return json.loads(path.read_bytes())


def ensure_json(path, payload):
    if not path.exists():
        create_private_file(path, payload)
    require(protected_json(path) == payload, 'Existing checkpoint does not match. Inspect the protected files.')


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    require(path.is_dir() and not path.is_symlink(), 'Invalid staging directory.')


def stage_rotation(root, directory, source, hardware, operation, digest, ntp):
    """Preserve the old key outside live storage before disabling it."""
    require(directory.is_dir() and not directory.is_symlink() and not directory.resolve().is_relative_to(root),
            'Use an existing private export directory outside the live key store.')
    marker_path = root / f'.{hardware}.retiring'
    if marker_path.exists() or marker_path.is_symlink():
        pending = protected_json(marker_path)
        require(isinstance(pending, dict) and pending.get('operation') == str(operation)
                and pending.get('digest') == digest, 'A different credential operation is pending.')
    live = root / f'{hardware}.json'
    previous = read_enrollment_key(live, hardware, source.site_id)
    run = directory / str(operation)
    private_directory(run)
    ensure_json(run / 'operation.json', {'digest': digest})
    private_directory(run / 'retired')
    private_directory(run / 'new')
    archive = run / 'retired' / retired_filename(source.pk)
    ensure_json(archive, protected_json(live))
    require(read_enrollment_key(archive, hardware, source.site_id) == previous, 'Backup verification failed.')
    fresh = run / 'new' / 'device-trust.json'
    if not fresh.exists():
        create_private_file(fresh, {'installation_id': installation_id(), 'hardware_id': hardware,
                                    'site_id': source.site_id, 'ntp_host': ntp, 'key': secrets.token_hex(32)})
    key = read_enrollment_key(fresh, hardware, source.site_id)
    require(key != previous and protected_json(fresh).get('ntp_host') == ntp, 'Invalid replacement bundle.')
    # Fail closed across the gap between PostgreSQL commit and filesystem publication.
    marker = {'operation': str(operation), 'digest': digest, 'new': hashlib.sha256(key).hexdigest()}
    ensure_json(marker_path, marker)
    return marker['new']


def finish_rotation(root, run, source, hardware, operation, digest, fingerprint):
    """Only publish the approved replacement. A retry never generates another key."""
    live = root / f'{hardware}.json'
    marker = root / f'.{hardware}.retiring'
    new_file = run / 'new' / 'device-trust.json'
    new_key = read_enrollment_key(new_file, hardware, source.site_id)
    require(hashlib.sha256(new_key).hexdigest() == fingerprint, 'Replacement checkpoint has changed.')
    current = read_enrollment_key(live, hardware, source.site_id)
    if not marker.exists() and not marker.is_symlink():
        require(current == new_key, 'Replacement is no longer current. No keys changed.')
        return
    require(protected_json(marker) == {'operation': str(operation), 'digest': digest, 'new': fingerprint},
            'A different credential operation is pending.')
    previous = read_enrollment_key(run / 'retired' / retired_filename(source.pk), hardware, source.site_id)
    require(previous != new_key and current in (previous, new_key), 'Unexpected live or archived key.')
    if current != new_key:
        staged = root / f'.{operation}.new'
        ensure_json(staged, protected_json(new_file))
        os.replace(staged, live)
    require(read_enrollment_key(live, hardware, source.site_id) == new_key, 'Publication verification failed.')
    marker.unlink()


class Command(BaseCommand):
    help = 'Preview or apply a same-site physical wearable to gateway transition. Never prints credentials.'

    def add_arguments(self, parser):
        for name in ('actor', 'source', 'hardware-id', 'gateway-id'):
            parser.add_argument('--' + name, required=True)
        parser.add_argument('--site', type=int, required=True)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--operation-id', type=uuid.UUID)
        parser.add_argument('--expected-version', type=int)
        parser.add_argument('--assignment', type=int)
        parser.add_argument('--reason')
        parser.add_argument('--ntp-host')
        parser.add_argument('--directory', type=Path)
        parser.add_argument('--queues-reconciled', action='store_true')

    def handle(self, *args, **options):
        hardware, target = options['hardware_id'], options['gateway_id']
        require(re.fullmatch('[A-F0-9]{6}', hardware) and re.fullmatch('[A-Za-z0-9_-]{1,23}', target)
                and target != 'compallette-ingestion', 'Invalid chip or gateway ID.')
        require(settings.COMPALLETTE_DEVICE_KEY_DIR, 'Set the protected key directory.')
        root = Path(settings.COMPALLETTE_DEVICE_KEY_DIR).resolve()
        operation = options['operation_id']
        if options['apply']:
            require(operation and options['expected_version'] and options['assignment']
                    and (options['reason'] or '').strip() and options['directory'] and options['queues_reconciled']
                    and re.fullmatch('[A-Za-z0-9.:-]{1,253}', options['ntp_host'] or ''),
                    'Apply requires operation ID, expected version, assignment, reason, directory, time host and reconciled queues.')
            options['directory'] = Path(options['directory'])
            try:
                options['operation_id'] = operation = uuid.UUID(str(operation))
            except ValueError as exc:
                raise CommandError('Expected a valid operation UUID.') from exc
        request = {k: options[k] for k in ('actor', 'source', 'site', 'hardware_id', 'gateway_id', 'expected_version',
                                            'assignment', 'reason', 'ntp_host')}
        request.update(action='repurpose_gateway', installation=installation_id())
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        try:
            with transaction.atomic():
                actor = get_user_model().objects.select_for_update().get(username=options['actor'], is_active=True)
                site = Site.objects.select_for_update().get(pk=options['site'], active=True, organisation__active=True)
                enforce(actor, 'manage_devices', site)
                source = Node.objects.select_for_update().get(pk=options['source'], site=site,
                                                              organisation_id=site.organisation_id)
                prior = PlatformOperation.objects.filter(pk=operation).first() if options['apply'] else None
                if prior:
                    require(prior.actor_id == actor.pk and prior.request_digest == digest,
                            'Operation ID already used for a different request.')
                    result = prior.result
                else:
                    result = self.transition(options, source, actor, site, root, digest)
                    if not options['apply']:
                        self.stdout.write(json.dumps(result))
                        return
            # A database rollback cannot restore a compromised key. A matching
            # operation may resume a blocked rotation without repeating retirement.
            with transaction.atomic():
                PlatformOperation.objects.select_for_update().get(pk=operation)
                gateway = GatewayRegistration.objects.select_for_update().get(
                    pk=result['gateway'], node_id=target, node__hardware_id=hardware,
                    node__archived=False, active=True, site=site)
                require(source.archived and source.retired_hardware_id == hardware,
                        'Retired identity no longer matches.')
                finish_rotation(root, options['directory'] / str(operation), source, hardware, operation, digest,
                                result['fingerprint'])
                self.stdout.write(json.dumps({'gateway': gateway.pk, 'node': target, 'operation': str(operation),
                                              'credentials_installed': gateway.credentials_installed}))
        except PermissionDenied as exc:
            raise CommandError('Permission denied or enrollment material invalid.') from exc
        except (ObjectDoesNotExist, IntegrityError) as exc:
            raise CommandError('Missing or competing registration. Check the site, actor and device.') from exc
        except (OSError, ValueError) as exc:
            raise CommandError('Credential checkpoint unavailable. Preserve files and retry the same operation.') from exc

    def transition(self, options, source, actor, site, root, digest):
        hardware, target = options['hardware_id'], options['gateway_id']
        require(source.hardware_id == hardware and source.role == 'WEARABLE' and source.commissioned
                and not source.archived and not source.is_simulated and not source.retired_hardware_id,
                'Expected an active commissioned physical wearable matching the chip.')
        require(not Node.objects.filter(pk=target).exists(), 'Gateway ID is already reserved.')
        assignment = DeviceAssignment.objects.select_for_update().get(node=source, site=site, ended_at=None)
        owner = assignment.personnel or assignment.asset
        require(type(owner).objects.select_for_update().filter(
            pk=owner.pk, site=site, organisation_id=site.organisation_id, assigned_node=source).exists(),
            'The assignment and current owner disagree. Reconcile the assignment before retirement.')
        require(not SafetyAlert.objects.filter(node=source).exclude(status='RESOLVED').exists(),
                'Resolve outstanding alerts before retirement.')
        require(not DeviceCommand.objects.filter(node=source, expires_at__gt=timezone.now())
                .exclude(state__in=['DEVICE_CONFIRMED', 'REJECTED', 'EXPIRED']).exists(),
                'Pending device commands block retirement.')
        if not options['apply']:
            device_key(hardware, site.pk)
            return {'preview': True, 'source': source.pk, 'hardware': hardware, 'gateway_id': target,
                    'expected_version': source.version, 'assignment': assignment.pk, 'operation_id': str(uuid.uuid4())}
        require(source.version == options['expected_version'] and assignment.pk == options['assignment'],
                'Assignment or version changed. Preview again.')
        operation = options['operation_id']
        reason = options['reason'].strip()
        close_assignment(assignment, actor, reason)
        source.refresh_from_db()
        source.retired_hardware_id, source.hardware_id = hardware, None
        source.archived, source.commissioned = True, False
        source.status = 'OFFLINE'
        source.version += 1
        source.save(update_fields=['retired_hardware_id', 'hardware_id', 'archived', 'commissioned',
                                   'status', 'version', 'updated_at'])
        node = Node.objects.create(node_id=target, hardware_id=hardware, site=site, organisation=site.organisation,
                                   role='GATEWAY', commissioned=False, status='OFFLINE', is_simulated=False)
        gateway = GatewayRegistration.objects.create(node=node, site=site, credential_hash='!', credentials_installed=False)
        metadata = {'operation_id': str(operation), 'hardware_id': hardware, 'assignment': assignment.pk,
                    'source': source.pk, 'gateway_id': target, 'reason': reason}
        audit(actor, site, 'WEARABLE_RETIRED', source, metadata)
        audit(actor, site, 'GATEWAY_REGISTERED', node, metadata)
        fingerprint = stage_rotation(root, options['directory'], source, hardware, operation, digest, options['ntp_host'])
        result = {'gateway': gateway.pk, 'fingerprint': fingerprint}
        PlatformOperation.objects.create(pk=operation, actor=actor, request_digest=digest, result=result)
        return result
