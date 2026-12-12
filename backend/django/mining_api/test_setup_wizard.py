import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import GatewayRegistration, IngestedEvent, Node, Site


@override_settings(COMPALLETTE_INSTALLATION_ID='6cb490b5-fdeb-4372-a197-a93ca7b5e92e',
                   COMPALLETTE_BUILD_REVISION='wizard-test')
class SetupWizardTests(TestCase):
    def setUp(self):
        self.private = TemporaryDirectory()
        self.addCleanup(self.private.cleanup)
        self.root = Path(self.private.name)
        (self.root / 'keys').mkdir()
        self.settings = override_settings(COMPALLETTE_DEVICE_KEY_DIR=str(self.root / 'keys'))
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        self.credentials = {'username': 'wizard-admin', 'password': 'Used-only-by-test-439!'}

    def wizard(self, action, **fields):
        body = dict(self.credentials, site_code='PILOT', **fields)
        output = io.StringIO()
        with patch('sys.stdin', io.StringIO(json.dumps(body))):
            call_command('setup_wizard', action, stdout=output, stderr=io.StringIO())
        return json.loads(output.getvalue())

    def test_bootstrap_is_resumable_and_never_resets_login(self):
        initial = self.wizard('bootstrap', site_name='Pilot Site', zones=[{'code': 'PORTAL', 'name': 'Portal'}])
        self.assertEqual(self.wizard('bootstrap'), initial)
        self.assertEqual(Site.objects.count(), 1)
        self.credentials['password'] = 'Incorrect-password-123!'
        with self.assertRaisesMessage(CommandError, 'authentication failed'):
            self.wizard('bootstrap')

    def test_requires_fresh_authenticated_event_from_exact_device_boot(self):
        site = Site.objects.get(pk=self.wizard('bootstrap', site_name='Pilot Site')['site'])
        node = Node.objects.create(node_id='GW-TEST', hardware_id='ABC123', site=site,
                                   organisation=site.organisation, role='GATEWAY', commissioned=True)
        gateway = GatewayRegistration.objects.create(node=node, site=site, credentials_installed=True)
        after = timezone.now().isoformat()
        fields = dict(gateway=gateway.pk, node_id=node.pk, hardware='ABC123', role='gateway', nonce='a' * 32, after=after)
        event = IngestedEvent.objects.create(node=node, site=site, gateway=gateway, event_type='HEARTBEAT',
                                             sequence=1, boot_nonce='b' * 32, authenticated=True,
                                             body_digest='c' * 64, payload={})
        with patch('mining_api.management.commands.setup_wizard.monotonic', side_effect=[0, 20]):
            self.assertFalse(self.wizard('evidence', **fields)['verified'])
        event.boot_nonce = 'a' * 32
        event.save(update_fields=['boot_nonce'])
        self.assertTrue(self.wizard('evidence', **fields)['verified'])
        with self.assertRaisesMessage(CommandError, 'does not match'):
            self.wizard('evidence', **dict(fields, hardware='DEF456'))

    def test_gateway_enrollment_reuses_files_before_verified_activation(self):
        site = Site.objects.get(pk=self.wizard('bootstrap', site_name='Pilot Site')['site'])
        node = Node.objects.create(node_id='GW-TEST', hardware_id='ABC123', site=site,
                                   organisation=site.organisation, role='GATEWAY')
        gateway = GatewayRegistration.objects.create(node=node, site=site)
        fields = dict(gateway=gateway.pk, node_id=node.pk, hardware='ABC123', role='gateway',
                      ntp_host='time.test.internal', run_id=str(uuid4()))
        with patch('mining_api.management.commands.setup_wizard.STAGING', self.root):
            self.assertTrue(self.wizard('stage', **fields)['staged'])
            bundle = self.root / fields['run_id'] / 'gateway-credentials.json'
            original = bundle.read_bytes()
            self.assertTrue(self.wizard('stage', **fields)['staged'])
            self.assertEqual(bundle.read_bytes(), original)
            with patch('mining_api.management.commands.provision_gateway_credentials.verify_broker') as verify:
                self.assertTrue(self.wizard('activate', **fields)['active'])
                verify.assert_called_once()
        gateway.refresh_from_db()
        self.assertTrue(gateway.credentials_installed)
