"""Operational authentication, shared by MQTT and HTTP; control is separate."""
import hashlib
import hmac
import json
import re

from django.conf import settings
from rest_framework.exceptions import PermissionDenied, ValidationError

from .device_trust import device_key
from .installation import verify_installation
from .models import Node

MAX_WIRE_BYTES = 2048
OPERATIONAL_TYPES = ('TELEMETRY', 'HEARTBEAT', 'ALERT', 'LOCAL_ACK')


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON member')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('Non-finite JSON constant')


def decode_frame_bytes(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_WIRE_BYTES:
        raise ValidationError({'error_code': 'FRAME_TOO_LARGE', 'error': 'Maximum event frame is 2048 bytes.'})
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ValidationError('Invalid event JSON.')


def normalize_operational(gateway, frame, _verified_context=None):
    if not isinstance(frame, dict):
        raise ValidationError('Event must be an object.')
    try:
        size = len(json.dumps(frame, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8'))
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValidationError('Invalid operational JSON.')
    if size > MAX_WIRE_BYTES:
        raise ValidationError({'error_code': 'FRAME_TOO_LARGE', 'error': 'Maximum event frame is 2048 bytes.'})
    if type(frame.get('ver')) is not int or frame.get('ver') != 3:
        if frame.get('type') == 'PROV_REQ' or settings.COMPALLETTE_ALLOW_LEGACY_EVENTS:
            return frame, None
        raise PermissionDenied({'error_code': 'SIGNED_FRAME_REQUIRED', 'error': 'Signed v3 operational frame required.'})
    if set(frame) != {'ver', 'hardware_id', 'signed_body', 'mac'}:
        raise ValidationError('Unexpected signed frame routing fields.')
    hardware, encoded, mac = frame.get('hardware_id'), frame.get('signed_body'), frame.get('mac')
    if (not isinstance(hardware, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', hardware)
            or not isinstance(encoded, str) or not isinstance(mac, str)
            or not re.fullmatch(r'[0-9a-fA-F]{64}', mac)):
        raise ValidationError('Invalid signed frame fields.')
    try:
        body_bytes = encoded.encode('utf-8')
    except UnicodeError:
        raise ValidationError('Signed body must be UTF-8.')
    if len(body_bytes) > MAX_WIRE_BYTES:
        raise ValidationError('Signed body exceeds frame bounds.')
    key = device_key(hardware, gateway.site_id)
    if not hmac.compare_digest(hmac.digest(key, body_bytes, 'sha256'), bytes.fromhex(mac)):
        raise PermissionDenied({'error_code': 'INVALID_EVENT_MAC', 'error': 'Operational authentication failed.'})
    # This context is created by our ingestion caller, never accepted from JSON.
    # Capture it before parsing/contract rejection, without retaining body/MAC.
    if _verified_context is not None:
        _verified_context.update(site_id=gateway.site_id, gateway_id=gateway.pk,
            hardware_id=hardware, body_digest=hashlib.sha256(body_bytes).hexdigest())
    try:
        body = json.loads(encoded, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, TypeError, RecursionError):
        raise ValidationError('Invalid signed operational body.')
    if (not isinstance(body, dict) or type(body.get('ver')) is not int
            or body.get('ver') != 3 or body.get('type') not in OPERATIONAL_TYPES):
        raise ValidationError('Invalid signed operational type/version.')
    verify_installation(body)
    if body.get('hardware_id') != hardware:
        raise PermissionDenied({'error_code': 'HARDWARE_MISMATCH', 'error': 'Signed hardware identity mismatch.'})
    boot = body.get('boot_nonce')
    if not isinstance(boot, str) or not re.fullmatch(r'[0-9a-f]{32}', boot):
        raise ValidationError('A bounded boot identity is required.')
    sender = body.get('sender')
    if not isinstance(sender, str) or not 1 <= len(sender) <= 32 or sender != sender.strip():
        raise ValidationError('Invalid signed sender.')
    node = Node.objects.filter(pk=sender).only('hardware_id', 'role', 'site_id', 'organisation_id', 'commissioned', 'archived').first()
    if (node is None or node.hardware_id != hardware or node.role != body.get('role')
            or node.site_id != gateway.site_id or node.organisation_id != gateway.site.organisation_id
            or not node.commissioned or node.archived):
        raise PermissionDenied({'error_code': 'SENDER_NOT_BOUND', 'error': 'Signed sender is not bound to this active enrolled hardware and site.'})
    quality = body.get('clock_quality')
    uptime, captured = body.get('capture_uptime_ms'), body.get('captured_at_ms')
    if (not {'clock_quality', 'capture_uptime_ms', 'captured_at_ms'} <= body.keys()
            or quality not in ('SIGNED_SYNC', 'UNSYNCHRONIZED') or type(uptime) is not int
            or not 0 <= uptime <= 9_223_372_036_854_775_807
            or (captured is not None and (type(captured) is not int or not 0 <= captured <= 9_223_372_036_854_775_807))
            or (quality == 'SIGNED_SYNC' and captured is None)
            or (quality == 'UNSYNCHRONIZED' and captured is not None)):
        raise ValidationError('Invalid capture metadata.')
    return body, {'hardware_id': hardware, 'body_digest': hashlib.sha256(body_bytes).hexdigest(),
                  'signed_body': encoded}
