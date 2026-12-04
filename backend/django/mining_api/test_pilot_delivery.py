"""Database-free safety and protocol checks for the isolated D5 host simulator."""
import copy
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import PermissionDenied

from .device_trust import sign, verify
from .management.commands import verify_pilot_delivery as delivery
from .operational_wire import decode_frame_bytes
from .wire_validation import AlertPayloadSerializer, LocalAckPayloadSerializer, validate_envelope, validate_payload


INSTALLATION = '22222222-2222-4222-8222-222222222222'
KEY = b'isolated-d5-unit-fixture-key-only!'
ENV = {'MQTT_HOST': 'localhost', 'MQTT_PORT': '8883', 'MQTT_USERNAME': 'compallette-ingestion',
       'MQTT_CA_FILE': '/verification/server.crt', 'MQTT_PASSWORD_FILE': '/verification/worker-password'}


def receipt(event, duplicate=False):
    node, kind, seq = event['identity']
    data = {'status': 'ok', 'node_id': node, 'event_type': kind, 'seq': seq,
            'installation_id': INSTALLATION, 'body_digest': event['digest'],
            'recorded': not duplicate, 'deduplicated': duplicate, 'event_id': seq}
    if kind == 'ALERT':
        data['alert_id'] = seq
    if kind in ('ALERT', 'LOCAL_ACK'):
        body = {'kind': 'PERSISTENCE_RECEIPT', 'status': 'PERSISTED', 'installation_id': INSTALLATION,
                'hardware_id': event['hardware'], 'sender': node, 'event_type': kind,
                'seq': seq, 'body_digest': event['digest']}
        data['persistence_receipt'] = {'hardware_id': event['hardware'], **sign(body, event['key'])}
    return data


class Transport:
    """Deterministic application acknowledgements, with no socket or worker process."""
    def __init__(self):
        self.now, self.probe = 0, None
        self.sent, self.pending = [], []
        self.acknowledge = True

    def publish(self, topic, raw, **kwargs):
        self.sent.append(raw)
        self.pending.append(self.probe.active)
        return NS(rc=0)

    def loop(self, timeout):
        self.now += .05
        if self.acknowledge and self.pending:
            event = self.pending.pop(0)
            data = receipt(event, duplicate=len(self.probe.attempts[event['identity']]) > 1)
            self.probe.received(self, None, NS(retain=False, payload=json.dumps(data).encode()))
        return 0


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION, COMPALLETTE_ALLOW_LEGACY_EVENTS=False,
                   COMPALLETTE_DEVICE_KEY_DIR='/tmp/d5-keys')
class PilotDeliveryTests(SimpleTestCase):
    def setUp(self):
        self.node = NS(pk='D5WEAR', hardware_id='D5HW', role='WEARABLE')
        self.config = {'guards': {'installation_id': INSTALLATION}, 'run_id': 'unit-fixture',
                       'broker': {'gateway_username': 'GW-VERIFY'}}

    def test_guard_rejects_wrong_database_context_before_connecting(self):
        variants = [('vendor', 'sqlite'), ('NAME', 'operational'), ('HOST', 'db'),
                    ('USER', 'operational'), ('PORT', '5433')]
        for field, value in variants:
            with self.subTest(field=field):
                database = Mock(vendor='postgresql', settings_dict=delivery.DATABASE.copy())
                if field == 'vendor':
                    database.vendor = value
                else:
                    database.settings_dict[field] = value
                with patch.dict(delivery.os.environ, ENV), self.assertRaises(CommandError):
                    delivery.guard(self.config, INSTALLATION, database)
                database.ensure_connection.assert_not_called()

    def test_guard_rejects_installation_and_transport_mismatch_before_connecting(self):
        for config, environment in [(dict(self.config, guards={'installation_id': 'other'}), ENV),
                                    (self.config, dict(ENV, MQTT_HOST='mqtt'))]:
            database = Mock(vendor='postgresql', settings_dict=delivery.DATABASE.copy())
            with patch.dict(delivery.os.environ, environment), self.assertRaises(CommandError):
                delivery.guard(config, INSTALLATION, database)
            database.ensure_connection.assert_not_called()

    def test_missing_migrations_fail_without_applying_them(self):
        database = Mock(vendor='postgresql', settings_dict=delivery.DATABASE.copy())
        database.cursor.return_value.__enter__ = Mock(return_value=Mock(
            fetchone=Mock(return_value=(delivery.DATABASE['NAME'], delivery.DATABASE['USER']))))
        database.cursor.return_value.__exit__ = Mock(return_value=False)
        with patch.dict(delivery.os.environ, ENV), patch.object(delivery, 'MigrationExecutor') as executor:
            executor.return_value.migration_plan.return_value = ['pending']
            with self.assertRaises(CommandError):
                delivery.guard(self.config, INSTALLATION, database)
            executor.return_value.migrate.assert_not_called()

    def test_exact_2048_byte_frames_keep_authenticated_body_and_capture_time(self):
        with patch.object(delivery.time, 'time', return_value=2000000000):
            for kind, validator in [('ALERT', AlertPayloadSerializer), ('LOCAL_ACK', LocalAckPayloadSerializer)]:
                event = delivery.frame(self.node, KEY, kind, 42, INSTALLATION,
                                       historical=True, cleared_sequence=41)
                self.assertEqual(len(event['raw']), 2048)
                self.assertTrue(event['raw'].endswith(b' '))
                decoded = decode_frame_bytes(event['raw'])
                body = verify(decoded, KEY)
                self.assertEqual(body['clock_quality'], 'SIGNED_SYNC')
                self.assertEqual(body['captured_at_ms'], 2000000000000 - 1800000)
                self.assertIsNone(validate_envelope(body, kind)[1])
                self.assertIsNone(validate_payload(validator, body['payload'])[1])
                if kind == 'LOCAL_ACK':
                    self.assertEqual(body['payload']['cleared_event_sequences'], [41])
            connected = delivery.frame(self.node, KEY, 'TELEMETRY', 43, INSTALLATION)
            self.assertEqual(verify(json.loads(connected['raw']), KEY)['captured_at_ms'], 2000000000000)

    def test_receipt_requires_matching_mac_identity_digest_and_original_incident(self):
        event = delivery.frame(self.node, KEY, 'ALERT', 7, INSTALLATION)
        first = receipt(event)
        self.assertEqual(delivery.validate_receipt(event, first),
                         delivery.validate_receipt(event, receipt(event, duplicate=True)))
        for field, value in [('node_id', 'OTHER'), ('seq', 8), ('body_digest', '0' * 64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                delivery.validate_receipt(event, {**first, field: value})
        forged = copy.deepcopy(first)
        forged['persistence_receipt']['mac'] = '0' * 64
        with self.assertRaises(PermissionDenied):
            delivery.validate_receipt(event, forged)
        wrong = copy.deepcopy(first)
        body = verify(wrong['persistence_receipt'], KEY)
        wrong['persistence_receipt'].update(sign({**body, 'sender': 'OTHER'}, KEY))
        with self.assertRaises(ValueError):
            delivery.validate_receipt(event, wrong)

    def probe(self, transport, devices=None):
        probe = delivery.Probe(transport, Mock(poll=Mock(return_value=None)),
                               devices or [(self.node, KEY)], INSTALLATION)
        transport.probe = probe
        return probe

    def test_priority_waits_for_existing_routine_and_keeps_shared_slot(self):
        transport = Transport()
        with patch.object(delivery.time, 'monotonic', side_effect=lambda: transport.now):
            probe = self.probe(transport)
            probe.start(probe.make((self.node, KEY), 'HEARTBEAT'))
            pending = probe.make((self.node, KEY), 'TELEMETRY')
            probe.pending[pending['identity'][:2]] = pending
            priority = probe.make((self.node, KEY), 'ALERT')
            probe.deliver(priority, 10)
            kinds = [json.loads(json.loads(raw)['signed_body'])['type'] for raw in transport.sent]
            self.assertEqual(kinds, ['HEARTBEAT', 'ALERT'])
            self.assertEqual(len(probe.pending), 1)
            self.assertEqual(probe.metrics['max_application_inflight'], 1)

    def test_routine_is_bounded_coalesced_and_reconciles_only_published_distinct(self):
        transport = Transport()
        devices = [(NS(pk=f'D5N{i}', hardware_id=f'D5H{i}', role='WEARABLE'), KEY) for i in range(11)]
        with patch.object(delivery.time, 'monotonic', side_effect=lambda: transport.now):
            probe = self.probe(transport, devices)
            priority = probe.make(devices[0], 'ALERT')
            probe.start(priority)
            probe.routine_enabled = True
            probe.priority_waiting = True
            transport.acknowledge = False
            probe.pump()
            transport.now = 4
            probe.pump()  # No retry yet and no routine publication beside the priority event.
            self.assertEqual(len(transport.sent), 1)
            transport.now = 31
            probe.pump()
            self.assertEqual(len(probe.pending), 22)
            self.assertEqual(probe.metrics['coalesced'], 22)
            probe.routine_enabled = probe.priority_waiting = False
            transport.acknowledge = True
            probe.wait(lambda: not probe.pending and probe.active is None, 40)
            self.assertEqual(probe.events.keys(), probe.receipts.keys())
            self.assertEqual(probe.metrics['generated'], len(probe.events) + probe.metrics['coalesced'])
            self.assertEqual(probe.metrics['max_application_inflight'], 1)

    def test_lost_receipt_and_forwarded_proof_replay_same_exact_bytes(self):
        transport = Transport()
        with patch.object(delivery.time, 'monotonic', side_effect=lambda: transport.now):
            probe = self.probe(transport)
            alert = probe.make((self.node, KEY), 'ALERT', historical=True)
            probe.drop_backend = alert['identity']
            probe.deliver(alert, 10)
            self.assertEqual(transport.sent[0], transport.sent[1])
            self.assertGreaterEqual(probe.attempts[alert['identity']][1] - probe.attempts[alert['identity']][0], 5)
            ack = probe.make((self.node, KEY), 'LOCAL_ACK', historical=True)
            self.assertEqual(verify(json.loads(ack['raw']), KEY)['payload']['cleared_event_sequences'],
                             [ack['identity'][2] - 1])
            probe.withhold_forward = ack['identity']
            probe.deliver(ack, 20)
            self.assertIn(ack['identity'], probe.wearable_retained)
            transport.now += 5
            probe.deliver(ack, 20)
            self.assertEqual(transport.sent[-2], transport.sent[-1])
            self.assertFalse(probe.wearable_retained)
            self.assertEqual(probe.duplicate_receipts, {alert['identity'], ack['identity']})

    def test_nearest_rank_p95(self):
        self.assertEqual(delivery.percentile95(list(range(1, 11))), 10)
        self.assertEqual(delivery.percentile95(list(range(1, 21))), 19)
