"""Exercise the real MQTT command with isolated transport/ORM boundaries."""
import io
import itertools
import os
import signal
import ssl
import tempfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.db import DatabaseError
from django.test import SimpleTestCase

from .management.commands import run_mqtt


class StopEvent:
    def __init__(self):
        self.stopped = False
        self.waits = []
        self.on_wait = None

    def set(self):
        self.stopped = True

    def is_set(self):
        return self.stopped

    def wait(self, timeout):
        self.waits.append(timeout)
        if len(self.waits) > 20:
            raise KeyboardInterrupt  # Bound a failed test without a real sleep.
        if self.on_wait:
            self.on_wait(timeout)
        return self.stopped


class MqttRecoveryTests(SimpleTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.password_file = Path(directory.name) / 'password'
        self.password_file.write_text('isolated-mocked-worker-password', encoding='utf-8')
        self.client = Mock()
        self.client.is_connected.return_value = True
        self.client.subscribe.return_value = (0, 1)
        self.client.publish.return_value = SimpleNamespace(rc=0)
        self.client.ack.return_value = 0
        self.client.loop.side_effect = KeyboardInterrupt
        self.event = StopEvent()
        self.progress = Mock()
        self.progress.report.return_value = True
        self.device_command = MagicMock()
        self.device_command.objects.filter.return_value.select_related.return_value.__getitem__.return_value = []
        self.db_connections = MagicMock()
        self.db_connections.__getitem__.return_value.settings_dict = {}
        self.persist = Mock(return_value=[])
        self.handlers = {}
        self.auto_suback = True
        self.grants = [SimpleNamespace(is_failure=False, value=1),
                       SimpleNamespace(is_failure=False, value=1)]

    def run_worker(self):
        command = run_mqtt.Command(stdout=io.StringIO(), stderr=io.StringIO())
        original_loop = self.client.loop
        original_connect, original_reconnect = self.client.connect, self.client.reconnect
        awaiting_connack = False

        def begin_connect(original, *args):
            nonlocal awaiting_connack
            result = original(*args)
            awaiting_connack = True
            return result

        def network_pass(timeout):
            nonlocal awaiting_connack
            result = original_loop(timeout=timeout)
            if awaiting_connack and self.client.is_connected():
                awaiting_connack = False
                self.client.on_connect(self.client, None, None,
                                       SimpleNamespace(is_failure=False, value=0), None)
                if self.auto_suback:
                    self.client.on_subscribe(self.client, None, self.client.subscribe.return_value[1], self.grants, None)
            return result

        self.client.connect = Mock(side_effect=lambda *args: begin_connect(original_connect, *args))
        self.client.reconnect = Mock(side_effect=lambda *args: begin_connect(original_reconnect, *args))
        self.client.loop = Mock(side_effect=network_pass)

        def install(signum, handler):
            previous = self.handlers.get(signum, signal.SIG_DFL)
            self.handlers[signum] = handler
            return previous

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {
                'MQTT_HOST': 'isolated.invalid', 'MQTT_CA_FILE': 'mock-ca',
                'MQTT_USERNAME': 'mock-worker', 'MQTT_PASSWORD_FILE': str(self.password_file),
            }))
            stack.enter_context(patch('paho.mqtt.client.Client', return_value=self.client))
            stack.enter_context(patch.object(run_mqtt, 'WorkerProgress', return_value=self.progress))
            stack.enter_context(patch.object(run_mqtt.threading, 'Event', return_value=self.event))
            stack.enter_context(patch.object(run_mqtt.signal, 'signal', side_effect=install))
            stack.enter_context(patch.object(run_mqtt, 'connections', self.db_connections))
            stack.enter_context(patch.object(run_mqtt, 'close_old_connections'))
            stack.enter_context(patch.object(run_mqtt, 'DeviceCommand', self.device_command))
            stack.enter_context(patch.object(run_mqtt, 'persist_deliveries', self.persist))
            stack.enter_context(patch.object(run_mqtt.time, 'monotonic', side_effect=itertools.count()))
            command.handle()
        self.assertEqual(self.handlers[signal.SIGINT], signal.SIG_DFL)
        self.assertEqual(self.handlers[signal.SIGTERM], signal.SIG_DFL)
        return command.stderr.getvalue()

    def reports(self, state=None):
        return [call.kwargs for call in self.progress.report.call_args_list
                if state is None or call.kwargs['state'] == state]

    def message(self, mid=1):
        return SimpleNamespace(mid=mid, qos=1, topic='compallette/v1/gateways/GW/events', payload=b'fixture')

    def test_initial_network_failure_reconnects_and_recovers(self):
        self.client.connect.side_effect = OSError('private-error-must-not-be-logged')
        self.client.loop.side_effect = [0, KeyboardInterrupt]
        errors = self.run_worker()
        self.assertEqual(self.event.waits, [1])
        self.client.reconnect.assert_called_once()
        self.assertTrue(self.reports('RUNNING')[0]['success'])
        self.assertIn('MQTT cycle deferred: NETWORK', errors)
        self.assertNotIn('private-error', errors)

    def test_retry_is_exponential_bounded_and_interruptible(self):
        self.client.connect.side_effect = OSError()
        self.client.reconnect.side_effect = OSError()
        self.event.on_wait = lambda _: self.event.set() if len(self.event.waits) == 8 else None
        self.run_worker()
        self.assertEqual(self.event.waits, [1, 2, 4, 8, 16, 30, 30, 30])
        self.assertFalse(self.reports('RUNNING'))
        self.assertFalse(any(report['success'] for report in self.reports()))

    def test_healthy_full_cycle_resets_backoff(self):
        self.client.connect.side_effect = OSError()
        self.client.loop.side_effect = [0, OSError(), KeyboardInterrupt]
        self.run_worker()
        self.assertEqual(self.event.waits, [1, 1])
        self.assertEqual(len(self.reports('RUNNING')), 1)

    def test_tls_failure_is_classified_without_exception_text(self):
        self.client.connect.side_effect = ssl.SSLError('secret-path')
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: TLS', errors)
        self.assertNotIn('secret-path', errors)
        self.assertTrue(any(report['error_code'] == 'TLS' for report in self.reports()))

    def test_broker_auth_rejection_has_no_success_and_retries(self):
        calls = 0

        def loop(timeout):
            nonlocal calls
            calls += 1
            if calls == 1:
                self.client.on_connect(self.client, None, None,
                                       SimpleNamespace(is_failure=True, value=135), None)
            raise KeyboardInterrupt

        self.client.loop.side_effect = loop
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: AUTH', errors)
        self.assertFalse(self.reports('RUNNING'))
        self.assertEqual(self.event.waits, [1])

    def test_subscription_failure_recovers(self):
        calls = 0
        self.client.subscribe.return_value = (4, 0)

        def loop(timeout):
            nonlocal calls
            calls += 1
            if calls == 1:
                self.client.on_connect(self.client, None, None,
                                       SimpleNamespace(is_failure=False, value=0), None)
            raise KeyboardInterrupt

        self.client.loop.side_effect = loop
        self.run_worker()
        self.assertEqual(self.event.waits, [1])
        self.assertFalse(self.reports('RUNNING'))

    def test_suback_denial_retries_auth_without_processing_or_healthy_progress(self):
        self.grants[1] = SimpleNamespace(is_failure=True, value=128)
        self.client.loop.side_effect = [0, KeyboardInterrupt]
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: AUTH', errors)
        self.assertEqual(self.event.waits, [1])
        self.assertFalse(self.reports('RUNNING'))
        self.device_command.objects.exclude.assert_not_called()
        self.persist.assert_not_called()

    def test_suback_qos_zero_downgrade_is_not_healthy(self):
        self.grants[0] = SimpleNamespace(is_failure=False, value=0)
        self.client.loop.side_effect = [0, KeyboardInterrupt]
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: NETWORK', errors)
        self.assertEqual(self.event.waits, [1])
        self.assertFalse(self.reports('RUNNING'))
        self.device_command.objects.exclude.assert_not_called()

    def test_missing_suback_times_out_and_retries_without_healthy_progress(self):
        self.auto_suback = False
        self.client.loop.side_effect = [0] * 12 + [KeyboardInterrupt]
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: NETWORK', errors)
        self.assertIn(1, self.event.waits)
        self.assertFalse(self.reports('RUNNING'))
        self.device_command.objects.exclude.assert_not_called()

    def test_suback_must_match_the_current_subscription_mid(self):
        self.auto_suback = False
        calls = 0

        def loop(timeout):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.client.on_subscribe(self.client, None, 99, self.grants, None)
            elif calls == 3:
                self.assertFalse(self.reports('RUNNING'))
                self.client.on_subscribe(self.client, None, 1, self.grants, None)
            elif calls > 3:
                raise KeyboardInterrupt
            return 0

        self.client.loop.side_effect = loop
        self.run_worker()
        self.assertEqual(len(self.reports('RUNNING')), 1)
        self.assertTrue(self.reports('RUNNING')[0]['success'])

    def test_suback_requires_exactly_two_qos_one_grants(self):
        self.grants = [SimpleNamespace(is_failure=False, value=1)]
        self.client.loop.side_effect = [0, KeyboardInterrupt]
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: NETWORK', errors)
        self.assertEqual(self.event.waits, [1])
        self.assertFalse(self.reports('RUNNING'))

    def test_reconnect_requires_a_new_suback_before_reporting_healthy(self):
        calls = 0

        def loop(timeout):
            nonlocal calls
            calls += 1
            if calls == 2:
                # Stop the first healthy connection, then withhold the new
                # subscription acknowledgement on its replacement connection.
                self.auto_suback = False
                self.client.subscribe.return_value = (0, 2)
                raise OSError()
            if calls == 4:
                self.assertEqual(len(self.reports('RUNNING')), 1)
                self.client.on_subscribe(self.client, None, 1, self.grants, None)
            elif calls == 5:
                self.assertEqual(len(self.reports('RUNNING')), 1)
                self.client.on_subscribe(self.client, None, 2, self.grants, None)
            elif calls > 5:
                raise KeyboardInterrupt
            return 0

        self.client.loop.side_effect = loop
        self.run_worker()
        self.assertEqual(len(self.reports('RUNNING')), 2)
        self.assertEqual(self.client.subscribe.call_count, 2)

    def test_outbox_database_error_retries_and_reports_only_recovered_cycle(self):
        self.device_command.objects.exclude.side_effect = [DatabaseError('private-db-context'), MagicMock()]
        self.client.loop.side_effect = [0, 0, KeyboardInterrupt]
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: DATABASE', errors)
        self.assertNotIn('private-db-context', errors)
        self.assertEqual(self.event.waits, [1])
        self.assertEqual(self.device_command.objects.exclude.call_count, 2)
        self.assertEqual(len(self.reports('RUNNING')), 1)
        self.db_connections.close_all.assert_called()

    def test_unexpected_loop_error_retries_without_claiming_success(self):
        self.client.loop.side_effect = [RuntimeError('payload-secret'), KeyboardInterrupt]
        errors = self.run_worker()
        self.assertIn('MQTT cycle deferred: UNEXPECTED', errors)
        self.assertNotIn('payload-secret', errors)
        self.assertFalse(self.reports('RUNNING'))

    def test_failed_command_publication_does_not_advance_command_state(self):
        command = SimpleNamespace(sent_at=None, pk='fixture-command', gateway=SimpleNamespace(node_id='GW'))
        self.device_command.objects.filter.return_value.select_related.return_value.__getitem__.return_value = [command]
        self.client.publish.return_value = SimpleNamespace(rc=4)
        self.client.loop.side_effect = [0, KeyboardInterrupt]
        with patch.object(run_mqtt, 'command_frame', return_value={'signed_body': 'exact-command', 'mac': 'fixture'}):
            self.run_worker()
        self.device_command.objects.filter.return_value.update.assert_not_called()
        self.assertEqual(self.event.waits, [1])
        self.assertFalse(self.reports('RUNNING'))

    def test_missing_connack_times_out_without_reporting_success(self):
        self.client.is_connected.return_value = False
        self.client.loop.side_effect = [0] * 11 + [KeyboardInterrupt]
        self.run_worker()
        self.assertFalse(self.reports('RUNNING'))
        self.assertIn(1, self.event.waits)
        self.device_command.objects.exclude.assert_not_called()

    def test_rollback_failure_never_publishes_or_acknowledges(self):
        message = self.message()
        self.persist.side_effect = DatabaseError('private-db-context')

        def loop(timeout):
            self.client.on_message(self.client, None, message)
            self.client.loop.side_effect = KeyboardInterrupt
            return 0

        self.client.loop.side_effect = loop
        errors = self.run_worker()
        self.assertIn('MQTT batch deferred: DatabaseError', errors)
        self.client.publish.assert_not_called()
        self.client.ack.assert_not_called()
        self.assertFalse(self.reports('RUNNING'))

    def test_failed_receipt_publication_replays_without_ack_and_preserves_body(self):
        message = self.message()
        receipt = {'status': 'ok', 'event_id': 7, 'persistence_receipt': {'signed_body': 'exact-proof', 'mac': 'fixture'}}
        self.persist.return_value = [(message, 'GW', receipt, None)]
        self.client.publish.side_effect = [SimpleNamespace(rc=4), SimpleNamespace(rc=0)]
        calls = 0

        def loop(timeout):
            nonlocal calls
            calls += 1
            if calls > 2:
                raise KeyboardInterrupt
            self.client.on_message(self.client, None, message)
            return 0

        self.client.loop.side_effect = loop
        self.run_worker()
        self.assertEqual(self.persist.call_count, 2)
        self.assertEqual(self.client.publish.call_count, 2)
        first, second = self.client.publish.call_args_list
        self.assertEqual(first, second)
        self.client.ack.assert_called_once_with(message.mid, message.qos)
        self.assertEqual(len(self.reports('RUNNING')), 1)

    def test_pending_callback_batch_is_bounded_and_not_acknowledged_on_overflow(self):
        def loop(timeout):
            self.client.loop.side_effect = KeyboardInterrupt
            for mid in range(33):
                self.client.on_message(self.client, None, self.message(mid))
            return 0

        self.client.loop.side_effect = loop
        self.run_worker()
        self.persist.assert_not_called()
        self.client.ack.assert_not_called()
        self.assertEqual(self.event.waits, [1])

    def test_shutdown_signals_interrupt_backoff_and_restore_handlers(self):
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=signum):
                self.event = StopEvent()
                self.client.connect.side_effect = OSError()
                self.event.on_wait = lambda _, signum=signum: self.handlers[signum](signum, None)
                self.run_worker()
                self.assertEqual(self.event.waits, [1])
                self.assertTrue(self.event.is_set())
        self.assertEqual(self.reports()[-1], {
            'connected': False, 'success': False, 'state': 'STOPPED', 'error_code': '',
        })

    def test_sigterm_during_network_pass_leaves_pending_message_unacknowledged(self):
        def loop(timeout):
            self.client.on_message(self.client, None, self.message())
            self.handlers[signal.SIGTERM](signal.SIGTERM, None)
            return 0

        self.client.loop.side_effect = loop
        self.run_worker()
        self.persist.assert_not_called()
        self.client.ack.assert_not_called()
        self.client.disconnect.assert_called_once()
        self.db_connections.close_all.assert_called_once()
