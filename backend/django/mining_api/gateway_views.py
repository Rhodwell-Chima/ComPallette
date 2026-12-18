import hashlib
import json
import re
import uuid
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction, IntegrityError
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from .access import enforce, permitted_sites
from .models import Node, GatewayRegistration, DeviceDiscovery, DeviceCommand, Zone, PlatformOperation
from .operations import audit, Conflict
from .worker_health import worker_snapshot
from .ingestion_diagnostics import site_diagnostics, metrics_snapshot
from .commands import TERMINAL
from .device_trust import device_key, ensure_device_key


def operation_uuid(value, field='operation_id'):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise ValidationError({field: 'A UUID is required.'})


def command_state(command, now):
    return 'EXPIRED' if command.state not in TERMINAL and command.expires_at <= now else command.state


def stale_version(message):
    return Conflict({'error': message, 'error_code': 'STALE_VERSION'})


def enrollment_key(hardware, site_id, *, provided=None, existing_only=False):
    if not settings.COMPALLETTE_DEVICE_KEY_DIR:
        raise PermissionDenied({'error': 'Local enrollment keys are not configured. Ask an administrator to verify protected storage.',
                                'error_code': 'ENROLLMENT_CONFIGURATION'})
    try:
        if existing_only:
            return device_key(hardware, site_id)
        return ensure_device_key(hardware, site_id, secret_hex=provided)
    except PermissionDenied as exc:
        detail = str(exc.detail.get('error', exc.detail)) if isinstance(exc.detail, dict) else str(exc.detail)
        raise PermissionDenied({'error': detail, 'error_code': 'ENROLLMENT_KEY_UNAVAILABLE'}) from exc
    except ValidationError as exc:
        raise ValidationError({'device_key': exc.detail}) from exc


class GatewaysView(APIView):
    def get(self, request):
        site = get_object_or_404(permitted_sites(request.user), pk=request.query_params.get('site'))
        enforce(request.user, 'manage_devices', site)
        commissioned_hw = Node.objects.filter(site=site, commissioned=True, archived=False).values_list('hardware_id', flat=True)
        discoveries = list(
            DeviceDiscovery.objects.filter(gateway__site=site)
            .exclude(hardware_id__in=commissioned_hw)
            .values('id', 'gateway_id', 'hardware_id', 'sender_id', 'last_seen', 'version', 'payload')
        )
        reserved = set(Node.objects.filter(site=site, hardware_id__in=[row['hardware_id'] for row in discoveries])
                       .values_list('hardware_id', flat=True))
        for discovery in discoveries:
            discovery['provisionable'] = discovery['hardware_id'] not in reserved
        now = timezone.now()
        commands = list(DeviceCommand.objects.filter(gateway__site=site).annotate(
            newer_attempt=Exists(DeviceCommand.objects.filter(
                node_id=OuterRef('node_id'), kind='PROVISION').filter(
                    Q(created_at__gt=OuterRef('created_at')) |
                    Q(created_at=OuterRef('created_at'), pk__gt=OuterRef('pk')))),
        ).order_by('-created_at', '-pk').values()[:100])
        gateways = list(GatewayRegistration.objects.filter(site=site).values(
            'id', 'node_id', 'site_id', 'active', 'credential_version', 'credentials_installed'))
        ready = {gateway['id'] for gateway in gateways if gateway['active'] and gateway['credentials_installed']}
        reserved_nodes = set(Node.objects.filter(site=site, commissioned=False, archived=False,
                                                 pk__in=[row['node_id'] for row in commands]).values_list('pk', flat=True))
        for command in commands:
            newer = command.pop('newer_attempt')
            if command['state'] not in TERMINAL and command['expires_at'] <= now:
                command['state'] = 'EXPIRED'
            command['can_retry_provisioning'] = (command['kind'] == 'PROVISION' and not newer
                and command['state'] in {'REJECTED', 'EXPIRED'} and command['node_id'] in reserved_nodes
                and command['gateway_id'] in ready)
        return Response({'worker_health': worker_snapshot(include_metrics=request.user.is_superuser),
            'processing_diagnostics': {'site': site_diagnostics(site, include_global=request.user.is_superuser),
                'http_process': metrics_snapshot() if request.user.is_superuser else None},
            'gateways': gateways,
            'discoveries': discoveries,
            'devices': list(Node.objects.filter(site=site, archived=False, commissioned=True).values('node_id', 'hardware_id', 'version', 'role')),
            'commands': commands})

    def post(self, request):
        try:
            return self._post(request)
        except IntegrityError as error:
            raise Conflict('A competing change was saved. Refresh before retrying.') from error

    @transaction.atomic
    def _post(self, request):
        site = get_object_or_404(permitted_sites(request.user), pk=request.data.get('site'))
        enforce(request.user, 'manage_devices', site)
        operation_id = operation_uuid(request.data.get('operation_id'))
        get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        digest = hashlib.sha256(json.dumps(['gateway', request.data], sort_keys=True).encode()).hexdigest()
        prior = PlatformOperation.objects.filter(pk=operation_id).first()
        if prior:
            if prior.actor_id != request.user.pk or prior.request_digest != digest:
                raise Conflict('Operation ID was already used for a different request.')
            return Response(prior.result)
        action = request.data.get('action', 'register')
        if action == 'register':
            node_id = str(request.data.get('node_id', '')).strip()
            hardware = str(request.data.get('hardware_id', '')).strip()
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,23}', node_id):
                raise ValidationError({'node_id': 'Use 1–23 letters, digits, underscores or hyphens.'})
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', hardware):
                raise ValidationError({'hardware_id': 'Use 1–32 letters, digits, underscores or hyphens.'})
            if Node.objects.filter(pk=node_id).exists():
                raise ValidationError({'node_id': 'Node identity already exists.'})
            if Node.objects.filter(hardware_id=hardware).exists():
                raise ValidationError({'hardware_id': 'Hardware identity already exists.'})
            node = Node.objects.create(node_id=node_id, hardware_id=hardware, site=site,
                organisation=site.organisation, role='GATEWAY', commissioned=False, status='OFFLINE', is_simulated=False)
            gateway = GatewayRegistration.objects.create(node=node, site=site, credential_hash='!', credentials_installed=False)
        else:
            gateway = get_object_or_404(GatewayRegistration.objects.select_for_update(), pk=request.data.get('gateway_id'), site=site)
            if type(request.data.get('expected_version')) is not int or request.data['expected_version'] != gateway.credential_version:
                raise stale_version('Gateway credentials changed. Review the refreshed gateway before retrying.')
            if not gateway.active:
                raise Conflict({'error': 'This gateway has been revoked.', 'error_code': 'GATEWAY_INELIGIBLE'})
            if action == 'revoke':
                gateway.active = False; gateway.credentials_installed = False; gateway.credential_hash = '!'
                gateway.save(update_fields=['active', 'credentials_installed', 'credential_hash'])
                audit(request.user, site, 'GATEWAY_REVOKED', gateway.node, {})
                result = {'status': 'revoked', 'notice': 'Application access revoked. Run local credential tooling to remove broker access and disconnect sessions.'}
                PlatformOperation.objects.create(id=operation_id, actor=request.user, request_digest=digest, result=result)
                return Response(result)
            if action != 'rotate': raise ValidationError('Unsupported action.')
            gateway.credential_hash = '!'; gateway.credential_version += 1; gateway.credentials_installed = False
            gateway.save(update_fields=['credential_hash', 'credential_version', 'credentials_installed'])
        audit(request.user, site, 'GATEWAY_CREDENTIAL', gateway.node, {'version': gateway.credential_version})
        result = {'gateway_id': gateway.pk, 'node_id': gateway.node_id, 'credentials_installed': False,
            'notice': 'Registration saved. Install credentials with the protected local provisioning tool before enabling traffic.'}
        PlatformOperation.objects.create(id=operation_id, actor=request.user, request_digest=digest, result=result)
        return Response(result, status=201)


class CommandsView(APIView):
    def post(self, request):
        try:
            return self._post(request)
        except IntegrityError as error:
            raise Conflict('A competing change was saved. Refresh before retrying.') from error

    @transaction.atomic
    def _post(self, request):
        operation_id = operation_uuid(request.data.get('operation_id'))
        gateway_id = request.data.get('gateway_id')
        if type(gateway_id) is not int or gateway_id <= 0:
            raise ValidationError({'gateway_id': 'Select a valid gateway.'})
        get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        gateway = (GatewayRegistration.objects.select_for_update(of=('self',)).select_related('site')
                   .filter(pk=gateway_id, site__in=permitted_sites(request.user)).first())
        if gateway is None:
            raise NotFound({'error': 'The gateway is unavailable for the selected site.', 'error_code': 'GATEWAY_INELIGIBLE'})
        enforce(request.user, 'manage_devices', gateway.site)
        digest = hashlib.sha256(json.dumps(request.data, sort_keys=True).encode()).hexdigest()
        existing = DeviceCommand.objects.filter(pk=operation_id, gateway=gateway).first()
        if existing:
            if existing.actor_id != request.user.pk or existing.request_digest != digest:
                raise Conflict('Operation ID was already used for a different request.')
            return Response({'command_id': str(existing.pk), 'state': command_state(existing, timezone.now())})
        if not gateway.active or not gateway.credentials_installed:
            raise Conflict({'error': 'The gateway must be active with credentials installed.',
                            'error_code': 'GATEWAY_INELIGIBLE'})
        kind = request.data.get('kind')
        if kind not in ('PROVISION', 'DIAGNOSTIC'):
            raise ValidationError({'kind': 'Only provisioning and diagnostics are supported.'})
        retry_of = request.data.get('retry_command_id')
        if retry_of is not None:
            if kind != 'PROVISION' or set(request.data) != {'kind', 'gateway_id', 'operation_id', 'retry_command_id'}:
                raise ValidationError({'retry_command_id': 'A provisioning retry uses the original assignment.'})
            previous, node = self._retry_target(gateway, operation_uuid(retry_of, 'retry_command_id'))
            return self._queue(request.user, gateway, node, kind, previous.payload, operation_id, digest, previous)
        expected_version = request.data.get('expected_version')
        if type(expected_version) is not int:
            raise ValidationError({'expected_version': 'An integer version is required.'})
        node_id = str(request.data.get('node_id', '')).strip()
        payload = {}
        if kind == 'PROVISION':
            discovery_id = request.data.get('discovery_id')
            if type(discovery_id) is not int or discovery_id <= 0:
                raise ValidationError({'discovery_id': 'Select valid discovered hardware.'})
            discovery = DeviceDiscovery.objects.select_for_update().filter(pk=discovery_id, gateway=gateway).first()
            if discovery is None:
                raise NotFound({'discovery_id': 'This discovery is no longer available.', 'error_code': 'DISCOVERY_INELIGIBLE'})
            if discovery.version != expected_version:
                raise stale_version('Discovery changed. Select the hardware again after refreshing.')
            role = request.data.get('role', 'WEARABLE')
            if role not in ('WEARABLE', 'ANCHOR'):
                raise ValidationError({'role': 'Select a wearable or anchor role.'})
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,23}', node_id):
                raise ValidationError({'node_id': 'Use 1–23 letters, digits, underscores or hyphens.'})
            if Node.objects.filter(pk=node_id).exists():
                raise ValidationError({'node_id': 'Node identity is already reserved. Review command history.'})
            if Node.objects.filter(hardware_id=discovery.hardware_id).exists():
                raise Conflict({'discovery_id': 'Hardware is already reserved. Review command history.',
                                'error': 'Hardware is already reserved. Review command history.', 'error_code': 'HARDWARE_RESERVED'})
            zone_id = request.data.get('zone_id')
            zone = None
            if zone_id is not None:
                if type(zone_id) is not int or zone_id <= 0:
                    raise ValidationError({'zone_id': 'Select a valid installation zone.'})
                zone = Zone.objects.filter(pk=zone_id, site=gateway.site, active=True).first()
                if zone is None:
                    raise ValidationError({'zone_id': 'Select an active installation zone at this site.'})
            if role == 'ANCHOR' and zone is None:
                raise ValidationError({'zone_id': 'An installation zone is required for an anchor.'})
            if zone and len(zone.code.encode()) > 23:
                raise ValidationError({'zone_id': 'The installation zone code exceeds the firmware limit of 23 bytes.'})
            enrollment_key(discovery.hardware_id, gateway.site_id, provided=request.data.get('device_key'))
            node = Node.objects.create(node_id=node_id, hardware_id=discovery.hardware_id,
                site=gateway.site, organisation=gateway.site.organisation, role=role,
                status='OFFLINE', is_simulated=False, installation_zone=zone if role == 'ANCHOR' else None)
            discovery.version += 1
            discovery.save(update_fields=['version'])
            payload = {'role': role, 'zone': zone.code if zone and role == 'ANCHOR' else 'UNASSIGNED'}
        else:
            node = Node.objects.select_for_update().filter(pk=node_id, site=gateway.site, archived=False, commissioned=True).first()
            if node is None:
                raise NotFound({'error': 'Select a commissioned device at this site.', 'error_code': 'DEVICE_INELIGIBLE'})
            if node.version != expected_version:
                raise stale_version('Device changed. Select it again after refreshing.')
        return self._queue(request.user, gateway, node, kind, payload, operation_id, digest)

    def _retry_target(self, gateway, previous_id):
        previous = DeviceCommand.objects.select_for_update().filter(pk=previous_id, gateway=gateway, kind='PROVISION').first()
        if previous is None:
            raise NotFound({'error': 'The original provisioning command is unavailable.', 'error_code': 'PROVISION_RETRY_INELIGIBLE'})
        node = Node.objects.select_for_update().get(pk=previous.node_id)
        latest = DeviceCommand.objects.filter(node=node, kind='PROVISION').order_by('-created_at', '-pk').first()
        now = timezone.now()
        has_live_attempt = (DeviceCommand.objects.filter(node=node, kind='PROVISION', expires_at__gt=now)
                            .exclude(state__in=TERMINAL).exists())
        role = previous.payload.get('role')
        zone_code = previous.payload.get('zone')
        if (latest.pk != previous.pk or has_live_attempt or command_state(previous, now) not in {'REJECTED', 'EXPIRED'}
                or node.site_id != gateway.site_id or node.archived or node.commissioned or not node.hardware_id
                or node.role != role or role not in {'WEARABLE', 'ANCHOR'}):
            raise Conflict({'error': 'Only the latest failed attempt for an unchanged, uncommissioned device can be retried.',
                            'error_code': 'PROVISION_RETRY_INELIGIBLE'})
        if role == 'ANCHOR':
            zone_valid = Zone.objects.select_for_update().filter(
                pk=node.installation_zone_id, site=gateway.site, active=True, code=zone_code).exists()
        else:
            zone_valid = zone_code == 'UNASSIGNED' and node.installation_zone_id is None
        if not zone_valid or not isinstance(zone_code, str) or not zone_code or len(zone_code.encode()) > 23:
            raise Conflict({'error': 'The original installation assignment is no longer valid.',
                            'error_code': 'PROVISION_RETRY_INELIGIBLE'})
        if not DeviceDiscovery.objects.filter(gateway=gateway, hardware_id=node.hardware_id).exists():
            raise Conflict({'error': 'Wait for the original gateway to rediscover this hardware.',
                            'error_code': 'DISCOVERY_INELIGIBLE'})
        enrollment_key(node.hardware_id, gateway.site_id, existing_only=True)
        if previous.state not in TERMINAL:
            previous.state = 'EXPIRED'
            previous.save(update_fields=['state'])
        return previous, node

    def _queue(self, actor, gateway, node, kind, payload, operation_id, digest, previous=None):
        command = DeviceCommand.objects.create(id=operation_id, gateway=gateway, node=node,
            actor=actor, kind=kind, payload=payload, request_digest=digest,
            expires_at=timezone.now() + timedelta(seconds=300 if kind == 'PROVISION' else 30))
        metadata = {'command_id': str(command.pk), 'kind': kind}
        if previous:
            metadata['retry_of'] = str(previous.pk)
        audit(actor, gateway.site, 'COMMAND_QUEUED', node, metadata)
        return Response({'command_id': str(command.pk), 'state': command.state}, status=201)
