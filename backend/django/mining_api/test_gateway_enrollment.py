import io
import hashlib
import hmac
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

from .device_trust import device_key
from .management.commands import gateway_enrollment
from .models import GatewayRegistration, Node, Organisation, Site

INSTALL = '6cb490b5-fdeb-4372-a197-a93ca7b5e92e'


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALL,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class EnrollmentTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.keys = Path(temp.name) / 'keys'
        self.keys.mkdir()
        self.folder = Path(temp.name) / 'export'
        self.folder.mkdir()
        self.enterContext(override_settings(COMPALLETTE_DEVICE_KEY_DIR=str(self.keys)))
        self.enterContext(patch.object(gateway_enrollment, 'EXPORT', self.folder))
        org = Organisation.objects.create(name='Test', slug='enroll-test')
        self.site = Site.objects.create(name='Enrollment', code='ENROLL', organisation=org)
        self.login = {'username': 'test-enroller', 'password': 'synthetic-only'}
        get_user_model().objects.create_superuser(**self.login)
        self.request = dict(self.login, installation=INSTALL, site=self.site.pk, hardware='ABCDE0',
                            node_id='GW-ABCDE0', ntp_host='clock.test', operation=str(uuid4()), reviewed='new')

    def run_action(self, action='prepare', **fields):
        stream = io.StringIO()
        with patch('sys.stdin', io.StringIO(json.dumps(dict(self.request, **fields)))):
            call_command('gateway_enrollment', action, stdout=stream)
        self.assertNotIn(self.login['password'], stream.getvalue())
        return json.loads(stream.getvalue())

    def test_session_and_access_control(self):
        self.assertIn(self.site.pk, [s['id'] for s in self.run_action('session')['sites']])
        get_user_model().objects.create_user(username='reader', password=self.login['password'])
        for action in ('session', 'inspect', 'prepare'):
            self.assertIn('error', self.run_action(action, username='reader'))
            self.assertIn('error', self.run_action(action, password='incorrect'))
        self.assertIn('error', self.run_action(installation=str(uuid4())))
        self.assertFalse(Node.objects.exists())

    def test_new_and_repeated_enrollment(self):
        self.assertEqual(self.run_action('inspect'), {'state': 'new'})
        self.assertFalse(Node.objects.exists())
        self.assertFalse(list(self.keys.iterdir()))
        result = self.run_action()
        self.assertEqual(result['state'], 'verified', result)
        gateway = GatewayRegistration.objects.get(pk=result['registration'])
        self.assertFalse(gateway.credentials_installed or gateway.node.commissioned)
        self.assertEqual(gateway.node.hardware_id, 'ABCDE0')
        files = {item.name: item.read_bytes() for item in self.folder.iterdir()}
        trust = json.loads(files['device-trust.json'])
        login = json.loads(files['gateway-credentials.json'])
        self.assertEqual(trust['key'], device_key('ABCDE0', self.site.pk).hex())
        self.assertRegex(login['credential'], r'^[\w-]{43}$')
        for secret in (trust['key'], login['credential']):
            self.assertNotIn(secret, json.dumps(result))
            self.assertNotIn(secret, files['enrollment-summary.json'].decode())
        self.assertEqual(self.run_action('inspect')['state'], 'verified')
        self.assertEqual(self.run_action(), result)
        self.assertEqual({item.name: item.read_bytes() for item in self.folder.iterdir()}, files)
        self.assertEqual(GatewayRegistration.objects.count(), 1)
        self.assertIn('error', self.run_action(operation=str(uuid4())))
        self.assertIn('error', self.run_action(ntp_host='another.test'))
        (self.folder / 'gateway-credentials.json').unlink()
        self.assertIn('error', self.run_action())
        self.assertFalse((self.folder / 'gateway-credentials.json').exists())

    def pending(self):
        node = Node.objects.create(node_id='GW-ABCDE0', hardware_id='ABCDE0', role='GATEWAY', site=self.site,
                                   organisation=self.site.organisation, is_simulated=False)
        return GatewayRegistration.objects.create(node=node, site=self.site, credential_hash='!')

    def test_resume_and_changes_since_review(self):
        self.pending()
        self.assertEqual(self.run_action('inspect', node_id='SUGGESTION', suggest=True),
                         {'suggested_id': 'GW-ABCDE0'})
        self.assertEqual(self.run_action('inspect')['state'], 'pending')
        self.assertIn('error', self.run_action())
        self.assertIn('error', self.run_action(node_id='DIFFERENT', reviewed='pending'))
        self.assertEqual(self.run_action(reviewed='pending')['state'], 'verified')

    def test_partial_and_tampered_exports_preserved(self):
        with patch.object(gateway_enrollment, 'call_command', side_effect=OSError()):
            self.assertIn('error', self.run_action())
        key = device_key('ABCDE0', self.site.pk)
        self.assertEqual(self.run_action(reviewed='pending')['state'], 'verified')
        self.assertEqual(device_key('ABCDE0', self.site.pk), key)
        path = self.folder / 'gateway-credentials.json'
        path.write_text('{}')
        self.assertIn('error', self.run_action())
        self.assertEqual(path.read_text(), '{}')

    def test_conflicts_never_write(self):
        gateway = self.pending()
        for active, installed, version in [(False, False, 1), (True, True, 1), (True, False, 2)]:
            GatewayRegistration.objects.update(active=active, credentials_installed=installed,
                                               credential_version=version)
            self.assertIn('error', self.run_action(reviewed='pending'))
        Node.objects.filter(pk=gateway.node_id).update(hardware_id=None)
        self.assertIn('error', self.run_action())
        Node.objects.filter(pk=gateway.node_id).update(hardware_id='ABCDE0', role='WEARABLE')
        self.assertIn('error', self.run_action())
        (self.keys / 'ABC123.json').write_text('{}')
        self.assertIn('error', self.run_action(hardware='ABC123', node_id='GW-ABC123'))
        self.assertFalse(list(self.folder.iterdir()))
        self.assertEqual(Node.objects.count(), 1)

    def test_certificate_authorization_checks_identity_and_preserves_enrollment(self):
        result = self.run_action()
        self.assertEqual(result['state'], 'verified')
        gateway = GatewayRegistration.objects.get()
        key = device_key('ABCDE0', self.site.pk)
        challenge = 'a' * 32
        identity = f"{INSTALL}|{self.site.pk}|ABCDE0|GW-ABCDE0|{challenge}"
        proof = hmac.new(key, f"CA-READ1|{identity}|missing|missing".encode(), hashlib.sha256).hexdigest()
        status = dict(hardware='ABCDE0', site=self.site.pk, challenge=challenge, proof=proof,
                      mqtt='missing', http='missing')
        pem = {'mqtt': 'public mqtt', 'http': 'public https'}
        expected = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in pem.items()}
        with patch.object(gateway_enrollment, 'site_certificates', return_value=('server.local', pem)):
            preview = self.run_action('certificates', status=status)
            self.assertEqual(preview, {'hostname': 'server.local', 'hashes': expected})
            self.assertIn('error', self.run_action('certificates', status=dict(status, mqtt='unreadable')))
            self.assertIn('error', self.run_action('certificates', status=status, authorize=True, expected={}))
            self.assertIn('error', self.run_action('certificates', status=status, node_id='OTHER'))
            gateway.node.commissioned = True
            gateway.node.save()
            gateway.credentials_installed = True
            gateway.save()
            before = gateway.credential_hash
            signed = self.run_action('certificates', status=status, authorize=True, expected=expected)
            message = f"CA-WRITE1|{identity}|{expected['mqtt']}|{expected['http']}"
            self.assertEqual(signed['signature'], hmac.new(key, message.encode(), hashlib.sha256).hexdigest())
            self.assertNotIn(key.hex(), json.dumps(signed))
            gateway.refresh_from_db()
            self.assertEqual(gateway.credential_hash, before)
            self.assertEqual(device_key('ABCDE0', self.site.pk), key)
            gateway.active = False
            gateway.save()
            self.assertIn('error', self.run_action('certificates', status=status, authorize=True, expected=expected))
