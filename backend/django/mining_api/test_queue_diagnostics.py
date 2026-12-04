import json
import time

from django.test import SimpleTestCase, TestCase, override_settings

from .ingestion import ingest
from .models import IngestedEvent
from .serializers import NodeSerializer
from .test_event_receipts import ReceiptFixtures
from .test_wire_v3 import INSTALLATION
from .wire_validation import FirmwareDiagnosticsSerializer, QueueDiagnosticsSerializer


UINT32_MAX = 4_294_967_295


def queue_snapshot():
    return {
        'priority_count': 2, 'priority_bytes': 4500, 'priority_capacity': 120,
        'storage_full': False, 'storage_degraded': True,
        'fs_total_bytes': 917504, 'fs_used_bytes': 16384,
        'temporary_count': 1, 'corrupt_count': 0, 'foreign_count': 1,
        'routine_coalesced': 8, 'routine_discarded': 3, 'routine_rejected': 6,
        'control_rejected': 1, 'priority_rejected': 2,
        'routine_memory_rejected': 1, 'routine_capacity_rejected': 2, 'routine_invalid': 3,
    }


def diagnostics(queue=None, boot='a' * 32):
    result = {
        'scope': 'SINCE_BOOT', 'boot_nonce': boot, 'reset_reason': 6,
        'sample_max_gap_ms': 20, 'sample_missed': 0, 'sample_late': 0,
        'event_overflows': 0, 'snapshot_misses': 0, 'sensor_stack_free': 4096,
        'watchdog_registered': True, 'watchdog_error': 0, 'watchdog_failures': 0,
        'persistence_degraded': False,
    }
    if queue is not None:
        result['queue'] = queue
    return result


class QueueValidationTests(SimpleTestCase):
    def test_complete_queue_and_explicit_null_filesystem_values(self):
        for total, used in ((917504, 16384), (None, None), (0, 0)):
            data = queue_snapshot()
            data.update(fs_total_bytes=total, fs_used_bytes=used)
            serializer = QueueDiagnosticsSerializer(data=data)
            self.assertTrue(serializer.is_valid(), serializer.errors)
            self.assertEqual(serializer.validated_data, data)

    def test_every_numeric_field_accepts_uint32_endpoints(self):
        for value in (0, UINT32_MAX):
            data = {key: value if type(item) is int else item for key, item in queue_snapshot().items()}
            serializer = QueueDiagnosticsSerializer(data=data)
            self.assertTrue(serializer.is_valid(), serializer.errors)
            self.assertEqual(serializer.validated_data, data)

    def test_every_numeric_field_rejects_coercion_nonfinite_and_out_of_bounds(self):
        for key, item in queue_snapshot().items():
            if type(item) is not int:
                continue
            for value in (-1, UINT32_MAX + 1, True, 1.0, 0.5, '1', float('nan'), float('inf')):
                data = queue_snapshot()
                data[key] = value
                serializer = QueueDiagnosticsSerializer(data=data)
                with self.subTest(field=key, value=value):
                    self.assertFalse(serializer.is_valid())
                    self.assertIn(key, serializer.errors)

    def test_booleans_are_json_booleans_and_only_filesystem_fields_allow_null(self):
        for key in queue_snapshot():
            if key in ('fs_total_bytes', 'fs_used_bytes'):
                continue
            data = queue_snapshot()
            data[key] = None
            with self.subTest(field=key):
                self.assertFalse(QueueDiagnosticsSerializer(data=data).is_valid())
        for key in ('storage_full', 'storage_degraded'):
            for value in (0, 1, 'true', 'false', [], {}):
                data = queue_snapshot()
                data[key] = value
                with self.subTest(field=key, value=value):
                    self.assertFalse(QueueDiagnosticsSerializer(data=data).is_valid())

    def test_optional_queue_does_not_default_missing_fields_to_zero(self):
        serializer = FirmwareDiagnosticsSerializer(data=diagnostics())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertNotIn('queue', serializer.validated_data)
        for key in queue_snapshot():
            data = queue_snapshot()
            del data[key]
            serializer = QueueDiagnosticsSerializer(data=data)
            with self.subTest(field=key):
                self.assertFalse(serializer.is_valid())
                self.assertIn(key, serializer.errors)
        for value in (None, {}, [], 'unavailable'):
            serializer = FirmwareDiagnosticsSerializer(data={**diagnostics(), 'queue': value})
            with self.subTest(queue=value):
                self.assertFalse(serializer.is_valid())

    def test_queue_cannot_override_scope_or_claim_lifetime_history(self):
        for key, value in (('scope', 'LIFETIME'), ('boot_nonce', 'b' * 32), ('lifetime_loss', 0)):
            serializer = QueueDiagnosticsSerializer(data={**queue_snapshot(), key: value})
            with self.subTest(field=key):
                self.assertFalse(serializer.is_valid())
        for key, value in (('scope', 'LIFETIME'), ('boot_nonce', 'unknown')):
            serializer = FirmwareDiagnosticsSerializer(data={**diagnostics(queue_snapshot()), key: value})
            with self.subTest(field=key):
                self.assertFalse(serializer.is_valid())


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION, COMPALLETTE_ALLOW_LEGACY_EVENTS=False)
class QueuePersistenceTests(ReceiptFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.now = int(time.time() * 1000)
        # Explicit physical fixture registration, as required by C4 promotion.
        self.node.is_simulated = False
        self.node.save(update_fields=['is_simulated'])

    def heartbeat(self, data, seq, captured=None):
        body = {**self.body, 'type': 'HEARTBEAT', 'seq': seq,
                'captured_at_ms': self.now if captured is None else captured,
                'clock_quality': 'SIGNED_SYNC', 'capture_uptime_ms': 5000,
                'boot_nonce': data['boot_nonce'], 'payload': {'heap': 100000, 'diagnostics': data}}
        body.pop('anchor', None)
        return self.frame(body)

    def test_signed_heartbeat_persists_all_fields_and_api_preserves_null(self):
        queue = queue_snapshot()
        queue.update(fs_total_bytes=None, fs_used_bytes=None)
        frame = self.heartbeat(diagnostics(queue), 100)
        result = self.client.post('/api/v1/events', frame, format='json', **self.headers)
        self.assertEqual(result.status_code, 200, result.data)
        self.node.refresh_from_db()
        stored = NodeSerializer(self.node).data['diagnostics']
        self.assertEqual(stored['queue'], queue)
        self.assertEqual(stored['scope'], 'SINCE_BOOT')
        self.assertEqual(stored['boot_nonce'], 'a' * 32)
        self.assertGreater(stored['received_at_ms'], 0)
        self.assertEqual(IngestedEvent.objects.get().payload, frame)

    def test_fresh_boot_replaces_counters_and_delayed_old_boot_cannot_overwrite(self):
        old = queue_snapshot()
        ingest(self.gateway, self.heartbeat(diagnostics(old), 100))
        fresh = {key: 0 if type(value) is int else value for key, value in old.items()}
        fresh.update(priority_count=2, priority_bytes=4500, priority_capacity=120,
                     fs_total_bytes=917504, fs_used_bytes=16384)
        ingest(self.gateway, self.heartbeat(diagnostics(fresh, 'b' * 32), 101, self.now + 1))
        ingest(self.gateway, self.heartbeat(diagnostics(old), 102, self.now - 1_800_000))
        self.node.refresh_from_db()
        stored = NodeSerializer(self.node).data['diagnostics']
        self.assertEqual(stored['boot_nonce'], 'b' * 32)
        self.assertEqual(stored['queue'], fresh)
        self.assertEqual(IngestedEvent.objects.count(), 3)

    def test_new_boot_without_queue_does_not_inherit_previous_boot_loss_counters(self):
        ingest(self.gateway, self.heartbeat(diagnostics(queue_snapshot()), 100))
        ingest(self.gateway, self.heartbeat(diagnostics(boot='b' * 32), 101, self.now + 1))
        self.node.refresh_from_db()
        stored = NodeSerializer(self.node).data['diagnostics']
        self.assertEqual(stored['boot_nonce'], 'b' * 32)
        self.assertNotIn('queue', stored)

    def test_complete_compact_diagnostics_frame_fits_wire_limit_at_counter_maxima(self):
        queue = {key: UINT32_MAX if type(value) is int else value
                 for key, value in queue_snapshot().items()}
        data = diagnostics(queue)
        for key, value in list(data.items()):
            if type(value) is int and key not in ('reset_reason', 'watchdog_error'):
                data[key] = UINT32_MAX
        frame = self.heartbeat(data, 100)
        body = json.loads(frame['signed_body'])
        body.update(sender='W' * 32, hardware_id='H' * 32, zone='Z' * 64)
        frame = self.frame(body)
        frame['hardware_id'] = body['hardware_id']
        wire = json.dumps(frame, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        self.assertLessEqual(len(wire), 2048)
        serializer = FirmwareDiagnosticsSerializer(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)
