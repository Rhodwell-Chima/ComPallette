"""Shared API/admin cooldown; concurrency evidence requires real PostgreSQL."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
import time
from unittest.mock import patch

from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import PermissionDenied
from django.db import connection, connections, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from .login_security import COOLDOWN, reset_login_cooldowns
from .models import (AuditEntry, LoginAttemptState, Organisation, Site,
                     SiteMembership)

PASSWORD = 'isolated-credential-never-for-deployment'
FAILURE = {'error': 'Invalid username or password'}


class LoginFixtures:
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='cooldown-user', password=PASSWORD)
        self.organisation = Organisation.objects.create(name='Cooldown fixture', slug='cooldown-fixture')
        self.site = Site.objects.create(organisation=self.organisation, name='Cooldown', code='COOLDOWN')
        SiteMembership.objects.create(user=self.user, organisation=self.organisation,
                                      site=self.site, role='VIEWER')
        self.client = APIClient()

    def api_login(self, username=None, password=PASSWORD, client=None):
        return (client or self.client).post('/api/v1/auth/session', {
            'username': self.user.username if username is None else username,
            'password': password,
        }, format='json')

    def lock_account(self):
        for _ in range(5):
            response = self.api_login(password='wrong-fixture-password')
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json(), FAILURE)
        return LoginAttemptState.objects.get(user=self.user)


class LoginSecurityTests(LoginFixtures, TestCase):
    def test_shared_backend_is_the_only_configured_backend(self):
        self.assertEqual(settings.AUTHENTICATION_BACKENDS, ['mining_api.login_security.CooldownBackend'])

    def test_fifth_failure_starts_cooldown_and_attempts_do_not_extend_it(self):
        start = timezone.now()
        with patch('mining_api.login_security.timezone.now', return_value=start):
            state = self.lock_account()
        self.assertEqual(state.failed_attempts, 5)
        self.assertEqual(state.locked_until, start + COOLDOWN)
        for password in (PASSWORD, 'still-wrong'):
            response = self.api_login(password=password)
            self.assertEqual((response.status_code, response.json()), (401, FAILURE))
        state.refresh_from_db()
        self.assertEqual(state.locked_until, start + COOLDOWN)
        self.assertEqual(state.failed_attempts, 5)
        self.assertEqual(AuditEntry.objects.filter(action='LOGIN_LOCKED').count(), 1)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_exact_expiry_resets_before_counting_next_failure(self):
        state = self.lock_account()
        expiry = state.locked_until
        with patch('mining_api.login_security.timezone.now', return_value=expiry):
            response = self.api_login(password='wrong-after-expiry')
        self.assertEqual(response.status_code, 401)
        state.refresh_from_db()
        self.assertEqual(state.failed_attempts, 1)
        self.assertIsNone(state.locked_until)

    def test_correct_password_at_expiry_recovers_and_audits_once(self):
        state = self.lock_account()
        with patch('mining_api.login_security.timezone.now', return_value=state.locked_until):
            self.assertEqual(self.api_login().status_code, 200)
        state.refresh_from_db()
        self.assertEqual(state.failed_attempts, 0)
        self.assertIsNone(state.locked_until)
        self.assertEqual(AuditEntry.objects.filter(action='LOGIN_RECOVERED').count(), 1)
        self.assertEqual(self.api_login().status_code, 200)
        self.assertEqual(AuditEntry.objects.filter(action='LOGIN_RECOVERED').count(), 1)

    def test_success_clears_subthreshold_failures(self):
        self.api_login(password='wrong')
        self.assertEqual(self.api_login().status_code, 200)
        self.assertEqual(LoginAttemptState.objects.get(user=self.user).failed_attempts, 0)

    def test_unknown_inactive_access_denied_and_wrong_credentials_are_generic(self):
        unknown = self.api_login(username='absent')
        self.assertEqual((unknown.status_code, unknown.json()), (401, FAILURE))
        self.assertFalse(LoginAttemptState.objects.exists())
        self.assertEqual(self.api_login(password='wrong').json(), FAILURE)
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        inactive = self.api_login()
        self.assertEqual((inactive.status_code, inactive.json()), (401, FAILURE))
        self.assertEqual(LoginAttemptState.objects.get(user=self.user).failed_attempts, 2)
        self.user.is_active = True
        self.user.save(update_fields=['is_active'])
        SiteMembership.objects.filter(user=self.user).update(active=False)
        denied = self.api_login()
        self.assertEqual((denied.status_code, denied.json()), (401, FAILURE))
        # Valid credentials are not counted as a password failure.
        self.assertEqual(LoginAttemptState.objects.get(user=self.user).failed_attempts, 0)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get('/api/v1/nodes').status_code, 401)

    def test_api_and_actual_admin_login_accumulate_failures_together(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=['is_staff', 'is_superuser'])
        admin_client = Client()
        for _ in range(2):
            self.assertEqual(self.api_login(password='wrong').status_code, 401)
        for _ in range(3):
            response = admin_client.post(reverse('admin:login'), {
                'username': self.user.username, 'password': 'wrong', 'next': '/admin/',
            })
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
        state = LoginAttemptState.objects.get(user=self.user)
        self.assertEqual(state.failed_attempts, 5)
        self.assertIsNotNone(state.locked_until)
        response = admin_client.post(reverse('admin:login'), {
            'username': self.user.username, 'password': PASSWORD, 'next': '/admin/',
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', admin_client.session)
        blocked = self.api_login()
        self.assertEqual((blocked.status_code, blocked.json()), (401, FAILURE))
        with patch('mining_api.login_security.timezone.now', return_value=state.locked_until):
            response = admin_client.post(reverse('admin:login'), {
                'username': self.user.username, 'password': PASSWORD, 'next': '/admin/',
            })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(admin_client.session['_auth_user_id'], str(self.user.pk))

    def test_csrf_remains_required_for_api_admin_and_reset(self):
        api = APIClient(enforce_csrf_checks=True)
        self.assertEqual(self.api_login(client=api).status_code, 403)
        token = api.get('/api/v1/auth/csrf').json()['csrfToken']
        response = api.post('/api/v1/auth/session', {
            'username': self.user.username, 'password': PASSWORD,
        }, format='json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        admin_client = Client(enforce_csrf_checks=True)
        self.assertEqual(admin_client.post(reverse('admin:login'), {
            'username': self.user.username, 'password': PASSWORD,
        }).status_code, 403)
        root = get_user_model().objects.create_superuser(username='csrf-root', password=PASSWORD)
        admin_client.force_login(root)
        self.assertEqual(admin_client.post(reverse('admin:mining_api_loginattemptstate_changelist'), {
            'action': 'reset_cooldowns', '_selected_action': [self.user.pk],
        }).status_code, 403)

    def test_authorized_session_still_gets_403_for_forbidden_mutation(self):
        self.assertEqual(self.api_login().status_code, 200)
        # A VIEWER is authenticated but cannot administer site users.
        response = self.client.post('/api/v1/users', {'site': self.site.pk, 'username': 'forbidden'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(get_user_model().objects.filter(username='forbidden').exists())

    def test_superuser_admin_reset_is_explicit_audited_and_does_not_grant_access(self):
        self.lock_account()
        root = get_user_model().objects.create_superuser(username='reset-root', password=PASSWORD)
        admin_client = Client()
        admin_client.force_login(root)
        endpoint = reverse('admin:mining_api_loginattemptstate_changelist')
        self.assertEqual(admin_client.get(endpoint).status_code, 200)
        response = admin_client.post(endpoint, {
            'action': 'reset_cooldowns', '_selected_action': [str(self.user.pk)], 'index': '0',
        })
        self.assertEqual(response.status_code, 302)
        state = LoginAttemptState.objects.get(user=self.user)
        self.assertEqual(state.failed_attempts, 0)
        self.assertIsNone(state.locked_until)
        audit = AuditEntry.objects.get(action='LOGIN_COOLDOWN_RESET')
        self.assertEqual(audit.actor_user_id, root.pk)
        self.assertEqual(audit.entity_id, str(self.user.pk))
        self.assertEqual(audit.metadata, {})
        self.assertTrue(LogEntry.objects.filter(user=root, change_message='Reset login cooldown.').exists())
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.api_login().status_code, 200)

    def test_staff_cannot_reset_or_inspect_account_security(self):
        state = self.lock_account()
        staff = get_user_model().objects.create_user(username='staff-reset', password=PASSWORD, is_staff=True)
        SiteMembership.objects.create(user=staff, organisation=self.organisation, site=self.site, role='SITE_ADMIN')
        admin_client = Client()
        admin_client.force_login(staff)
        endpoint = reverse('admin:mining_api_loginattemptstate_changelist')
        self.assertEqual(admin_client.get(endpoint).status_code, 403)
        self.assertEqual(admin_client.post(endpoint, {
            'action': 'reset_cooldowns', '_selected_action': [self.user.pk],
        }).status_code, 403)
        with self.assertRaises(PermissionDenied):
            reset_login_cooldowns(staff, [self.user.pk])
        state.refresh_from_db()
        self.assertEqual(state.failed_attempts, 5)
        self.assertFalse(AuditEntry.objects.filter(action='LOGIN_COOLDOWN_RESET').exists())

    def test_malformed_credentials_do_not_create_state_or_leak_secrets(self):
        for username, password in (({}, PASSWORD), (self.user.username, {}), ('x' * 151, PASSWORD)):
            response = self.api_login(username=username, password=password)
            self.assertEqual((response.status_code, response.json()), (401, FAILURE))
        self.assertFalse(LoginAttemptState.objects.exists())
        self.lock_account()
        encoded = json.dumps(list(AuditEntry.objects.filter(action='LOGIN_LOCKED').values('actor', 'details', 'metadata')))
        self.assertNotIn(PASSWORD, encoded)
        self.assertNotIn('wrong-fixture-password', encoded)


class LoginConcurrencyTests(LoginFixtures, TransactionTestCase):
    def test_five_parallel_requests_count_atomically_on_separate_postgresql_connections(self):
        self.assertEqual(connection.vendor, 'postgresql', 'Concurrency evidence requires PostgreSQL.')
        barrier = Barrier(5)

        def fail_login():
            try:
                pids = set()

                def observe_connection(execute, sql, params, many, context):
                    if 'FOR UPDATE' in sql:
                        # Observe the actual login transaction's connection,
                        # including request-lifecycle connection recycling.
                        pids.add(context['connection'].connection.get_backend_pid())
                    return execute(sql, params, many, context)

                barrier.wait(timeout=15)
                with connection.execute_wrapper(observe_connection):
                    response = self.api_login(client=APIClient(), password='concurrent-wrong')
                self.assertEqual(len(pids), 1)
                return pids.pop(), response.status_code, response.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(fail_login) for _ in range(5)]
            outcomes = [future.result(timeout=30) for future in futures]
        self.assertEqual(len({pid for pid, _, _ in outcomes}), 5)
        self.assertTrue(all(status == 401 and body == FAILURE for _, status, body in outcomes))
        state = LoginAttemptState.objects.get(user=self.user)
        self.assertEqual(LoginAttemptState.objects.filter(user=self.user).count(), 1)
        self.assertEqual(state.failed_attempts, 5)
        self.assertGreater(state.locked_until, timezone.now())
        self.assertEqual(AuditEntry.objects.filter(action='LOGIN_LOCKED').count(), 1)
        self.assertIsNone(authenticate(username=self.user.username, password=PASSWORD))

    def test_admin_reset_waits_for_the_same_user_lock_as_login(self):
        self.assertEqual(connection.vendor, 'postgresql', 'Lock evidence requires PostgreSQL.')
        self.lock_account()
        root = get_user_model().objects.create_superuser(username='concurrent-reset-root', password=PASSWORD)
        started = Event()
        reset_pid = []

        def reset():
            try:
                actor = get_user_model().objects.get(pk=root.pk)
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute('SELECT pg_backend_pid()')
                    reset_pid.append(cursor.fetchone()[0])
                started.set()
                return reset_login_cooldowns(actor, [self.user.pk])
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                get_user_model().objects.select_for_update().get(pk=self.user.pk)
                future = pool.submit(reset)
                self.assertTrue(started.wait(timeout=5))
                deadline = time.monotonic() + 5
                blocked = False
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))', [reset_pid[0]])
                        blocked = cursor.fetchone()[0]
                    if blocked:
                        break
                    time.sleep(0.01)
                self.assertTrue(blocked, 'Reset must wait on the credential-authentication user lock.')
                self.assertFalse(future.done())
            self.assertEqual(future.result(timeout=15), [self.user.pk])
        self.assertEqual(LoginAttemptState.objects.get(user=self.user).failed_attempts, 0)
        self.assertEqual(AuditEntry.objects.filter(action='LOGIN_COOLDOWN_RESET').count(), 1)
