"""Settings and security-middleware checks; no database connection is required."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = {
    'SECRET_KEY': 'isolated-settings-fixture-key-with-over-fifty-characters-123456789',
    'DEBUG': '0', 'ALLOWED_HOSTS': 'cockpit.example.test',
    'CSRF_TRUSTED_ORIGINS': 'https://cockpit.example.test',
    'DB_HOST': 'database.invalid', 'DB_NAME': 'isolated_settings',
    'DB_USER': 'isolated_settings', 'DB_PASSWORD': 'isolated-fixture-only',
}


def load_settings(**changes):
    environment = {**PRODUCTION, **changes}
    environment = {key: value for key, value in environment.items() if value is not None}
    with patch.dict(os.environ, environment, clear=True):
        return runpy.run_path(str(ROOT / 'compallette' / 'settings.py'))


class DeploymentSettingsTests(unittest.TestCase):
    def test_postgresql_password_required_even_in_debug(self):
        for debug in ('0', '1'):
            for password in (None, '', '   '):
                with self.subTest(debug=debug, password_present=bool(password)), self.assertRaisesRegex(RuntimeError, 'DB_PASSWORD'):
                    load_settings(DEBUG=debug, DB_PASSWORD=password)

    def test_missing_host_cannot_silently_select_sqlite(self):
        for debug in ('0', '1'):
            with self.subTest(debug=debug), self.assertRaisesRegex(RuntimeError, 'DB_HOST'):
                load_settings(DEBUG=debug, DB_HOST=None)

    def test_sqlite_requires_both_explicit_local_flags(self):
        local = load_settings(DEBUG='1', DB_HOST=None, COMPALLETTE_ALLOW_SQLITE='1')
        self.assertEqual(local['DATABASES']['default']['ENGINE'], 'django.db.backends.sqlite3')
        with self.assertRaisesRegex(RuntimeError, 'DB_HOST'):
            load_settings(DB_HOST=None, COMPALLETTE_ALLOW_SQLITE='1')

    def test_production_requires_explicit_hosts_and_https_origins(self):
        for changes in ({'ALLOWED_HOSTS': None}, {'CSRF_TRUSTED_ORIGINS': ''},
                        {'CSRF_TRUSTED_ORIGINS': 'http://cockpit.example.test'}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                load_settings(**changes)

    def test_wildcard_hosts_and_cors_remain_forbidden(self):
        for changes in ({'ALLOWED_HOSTS': '*'}, {'CORS_ALLOW_ALL': '1'}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                load_settings(**changes)

    def test_production_enforces_https_secure_cookies_and_json(self):
        production = load_settings()
        for key in ('SECURE_SSL_REDIRECT', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE'):
            self.assertTrue(production[key], key)
        self.assertTrue(production['SESSION_COOKIE_HTTPONLY'])
        self.assertEqual(production['SESSION_COOKIE_SAMESITE'], 'Lax')
        self.assertEqual(production['REST_FRAMEWORK']['DEFAULT_RENDERER_CLASSES'], ['rest_framework.renderers.JSONRenderer'])
        with self.assertRaisesRegex(RuntimeError, 'HTTPS'):
            load_settings(USE_HTTPS='0')

    def test_local_development_preserves_http_and_browsable_api(self):
        local = load_settings(DEBUG='1')
        self.assertFalse(local['SESSION_COOKIE_SECURE'])
        self.assertFalse(local['SECURE_SSL_REDIRECT'])
        self.assertIn('rest_framework.renderers.BrowsableAPIRenderer', local['REST_FRAMEWORK']['DEFAULT_RENDERER_CLASSES'])

    def test_proxy_trust_is_opt_in_and_never_trusts_forwarded_host(self):
        self.assertIsNone(load_settings()['SECURE_PROXY_SSL_HEADER'])
        proxied = load_settings(COMPALLETTE_TRUST_PROXY='1')
        self.assertEqual(proxied['SECURE_PROXY_SSL_HEADER'], ('HTTP_X_FORWARDED_PROTO', 'https'))
        self.assertFalse(proxied['USE_X_FORWARDED_HOST'])

    def test_hsts_requires_explicit_rollout_after_https(self):
        self.assertEqual(load_settings()['SECURE_HSTS_SECONDS'], 0)
        enabled = load_settings(SECURE_HSTS_SECONDS='300')
        self.assertEqual(enabled['SECURE_HSTS_SECONDS'], 300)
        self.assertFalse(enabled['SECURE_HSTS_INCLUDE_SUBDOMAINS'])
        self.assertFalse(enabled['SECURE_HSTS_PRELOAD'])
        with self.assertRaisesRegex(RuntimeError, 'HSTS'):
            load_settings(SECURE_HSTS_SECONDS='-1')
        with self.assertRaisesRegex(RuntimeError, 'HSTS'):
            load_settings(DEBUG='1', USE_HTTPS='0', SECURE_HSTS_SECONDS='300')

    def test_actual_middleware_ignores_spoofed_scheme_until_proxy_opt_in(self):
        # Run actual Django middleware in clean subprocesses without opening DB.
        script = '''
import django
django.setup()
from django.http import HttpResponse
from django.middleware.security import SecurityMiddleware
from django.test import RequestFactory
middleware = SecurityMiddleware(lambda request: HttpResponse('ok'))
request = RequestFactory().get('/api/v1/auth/session', HTTP_HOST='cockpit.example.test', HTTP_X_FORWARDED_PROTO='https')
print(middleware(request).status_code)
health = RequestFactory().get('/health/', HTTP_HOST='cockpit.example.test')
assert middleware(health).status_code == 200
'''
        for trusted, expected in (('0', '301'), ('1', '200')):
            environment = {**os.environ, **PRODUCTION, 'DJANGO_SETTINGS_MODULE': 'compallette.settings',
                           'COMPALLETTE_TRUST_PROXY': trusted}
            result = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=environment,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)


if __name__ == '__main__':
    unittest.main()
