import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import PermissionDenied, ValidationError

from .device_trust import device_key, ensure_device_key


@override_settings(COMPALLETTE_INSTALLATION_ID='11111111-1111-4111-8111-111111111111')
class EnrollmentSecurityTests(SimpleTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        config = override_settings(COMPALLETTE_DEVICE_KEY_DIR=directory.name)
        config.enable()
        self.addCleanup(config.disable)

    def test_invalid_context_and_changed_secret_preserve_existing_file(self):
        ensure_device_key('SAFE', 1, 'ab' * 32)
        path = self.root / 'SAFE.json'
        original = path.read_bytes()
        for site, secret in [(2, None), (1, 'cd' * 32)]:
            with self.assertRaises(PermissionDenied):
                ensure_device_key('SAFE', site, secret)
            self.assertEqual(path.read_bytes(), original)

    def test_malformed_inputs_never_create_files(self):
        for secret in ['', ' ', 'ab' * 32 + ' ', ' ab' * 32, 123, 'zz' * 32]:
            with self.assertRaises(ValidationError):
                ensure_device_key('INVALID', 1, secret)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_reader_rejects_non_exact_hex_and_non_object(self):
        for data in [[], {'hardware_id': 'BAD', 'site_id': 1,
                          'installation_id': '11111111-1111-4111-8111-111111111111',
                          'key': ('ab ' * 32)}]:
            (self.root / 'BAD.json').write_text(json.dumps(data))
            with self.assertRaises(PermissionDenied):
                device_key('BAD', 1)

    def test_concurrent_creation_publishes_one_complete_private_key(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: ensure_device_key('RACE', 1), range(4)))
        self.assertTrue(all(key == results[0] for key in results))
        self.assertEqual(device_key('RACE', 1), results[0])
        self.assertEqual([p.name for p in self.root.iterdir()], ['RACE.json'])
