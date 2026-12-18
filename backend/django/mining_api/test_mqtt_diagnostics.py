"""MQTT diagnostic orchestration; existing PostgreSQL tests prove commit order."""
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.db import DatabaseError
from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import test_worker_recovery as recovery
from .management.commands import run_mqtt
from .management.commands.verify_pilot_delivery import classify_worker_output


class MqttBatchDiagnosticsTests(SimpleTestCase):
    def setUp(self):
        self.gateway = SimpleNamespace(pk=7)
        self.lookup = Mock()
        self.lookup.get.return_value = self.gateway
        self.patches = [
            patch.object(run_mqtt.GatewayRegistration.objects, 'select_related', return_value=self.lookup),
            patch.object(run_mqtt, 'ingest'),
            patch.object(run_mqtt, 'accept_result'),
            patch.object(run_mqtt, 'note_rejection'),
            patch.object(run_mqtt, 'store_rejections'),
        ]
        _, self.ingest, self.accept_result, self.note, self.store = [item.start() for item in self.patches]
        for item in self.patches:
            self.addCleanup(item.stop)

    def message(self, *, payload=b'{}', retain=False, kind='events'):
        return SimpleNamespace(topic=f'compallette/v1/gateways/GW/{kind}',
                               payload=payload, retain=retain)

    def batch(self, messages):
        # Execute the production body without entering a database transaction.
        # No database/commit evidence is claimed by these orchestration tests.
        return run_mqtt.persist_deliveries.__wrapped__(messages)

    def test_rejections_store_only_after_all_gateway_and_ingestion_work(self):
        order, buffers = [], []

        def ingest(gateway, data, *, transport, rejection_buffer):
            self.assertEqual(transport, 'MQTT')
            buffers.append(rejection_buffer)
            order.append('ingest')
            if len(buffers) == 1:
                rejection_buffer.append({'digest': 'authenticated-fixture-digest'})
                raise ValidationError('invalid authenticated fixture')
            return {'status': 'ok'}

        self.ingest.side_effect = ingest
        self.store.side_effect = lambda items, **kwargs: order.append('store')
        outcomes = self.batch([self.message(), self.message()])
        self.assertEqual(order, ['ingest', 'ingest', 'store'])
        self.assertIs(buffers[0], buffers[1])
        self.store.assert_called_once_with(buffers[0], using='default')
        self.assertEqual(len(buffers[0]), 1)
        self.assertEqual(outcomes[0][3], 'ValidationError')
        self.assertEqual(outcomes[1][2], {'status': 'ok'})
        self.assertIsNone(outcomes[1][4])
        self.note.assert_not_called()  # The ingestion wrapper owns its counter.

    def test_32_rejections_are_collected_before_one_storage_call(self):
        def ingest(gateway, data, *, transport, rejection_buffer):
            rejection_buffer.append({'digest': f'fixture-{len(rejection_buffer)}'})
            raise ValidationError('fixture rejection')

        self.ingest.side_effect = ingest
        self.batch([self.message() for _ in range(32)])
        self.assertEqual(self.ingest.call_count, 32)
        self.store.assert_called_once()
        self.assertEqual(len(self.store.call_args.args[0]), 32)
        self.note.assert_not_called()

    def test_decode_rejection_counts_once_without_storing_payload(self):
        message = self.message(payload=b'not-json-secret-fixture')
        outcome = self.batch([message])[0]
        self.assertEqual(outcome[3], 'ValidationError')
        self.note.assert_called_once_with('MQTT', reason='DECODE')
        self.store.assert_called_once_with([], using='default')
        self.ingest.assert_not_called()

    def test_unknown_gateway_counts_auth_without_storing_raw_event(self):
        self.lookup.get.side_effect = run_mqtt.GatewayRegistration.DoesNotExist
        self.batch([self.message()])
        self.note.assert_called_once_with('MQTT', reason='AUTH')
        self.store.assert_called_once_with([], using='default')
        self.ingest.assert_not_called()

    def test_retained_event_counts_envelope_rejection(self):
        self.batch([self.message(retain=True)])
        self.note.assert_called_once_with('MQTT', reason='ENVELOPE')
        self.store.assert_called_once_with([], using='default')
        self.ingest.assert_not_called()

    def test_result_authentication_failure_counts_once_without_ingestion(self):
        self.accept_result.side_effect = PermissionDenied('fixture-authentication-failure')
        self.batch([self.message(kind='results')])
        self.note.assert_called_once_with('MQTT', reason='AUTH')
        self.ingest.assert_not_called()
        self.store.assert_called_once_with([], using='default')

    @override_settings(COMPALLETTE_INSTALLATION_ID='11111111-1111-1111-1111-111111111111')
    def test_rejection_feedback_classifies_retryable_vs_permanent_and_suppresses_revoked(self):
        payload = b'{"ver":3,"secret":"never-echoed"}'
        expected_digest = hashlib.sha256(payload).hexdigest()

        for code in ('SENDER_NOT_BOUND', 'ENROLLMENT_KEY_UNAVAILABLE', 'ENROLLMENT_MAINTENANCE', 'ENROLLMENT_CONFIGURATION'):
            self.ingest.side_effect = PermissionDenied({'error_code': code, 'error': 'retryable'})
            outcome = self.batch([self.message(payload=payload)])[0]
            self.assertEqual(outcome[1], 'GW')
            self.assertIsNone(outcome[2])
            self.assertEqual(outcome[4], {
                'status': 'rejected',
                'installation_id': '11111111-1111-1111-1111-111111111111',
                'frame_digest': expected_digest,
                'reason': 'IDENTITY_BINDING',
                'retryable': True,
            })

        permanent_cases = [
            ('events', PermissionDenied({'error_code': 'INVALID_EVENT_MAC', 'error': 'bad mac'}), 'AUTH'),
            ('events', PermissionDenied({'error_code': 'SIGNED_FRAME_REQUIRED', 'error': 'v3 required'}), 'AUTH'),
            ('events', PermissionDenied({'error_code': 'INSTALLATION_MISMATCH', 'error': 'wrong site'}), 'INSTALLATION'),
            ('events', PermissionDenied({'error_code': 'HARDWARE_MISMATCH', 'error': 'hw mismatch'}), 'IDENTITY_BINDING'),
            ('results', PermissionDenied({'error_code': 'INVALID_CONTROL_MAC', 'error': 'bad ctrl mac'}), 'AUTH'),
            ('results', PermissionDenied({'error_code': 'TARGET_MISMATCH', 'error': 'wrong node'}), 'AUTH'),
            ('results', PermissionDenied({'error_code': 'INSTALLATION_MISMATCH', 'error': 'wrong install'}), 'INSTALLATION'),
            ('results', ValidationError('invalid state'), 'VALIDATION'),
        ]
        for kind, exc, expected_reason in permanent_cases:
            if kind == 'events':
                self.ingest.side_effect = exc
            else:
                self.accept_result.side_effect = exc
            outcome = self.batch([self.message(payload=payload, kind=kind)])[0]
            self.assertIsNone(outcome[2])
            self.assertEqual(outcome[4], {
                'status': 'rejected',
                'installation_id': '11111111-1111-1111-1111-111111111111',
                'frame_digest': expected_digest,
                'reason': expected_reason,
                'retryable': False,
            })

        # Revoked gateways, retained frames, unknown gateways, and unconfigured installation stay silent.
        self.accept_result.side_effect = PermissionDenied({'error_code': 'GATEWAY_REVOKED', 'error': 'revoked'})
        revoked = self.batch([self.message(payload=payload, kind='results')])[0]
        self.assertIsNone(revoked[1])
        self.assertIsNone(revoked[4])

        retained = self.batch([self.message(payload=payload, retain=True)])[0]
        self.assertIsNone(retained[4])

        with override_settings(COMPALLETTE_INSTALLATION_ID=''):
            self.ingest.side_effect = PermissionDenied({'error_code': 'SENDER_NOT_BOUND', 'error': 'unbound'})
            unconfigured = self.batch([self.message(payload=payload)])[0]
            self.assertIsNone(unconfigured[4])

        self.lookup.get.side_effect = run_mqtt.GatewayRegistration.DoesNotExist
        unknown_gw = self.batch([self.message(payload=payload)])[0]
        self.assertIsNone(unknown_gw[1])
        self.assertIsNone(unknown_gw[4])

    def test_results_outcome_returns_status_ok_for_command_receipts(self):
        expected = {'status': 'ok', 'command_id': 'cmd-1', 'state': 'DEVICE_CONFIRMED', 'received_state': 'DEVICE_CONFIRMED'}
        self.accept_result.return_value = expected
        outcome = self.batch([self.message(kind='results')])[0]
        self.assertEqual(outcome[1], 'GW')
        self.assertEqual(outcome[2], expected)
        self.assertIsNone(outcome[3])
        self.assertIsNone(outcome[4])

    def test_database_failure_propagates_for_retry_instead_of_rejection(self):
        self.ingest.side_effect = DatabaseError('fixture database unavailable')
        with self.assertRaises(DatabaseError):
            self.batch([self.message()])
        self.note.assert_not_called()
        self.store.assert_not_called()

    def test_rejection_storage_failure_propagates_after_event_processing(self):
        self.store.side_effect = DatabaseError('fixture log storage unavailable')
        self.ingest.return_value = {'status': 'ok'}
        with self.assertRaises(DatabaseError):
            self.batch([self.message(), self.message()])
        self.assertEqual(self.ingest.call_count, 2)
        self.note.assert_not_called()


class MqttReceiptDiagnosticsTests(SimpleTestCase):
    # Reuse the network-free worker harness without rediscovering its test class.
    setUp = recovery.MqttRecoveryTests.setUp
    run_worker = recovery.MqttRecoveryTests.run_worker
    reports = recovery.MqttRecoveryTests.reports
    message = recovery.MqttRecoveryTests.message

    def queue_messages(self, messages):
        def loop(timeout):
            for message in messages:
                self.client.on_message(self.client, None, message)
            self.client.loop.side_effect = KeyboardInterrupt
            return 0

        self.client.loop.side_effect = loop

    def test_latency_is_noted_after_successful_postcommit_enqueue_before_ack(self):
        message, order = self.message(), []
        result = {'status': 'ok', 'event_type': 'ALERT', 'persistence_receipt': {'signed_body': 'unchanged'}}
        self.persist.side_effect = lambda messages: order.append('persist-returned') or [(message, 'GW', result, None)]
        self.client.publish.side_effect = lambda *args, **kwargs: order.append('enqueue') or SimpleNamespace(rc=0)
        self.client.ack.side_effect = lambda *args: order.append('ack') or 0
        self.queue_messages([message])
        with patch.object(run_mqtt, 'note_receipt', side_effect=lambda *args, **kwargs: order.append('latency')) as note:
            self.run_worker()
        self.assertEqual(order, ['persist-returned', 'enqueue', 'latency', 'ack'])
        note.assert_called_once()
        self.assertEqual(note.call_args.args[0], 'MQTT')
        self.assertGreaterEqual(note.call_args.args[1], 0)
        self.assertEqual(note.call_args.kwargs, {'kind': 'ALERT'})

    def test_failed_publication_does_not_report_latency_or_ack(self):
        message = self.message()
        self.persist.return_value = [(message, 'GW', {'status': 'ok'}, None)]
        self.client.publish.return_value = SimpleNamespace(rc=4)
        self.queue_messages([message])
        with patch.object(run_mqtt, 'note_receipt') as note:
            self.run_worker()
        note.assert_not_called()
        self.client.ack.assert_not_called()

    def test_database_rollback_does_not_report_latency_or_ack(self):
        self.persist.side_effect = DatabaseError('fixture rollback')
        self.queue_messages([self.message()])
        with patch.object(run_mqtt, 'note_receipt') as note:
            self.run_worker()
        note.assert_not_called()
        self.client.publish.assert_not_called()
        self.client.ack.assert_not_called()

    def test_permanent_rejection_has_no_receipt_latency(self):
        message = self.message()
        self.persist.return_value = [(message, None, None, 'ValidationError')]
        self.queue_messages([message])
        with patch.object(run_mqtt, 'note_receipt') as note:
            self.run_worker()
        note.assert_not_called()
        self.client.publish.assert_not_called()
        self.client.ack.assert_called_once_with(message.mid, message.qos)

    def test_each_receipt_uses_batch_oldest_callback_age_and_exact_body(self):
        messages = [self.message(1), self.message(2)]
        results = [{'status': 'ok', 'event_type': 'ALERT'}, {'status': 'ok', 'event_type': 'LOCAL_ACK'}]
        self.persist.return_value = [(message, 'GW', result, None) for message, result in zip(messages, results)]
        self.queue_messages(messages)
        with patch.object(run_mqtt, 'note_receipt') as note:
            self.run_worker()
        self.assertEqual(note.call_count, 2)
        first, second = note.call_args_list
        self.assertGreater(second.args[1], first.args[1])
        self.assertEqual([first.kwargs['kind'], second.kwargs['kind']], ['ALERT', 'LOCAL_ACK'])
        self.assertEqual([json.loads(call.args[1]) for call in self.client.publish.call_args_list], results)
        self.assertEqual(self.client.ack.call_count, 2)

    def test_command_result_receipt_logs_command_result_kind(self):
        message = self.message()
        result = {'status': 'ok', 'command_id': 'cmd-1', 'state': 'GATEWAY_RECEIVED', 'received_state': 'GATEWAY_RECEIVED'}
        self.persist.return_value = [(message, 'GW', result, None, None)]
        self.queue_messages([message])
        with patch.object(run_mqtt, 'note_receipt') as note:
            self.run_worker()
        note.assert_called_once()
        self.assertEqual(note.call_args.kwargs, {'kind': 'COMMAND_RESULT'})
        self.client.publish.assert_called_once_with(
            'compallette/v1/gateways/GW/receipts', json.dumps(result), qos=1, retain=False)

    def test_rejection_feedback_publishes_post_commit_without_receipt_metric_or_log_drift(self):
        message, order = self.message(), []
        message.payload = b'{"raw":"secret"}'
        feedback = {'status': 'rejected', 'installation_id': 'inst-1',
                    'frame_digest': 'a' * 64, 'reason': 'IDENTITY_BINDING', 'retryable': True}
        self.persist.side_effect = lambda msgs: order.append('persist') or [(message, 'GW', None, 'PermissionDenied', feedback)]
        self.client.publish.side_effect = lambda *args, **kwargs: order.append('publish') or SimpleNamespace(rc=0)
        self.client.ack.side_effect = lambda *args: order.append('ack') or 0
        self.queue_messages([message])
        with patch.object(run_mqtt, 'note_receipt') as note:
            stderr = self.run_worker()
        self.assertEqual(order, ['persist', 'publish', 'ack'])
        note.assert_not_called()
        self.client.publish.assert_called_once_with(
            'compallette/v1/gateways/GW/receipts',
            json.dumps(feedback, separators=(',', ':')), qos=1, retain=False)
        self.assertNotIn('secret', self.client.publish.call_args.args[1])
        classified = classify_worker_output(stderr.splitlines())
        self.assertEqual(classified['Rejected MQTT packet'], 1)
        self.assertEqual(classified['unexpected_output_lines'], 0)

    def test_failed_rejection_publish_raises_network_before_ack(self):
        message = self.message()
        feedback = {'status': 'rejected', 'installation_id': 'inst-1',
                    'frame_digest': 'b' * 64, 'reason': 'VALIDATION', 'retryable': False}
        self.persist.return_value = [(message, 'GW', None, 'ValidationError', feedback)]
        self.client.publish.return_value = SimpleNamespace(rc=4)
        self.queue_messages([message])
        with patch.object(run_mqtt, 'note_receipt') as note:
            self.run_worker()
        note.assert_not_called()
        self.client.ack.assert_not_called()
