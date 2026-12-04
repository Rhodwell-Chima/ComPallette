"""Capture-time evidence and conservative projections; receipt time is separate."""
import time

from django.conf import settings
from django.db.models import Case, CharField, Q, Value, When

OBSERVATION_FIELDS = ('captured_at_ms', 'capture_uptime_ms', 'clock_quality',
                      'observation_age_ms', 'time_quality', 'authenticated', 'is_current')
CAPTURE_FIELDS = ('captured_at_ms', 'capture_uptime_ms', 'clock_quality', 'time_quality', 'authenticated')
LOCATION_MAX_AGE_MS = 45_000
MEASUREMENT_MAX_AGE_MS = 60_000
FUTURE_TOLERANCE_MS = 5_000


def now_ms():
    return int(time.time() * 1000)


def capture_metadata(body, verified, received):
    if not verified:
        return dict(captured_at_ms=None, capture_uptime_ms=None, clock_quality=None,
                    time_quality='LEGACY_UNKNOWN', authenticated=False)
    captured = body['captured_at_ms']
    quality = ('UNSYNCHRONIZED' if body['clock_quality'] == 'UNSYNCHRONIZED' else
               'INVALID_FUTURE' if captured > received + FUTURE_TOLERANCE_MS else 'TRUSTED')
    return dict(captured_at_ms=captured, capture_uptime_ms=body['capture_uptime_ms'],
                clock_quality=body['clock_quality'], time_quality=quality, authenticated=True)


def observation_age(captured, at=None):
    at = now_ms() if at is None else at
    if captured is None or captured > at + FUTURE_TOLERANCE_MS:
        return None
    return max(0, at - captured)


def fresh(captured, maximum=MEASUREMENT_MAX_AGE_MS, at=None):
    age = observation_age(captured, at)
    return age is not None and age <= maximum


def observation_fields(record=None, *, at=None, maximum=MEASUREMENT_MAX_AGE_MS):
    values = {key: getattr(record, key, None) for key in CAPTURE_FIELDS}
    values['authenticated'] = values['authenticated'] is True
    values['time_quality'] = values['time_quality'] or 'LEGACY_UNKNOWN'
    trusted = values['authenticated'] and values['time_quality'] == 'TRUSTED'
    age = observation_age(values['captured_at_ms'], at) if trusted else None
    values.update(observation_age_ms=age, is_current=trusted and age is not None and age <= maximum)
    return values


def can_promote(captured, previous, sequence, high_water):
    return previous is None or captured > previous or (captured == previous and sequence > high_water)


def communication_status(node, at=None):
    age = observation_age(node.communication_observed_at_ms, at)
    if age is None or age > settings.OFFLINE_THRESHOLD_SEC * 1000:
        return 'OFFLINE'
    return 'STALE' if age > settings.STALE_THRESHOLD_SEC * 1000 else 'ONLINE'


def communication_queryset(records, at=None):
    at = now_ms() if at is None else at
    valid = Q(communication_observed_at_ms__lte=at + FUTURE_TOLERANCE_MS)
    return records.annotate(effective_status=Case(
        When(valid & Q(communication_observed_at_ms__gte=at - settings.STALE_THRESHOLD_SEC * 1000), then=Value('ONLINE')),
        When(valid & Q(communication_observed_at_ms__gte=at - settings.OFFLINE_THRESHOLD_SEC * 1000), then=Value('STALE')),
        default=Value('OFFLINE'), output_field=CharField(),
    ))


def prime_anchor_cache(nodes, extra_ids=()):
    from .models import Node
    nodes = list(nodes)
    ids = {node.location_anchor_id for node in nodes if node.location_anchor_id} | set(extra_ids)
    anchors = {anchor.pk: anchor for anchor in Node.objects.filter(pk__in=ids).select_related('installation_zone', 'site__organisation')}
    for node in nodes:
        node._freshness_anchors = anchors
    return anchors


def qualified_anchor(anchor, node, zone_code, at=None):
    return bool(anchor and anchor.hardware_id and anchor.commissioned and not anchor.archived
                and not anchor.is_simulated and anchor.role in ('ANCHOR', 'GATEWAY')
                and anchor.site_id == node.site_id and anchor.organisation_id == node.organisation_id
                and anchor.site and anchor.site.active and anchor.site.organisation.active
                and anchor.installation_zone and anchor.installation_zone.active
                and anchor.installation_zone.site_id == node.site_id
                and anchor.installation_zone.code == zone_code
                and fresh(anchor.communication_observed_at_ms, LOCATION_MAX_AGE_MS, at))


def anchor_for(node, anchor_id):
    if hasattr(node, '_freshness_anchors'):
        return node._freshness_anchors.get(anchor_id)
    from .models import Node
    return Node.objects.filter(pk=anchor_id).select_related('installation_zone', 'site__organisation').first()


def location_current(node, at=None):
    if (node.archived or not node.commissioned or node.is_simulated
            or node.location_evidence not in ('CURRENT', 'CONFIRMED')
            or not fresh(node.location_captured_at_ms, LOCATION_MAX_AGE_MS, at)
            or not node.zone_ref or not node.zone_ref.active or node.zone_ref.site_id != node.site_id):
        return False
    if node.role == 'WEARABLE':
        return qualified_anchor(anchor_for(node, node.location_anchor_id), node, node.current_zone, at)
    return bool(node.installation_zone and node.installation_zone.active
                and node.installation_zone.site_id == node.site_id
                and node.installation_zone.code == node.current_zone)


def node_freshness(node, at=None):
    at = now_ms() if at is None else at
    data = {}
    for prefix, field in (('communication', 'communication_observed_at_ms'),
                          ('telemetry', 'telemetry_observed_at_ms'),
                          ('battery', 'battery_observed_at_ms'), ('location', 'location_captured_at_ms')):
        value = getattr(node, field)
        data[field] = value
        data[f'{prefix}_observation_age_ms'] = observation_age(value, at)
    data.update(telemetry_is_current=fresh(node.telemetry_observed_at_ms, at=at),
                battery_is_current=fresh(node.battery_observed_at_ms, at=at),
                location_is_current=location_current(node, at))
    return data
