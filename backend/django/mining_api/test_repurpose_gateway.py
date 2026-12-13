import hashlib
import json
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from .device_trust import device_key, ensure_device_key, retired_filename, sign, verify
from .ingestion import ingest
from .management.commands import verify_pilot_restore
from .management.commands.verify_pilot_delivery import frame as heartbeat
from .models import (AuditEntry, DeviceAssignment, DeviceCommand, GatewayRegistration, IngestedEvent, LocationObservation,
                     Node, Organisation, Personnel, PlatformOperation, SafetyAlert, Site)
from .serializers import NodeSerializer

INSTALLATION = '11111111-1111-4111-8111-111111111111'
HARDWARE = 'AB1234'
TARGET = 'GW-TEST'
COMMAND = 'mining_api.management.commands.repurpose_gateway'


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION)
class RepurposeTests(TransactionTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = self.root / 'enrollment'
        settings = override_settings(COMPALLETTE_DEVICE_KEY_DIR=str(self.store))
        settings.enable()
        self.addCleanup(settings.disable)
        self.actor = get_user_model().objects.create_superuser(username='test-admin')
        org = Organisation.objects.create(name='Lab', slug='lab')
        self.site = Site.objects.create(organisation=org, code='LAB', name='Lab')
        self.source = Node.objects.create(node_id='TEST-WEAR', hardware_id=HARDWARE, role='WEARABLE',
                                          site=self.site, organisation=org, commissioned=True, is_simulated=False)
        self.owner = Personnel.objects.create(identifier='P1', display_name='Lab', assigned_node=self.source,
                                              organisation=org, site=self.site)
        self.assignment = DeviceAssignment.objects.create(personnel=self.owner, node=self.source, site=self.site,
                                                           started_by=self.actor)
        existing = Node.objects.create(node_id='EXISTING', hardware_id='DD1234', role='GATEWAY',
                                       organisation=org, site=self.site)
        ensure_device_key(existing.hardware_id, self.site.pk)
        registration = GatewayRegistration.objects.create(node=existing, site=self.site, credential_hash='!')
        self.old = ensure_device_key(HARDWARE, self.site.pk)
        frame = sign({'installation_id': INSTALLATION, 'hardware_id': HARDWARE, 'sender': self.source.pk,
                      'role': 'WEARABLE', 'type': 'HEARTBEAT', 'seq': 6}, self.old)
        self.event = IngestedEvent.objects.create(node=self.source, site=self.site, gateway=registration,
            event_type='HEARTBEAT', sequence=6, payload=frame, capture_assignment=self.assignment,
            body_digest=hashlib.sha256(frame['signed_body'].encode()).hexdigest())
        LocationObservation.objects.create(node=self.source, event=self.event, site=self.site)
        self.base = dict(actor=self.actor.username, source=self.source.pk, hardware_id=HARDWARE,
                         gateway_id=TARGET, site=self.site.pk)
        self.options = dict(apply=True, expected_version=self.source.version, assignment=self.assignment.pk,
                            reason='Lab reuse', operation_id=uuid.uuid4(), directory=self.root,
                            ntp_host='clock.test', queues_reconciled=True)

    def command(self, **opts):
        out = StringIO()
        call_command('repurpose_gateway', stdout=out, **(self.base | opts))
        self.assertNotIn(self.old.hex(), out.getvalue())
        return json.loads(out.getvalue())

    def apply(self, **changes):
        return self.command(**(self.options | changes))

    def assert_preserved(self):
        self.source.refresh_from_db()
        self.assignment.refresh_from_db()
        self.assertIsNone(self.assignment.ended_at)
        self.assertFalse(self.source.archived)
        self.assertEqual(self.source.hardware_id, HARDWARE)
        self.assertFalse(Node.objects.filter(pk=TARGET).exists())
        self.assertEqual(device_key(HARDWARE, self.site.pk), self.old)

    def test_preview_and_guards(self):
        self.assertEqual(self.command()['assignment'], self.assignment.pk)
        other = get_user_model().objects.create_user(username='viewer')
        for changes in ({'actor': other.username}, {'expected_version': 0}, {'expected_version': 10},
                        {'assignment': self.assignment.pk + 1}, {'queues_reconciled': False},
                        {'gateway_id': 'EXISTING'}, {'hardware_id': 'EEEEEE'}, {'reason': ''}):
            with self.assertRaises(CommandError):
                self.apply(**changes)
        SafetyAlert.objects.create(node=self.source, site=self.site, alert_code='TEST', details='test',
                                   seq=3, created_at=1700000000000)
        with self.assertRaisesMessage(CommandError, 'alerts'):
            self.apply()
        self.assert_preserved()
        self.assertFalse(PlatformOperation.objects.exists())

    def test_retire_activate_and_preserve_history(self):
        result = self.apply()
        self.assertEqual(self.apply(), result)
        self.source.refresh_from_db()
        self.assignment.refresh_from_db()
        self.owner.refresh_from_db()
        self.assertIsNone(self.owner.assigned_node_id)
        self.assertEqual(self.assignment.ended_by, self.actor)
        self.assertIsNotNone(self.assignment.ended_at)
        self.assertTrue(self.source.archived)
        self.assertEqual(self.source.retired_hardware_id, HARDWARE)
        self.assertIsNone(self.source.hardware_id)
        self.assertNotIn('retired_hardware_id', NodeSerializer(self.source).data)
        self.assertEqual(AuditEntry.objects.filter(action='WEARABLE_RETIRED').count(), 1)
        self.assertTrue(GatewayRegistration.objects.get(node_id='EXISTING').active)
        gateway = GatewayRegistration.objects.get(pk=result['gateway'])
        self.assertFalse(gateway.credentials_installed or gateway.node.commissioned)
        self.assertEqual(gateway.node.hardware_id, HARDWARE)
        self.assertEqual(gateway.node.role, 'GATEWAY')
        run = self.root / str(self.options['operation_id'])
        with patch.object(verify_pilot_restore, 'RECOVERY', run):
            self.assertEqual(verify_pilot_restore.lineage()[0][0], self.event.pk)
        self.event.refresh_from_db()
        self.assertEqual(self.event.capture_assignment_id, self.assignment.pk)
        new = device_key(HARDWARE, self.site.pk)
        self.assertNotEqual(self.old, new)
        with self.assertRaises(PermissionDenied):
            verify(self.event.payload, new)
        with self.assertRaises(CommandError):
            self.apply(reason='changed')
        args = dict(actor=self.actor.username, gateway=gateway.pk, directory=str(run / 'new'), stdout=StringIO())
        call_command('provision_gateway_credentials', 'prepare', **args)
        with patch('mining_api.management.commands.provision_gateway_credentials.verify_broker') as broker:
            call_command('provision_gateway_credentials', 'activate', broker_host='test', ca_file='ca', **args)
            broker.assert_called_once()
        gateway.refresh_from_db()
        self.assertTrue(gateway.credentials_installed and gateway.node.commissioned)
        def packet(key):
            return json.loads(heartbeat(gateway.node, key, 'HEARTBEAT', 7, INSTALLATION)['raw'])

        with self.assertRaises(PermissionDenied):
            ingest(gateway, packet(self.old))
        self.assertFalse(ingest(gateway, packet(new))['deduplicated'])
        self.assertEqual(IngestedEvent.objects.get(node=gateway.node).sequence, 7)
        self.assertEqual(IngestedEvent.objects.get(node=self.source).pk, self.event.pk)

    def test_retired_keys_only_used_by_offline_verifier(self):
        self.apply()
        run = self.root / str(self.options['operation_id'])
        (run / 'retired').rename(self.root / 'retired')
        archive = self.root / 'retired' / retired_filename(self.source.pk)
        with patch.object(verify_pilot_restore, 'RECOVERY', self.root):
            self.assertIn('retired/' + archive.name, verify_pilot_restore.enrollment_snapshot())
            (self.root / 'retired' / 'extra.json').write_text('{}')
            with self.assertRaisesMessage(CommandError, 'RETIRED_INVENTORY_MISMATCH'):
                verify_pilot_restore.enrollment_snapshot()
            archive.unlink()
            with self.assertRaises(PermissionDenied):
                verify_pilot_restore.lineage()
        self.assertNotEqual(device_key(HARDWARE, self.site.pk), self.old)

    def test_pending_commands_and_conflicting_assignment_block_retirement(self):
        command = DeviceCommand.objects.create(node=self.source, actor=self.actor, gateway=self.event.gateway,
            kind='DIAGNOSTIC', expires_at=timezone.now() + timedelta(minutes=10))
        with self.assertRaisesMessage(CommandError, 'Pending'):
            self.apply()
        command.state = 'EXPIRED'
        command.save()
        self.owner.assigned_node = None
        self.owner.save()
        with self.assertRaisesMessage(CommandError, 'owner'):
            self.apply()
        self.assert_preserved()

    def test_missing_key_or_in_store_export_rolls_back(self):
        with self.assertRaisesMessage(CommandError, 'outside'):
            self.apply(directory=self.store)
        self.assert_preserved()
        (self.store / f'{HARDWARE}.json').unlink()
        with self.assertRaises(CommandError):
            self.apply()
        self.assignment.refresh_from_db()
        self.assertIsNone(self.assignment.ended_at)
        self.assertFalse(Node.objects.filter(pk=TARGET).exists())
        self.assertFalse(PlatformOperation.objects.exists())

    def test_database_failure_rolls_back(self):
        with patch(COMMAND + '.audit', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.apply()
        self.assert_preserved()

    def test_interrupted_rotation_blocks_old_key_and_resumes(self):
        with patch(COMMAND + '.os.replace', side_effect=OSError):
            with self.assertRaises(CommandError):
                self.apply()
        with self.assertRaises(PermissionDenied):
            device_key(HARDWARE, self.site.pk)
        self.assertFalse(GatewayRegistration.objects.get(node_id=TARGET).credentials_installed)
        self.apply()
        self.assertNotEqual(device_key(HARDWARE, self.site.pk), self.old)
        self.assertEqual(PlatformOperation.objects.count(), 1)

    def test_interrupted_database_commit_requires_same_operation(self):
        with patch.object(PlatformOperation.objects, 'create', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.apply()
        self.assignment.refresh_from_db()
        self.assertIsNone(self.assignment.ended_at)
        self.assertFalse(Node.objects.filter(pk=TARGET).exists())
        with self.assertRaises(PermissionDenied):
            device_key(HARDWARE, self.site.pk)
        with self.assertRaises(CommandError):
            self.command()
        with self.assertRaises(CommandError):
            self.apply(operation_id=uuid.uuid4())
        self.apply(directory=str(self.root), operation_id=str(self.options['operation_id']))
        self.assertEqual(PlatformOperation.objects.count(), 1)
        self.assertNotEqual(device_key(HARDWARE, self.site.pk), self.old)

    def test_concurrent_applications_have_one_winner(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Requires PostgreSQL row locks')

        def attempt(target):
            try:
                self.apply(gateway_id=target, operation_id=uuid.uuid4())
                return True
            except CommandError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt, ('GW-A', 'GW-B'))), 1)
        self.assertEqual(Node.objects.filter(hardware_id=HARDWARE).count(), 1)
        self.assertEqual(PlatformOperation.objects.count(), 1)
