from django.test import TestCase, override_settings
from rest_framework.exceptions import ValidationError

from .ingestion import ingest
from .models import GatewayRegistration, MeasurementReading, Node, Organisation, Site, TelemetryRecord
from .models import AuditEntry, SafetyAlert
from .serializers import NodeSerializer, TelemetryRecordSerializer


INSTALLATION = '22222222-2222-4222-8222-222222222222'
CHANNELS = ('temperature_c', 'humidity_pct', 'pressure_pa', 'gas_resistance_ohm',
            'co_ppm', 'battery_v', 'motion')


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION)
@override_settings(COMPALLETTE_ALLOW_LEGACY_EVENTS=True)
class SensorValidityTests(TestCase):
    def setUp(self):
        org = Organisation.objects.create(name='Sensor test', slug='sensor-test')
        site = Site.objects.create(organisation=org, name='Isolated', code='TEST')
        gateway_node = Node.objects.create(node_id='GW', role='GATEWAY', organisation=org, site=site, commissioned=True)
        self.gateway = GatewayRegistration.objects.create(node=gateway_node, site=site, credentials_installed=True)
        self.node = Node.objects.create(node_id='WEAR', role='WEARABLE', organisation=org, site=site, commissioned=True,
                                        latest_temp=25, latest_co=10, latest_hum=50, battery_v=4)

    def packet(self, payload, seq=1, kind='TELEMETRY'):
        return {'installation_id': INSTALLATION, 'ver': 2, 'sender': 'WEAR', 'role': 'WEARABLE',
                'seq': seq, 'type': kind, 'zone': 'UNASSIGNED', 'uptime': 5000, 'payload': payload}

    def test_missing_channels_are_null_and_invalidate_previous_projection(self):
        ingest(self.gateway, self.packet({'sensor_health': dict.fromkeys(CHANNELS, False), 'ok': False}))
        record = TelemetryRecord.objects.get()
        self.assertIsNone(record.temp_c)
        self.assertIsNone(record.co_ppm)
        self.assertIsNone(record.humidity_pct)
        self.assertIsNone(record.battery_v)
        self.assertFalse(MeasurementReading.objects.exists())
        self.node.refresh_from_db()
        self.assertIsNone(NodeSerializer(self.node).data['latest_temp'])
        self.assertIsNone(TelemetryRecordSerializer(record).data['co_ppm'])
        self.assertFalse(self.node.sensor_health['temperature_c'])

    def test_real_zero_survives_and_other_sensor_fault_does_not_remove_it(self):
        ingest(self.gateway, self.packet({'co': 0, 'temp': 0, 'ok': False,
              'sensor_health': {'co_ppm': True, 'temperature_c': True, 'motion': False}}))
        self.assertEqual(TelemetryRecord.objects.get().co_ppm, 0)
        reading = MeasurementReading.objects.get(measurement_key='co_ppm')
        self.assertEqual(reading.value, 0)
        self.assertIs(reading.quality['valid'], True)

    def test_invalid_gas_and_channel_cannot_become_valid_measurement(self):
        ingest(self.gateway, self.packet({'temp': 25, 'gas_res': 1000, 'gas_valid': False,
              'sensor_health': {'temperature_c': False, 'gas_resistance_ohm': False}}))
        self.assertFalse(MeasurementReading.objects.exists())
        self.assertIsNone(TelemetryRecord.objects.get().temp_c)

    def test_nonfinite_measurements_are_rejected_without_persistence(self):
        for value in (float('nan'), float('inf'), float('-inf'), 'NaN', 'Infinity'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                ingest(self.gateway, self.packet({'temp': value}))
        self.assertFalse(TelemetryRecord.objects.exists())

    def test_heartbeat_can_report_missing_battery_without_inventing_zero(self):
        ingest(self.gateway, self.packet({'heap': 20000}, kind='HEARTBEAT'))
        self.node.refresh_from_db()
        self.assertIsNone(self.node.battery_v)

    def test_new_defaults_are_unknown_and_existing_zero_is_preserved(self):
        unknown = Node.objects.create(node_id='UNKNOWN')
        self.assertIsNone(unknown.latest_temp)
        self.node.latest_temp = 0
        self.node.save(update_fields=['latest_temp'])
        ingest(self.gateway, self.packet({'batt': 4.1}))  # legacy partial fixture
        self.node.refresh_from_db()
        self.assertEqual(self.node.latest_temp, 0)

    def test_local_ack_references_alarm_but_does_not_resolve_incident(self):
        alert = self.packet({'severity': 'CRITICAL', 'code': 'PANIC_SOS'}, seq=10, kind='ALERT')
        ingest(self.gateway, alert)
        ingest(self.gateway, alert)  # Exact event retry does not create another incident.
        self.assertEqual(SafetyAlert.objects.count(), 1)
        ack = self.packet({'cleared': 1, 'held_ms': 2000, 'cleared_event_sequences': [10]},
                          seq=11, kind='LOCAL_ACK')
        ingest(self.gateway, ack)
        self.assertEqual(SafetyAlert.objects.get().status, 'NEW')
        self.assertEqual(AuditEntry.objects.get(action='LOCAL_ALARM_ACKNOWLEDGED').metadata['cleared_event_sequences'], [10])

    def diagnostics(self, boot='a' * 32):
        return {'scope': 'SINCE_BOOT', 'boot_nonce': boot, 'reset_reason': 6,
                'sample_max_gap_ms': 20, 'sample_missed': 0, 'sample_late': 0,
                'event_overflows': 0, 'snapshot_misses': 0, 'sensor_stack_free': 4096,
                'watchdog_registered': True, 'watchdog_error': 0, 'watchdog_failures': 0,
                'persistence_degraded': False}

    def test_boot_reset_and_task_health_reach_authenticated_device_api(self):
        diagnostics = self.diagnostics()
        diagnostics.update(watchdog_registered=False, watchdog_error=-1, watchdog_failures=2)
        ingest(self.gateway, self.packet({'heap': 20000, 'diagnostics': diagnostics}, seq=20, kind='HEARTBEAT'))
        self.node.refresh_from_db()
        result = NodeSerializer(self.node).data['diagnostics']
        self.assertEqual(result['reset_reason'], 6)
        self.assertEqual(result['boot_nonce'], 'a' * 32)
        self.assertFalse(result['watchdog_registered'])
        self.assertEqual(result['watchdog_error'], -1)
        self.assertGreater(result['received_at_ms'], 0)

    def test_replayed_diagnostics_do_not_reset_current_boot_counters(self):
        current = self.diagnostics()
        current['sample_missed'] = 4
        ingest(self.gateway, self.packet({'heap': 20000, 'diagnostics': current}, seq=20, kind='HEARTBEAT'))
        ingest(self.gateway, self.packet({'heap': 20000, 'diagnostics': self.diagnostics('b' * 32)},
                                        seq=19, kind='HEARTBEAT'))
        self.node.refresh_from_db()
        self.assertEqual(self.node.diagnostics['sample_missed'], 4)
        self.assertEqual(self.node.diagnostics['boot_nonce'], 'a' * 32)

    def test_diagnostics_cannot_claim_lifetime_or_unbounded_counters(self):
        for field, value in (('scope', 'LIFETIME'), ('boot_nonce', 'unknown'), ('sample_missed', -1),
                             ('event_overflows', 4_294_967_296)):
            diagnostics = self.diagnostics()
            diagnostics[field] = value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ingest(self.gateway, self.packet({'heap': 20000, 'diagnostics': diagnostics}, kind='HEARTBEAT'))
