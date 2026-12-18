"""Fixed-label, process-scoped metrics and a bounded authenticated rejection log."""
from collections import Counter
from datetime import timedelta
import json
import logging
import re
from threading import Lock
import time
import uuid
from django.conf import settings
from django.db import connections, transaction
from django.db.models import Count
from django.utils import timezone
from .models import IngestedEvent, RejectedEvent

KINDS = ('TELEMETRY', 'HEARTBEAT', 'ALERT', 'LOCAL_ACK', 'PROV_REQ', 'COMMAND_RESULT', 'UNKNOWN')
TRANSPORTS = ('HTTP', 'MQTT', 'INTERNAL')
REASONS = ('IDENTITY_CONFLICT', 'VALIDATION', 'IDENTITY_BINDING', 'INSTALLATION', 'DECODE', 'AUTH', 'ENVELOPE')
EVENTS = ('accepted', 'duplicate', 'rejected', 'identity_conflict', 'discovery', 'receipt_enqueued', 'rejection_log_omitted')
LOCK_KEY = 1129335896
MAX_COUNT = 9007199254740991
PROCESS_ID, STARTED_AT = str(uuid.uuid4()), timezone.now().isoformat()
_lock, _counts, _latencies = Lock(), Counter(), {}
logger = logging.getLogger('mining_api.processing')


def _record(event, transport, kind='UNKNOWN', elapsed_ms=None, amount=1, reason=None):
    if event not in EVENTS or transport not in TRANSPORTS:
        raise ValueError('Unknown processing metric label')
    kind = kind if kind in KINDS else 'UNKNOWN'
    duration = max(0, min(MAX_COUNT, int(elapsed_ms))) if elapsed_ms is not None else None
    with _lock:
        _counts[event] = min(MAX_COUNT, _counts[event] + amount)
        if duration is not None:
            timing = ('MQTT_batch_oldest_to_receipt_enqueue' if transport == 'MQTT' else 'HTTP_receipt_prepared') if event == 'receipt_enqueued' else 'ingestion_commit'
            item = _latencies.setdefault(timing, {'count': 0, 'total_ms': 0, 'max_ms': 0})
            item['count'] = min(MAX_COUNT, item['count'] + 1)
            item['total_ms'] = min(MAX_COUNT, item['total_ms'] + duration)
            item['max_ms'] = max(item['max_ms'], duration)
    logger.info(json.dumps({'component': 'pilot_ingestion', 'schema': 1, 'event': event,
        'transport': transport, 'kind': kind, 'elapsed_ms': duration, 'amount': amount,
        'scope': 'SINCE_PROCESS_START', 'reason': reason if reason in REASONS else None}, separators=(',', ':')))


def metrics_snapshot():
    with _lock:
        return {'version': 1, 'scope': 'SINCE_PROCESS_START', 'process_id': PROCESS_ID,
                'started_at': STARTED_AT, 'counts': {key: _counts[key] for key in EVENTS},
                'latencies': {key: dict(value) for key, value in _latencies.items()}}


def note_rejection(transport, reason='DECODE', *, conflict=False):
    transaction.on_commit(lambda: _record('identity_conflict' if conflict else 'rejected', transport, reason=reason))


def note_receipt(transport, elapsed_ms, kind='UNKNOWN'):
    # Called after the database commit and successful transport enqueue/preparation.
    _record('receipt_enqueued', transport, kind, elapsed_ms)


def note_result(result, transport, started):
    kind = result.get('event_type', 'UNKNOWN')
    event = ('accepted' if result.get('recorded') is True else 'duplicate') if result.get('event_id') else 'discovery'
    transaction.on_commit(lambda: _record(event, transport, kind, (time.monotonic()-started)*1000))


def rejection_reason(error):
    detail = getattr(error, 'detail', {})
    code = detail.get('error_code') if isinstance(detail, dict) else None
    if code == 'IDENTITY_CONFLICT': return 'IDENTITY_CONFLICT'
    if code == 'INSTALLATION_MISMATCH': return 'INSTALLATION'
    if code in ('INVALID_EVENT_MAC', 'INVALID_CONTROL_MAC', 'SIGNED_FRAME_REQUIRED', 'GATEWAY_REVOKED') or getattr(error, 'status_code', None) == 401: return 'AUTH'
    return 'IDENTITY_BINDING' if getattr(error, 'status_code', None) in (401, 403) else 'VALIDATION'


def rejection_summary(context, error, transport):
    if not context:
        return None
    return {key: context[key] for key in ('site_id', 'gateway_id', 'hardware_id', 'body_digest')} | {
        'reason': rejection_reason(error), 'transport': transport}


def cutoff():
    return timezone.now() - timedelta(days=settings.COMPALLETTE_REJECTION_RETENTION_DAYS)


def _capacity():
    value = settings.COMPALLETTE_REJECTION_LOG_CAPACITY
    if type(value) is not int or not 1 <= value <= 10000:
        raise ValueError('Rejection log capacity must be1..10000')
    return value


def _serialize(using):
    if connections[using].vendor == 'postgresql':
        with connections[using].cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK_KEY])


def _purge(using):
    rows = RejectedEvent.objects.using(using)
    ids = list(rows.filter(created_at__lt=cutoff()).order_by('created_at', 'pk').values_list('pk', flat=True)[:250])
    if ids:
        rows.filter(pk__in=ids).delete()
    return len(ids)


def purge_rejections(using='default'):
    with transaction.atomic(using=using):
        _serialize(using)
        return _purge(using)


def store_rejections(items, using='default'):
    if not items:
        return
    if len(items) > 32:
        raise ValueError('Rejection batch exceeds32')
    for item in items:
        if (item['reason'] not in REASONS or item['transport'] not in TRANSPORTS
                or type(item['site_id']) is not int or item['site_id'] <= 0
                or type(item['gateway_id']) is not int or item['gateway_id'] <= 0
                or not re.fullmatch(r'[a-f0-9]{64}', item['body_digest'])
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', item['hardware_id'])):
            raise ValueError('Invalid trusted rejection summary')
    with transaction.atomic(using=using):
        _serialize(using)
        _purge(using)
        available = max(0, _capacity() - RejectedEvent.objects.using(using).count())
        admitted = items[:available]
        RejectedEvent.objects.using(using).bulk_create([RejectedEvent(**item) for item in admitted])
        omitted = len(items) - len(admitted)
        if omitted:
            transaction.on_commit(lambda: _record('rejection_log_omitted', items[0]['transport'], amount=omitted), using=using)


def site_diagnostics(site, include_global=False):
    retained = RejectedEvent.objects.filter(site_id=site.pk, created_at__gte=cutoff())
    groups = {row['reason']: row['total'] for row in retained.values('reason').annotate(total=Count('pk'))}
    return {'retained_logical_events': IngestedEvent.objects.filter(site=site).count(),
            'retained_rejection_records': retained.count(),
            'rejection_reasons': {key: groups.get(key, 0) for key in REASONS},
            'retention_days': settings.COMPALLETTE_REJECTION_RETENTION_DAYS,
            'shared_log_saturated': RejectedEvent.objects.count() >= _capacity() if include_global else None,
            'scope': 'SELECTED_SITE_RETAINED_RECORDS', 'automatic_replay': False}
