import math
from rest_framework import serializers


class FiniteFloatField(serializers.FloatField):
    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            raise serializers.ValidationError('A finite measurement is required.')
        return value


SENSOR_CHANNELS = ('temperature_c', 'humidity_pct', 'pressure_pa',
                   'gas_resistance_ohm', 'co_ppm', 'battery_v', 'motion')


class AnchorSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=32, required=False, allow_blank=True)
    zone = serializers.CharField(max_length=64, required=False, allow_blank=True)
    state = serializers.ChoiceField(
        choices=('UNKNOWN', 'CURRENT', 'CONFIRMED', 'TRANSITIONING', 'AMBIGUOUS', 'LAST_KNOWN', 'ESTIMATED'),
        required=False
    )
    hop = serializers.IntegerField(required=False)
    rssi = serializers.IntegerField(required=False)


class EnvelopeSerializer(serializers.Serializer):
    ver = serializers.IntegerField(min_value=1, max_value=3)
    type = serializers.CharField(max_length=16)
    seq = serializers.IntegerField(min_value=1, max_value=2_147_483_647)
    sender = serializers.CharField(max_length=32, allow_blank=False)
    role = serializers.ChoiceField(choices=('WEARABLE', 'ANCHOR', 'GATEWAY', 'UNASSIGNED'))
    zone = serializers.CharField(max_length=64, allow_blank=False)
    uptime = serializers.IntegerField(min_value=0)
    anchor = AnchorSerializer(required=False, allow_null=True)
    payload = serializers.DictField()


def validate_envelope(data, expected_type):
    if not isinstance(data, dict):
        return None, {"error": "Payload must be a JSON object"}
    serializer = EnvelopeSerializer(data=data)
    if not serializer.is_valid():
        return None, {"error": "Invalid wire envelope", "details": serializer.errors}
    normalized = serializer.validated_data
    if normalized['type'] != expected_type:
        return None, {"error": f"Expected message type {expected_type}"}
    return normalized, None


class TelemetryPayloadSerializer(serializers.Serializer):
    co = FiniteFloatField(min_value=0, max_value=10000, required=False)
    co_ppm = FiniteFloatField(min_value=0, max_value=10000, required=False)
    temp = FiniteFloatField(min_value=-50, max_value=100, required=False)
    temp_c = FiniteFloatField(min_value=-50, max_value=100, required=False)
    hum = FiniteFloatField(min_value=0, max_value=100, required=False)
    humidity_pct = FiniteFloatField(min_value=0, max_value=100, required=False)
    press = FiniteFloatField(min_value=0, max_value=200000, required=False)
    pressure_pa = FiniteFloatField(min_value=0, max_value=200000, required=False)
    gas_res = FiniteFloatField(min_value=0, max_value=100000000, required=False)
    gas_resistance_ohm = FiniteFloatField(min_value=0, max_value=100000000, required=False)
    fall = serializers.BooleanField(required=False)
    fall_detected = serializers.BooleanField(required=False)
    batt = FiniteFloatField(min_value=0, max_value=10, required=False)
    battery_v = FiniteFloatField(min_value=0, max_value=10, required=False)
    battery_pct = FiniteFloatField(min_value=0, max_value=100, required=False)
    gas_valid = serializers.BooleanField(required=False)
    bme_gas_valid = serializers.BooleanField(required=False)
    warming = serializers.BooleanField(required=False)
    sim = serializers.BooleanField(required=False)
    is_simulated = serializers.BooleanField(required=False)
    ok = serializers.BooleanField(required=False)
    sensor_ok = serializers.BooleanField(required=False)
    active_alarms = serializers.IntegerField(min_value=0, max_value=255, required=False)
    alarm_severity = serializers.IntegerField(min_value=0, max_value=3, required=False)
    accel_magnitude = FiniteFloatField(required=False)

    sensor_fault_mask = serializers.IntegerField(min_value=0, max_value=7, required=False)
    sensor_health = serializers.DictField(child=serializers.BooleanField(), required=False)
    batt_pct = FiniteFloatField(min_value=0, max_value=100, required=False)

    def validate(self, attrs):
        health = attrs.get('sensor_health')
        if health is not None and set(health) - set(SENSOR_CHANNELS):
            raise serializers.ValidationError('Unknown sensor health channel.')
        candidates = ('co', 'co_ppm', 'temp', 'temp_c', 'hum', 'humidity_pct',
                      'press', 'pressure_pa', 'gas_res', 'gas_resistance_ohm',
                      'batt', 'battery_v', 'battery_pct')
        if not any(k in attrs for k in candidates) and not attrs.get('sensor_health'):
            raise serializers.ValidationError('At least one measurement metric is required in telemetry payload')
        return attrs


class AlertPayloadSerializer(serializers.Serializer):
    severity = serializers.ChoiceField(choices=('INFO', 'WARNING', 'CRITICAL'))
    code = serializers.CharField(max_length=32, required=False)
    alert_code = serializers.CharField(max_length=32, required=False)
    details = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    val = FiniteFloatField(min_value=0, required=False)
    trigger_value = FiniteFloatField(min_value=0, required=False)

    def validate(self, attrs):
        if not attrs.get('code') and not attrs.get('alert_code'):
            raise serializers.ValidationError('code or alert_code is required')
        return attrs


class QueueUInt32Field(serializers.IntegerField):
    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_value=4_294_967_295, **kwargs)

    def to_internal_value(self, data):
        # Wire JSON numbers must be integers, not coerced strings/bools/floats.
        if type(data) is not int:
            raise serializers.ValidationError('An unsigned 32-bit integer is required.')
        return super().to_internal_value(data)


class QueueBooleanField(serializers.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            raise serializers.ValidationError('A JSON boolean is required.')
        return data


class QueueDiagnosticsSerializer(serializers.Serializer):
    # The object is optional for older firmware. Present objects are complete;
    # no defaults may turn missing counters into reported zero loss.
    priority_count = QueueUInt32Field()
    priority_bytes = QueueUInt32Field()
    priority_capacity = QueueUInt32Field()
    storage_full = QueueBooleanField()
    storage_degraded = QueueBooleanField()
    fs_total_bytes = QueueUInt32Field(allow_null=True)
    fs_used_bytes = QueueUInt32Field(allow_null=True)
    temporary_count = QueueUInt32Field()
    corrupt_count = QueueUInt32Field()
    foreign_count = QueueUInt32Field()
    routine_coalesced = QueueUInt32Field()
    routine_discarded = QueueUInt32Field()
    routine_rejected = QueueUInt32Field()
    control_rejected = QueueUInt32Field()
    priority_rejected = QueueUInt32Field()
    routine_memory_rejected = QueueUInt32Field()
    routine_capacity_rejected = QueueUInt32Field()
    routine_invalid = QueueUInt32Field()

    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError('Unknown queue diagnostic field or scope claim.')
        return super().to_internal_value(data)


class FirmwareDiagnosticsSerializer(serializers.Serializer):
    scope = serializers.ChoiceField(choices=('SINCE_BOOT',))
    boot_nonce = serializers.RegexField(r'^[0-9a-f]{32}$')
    reset_reason = serializers.IntegerField(min_value=0, max_value=255)
    sample_max_gap_ms = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    sample_missed = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    sample_late = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    event_overflows = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    snapshot_misses = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    sensor_stack_free = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    watchdog_registered = serializers.BooleanField()
    watchdog_error = serializers.IntegerField(min_value=-2_147_483_648, max_value=2_147_483_647)
    watchdog_failures = serializers.IntegerField(min_value=0, max_value=4_294_967_295)
    persistence_degraded = serializers.BooleanField()
    queue = QueueDiagnosticsSerializer(required=False)


class HeartbeatPayloadSerializer(serializers.Serializer):
    diagnostics = FirmwareDiagnosticsSerializer(required=False)
    heap = serializers.IntegerField(min_value=0, max_value=2_147_483_647, required=False)
    free_heap = serializers.IntegerField(min_value=0, max_value=2_147_483_647, required=False)
    batt = FiniteFloatField(min_value=0, max_value=10, required=False)
    battery_v = FiniteFloatField(min_value=0, max_value=10, required=False)

    def validate(self, attrs):
        if 'heap' not in attrs and 'free_heap' not in attrs:
            raise serializers.ValidationError('heap or free_heap is required')
        return attrs


class ProvisionPayloadSerializer(serializers.Serializer):
    clock_request = serializers.JSONField(required=False)
    chip_id = serializers.CharField(max_length=16, allow_blank=False, required=False)
    chip_mac = serializers.CharField(max_length=24, allow_blank=False, required=False)
    mesh_id = serializers.IntegerField(min_value=0, required=False)
    fw_ver = serializers.CharField(max_length=16, required=False)
    batt = FiniteFloatField(min_value=0, max_value=10, required=False)
    mq_ok = serializers.BooleanField(required=False)
    mpu_ok = serializers.BooleanField(required=False)


class LocalAckPayloadSerializer(serializers.Serializer):
    cleared_event_sequences = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2_147_483_647), max_length=2, required=False)
    cleared_alarms = serializers.IntegerField(min_value=0, max_value=255, required=False)
    cleared = serializers.IntegerField(min_value=0, max_value=255, required=False)
    held_ms = serializers.IntegerField(min_value=0, required=False)
    device_id = serializers.CharField(max_length=32, required=False, allow_blank=True)
    device = serializers.CharField(max_length=32, required=False, allow_blank=True)


def validate_payload(serializer_class, payload):
    serializer = serializer_class(data=payload)
    if not serializer.is_valid():
        return None, {"error": "Invalid message payload", "details": serializer.errors}
    return serializer.validated_data, None
