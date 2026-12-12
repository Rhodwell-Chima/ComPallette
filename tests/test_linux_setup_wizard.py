from base64 import b64encode
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.django.mining_api import setup_volumes
from tools.build_setup_kit import exported_image_config_ids
from tools.setup_wizard import linux
from tools.setup_wizard.kit import SetupError


def request(action, files):
    return {'action': action, 'files': {name: b64encode(value).decode('ascii') for name, value in files.items()}}


class LinuxHostTests(unittest.TestCase):
    def test_old_compose_cannot_run_linux_overlay(self):
        linux.validate_compose('v2.24.4')
        linux.validate_compose('v5.1.0-desktop.1')
        with self.assertRaises(SetupError):
            linux.validate_compose('2.24.3')

    @patch('tools.setup_wizard.usb.execute')
    def test_refuses_remote_context_and_rootless_engines(self, execute):
        execute.side_effect = ['outside', '"ssh://operator@example.internal"']
        with self.assertRaises(SetupError):
            linux.docker_command()
        execute.side_effect = ['default', '"unix:///var/run/docker.sock"', '["name=rootless"]']
        with self.assertRaises(SetupError):
            linux.docker_command()
        execute.side_effect = ['default', '"unix:///var/run/docker.sock"', '["name=selinux"]']
        self.assertEqual(linux.docker_command(), ['docker', '--context', 'default'])


class NamedVolumeTests(unittest.TestCase):
    def test_retry_preserves_existing_credentials(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in setup_volumes.OWNERS:
                (root / name).mkdir()
            worker = b'compallette-ingestion:$7$seed\n'
            first = dict.fromkeys(setup_volumes.SEED, b'test')
            first['broker/passwords'] = worker
            with patch.object(os, 'chown', create=True), patch.object(os, 'fchown', create=True):
                setup_volumes.seed(request('initialize', first), root)
                valid = worker + b'GW-TEST:$7$other\n'
                setup_volumes.seed(request('broker', {'broker/passwords': valid}), root)
                setup_volumes.seed(request('initialize', first), root)
                with self.assertRaises(ValueError):
                    setup_volumes.seed(request('broker', {'broker/passwords': b'GW-TEST:$7$other\n'}), root)
                with self.assertRaises(ValueError):
                    setup_volumes.seed(request('broker', {'../outside': valid}), root)
                self.assertEqual((root / 'broker/passwords').read_bytes(), valid)


class DockerArchiveTests(unittest.TestCase):
    def test_release_retains_the_classic_engine_image_id(self):
        tag = 'compallette-django:prepared'
        config = b'{"os":"linux"}'
        metadata = json.dumps([{'RepoTags': [tag], 'Config': 'config.json'}]).encode()
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'images.tar'
            with tarfile.open(path, 'w') as archive:
                for name, contents in [('manifest.json', metadata), ('config.json', config)]:
                    member = tarfile.TarInfo(name)
                    member.size = len(contents)
                    archive.addfile(member, BytesIO(contents))
            self.assertEqual(exported_image_config_ids(path, [tag]),
                             {tag: 'sha256:' + hashlib.sha256(config).hexdigest()})
            with self.assertRaises(ValueError):
                exported_image_config_ids(path, ['missing'])


if __name__ == '__main__':
    unittest.main()
