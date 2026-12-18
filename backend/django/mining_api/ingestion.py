"""Transport-independent ingestion; publish returned receipts after outer commit."""
import logging
import time
from datetime import datetime, timezone as datetime_timezone
from django.db.models import Q
from django.contrib.auth.hashers import check_password
from django.db import transaction, DatabaseError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError, APIException
from .models import (GatewayRegistration, DeviceDiscovery, Node, IngestedEvent,
    DeviceAssignment, LocationObservation, TelemetryRecord, MeasurementReading,
    DeviceCapability, SafetyAlert, AuditEntry, Zone, QuarantinedEvent, LocationEvidence,
    DeviceCommand)
from .wire_validation import (validate_envelope, validate_payload, TelemetryPayloadSerializer,
                             HeartbeatPayloadSerializer, AlertPayloadSerializer, ProvisionPayloadSerializer,
                             LocalAckPayloadSerializer)
from .commands import command_frame
from .operational_receipts import bind_verified_digest, add_persistence_receipt
from .time_policy import (capture_metadata, fresh, can_promote, qualified_anchor,
                          LOCATION_MAX_AGE_MS)


logger = logging.getLogger(__name__)


def attach_downlink_control(gateway, receipt):
    if 'control' in receipt:
        return
    pending_cmd = DeviceCommand.objects.select_for_update().filter(
        gateway=gateway, state='QUEUED', expires_at__gt=timezone.now()
    ).order_by('created_at').first()
    if pending_cmd:
        try:
            receipt['control'] = command_frame(pending_cmd)
            pending_cmd.state = 'SENT'
            pending_cmd.save(update_fields=['state'])
            receipt['command_id'] = str(pending_cmd.pk)
        except DatabaseError:
            raise  # Never return a success receipt from a rollback-marked transaction.
        except Exception as error:
            logger.warning('Downlink preparation deferred: %s', type(error).__name__)


def authenticate_gateway(gateway_id, key):
    gateway = GatewayRegistration.objects.select_related('site__organisation', 'node').filter(
        node_id=gateway_id, active=True, credentials_installed=True, site__active=True, site__organisation__active=True,
        node__archived=False).first()
    if not gateway or not check_password(key or '', gateway.credential_hash):
        raise AuthenticationFailed('Invalid gateway credentials.')
    return gateway


def ingest(gateway, data, expected_type=None, *, transport='INTERNAL', rejection_buffer=None, started=None):
    from .ingestion_diagnostics import (note_rejection, note_result, rejection_reason,
                                        rejection_summary, store_rejections)
    began, context = time.monotonic() if started is None else started, {}
    try:
        result = _ingest(gateway, data, expected_type=expected_type, verified_context=context)
    except APIException as error:
        if error.status_code >= 500:
            raise  # Installation/configuration/service errors remain retryable.
        # The inner savepoint has rolled back. MQTT defers log admission until
        # every event in its outer batch is processed, preserving lock order.
        summary = rejection_summary(context, error, transport)
        if summary:
            if rejection_buffer is None:
                store_rejections([summary])
            else:
                if len(rejection_buffer) >= 32:
                    raise ValueError('Rejection buffer exceeds32')
                rejection_buffer.append(summary)
        note_rejection(transport, rejection_reason(error), conflict=rejection_reason(error) == 'IDENTITY_CONFLICT')
        raise
    note_result(result, transport, began)
    return result


def ingest_http(request, expected_type=None):
    from .operational_wire import decode_frame_bytes
    from .ingestion_diagnostics import note_rejection, note_receipt
    started = time.monotonic()
    try:
        gateway = authenticate_gateway(request.headers.get('X-Gateway-ID'), request.headers.get('X-API-Key'))
    except APIException:
        note_rejection('HTTP', reason='AUTH')
        raise
    try:
        data = decode_frame_bytes(request.body)
    except APIException:
        note_rejection('HTTP', reason='DECODE')
        raise
    result = ingest(gateway, data, expected_type=expected_type, transport='HTTP', started=started)
    transaction.on_commit(lambda: note_receipt('HTTP', (time.monotonic()-started)*1000, result.get('event_type', 'UNKNOWN')))
    return result


@transaction.atomic
def _ingest(gateway, data, expected_type=None, verified_context=None):
    from .installation import verify_installation
    from .operational_wire import normalize_operational
    wire_frame = data
    data, verified = normalize_operational(gateway, data, _verified_context=verified_context)
    kind = data.get('type')
    if expected_type is not None and kind not in ((expected_type,) if isinstance(expected_type, str) else expected_type):
        raise ValidationError({'error_code': 'VALIDATION_ERROR', 'error': 'Unexpected event type.'})
    deployment = verify_installation(data)
    serializers = {
        'TELEMETRY': TelemetryPayloadSerializer,
        'HEARTBEAT': HeartbeatPayloadSerializer,
        'ALERT': AlertPayloadSerializer,
        'PROV_REQ': ProvisionPayloadSerializer,
        'LOCAL_ACK': LocalAckPayloadSerializer,
    }
    if kind not in serializers:
        raise ValidationError({'error_code': 'VALIDATION_ERROR', 'error': 'Unsupported event type.'})
    envelope, error = validate_envelope(data, kind)
    if error:
        raise ValidationError({**error, 'error_code': 'VALIDATION_ERROR'})
    payload, error = validate_payload(serializers[kind], envelope['payload'])
    if error:
        raise ValidationError({**error, 'error_code': 'VALIDATION_ERROR'})
    # Recheck revocation under lock, including long-lived MQTT sessions.
    gateway = GatewayRegistration.objects.select_for_update(of=('self',)).select_related('site__organisation').get(pk=gateway.pk)
    if not gateway.active or not gateway.credentials_installed or not gateway.site.active or not gateway.site.organisation.active:
        raise PermissionDenied({'error_code': 'GATEWAY_REVOKED', 'error': 'Gateway has been revoked.'})
    sender, seq = envelope['sender'], envelope['seq']
    receipt = {'status': 'ok', 'node_id': sender, 'seq': seq, 'event_type': kind, 'deduplicated': False, 'installation_id': deployment}
    node = Node.objects.select_for_update().filter(pk=sender).first()
    if kind == 'PROV_REQ' or node is None:
        hardware = payload.get('chip_id') or payload.get('chip_mac') or sender
        from .device_trust import clock_reply
        control = None
        if payload.get('clock_request'):
            try:
                control = clock_reply(gateway, hardware, payload['clock_request'])
            except (PermissionDenied, ValidationError) as e:
                logger.info("Clock reply deferred for uncommissioned hardware %s: %s", hardware, e)
                control = None
        discovery, created = DeviceDiscovery.objects.get_or_create(gateway=gateway, hardware_id=hardware, defaults={'sender_id': sender, 'payload': data})
        if not created and (control or not discovery.payload.get('payload', {}).get('clock_request')):
            discovery.sender_id = sender
            discovery.payload = data
            discovery.save(update_fields=['sender_id', 'payload', 'last_seen'])
        if control:
            receipt['control'] = control
        quarantined, created = QuarantinedEvent.objects.get_or_create(gateway=gateway, installation_id=deployment, sender_id=sender, event_type=kind, sequence=seq, defaults={'site': gateway.site, 'payload': data})
        attach_downlink_control(gateway, receipt)
        return {**receipt, 'recorded': False, 'discovered': True, 'quarantined': True, 'quarantine_id': quarantined.pk, 'deduplicated': not created}
    if node.site_id != gateway.site_id or node.organisation_id != gateway.site.organisation_id:
        raise PermissionDenied({'error_code': 'SENDER_NOT_BOUND', 'error': 'Sender is not registered in this gateway site.'})
    if node.archived or not node.commissioned:
        raise PermissionDenied({'error_code': 'SENDER_NOT_BOUND', 'error': 'Sender is not commissioned and active.'})
    if envelope['role'] != node.role:
        raise ValidationError('Reported role differs from registered role.')
    if verified and node.hardware_id != verified['hardware_id']:
        raise PermissionDenied({'error_code': 'HARDWARE_MISMATCH', 'error': 'Registered hardware binding changed during authentication.'})
    existing = IngestedEvent.objects.filter(node=node, event_type=kind, sequence=seq).first()
    if existing:
        if verified:
            bind_verified_digest(existing, verified)
            add_persistence_receipt(receipt, node, existing, deployment)
        if kind == 'ALERT':
            receipt['alert_id'] = SafetyAlert.objects.get(source_event=existing).pk
        attach_downlink_control(gateway, receipt)
        return {**receipt, 'recorded': False, 'deduplicated': True, 'event_id': existing.pk}
    assignment = DeviceAssignment.objects.filter(node=node, ended_at__isnull=True).first()
    now = int(time.time() * 1000)
    timing = capture_metadata(data, verified, now)
    captured = timing['captured_at_ms']
    captured_dt = (datetime.fromtimestamp(captured / 1000, tz=datetime_timezone.utc)
                   if timing['time_quality'] == 'TRUSTED' else None)
    capture_assignment = (DeviceAssignment.objects.filter(node=node, site=gateway.site,
        started_at__lte=captured_dt).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=captured_dt))
        .order_by('-started_at').first()) if captured_dt else None
    event = IngestedEvent.objects.create(node=node, site=gateway.site, gateway=gateway,
        event_type=kind, sequence=seq, payload=wire_frame if verified else data,
        body_digest=verified['body_digest'] if verified else None, assignment_at_receipt=assignment,
        capture_assignment=capture_assignment, boot_nonce=data.get('boot_nonce') if verified else None, **timing)
    simulated = bool(payload.get('sim', payload.get('is_simulated', node.is_simulated)))
    eligible = bool(verified and timing['time_quality'] == 'TRUSTED' and not simulated
                    and fresh(captured, at=now))
    legacy_newer = not verified and seq > node.last_seq
    communication_newer = eligible and can_promote(captured, node.communication_observed_at_ms, seq, node.last_seq)
    telemetry_newer = legacy_newer or (eligible and can_promote(captured, node.telemetry_observed_at_ms, seq, node.last_seq))
    battery_newer = legacy_newer or (eligible and can_promote(captured, node.battery_observed_at_ms, seq, node.last_seq))

    # Direct anchor location evidence determination
    target_zone = None
    target_zone_code = 'UNASSIGNED'
    evidence = LocationEvidence.UNKNOWN
    obs_source = 'SIMULATED' if simulated else 'LEGACY_REPORTED'
    obs_quality = 'UNKNOWN'

    anchor_ctx = envelope.get('anchor')
    if node.role == 'WEARABLE':
        if anchor_ctx:
            obs_source = 'DIRECT_ANCHOR'
            anchor_id = anchor_ctx.get('id')
            anchor_zone_code = anchor_ctx.get('zone')
            link_state = anchor_ctx.get('state', 'UNKNOWN')
            hop = anchor_ctx.get('hop', 99)

            # Direct stationary anchor association requires hop == 1
            if hop == 1 and anchor_id and link_state in ('CURRENT', 'CONFIRMED'):
                zone_lookup = Zone.objects.filter(site=gateway.site, code=anchor_zone_code, active=True).first() if anchor_zone_code and anchor_zone_code != 'UNASSIGNED' else None
                if zone_lookup:
                    target_zone = zone_lookup
                    target_zone_code = anchor_zone_code
                    evidence = LocationEvidence.CURRENT
                    obs_quality = 'VALID'
                else:
                    target_zone_code = anchor_zone_code or 'UNASSIGNED'
                    evidence = LocationEvidence.CURRENT
                    obs_quality = 'UNRESOLVED_ZONE'
            elif link_state == 'TRANSITIONING':
                evidence = LocationEvidence.TRANSITIONING
                obs_quality = 'TRANSITIONING'
                if anchor_zone_code and anchor_zone_code != 'UNASSIGNED':
                    target_zone = Zone.objects.filter(site=gateway.site, code=anchor_zone_code, active=True).first()
                    target_zone_code = anchor_zone_code
            elif link_state == 'AMBIGUOUS':
                evidence = LocationEvidence.AMBIGUOUS
                obs_quality = 'AMBIGUOUS'
                if anchor_zone_code and anchor_zone_code != 'UNASSIGNED':
                    target_zone = Zone.objects.filter(site=gateway.site, code=anchor_zone_code, active=True).first()
                    target_zone_code = anchor_zone_code
            elif link_state == 'LAST_KNOWN':
                evidence = LocationEvidence.LAST_KNOWN
                obs_quality = 'EXPIRED'
                if anchor_zone_code and anchor_zone_code != 'UNASSIGNED':
                    target_zone = Zone.objects.filter(site=gateway.site, code=anchor_zone_code, active=True).first()
                    target_zone_code = anchor_zone_code
            else:
                evidence = LocationEvidence.UNKNOWN
                obs_quality = 'UNKNOWN'
        else:
            evidence = LocationEvidence.UNKNOWN
            obs_quality = 'UNKNOWN'
    else:
        # Stationary infrastructure (ANCHOR or GATEWAY)
        target_zone_code = envelope.get('zone') or node.current_zone
        if target_zone_code and target_zone_code != 'UNASSIGNED':
            target_zone = Zone.objects.filter(site=gateway.site, code=target_zone_code, active=True).first()
        evidence = LocationEvidence.CONFIRMED
        obs_source = 'REGISTERED_INFRASTRUCTURE'
        obs_quality = 'CONFIRMED'

    anchor_id = None
    if verified:
        # Registration, fresh authenticated infrastructure evidence and capture
        # age all qualify location. A signed report alone cannot establish it.
        evidence, obs_quality = LocationEvidence.UNKNOWN, 'UNKNOWN'
        target_zone = None
        target_zone_code = envelope.get('zone', 'UNASSIGNED')
        location_eligible = eligible and fresh(captured, LOCATION_MAX_AGE_MS, now)
        if node.role == 'WEARABLE':
            obs_source = 'DIRECT_ANCHOR' if anchor_ctx else 'UNKNOWN'
            context = anchor_ctx or {}
            target_zone_code = context.get('zone') or 'UNASSIGNED'
            anchor = Node.objects.filter(pk=context.get('id')).select_related('installation_zone', 'site__organisation').first() if context.get('id') else None
            if (context.get('hop') == 1 and context.get('state') in ('CURRENT', 'CONFIRMED')
                    and qualified_anchor(anchor, node, target_zone_code, now)):
                anchor_id = anchor.pk
                target_zone = anchor.installation_zone
                evidence = LocationEvidence.CURRENT if location_eligible else LocationEvidence.LAST_KNOWN
                obs_quality = 'VALID' if location_eligible else 'EXPIRED'
        else:
            obs_source = 'REGISTERED_INFRASTRUCTURE'
            zone = node.installation_zone
            if (zone and zone.active and zone.site_id == node.site_id
                    and zone.code == target_zone_code and not simulated):
                target_zone = zone
                evidence = LocationEvidence.CONFIRMED if location_eligible else LocationEvidence.LAST_KNOWN
                obs_quality = 'CONFIRMED' if location_eligible else 'EXPIRED'

    LocationObservation.objects.create(
        node=node,
        site=gateway.site,
        event=event,
        zone=target_zone,
        reported_zone=target_zone_code,
        simulated=simulated,
        source=obs_source,
        quality=obs_quality,
        captured_at=captured_dt,
        anchor_id=anchor_id,
    )

    changed = []
    if kind == 'TELEMETRY':
        co = payload.get('co', payload.get('co_ppm'))
        temp = payload.get('temp', payload.get('temp_c'))
        hum = payload.get('hum', payload.get('humidity_pct'))
        pressure = payload.get('press', payload.get('pressure_pa'))
        gas_res = payload.get('gas_res', payload.get('gas_resistance_ohm'))
        batt = payload.get('batt', payload.get('battery_v'))
        health = payload.get('sensor_health')
        # An overall fault in one sensor does not invalidate another channel.
        # A specifically invalid channel is never persisted as a measurement.
        values = {'co_ppm': co, 'temperature_c': temp, 'humidity_pct': hum,
                  'pressure_pa': pressure, 'gas_resistance_ohm': gas_res, 'battery_v': batt}
        for key in values:
            if health is not None and health.get(key) is False:
                values[key] = None
        if payload.get('gas_valid', payload.get('bme_gas_valid')) is False:
            values['gas_resistance_ohm'] = None
        co = values['co_ppm']
        temp = values['temperature_c']
        hum = values['humidity_pct']
        pressure = values['pressure_pa']
        gas_res = values['gas_resistance_ohm']
        batt = values['battery_v']
        healthy = payload.get('ok', payload.get('sensor_ok', False))

        resolved_zone = target_zone_code if target_zone_code != 'UNASSIGNED' else envelope.get('zone', '')
        TelemetryRecord.objects.create(
            node=node, site=gateway.site, source_event=event, seq=seq,
            zone=resolved_zone, co_ppm=co, temp_c=temp, humidity_pct=hum,
            fall_detected=payload.get('fall', payload.get('fall_detected', False)), battery_v=batt,
            is_simulated=simulated, sensor_ok=healthy, uptime_ms=envelope['uptime'], received_at=now
        )

        channels = []
        if co is not None:
            channels.append(('co_ppm', 'Carbon monoxide', 'ppm', co))
        if temp is not None:
            channels.append(('temperature_c', 'Temperature', '°C', temp))
        if hum is not None:
            channels.append(('humidity_pct', 'Relative humidity', '%RH', hum))
        if pressure is not None:
            channels.append(('pressure_pa', 'Barometric pressure', 'Pa', pressure))
        if gas_res is not None:
            channels.append(('gas_resistance_ohm', 'Gas resistance', 'Ω', gas_res))

        for key, label, unit, value in channels:
            capability, _ = DeviceCapability.objects.get_or_create(
                node=node, measurement_key=key,
                defaults={'display_name': label, 'unit': unit}
            )
            MeasurementReading.objects.create(
                node=node, site=gateway.site, source_event=event,
                capability=capability, measurement_key=key, unit=unit, value=value,
                source_seq=seq, zone=resolved_zone, received_at=now,
                quality={'valid': health.get(key) if health is not None else None,
                         'warming': payload.get('warming'),
                         'gas_valid': payload.get('gas_valid', payload.get('bme_gas_valid'))
                         if key == 'gas_resistance_ohm' else None}, **timing
            )

        if telemetry_newer:
            if verified or co is not None or (health is not None and 'co_ppm' in health):
                node.latest_co = co
            if verified or temp is not None or (health is not None and 'temperature_c' in health):
                node.latest_temp = temp
            if verified or hum is not None or (health is not None and 'humidity_pct' in health):
                node.latest_hum = hum
            if verified or pressure is not None or (health is not None and 'pressure_pa' in health):
                node.latest_pressure = float(pressure) if pressure is not None else None
            if verified or gas_res is not None or (health is not None and 'gas_resistance_ohm' in health):
                node.latest_gas_resistance = int(gas_res) if gas_res is not None else None
            if health is not None:
                node.sensor_health = health
            node.sensor_ok = healthy
            node.is_simulated = simulated
            if verified:
                node.telemetry_observed_at_ms = captured
            changed += ['latest_co', 'latest_temp', 'latest_hum', 'latest_pressure', 'latest_gas_resistance',
                        'sensor_ok', 'sensor_health', 'is_simulated', 'telemetry_observed_at_ms']
        if battery_newer:
            node.battery_v = batt
            if verified:
                node.battery_observed_at_ms = captured if batt is not None else None
            changed += ['battery_v', 'battery_observed_at_ms']
    elif kind == 'HEARTBEAT' and (legacy_newer or communication_newer):
        if 'diagnostics' in payload:
            node.diagnostics = {**payload['diagnostics'], 'received_at_ms': now}
        node.free_heap = payload.get('heap', payload.get('free_heap', 0))
        changed += ['free_heap', 'diagnostics']
        if battery_newer:
            node.battery_v = payload.get('batt', payload.get('battery_v'))
            if verified:
                node.battery_observed_at_ms = captured if node.battery_v is not None else None
            changed += ['battery_v', 'battery_observed_at_ms']
    elif kind == 'ALERT':
        resolved_zone = target_zone_code if target_zone_code != 'UNASSIGNED' else envelope.get('zone', '')
        alert = SafetyAlert.objects.create(
            node=node, site=gateway.site, source_event=event,
            seq=seq, zone=resolved_zone, severity=payload['severity'],
            alert_code=payload.get('code', payload.get('alert_code')), details=payload.get('details', ''),
            trigger_value=payload.get('val', payload.get('trigger_value', 0.0)), created_at=now
        )
        receipt['alert_id'] = alert.pk
        AuditEntry.objects.create(
            site=gateway.site, timestamp=now, actor=sender, action='ALERT_TRIGGERED',
            entity_type='safetyalert', entity_id=str(alert.pk), metadata={'event_id': event.pk}
        )
    elif kind == 'LOCAL_ACK':
        cleared = payload.get('cleared', payload.get('cleared_alarms', 0))
        held_ms = payload.get('held_ms', 2000)
        AuditEntry.objects.create(
            site=gateway.site, timestamp=now, actor=sender, action='LOCAL_ALARM_ACKNOWLEDGED',
            entity_type='node', entity_id=sender,
            details=f"Wearable physical acknowledge button held for {held_ms} ms (cleared mask: 0x{cleared:02X})",
            metadata={'cleared_alarms': cleared, 'held_ms': held_ms, 'event_id': event.pk,
                      'cleared_event_sequences': payload.get('cleared_event_sequences', [])}
        )

    if legacy_newer or communication_newer:
        node.last_seen_ts = now
        node.status = 'ONLINE'
        if verified:
            node.communication_observed_at_ms = captured
        changed += ['last_seen_ts', 'status', 'communication_observed_at_ms']

    location_newer = legacy_newer or (eligible and can_promote(captured, node.location_captured_at_ms, seq, node.last_seq))
    if location_newer:
        if evidence in (LocationEvidence.CURRENT, LocationEvidence.CONFIRMED):
            node.current_zone = target_zone_code
            node.zone_ref = target_zone
            node.location_evidence = evidence
            node.location_observed_at = now
            if verified:
                node.location_captured_at_ms = captured
                node.location_anchor_id = anchor_id
        elif evidence in (LocationEvidence.TRANSITIONING, LocationEvidence.AMBIGUOUS, LocationEvidence.LAST_KNOWN):
            node.location_evidence = evidence
            if target_zone:
                node.current_zone = target_zone_code
                node.zone_ref = target_zone
        else:
            if not node.zone_ref:
                node.current_zone = 'UNASSIGNED'
                node.zone_ref = None
                node.location_evidence = LocationEvidence.UNKNOWN
                node.location_observed_at = 0
            else:
                node.location_evidence = LocationEvidence.LAST_KNOWN

        changed += ['current_zone', 'zone_ref', 'location_evidence', 'location_observed_at',
                    'location_captured_at_ms', 'location_anchor_id']
    if seq > node.last_seq:
        node.last_seq = seq
        changed.append('last_seq')
    if changed:
        node.save(update_fields=list(set(changed)))
    if verified:
        add_persistence_receipt(receipt, node, event, deployment)
    attach_downlink_control(gateway, receipt)
    return {**receipt, 'recorded': True, 'event_id': event.pk}
