import copy
import hashlib
import hmac
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.test import TestCase, override_settings
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIClient

from .ingestion import ingest
from .management.commands.run_mqtt import persist_deliveries
from .models import GatewayRegistration, IngestedEvent, Node, Organisation, SafetyAlert, Site
from .operational_wire import normalize_operational


INSTALLATION = '22222222-2222-4222-8222-222222222222'


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION, COMPALLETTE_ALLOW_LEGACY_EVENTS=False)
class SignedOperationalTests(TestCase):
    def setUp(self):
        self.fixture = json.loads((Path(settings.BASE_DIR).parents[1] / 'tests/fixtures/operational-v3.json').read_text(encoding='utf-8'))
        self.key = bytes.fromhex(self.fixture['fixture_only_key'])
        self.body = json.loads(self.fixture['signed_body'])
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        config = override_settings(COMPALLETTE_DEVICE_KEY_DIR=self.directory.name)
        config.enable()
        self.addCleanup(config.disable)
        org = Organisation.objects.create(name='Wire v3', slug='wire-v3')
        self.site = Site.objects.create(organisation=org, name='Wire v3', code='TEST')
        gw = Node.objects.create(node_id='GW', hardware_id='GW01', role='GATEWAY', site=self.site,
                                 organisation=org, commissioned=True)
        self.credential = 'isolated-wire-test-gateway-credential'
        self.gateway = GatewayRegistration.objects.create(node=gw, site=self.site, credentials_installed=True,
                                                          credential_hash=make_password(self.credential))
        self.node = Node.objects.create(node_id='WEAR', hardware_id='HW01', role='WEARABLE',
                                        site=self.site, organisation=org, commissioned=True)
        self.key_file = Path(self.directory.name) / 'HW01.json'
        self.enrollment = {'hardware_id': 'HW01', 'installation_id': INSTALLATION,
                           'site_id': self.site.pk, 'key': self.key.hex()}
        self.key_file.write_text(json.dumps(self.enrollment), encoding='utf-8')
        self.client = APIClient()
        self.headers = {'HTTP_X_GATEWAY_ID': 'GW', 'HTTP_X_API_KEY': self.credential}

    def frame(self, body=None, encoded=None):
        encoded = encoded if encoded is not None else json.dumps(body or self.body, separators=(',', ':'), ensure_ascii=False)
        return {'ver': 3, 'hardware_id': 'HW01', 'signed_body': encoded,
                'mac': hmac.new(self.key, encoded.encode('utf-8'), hashlib.sha256).hexdigest()}

    def assertNoOperationalRecords(self):
        self.assertFalse(IngestedEvent.objects.exists())
        self.assertFalse(SafetyAlert.objects.exists())

    def test_shared_native_known_answer_and_exact_signed_body_are_persisted(self):
        frame = self.frame(encoded=self.fixture['signed_body'])
        self.assertEqual(frame['mac'], self.fixture['mac'])
        body, verified = normalize_operational(self.gateway, frame)
        self.assertEqual(body['payload']['val'], 1)
        self.assertEqual(verified['body_digest'], self.fixture['body_digest'])
        self.assertTrue(ingest(self.gateway, frame)['recorded'])
        self.assertEqual(IngestedEvent.objects.get().payload, frame)

    def test_http_and_mqtt_share_authentication_and_duplicate_contract(self):
        frame = self.frame()
        response = self.client.post('/api/v1/events', frame, format='json', **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        message = SimpleNamespace(topic='compallette/v1/gateways/GW/events', payload=json.dumps(frame).encode(), retain=False)
        outcome = persist_deliveries([message])[0]
        self.assertIsNone(outcome[3])
        self.assertTrue(outcome[2]['deduplicated'])
        self.assertEqual(IngestedEvent.objects.count(), 1)
        self.assertEqual(SafetyAlert.objects.count(), 1)

    def test_typed_http_endpoint_checks_verified_type(self):
        response = self.client.post('/api/v1/heartbeat', self.frame(), format='json', **self.headers)
        self.assertEqual(response.status_code, 400)
        self.assertNoOperationalRecords()

    def test_modified_body_and_wrong_key_fail_mac(self):
        frame = self.frame()
        frame['signed_body'] = frame['signed_body'].replace('SOS', 'BAD')
        with self.assertRaises(PermissionDenied):
            ingest(self.gateway, frame)
        frame = self.frame()
        frame['mac'] = hmac.new(b'x' * 32, frame['signed_body'].encode(), hashlib.sha256).hexdigest()
        with self.assertRaises(PermissionDenied):
            ingest(self.gateway, frame)
        self.assertNoOperationalRecords()

    def test_signed_identity_role_and_installation_cannot_be_rebound(self):
        for field, value in (('sender', 'PEER'), ('hardware_id', 'PEERHW'), ('role', 'ANCHOR'),
                             ('installation_id', '33333333-3333-4333-8333-333333333333')):
            body = copy.deepcopy(self.body)
            body[field] = value
            with self.subTest(field=field), self.assertRaises(PermissionDenied):
                ingest(self.gateway, self.frame(body))
        self.assertNoOperationalRecords()

    def test_key_context_wrong_site_or_missing_storage_blocks_ingestion(self):
        enrollment = {**self.enrollment, 'site_id': self.site.pk + 1}
        self.key_file.write_text(json.dumps(enrollment))
        with self.assertRaises(PermissionDenied):
            ingest(self.gateway, self.frame())
        with override_settings(COMPALLETTE_DEVICE_KEY_DIR=''), self.assertRaises(PermissionDenied):
            ingest(self.gateway, self.frame())
        self.assertNoOperationalRecords()

    def test_outer_fields_cannot_override_signed_body(self):
        frame = {**self.frame(), 'sender': 'PEER'}
        with self.assertRaises(ValidationError):
            ingest(self.gateway, frame)
        frame = {**self.frame(), 'hardware_id': 'PEERHW'}
        with self.assertRaises(PermissionDenied):
            ingest(self.gateway, frame)
        self.assertNoOperationalRecords()

    def test_oversized_frame_and_malformed_mac_are_rejected(self):
        for frame in ({**self.frame(), 'signed_body': 'x' * 2049}, {**self.frame(), 'mac': 'not-hex'}):
            with self.subTest(length=len(frame['signed_body'])), self.assertRaises(ValidationError):
                ingest(self.gateway, frame)
        self.assertNoOperationalRecords()

    def test_duplicate_members_and_nonfinite_json_are_rejected_after_authentication(self):
        for body in (self.fixture['signed_body'].replace('"seq":1', '"seq":1,"seq":2'),
                     self.fixture['signed_body'].replace('1.00', 'NaN')):
            with self.subTest(body=body), self.assertRaises(ValidationError):
                ingest(self.gateway, self.frame(encoded=body))
        self.assertNoOperationalRecords()

    def test_capture_metadata_and_unknown_clock_remain_explicit(self):
        for field, value in (('clock_quality', 'TRUST_ME'), ('capture_uptime_ms', -1),
                             ('captured_at_ms', 1700000000000), ('boot_nonce', 'unknown')):
            body = {**self.body, field: value}
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ingest(self.gateway, self.frame(body))
        self.assertTrue(ingest(self.gateway, self.frame())['recorded'])

    def test_legacy_operational_requires_explicit_fixture_selection(self):
        legacy = {**self.body, 'ver': 2}
        with self.assertRaises(PermissionDenied):
            ingest(self.gateway, legacy)
        with override_settings(COMPALLETTE_ALLOW_LEGACY_EVENTS=True):
            self.assertTrue(ingest(self.gateway, legacy)['recorded'])

    def test_local_ack_http_recovery_uses_generic_event_endpoint(self):
        body = {**self.body, 'type': 'LOCAL_ACK', 'payload': {'cleared': 1, 'held_ms': 2000, 'cleared_event_sequences': [7]}}
        response = self.client.post('/api/v1/events', self.frame(body), format='json', **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(IngestedEvent.objects.get().event_type, 'LOCAL_ACK')

    def test_http_frame_limit_counts_raw_bytes_including_whitespace(self):
        encoded = json.dumps(self.frame()).encode('utf-8')
        oversized = b' ' * (2049 - len(encoded)) + encoded
        response = self.client.post('/api/v1/events', oversized, content_type='application/json', **self.headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['error_code'], 'FRAME_TOO_LARGE')
        self.assertNoOperationalRecords()
