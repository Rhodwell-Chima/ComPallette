import io
import json
import time
from datetime import timedelta
from unittest.mock import Mock, patch
from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.db import connection, connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Organisation, Site, Node, SafetyAlert, SiteMembership, WorkerHealth
from .watchdog import WatchdogSession, LOCK_KEY, check_and_update_watchdog
from .worker_health import WorkerProgress, worker_snapshot
from .management.commands.run_watchdog import Command


class WatchdogOwnershipTests(TransactionTestCase):
    databases = {'default', 'watchdog'}

    def setUp(self):
        self.org = Organisation.objects.create(name='Watchdog fixture', slug='watchdog-fixture')
        self.site = Site.objects.create(organisation=self.org, name='Watchdog', code='WATCHDOG')
        self.node = Node.objects.create(node_id='WD-NODE', hardware_id='WDHW', organisation=self.org,
            site=self.site, commissioned=True, status='ONLINE',
            communication_observed_at_ms=int(time.time() * 1000) - 121000)
        self.owner, self.other = WatchdogSession(), WatchdogSession('default')
        self.addCleanup(self.owner.close)
        self.addCleanup(self.other.close)

    def test_two_actual_sessions_have_one_owner_and_one_incident(self):
        self.assertTrue(self.owner.acquire())
        self.assertFalse(self.other.acquire())
        with self.assertRaises(RuntimeError):
            self.other.evaluate()
        self.owner.evaluate()
        self.owner.evaluate()
        self.assertEqual(SafetyAlert.objects.count(), 1)
        self.owner.close()
        self.assertTrue(self.other.acquire())
        self.other.evaluate()
        self.assertEqual(SafetyAlert.objects.count(), 1)

    def test_repeat_acquire_does_not_stack_a_reentrant_lock(self):
        self.assertTrue(self.owner.acquire())
        self.assertTrue(self.owner.acquire())
        with connections['watchdog'].cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock(%s)', [LOCK_KEY])
            self.assertTrue(cursor.fetchone()[0])
        self.assertTrue(self.other.acquire())

    def test_terminated_owner_cannot_evaluate_until_ownership_reacquired(self):
        self.assertTrue(self.owner.acquire())
        with connections['watchdog'].cursor() as cursor:
            cursor.execute('SELECT pg_backend_pid()')
            pid = cursor.fetchone()[0]
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_terminate_backend(%s)', [pid])
            self.assertTrue(cursor.fetchone()[0])
        # Termination is requested asynchronously; observe actual lock release.
        deadline = time.monotonic() + 3
        acquired = self.other.acquire()
        while not acquired and time.monotonic() < deadline:
            time.sleep(.01)
            acquired = self.other.acquire()
        self.assertTrue(acquired)
        with self.assertRaises(RuntimeError):
            self.owner.evaluate()
        self.assertEqual(SafetyAlert.objects.count(), 0)
        self.assertFalse(self.owner.acquire())
        self.other.close()
        self.assertTrue(self.owner.acquire())
        self.owner.evaluate()
        self.assertEqual(SafetyAlert.objects.count(), 1)

    def test_unknown_observation_and_inactive_organisation_do_not_fabricate_loss(self):
        self.node.communication_observed_at_ms = None
        self.node.save()
        check_and_update_watchdog()
        self.node.refresh_from_db()
        self.assertEqual(self.node.status, 'OFFLINE')
        self.assertFalse(SafetyAlert.objects.exists())
        self.node.status = 'ONLINE'
        self.node.communication_observed_at_ms = int(time.time() * 1000) - 121000
        self.node.save()
        self.org.active = False
        self.org.save()
        check_and_update_watchdog()
        self.node.refresh_from_db()
        self.assertEqual(self.node.status, 'ONLINE')
        self.assertFalse(SafetyAlert.objects.exists())

    def test_recurring_loss_after_resolved_episode_keeps_distinct_sequence(self):
        self.assertTrue(self.owner.acquire())
        self.owner.evaluate()
        SafetyAlert.objects.update(status='RESOLVED')
        self.node.status = 'ONLINE'
        self.node.save()
        self.owner.evaluate()
        self.assertEqual(list(SafetyAlert.objects.order_by('seq').values_list('seq', flat=True)), [1, 2])


class WorkerProgressTests(TestCase):
    def test_report_cadence_is_bounded_and_state_changes_are_immediate(self):
        progress = WorkerProgress('mqtt')
        with patch('mining_api.worker_health.time.monotonic', side_effect=[0, 1, 2]):
            progress.report(connected=True, success=True)
            first = WorkerHealth.objects.get(role='mqtt').last_loop_at
            progress.report(connected=True, success=True)
            self.assertEqual(WorkerHealth.objects.get(role='mqtt').last_loop_at, first)
            progress.report(connected=False, state='RECONNECTING', error_code='NETWORK')
            self.assertFalse(WorkerHealth.objects.get(role='mqtt').connected)

    def test_health_command_requires_successful_fresh_connected_progress(self):
        with self.assertRaises(CommandError):
            call_command('check_worker_health', role='mqtt', stdout=io.StringIO())
        progress = WorkerProgress('mqtt')
        progress.report(connected=True, success=True)
        call_command('check_worker_health', role='mqtt', stdout=io.StringIO())
        progress.report(connected=False, state='RECONNECTING', error_code='NETWORK')
        with self.assertRaises(CommandError):
            call_command('check_worker_health', role='mqtt', stdout=io.StringIO())

    def test_unknown_stale_and_stopped_are_distinct_from_running(self):
        self.assertIsNone(worker_snapshot()['mqtt']['connected'])
        progress = WorkerProgress('mqtt')
        self.assertTrue(progress.report(connected=True, success=True))
        self.assertTrue(worker_snapshot()['mqtt']['fresh'])
        self.assertIsNotNone(worker_snapshot()['mqtt']['last_success_at'])
        WorkerHealth.objects.filter(role='mqtt').update(last_loop_at=timezone.now() - timedelta(seconds=31))
        self.assertFalse(worker_snapshot()['mqtt']['fresh'])
        progress.report(connected=False, state='STOPPED')
        self.assertEqual(worker_snapshot()['mqtt']['state'], 'STOPPED')
        self.assertFalse(worker_snapshot()['mqtt']['connected'])
        with self.assertRaises(ValueError):
            WorkerProgress('unbounded-label')

    def test_gateway_diagnostics_are_protected_and_missing_worker_is_unknown(self):
        org = Organisation.objects.create(name='Health', slug='health')
        site = Site.objects.create(organisation=org, name='Health', code='HEALTH')
        user = get_user_model().objects.create_user(username='health-viewer')
        SiteMembership.objects.create(user=user, organisation=org, site=site, role='VIEWER')
        client = APIClient()
        client.force_authenticate(user)
        self.assertEqual(client.get('/api/v1/gateways', {'site': site.pk}).status_code, 403)
        root = get_user_model().objects.create_superuser(username='health-root')
        client.force_authenticate(root)
        response = client.get('/api/v1/gateways', {'site': site.pk})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['worker_health']['watchdog']['reported'])
        self.assertIsNone(response.data['worker_health']['watchdog']['last_success_at'])


class WatchdogLoopTests(SimpleTestCase):
    def run_loop(self, acquire):
        owner = Mock()
        owner.connection.vendor = 'postgresql'
        owner.acquire.side_effect = acquire
        owner.token = None
        stop = Mock()
        waits = []
        stop.is_set.side_effect = lambda: len(waits) >= len(acquire)
        stop.wait.side_effect = lambda seconds: waits.append(seconds)
        errors, progress = io.StringIO(), Mock()
        with patch('mining_api.management.commands.run_watchdog.WatchdogSession', return_value=owner), \
             patch('mining_api.management.commands.run_watchdog.WorkerProgress', return_value=progress), \
             patch('mining_api.management.commands.run_watchdog.Event', return_value=stop), \
             patch('mining_api.management.commands.run_watchdog.close_old_connections'):
            Command(stderr=errors).handle()
        return owner, progress, waits, errors.getvalue()

    def test_standby_does_not_evaluate_or_overwrite_active_progress(self):
        owner, progress, waits, _ = self.run_loop([False])
        owner.evaluate.assert_not_called()
        progress.report.assert_not_called()
        self.assertEqual(waits, [5])

    def test_repeated_loop_errors_back_off_and_never_log_payload(self):
        _, progress, waits, errors = self.run_loop([RuntimeError('secret-payload')] * 7)
        self.assertEqual(waits, [1, 2, 4, 8, 16, 30, 30])
        self.assertNotIn('secret-payload', errors)
        self.assertEqual(len([json.loads(line) for line in errors.splitlines()]), 7)
        progress.report.assert_not_called()
