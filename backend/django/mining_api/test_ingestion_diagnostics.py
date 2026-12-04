import copy
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction, DatabaseError, OperationalError
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient
from . import ingestion_diagnostics as diagnostics
from .ingestion import ingest
from .models import IngestedEvent, RejectedEvent, SafetyAlert, Site, SiteMembership, DeviceCommand
from .test_event_receipts import ReceiptFixtures
from .test_wire_v3 import INSTALLATION
from .management.commands.run_mqtt import persist_deliveries
from .management.commands.verify_pilot_delivery import classify_worker_output
from .worker_health import WorkerProgress
from .installation import InstallationNotConfigured


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION, COMPALLETTE_ALLOW_LEGACY_EVENTS=False)
class IngestionDiagnosticsTests(ReceiptFixtures, TransactionTestCase):
    def setUp(self):
        ReceiptFixtures.setUp(self)
        for name, value in (('_counts', Counter()), ('_latencies', {})):
            active = patch.object(diagnostics, name, value)
            active.start()
            self.addCleanup(active.stop)

    def invalid_frame(self):
        body = copy.deepcopy(self.body)
        body['payload']['val'] = 'SECRET-DIAGNOSTIC-NEVER-STORE'
        return self.frame(body)

    def test_internal_batch_bounds_and_service_errors_do_not_become_permanent_rejects(self):
        with self.assertRaises(ValueError):
            persist_deliveries([self.message()] * 33)
        with self.assertRaises(ValueError):
            diagnostics.store_rejections([self.summary()] * 33)
        with patch('mining_api.operational_wire.normalize_operational', side_effect=InstallationNotConfigured()):
            with self.assertRaises(InstallationNotConfigured):
                persist_deliveries([self.message()])
        self.assertFalse(RejectedEvent.objects.exists())
        self.assertTrue(all(value == 0 for value in diagnostics.metrics_snapshot()['counts'].values()))

    def summary(self, number=1, site=None):
        return {'site_id': (site or self.site).pk, 'gateway_id': self.gateway.pk,
                'hardware_id': 'HW01', 'body_digest': f'{number:064x}',
                'reason': 'VALIDATION', 'transport': 'MQTT'}

    def test_committed_accept_duplicate_and_conflict_are_exclusive_and_redacted(self):
        with self.assertLogs('mining_api.processing', level='INFO') as logs:
            ingest(self.gateway, self.frame())
            ingest(self.gateway, self.frame())
            changed = copy.deepcopy(self.body)
            changed['payload']['details'] = 'SECRET-CONFLICT-CONTENT'
            with self.assertRaises(APIException):
                ingest(self.gateway, self.frame(changed))
        counts = diagnostics.metrics_snapshot()['counts']
        self.assertEqual((counts['accepted'], counts['duplicate'], counts['identity_conflict'], counts['rejected']), (1, 1, 1, 0))
        row = RejectedEvent.objects.get()
        self.assertEqual(row.reason, 'IDENTITY_CONFLICT')
        self.assertEqual(row.body_digest, hashlib.sha256(self.frame(changed)['signed_body'].encode()).hexdigest())
        self.assertEqual(IngestedEvent.objects.count(), 1)
        self.assertEqual(SafetyAlert.objects.count(), 1)
        evidence = json.dumps(list(RejectedEvent.objects.values()), default=str)
        for value in (evidence, '\n'.join(logs.output)):
            self.assertNotIn('SECRET-CONFLICT-CONTENT', value)
            self.assertNotIn(self.key.hex(), value)
            self.assertNotIn('signed_body', value)
            self.assertNotIn('"mac"', value)

    def test_unauthenticated_bad_mac_decoder_and_retained_traffic_store_no_raw_evidence(self):
        frame = self.frame()
        frame['mac'] = '0' * 64
        self.assertEqual(self.client.post('/api/v1/events', frame, format='json', **self.headers).status_code, 403)
        bad_headers = {**self.headers, 'HTTP_X_API_KEY': 'wrong-fixture-credential'}
        self.assertEqual(self.client.post('/api/v1/events', self.frame(), format='json', **bad_headers).status_code, 401)
        self.assertEqual(self.client.post('/api/v1/events', b'not-json', content_type='application/json', **self.headers).status_code, 400)
        message = self.message()
        message.retain = True
        persist_deliveries([message])
        self.assertEqual(diagnostics.metrics_snapshot()['counts']['rejected'], 4)
        self.assertFalse(RejectedEvent.objects.exists())
        self.assertFalse(IngestedEvent.objects.exists())

    def test_authenticated_malformed_body_is_digest_only_evidence(self):
        frame = self.frame(encoded='SECRET-NON-JSON-BUT-AUTHENTICATED')
        with self.assertRaises(APIException):
            ingest(self.gateway, frame)
        row = RejectedEvent.objects.get()
        self.assertEqual((row.hardware_id, row.site_id, row.gateway_id, row.reason), ('HW01', self.site.pk, self.gateway.pk, 'VALIDATION'))
        self.assertNotIn('SECRET-NON-JSON', str(list(RejectedEvent.objects.values())))
        self.assertFalse(IngestedEvent.objects.exists())

    def test_http_and_mqtt_share_authenticated_rejection_without_double_counting(self):
        bad = self.invalid_frame()
        self.assertEqual(self.client.post('/api/v1/events', bad, format='json', **self.headers).status_code, 400)
        self.assertIsNotNone(persist_deliveries([self.message(bad)])[0][3])
        self.assertEqual(set(RejectedEvent.objects.values_list('transport', flat=True)), {'HTTP', 'MQTT'})
        self.assertEqual(RejectedEvent.objects.values('body_digest').distinct().count(), 1)
        self.assertEqual(diagnostics.metrics_snapshot()['counts']['rejected'], 2)
        self.assertFalse(IngestedEvent.objects.exists())

    def test_outer_rollback_discards_events_rejections_and_commit_counters(self):
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ingest(self.gateway, self.frame())
                try:
                    ingest(self.gateway, self.invalid_frame())
                except APIException:
                    pass
                raise DatabaseError('fixture rollback')
        self.assertFalse(IngestedEvent.objects.exists())
        self.assertFalse(RejectedEvent.objects.exists())
        self.assertTrue(all(value == 0 for value in diagnostics.metrics_snapshot()['counts'].values()))

    def test_rejection_storage_database_failure_remains_retryable(self):
        with patch.object(diagnostics, 'store_rejections', side_effect=OperationalError('fixture unavailable')):
            with self.assertRaises(OperationalError):
                ingest(self.gateway, self.invalid_frame())
        self.assertEqual(diagnostics.metrics_snapshot()['counts']['rejected'], 0)

    def test_downlink_save_database_failure_cannot_return_a_rolled_back_success(self):
        actor = get_user_model().objects.create_user(username='downlink-fixture-actor')
        DeviceCommand.objects.create(node=self.node, gateway=self.gateway, kind='DIAGNOSTIC',
            actor=actor, payload={}, expires_at=timezone.now()+timedelta(minutes=5))
        def fail_save(*args, **kwargs):
            transaction.set_rollback(True)
            raise OperationalError('fixture broken transaction')
        with patch('mining_api.ingestion.command_frame', return_value={'fixture_only': True}), \
             patch.object(DeviceCommand, 'save', side_effect=fail_save):
            with self.assertRaises(OperationalError):
                ingest(self.gateway, self.frame())
        self.assertFalse(IngestedEvent.objects.exists())
        self.assertFalse(SafetyAlert.objects.exists())
        self.assertEqual(DeviceCommand.objects.get().state, 'QUEUED')
        self.assertEqual(diagnostics.metrics_snapshot()['counts']['accepted'], 0)

    @override_settings(COMPALLETTE_REJECTION_LOG_CAPACITY=3)
    def test_concurrent_admission_preserves_existing_records_and_hard_cap(self):
        barrier = Barrier(6)
        def admit(number):
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                diagnostics.store_rejections([self.summary(number)])
                return pid
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=6) as pool:
            pids = list(pool.map(admit, range(6)))
        self.assertEqual(len(set(pids)), 6)
        self.assertEqual(RejectedEvent.objects.count(), 3)
        originals = set(RejectedEvent.objects.values_list('body_digest', flat=True))
        diagnostics.store_rejections([self.summary(100)])
        self.assertEqual(set(RejectedEvent.objects.values_list('body_digest', flat=True)), originals)
        self.assertEqual(diagnostics.metrics_snapshot()['counts']['rejection_log_omitted'], 4)
        self.assertTrue(diagnostics.site_diagnostics(self.site, include_global=True)['shared_log_saturated'])

    def test_seven_day_filter_and_bounded_purge(self):
        RejectedEvent.objects.bulk_create([RejectedEvent(**self.summary(i)) for i in range(251)])
        RejectedEvent.objects.update(created_at=timezone.now()-timedelta(days=8))
        self.assertEqual(diagnostics.site_diagnostics(self.site)['retained_rejection_records'], 0)
        self.assertEqual(diagnostics.purge_rejections(), 250)
        self.assertEqual(RejectedEvent.objects.count(), 1)
        self.assertEqual(diagnostics.purge_rejections(), 1)

    def test_site_records_and_global_process_counters_have_distinct_permissions(self):
        ingest(self.gateway, self.frame())
        diagnostics.store_rejections([self.summary()])
        other = Site.objects.create(organisation=self.site.organisation, name='Other evidence', code='OTHER-EVIDENCE')
        diagnostics.store_rejections([self.summary(2, other), self.summary(3, other)])
        WorkerProgress('mqtt').report(connected=True, success=True)
        operator = get_user_model().objects.create_user(username='evidence-site-admin')
        SiteMembership.objects.create(user=operator, organisation=self.site.organisation, site=self.site, role='SITE_ADMIN')
        client = APIClient()
        client.force_authenticate(operator)
        response = client.get('/api/v1/gateways', {'site': self.site.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['processing_diagnostics']['site']['retained_rejection_records'], 1)
        self.assertEqual(response.data['processing_diagnostics']['site']['retained_logical_events'], 1)
        self.assertIsNone(response.data['processing_diagnostics']['http_process'])
        self.assertIsNone(response.data['processing_diagnostics']['site']['shared_log_saturated'])
        self.assertIsNone(response.data['worker_health']['mqtt']['metrics'])
        self.assertEqual(client.get('/api/v1/gateways', {'site': other.pk}).status_code, 404)
        root = get_user_model().objects.create_superuser(username='evidence-root')
        client.force_authenticate(root)
        response = client.get('/api/v1/gateways', {'site': self.site.pk})
        self.assertEqual(response.data['processing_diagnostics']['http_process']['scope'], 'SINCE_PROCESS_START')
        self.assertEqual(response.data['worker_health']['mqtt']['metrics']['counts']['accepted'], 1)

    def test_http_receipt_timing_and_strict_benchmark_log_classification(self):
        with self.assertLogs('mining_api.processing', level='INFO') as logs:
            response = self.client.post('/api/v1/events', self.frame(), format='json', **self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(diagnostics.metrics_snapshot()['latencies']['HTTP_receipt_prepared']['count'], 1)
        lines = [record.getMessage() for record in logs.records]
        classified = classify_worker_output(lines)
        self.assertEqual(classified['processing_log_lines'], len(lines))
        self.assertEqual(classified['unexpected_output_lines'], 0)
        forged = json.loads(lines[0])
        forged['payload'] = 'SECRET'
        self.assertEqual(classify_worker_output([json.dumps(forged)])['unexpected_output_lines'], 1)
