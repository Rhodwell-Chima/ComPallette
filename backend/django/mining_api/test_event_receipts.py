import copy
import hashlib
import io
import itertools
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.db import DatabaseError, connection, connections
from django.test import TestCase, TransactionTestCase, override_settings

from . import test_wire_v3 as wire_fixtures
from .device_trust import verify
from .ingestion import ingest
from .management.commands.run_mqtt import Command, persist_deliveries
from .models import GatewayRegistration, IngestedEvent, Node, SafetyAlert
from .operational_receipts import IdentityConflict


class ReceiptFixtures:
    # Reuse setup helpers without inheriting or rediscovering the C2 tests.
    setUp = wire_fixtures.SignedOperationalTests.setUp
    frame = wire_fixtures.SignedOperationalTests.frame

    def message(self, frame=None):
        return SimpleNamespace(topic='compallette/v1/gateways/GW/events',
                               payload=json.dumps(frame or self.frame()).encode('utf-8'),
                               retain=False, mid=1, qos=1)


@override_settings(COMPALLETTE_INSTALLATION_ID=wire_fixtures.INSTALLATION,
                   COMPALLETTE_ALLOW_LEGACY_EVENTS=False)
class EventReceiptTests(ReceiptFixtures, TestCase):
    def test_duplicate_has_original_identity_digest_and_identical_signed_receipt(self):
        frame = self.frame()
        first = ingest(self.gateway, frame)
        duplicate = ingest(self.gateway, frame)
        self.assertTrue(first['recorded'])
        self.assertTrue(duplicate['deduplicated'])
        self.assertFalse(duplicate['recorded'])
        for key in ('event_id', 'alert_id', 'body_digest', 'persistence_receipt'):
            self.assertEqual(first[key], duplicate[key])
        self.assertEqual(first['body_digest'], hashlib.sha256(frame['signed_body'].encode()).hexdigest())
        self.assertEqual(IngestedEvent.objects.count(), 1)
        self.assertEqual(SafetyAlert.objects.count(), 1)

    def test_signed_receipt_exact_contract_and_device_key(self):
        result = ingest(self.gateway, self.frame())
        signed = result['persistence_receipt']
        self.assertEqual(signed['hardware_id'], 'HW01')
        self.assertEqual(verify(signed, self.key), {
            'kind': 'PERSISTENCE_RECEIPT', 'status': 'PERSISTED',
            'installation_id': wire_fixtures.INSTALLATION, 'hardware_id': 'HW01',
            'sender': 'WEAR', 'event_type': 'ALERT', 'seq': self.body['seq'],
            'body_digest': result['body_digest'],
        })
        # Ordinary reboot is not part of receipt identity or validity.
        self.assertNotIn('boot_nonce', json.loads(signed['signed_body']))
        self.assertNotIn('expires_at', json.loads(signed['signed_body']))

    def test_changed_body_conflicts_without_touching_original(self):
        frame = self.frame()
        first = ingest(self.gateway, frame)
        before = list(IngestedEvent.objects.values())
        alert_before = list(SafetyAlert.objects.values())
        body = copy.deepcopy(self.body)
        body['payload']['details'] = 'A different signed event using the same identity'
        response = self.client.post('/api/v1/events', self.frame(body), format='json', **self.headers)
        self.assertEqual(response.status_code, 409, response.data)
        self.assertEqual(response.data['error_code'], 'IDENTITY_CONFLICT')
        self.assertNotIn('persistence_receipt', response.data)
        self.assertEqual(list(IngestedEvent.objects.values()), before)
        self.assertEqual(list(SafetyAlert.objects.values()), alert_before)
        self.assertEqual(ingest(self.gateway, frame)['event_id'], first['event_id'])

    def test_local_ack_receipt(self):
        body = {**self.body, 'type': 'LOCAL_ACK',
                'payload': {'cleared': 1, 'held_ms': 2000, 'cleared_event_sequences': [7]}}
        result = ingest(self.gateway, self.frame(body))
        decoded = verify(result['persistence_receipt'], self.key)
        self.assertEqual(decoded['event_type'], 'LOCAL_ACK')
        self.assertEqual(decoded['body_digest'], result['body_digest'])
        self.assertFalse(SafetyAlert.objects.exists())

    def test_heartbeat_has_digest_but_no_signed_priority_receipt(self):
        body = {**self.body, 'type': 'HEARTBEAT', 'payload': {'heap': 100000}}
        result = ingest(self.gateway, self.frame(body))
        self.assertEqual(result['body_digest'], IngestedEvent.objects.get().body_digest)
        self.assertNotIn('persistence_receipt', result)

    def test_c2_exact_stored_signed_body_can_gain_digest_on_replay(self):
        frame = self.frame()
        first = ingest(self.gateway, frame)
        IngestedEvent.objects.update(body_digest=None)
        result = ingest(self.gateway, frame)
        self.assertTrue(result['deduplicated'])
        self.assertEqual(result['event_id'], first['event_id'])
        self.assertEqual(result['persistence_receipt'], first['persistence_receipt'])
        self.assertEqual(IngestedEvent.objects.get().body_digest, first['body_digest'])

    def test_c2_null_digest_with_different_exact_bytes_conflicts(self):
        frame = self.frame()
        ingest(self.gateway, frame)
        IngestedEvent.objects.update(body_digest=None)
        # Semantically equal JSON with different signed bytes is a conflict.
        changed = self.frame(encoded=json.dumps(self.body, indent=1))
        with self.assertRaises(IdentityConflict):
            ingest(self.gateway, changed)
        event = IngestedEvent.objects.get()
        self.assertIsNone(event.body_digest)
        self.assertEqual(event.payload, frame)

    def test_null_digest_legacy_record_cannot_be_promoted_to_signed(self):
        frame = self.frame()
        ingest(self.gateway, frame)
        legacy = {**self.body, 'ver': 2}
        IngestedEvent.objects.update(body_digest=None, payload=legacy)
        with self.assertRaises(IdentityConflict):
            ingest(self.gateway, frame)
        self.assertIsNone(IngestedEvent.objects.get().body_digest)
        self.assertEqual(IngestedEvent.objects.get().payload, legacy)

    def test_legacy_fixtures_keep_unsigned_duplicate_path(self):
        legacy = {**self.body, 'ver': 2}
        with override_settings(COMPALLETTE_ALLOW_LEGACY_EVENTS=True):
            first = ingest(self.gateway, legacy)
            duplicate = ingest(self.gateway, legacy)
        self.assertTrue(duplicate['deduplicated'])
        self.assertEqual(first['event_id'], duplicate['event_id'])
        self.assertIsNone(IngestedEvent.objects.get().body_digest)
        for result in (first, duplicate):
            self.assertNotIn('body_digest', result)
            self.assertNotIn('persistence_receipt', result)

    def test_mqtt_conflict_is_rejection_and_original_replay_still_succeeds(self):
        import hashlib
        first = persist_deliveries([self.message()])[0][2]
        body = copy.deepcopy(self.body)
        body['payload']['details'] = 'Changed'
        conflict_msg = self.message(self.frame(body))
        conflict, replay = persist_deliveries([conflict_msg, self.message()])
        self.assertIsNone(conflict[2])
        self.assertEqual(conflict[3], 'IdentityConflict')
        self.assertEqual(conflict[4], {
            'status': 'rejected',
            'installation_id': wire_fixtures.INSTALLATION,
            'frame_digest': hashlib.sha256(conflict_msg.payload).hexdigest(),
            'reason': 'IDENTITY_CONFLICT',
            'retryable': False,
        })
        self.assertEqual(replay[2]['persistence_receipt'], first['persistence_receipt'])
        self.assertEqual(IngestedEvent.objects.count(), 1)


@override_settings(COMPALLETTE_INSTALLATION_ID=wire_fixtures.INSTALLATION,
                   COMPALLETTE_ALLOW_LEGACY_EVENTS=False)
class EventReceiptTransactionTests(ReceiptFixtures, TransactionTestCase):
    def test_concurrent_identical_deliveries_via_two_gateways(self):
        self.assertEqual(connection.vendor, 'postgresql', 'Concurrency evidence requires PostgreSQL.')
        gw_node = Node.objects.create(node_id='GW2', hardware_id='GW02', role='GATEWAY',
                                      site=self.site, organisation=self.site.organisation, commissioned=True)
        second_gateway = GatewayRegistration.objects.create(node=gw_node, site=self.site,
                                                            credentials_installed=True, credential_hash='fixture-only')
        barrier = Barrier(2)
        frame = self.frame()

        def deliver(gateway_pk):
            try:
                gateway = GatewayRegistration.objects.select_related('site__organisation').get(pk=gateway_pk)
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                barrier.wait(timeout=10)
                return ingest(gateway, frame)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(deliver, gateway.pk) for gateway in (self.gateway, second_gateway)]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(sum(result['recorded'] for result in results), 1)
        self.assertEqual(sum(result['deduplicated'] for result in results), 1)
        self.assertEqual(results[0]['event_id'], results[1]['event_id'])
        self.assertEqual(results[0]['alert_id'], results[1]['alert_id'])
        self.assertEqual(results[0]['persistence_receipt'], results[1]['persistence_receipt'])
        self.assertEqual(IngestedEvent.objects.count(), 1)
        self.assertEqual(SafetyAlert.objects.count(), 1)

    def run_mock_transport_worker(self, fail_commit=False):
        """Exercise real worker commit/publication ordering without network access."""
        client = Mock()
        client.subscribe.return_value = (0, 71)
        client.is_connected.return_value = True
        message = self.message()
        calls = 0

        def loop(timeout):
            nonlocal calls
            calls += 1
            if calls == 1:
                client.on_connect(client, None, None, SimpleNamespace(is_failure=False, value=0), None)
                client.on_subscribe(client, None, 71, [
                    SimpleNamespace(is_failure=False, value=1),
                    SimpleNamespace(is_failure=False, value=1),
                ], None)
                client.on_message(client, None, message)
                return 0
            raise KeyboardInterrupt

        def published(topic, encoded, **kwargs):
            self.assertFalse(connection.in_atomic_block)
            self.assertTrue(IngestedEvent.objects.exists())
            result = json.loads(encoded)
            self.assertEqual(verify(result['persistence_receipt'], self.key)['status'], 'PERSISTED')
            return SimpleNamespace(rc=0)

        client.loop.side_effect = loop
        client.publish.side_effect = published
        password_file = Path(self.directory.name) / 'mock-mqtt-password'
        password_file.write_text('isolated-mocked-transport-password')
        command = Command(stdout=io.StringIO(), stderr=io.StringIO())
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {
                'MQTT_HOST': 'no-network.invalid', 'MQTT_CA_FILE': 'mock-ca',
                'MQTT_USERNAME': 'mock-worker', 'MQTT_PASSWORD_FILE': str(password_file),
            }))
            stack.enter_context(patch('paho.mqtt.client.Client', return_value=client))
            stack.enter_context(patch('mining_api.management.commands.run_mqtt.close_old_connections'))
            stack.enter_context(patch('mining_api.management.commands.run_mqtt.time.monotonic',
                                      side_effect=itertools.count()))
            if fail_commit:
                stack.enter_context(patch.object(connection, 'commit', side_effect=DatabaseError('isolated commit failure')))
            command.handle()
        return client, command.stderr.getvalue()

    def test_worker_publishes_only_after_outer_commit(self):
        client, errors = self.run_mock_transport_worker()
        self.assertEqual(errors, '')
        client.publish.assert_called_once()
        client.ack.assert_called_once_with(1, 1)
        self.assertEqual(IngestedEvent.objects.count(), 1)

    def test_failed_outer_commit_rolls_back_and_publishes_no_success(self):
        client, errors = self.run_mock_transport_worker(fail_commit=True)
        client.publish.assert_not_called()
        client.ack.assert_not_called()
        self.assertIn('MQTT batch deferred: DatabaseError', errors)
        self.assertFalse(IngestedEvent.objects.exists())
        self.assertFalse(SafetyAlert.objects.exists())
