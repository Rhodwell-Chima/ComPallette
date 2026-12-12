import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from tools.setup_wizard.kit import FS_BYTES, SetupError, flash_parts
from tools.setup_wizard.usb import USB, allowed_fuses
from tools.setup_wizard.workflow import Workflow


def partition_table():
    rows = ((1, 2, 0x9000, 0x5000, b'nvs'), (1, 0, 0xe000, 0x2000, b'otadata'),
            (0, 16, 0x10000, 0x300000, b'app0'), (1, 0x82, 0x310000, FS_BYTES, b'spiffs'),
            (1, 3, 0x3f0000, 0x10000, b'coredump'))
    entries = b''.join(struct.pack('<HBBII16sI', 0x50aa, *row, 0) for row in rows)
    return entries + b'\xeb\xeb' + b'\xff' * 14 + hashlib.md5(entries, usedforsecurity=False).digest()


class FlashTests(unittest.TestCase):
    def test_partition_checksum_and_layout(self):
        good = partition_table()
        flash_parts(good)
        corrupt = good.replace(b'spiffs', b'ffatxx')
        with self.assertRaises(SetupError):
            flash_parts(corrupt)
        with self.assertRaises(SetupError):
            flash_parts(b'\xff' * 4096)

    def test_fuses_must_be_readable_and_disabled(self):
        names = ('ABS_DONE_0', 'ABS_DONE_1', 'FLASH_CRYPT_CNT')
        fields = {name: {'readable': True, 'raw_value': '0x00'} for name in names}
        self.assertTrue(allowed_fuses('esp32', fields))
        fields['FLASH_CRYPT_CNT']['raw_value'] = '0x01'
        self.assertFalse(allowed_fuses('esp32', fields))
        self.assertFalse(allowed_fuses('esp32s3', fields))

    def test_blank_inspection_stops_at_existing_partition_table(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            board = USB.__new__(USB)
            board.chip, board.port = 'esp32', 'COM1'
            board.kit = Mock(tools={'espefuse': 'espefuse'})
            names = ('ABS_DONE_0', 'ABS_DONE_1', 'FLASH_CRYPT_CNT')

            def execute_fuses(arguments, _message):
                fields = {name: {'readable': True, 'raw_value': '0x00'} for name in names}
                (stage / 'fuses.json').write_text(json.dumps(fields), encoding='utf-8')

            def flash_tool(*args, **kwargs):
                if args[0] == 'flash-id':
                    return 'Detected flash size: 4MB'
                args[-1].write_bytes(partition_table().ljust(4096, b'\xff'))

            board._flash_tool = Mock(side_effect=flash_tool)
            with patch('tools.setup_wizard.usb.execute', side_effect=execute_fuses):
                with self.assertRaisesRegex(SetupError, 'has a partition table'):
                    board.inspect_blank(stage)
            self.assertEqual(board._flash_tool.call_count, 2)
            self.assertEqual(list(stage.iterdir()), [])


class ResumeTests(unittest.TestCase):
    def make_workflow(self, stage, state):
        run = Workflow.__new__(Workflow)
        run.usb, run.report = Mock(), Mock()
        run.run, run.record = state, stage / 'journal.json'
        (stage / 'littlefs.bin').write_bytes(b'\xff' * FS_BYTES)
        return run

    def test_resume_verifies_and_does_not_rewrite(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            run = self.make_workflow(stage, {'flash_started': True})
            run.prepare_flash(stage)
            run.usb.flash.assert_called_once_with(stage / 'littlefs.bin', verify_only=True)
            self.assertTrue(json.loads(run.record.read_text())['flashed'])

    def test_partial_or_unknown_contents_never_get_rewritten(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            run = self.make_workflow(stage, {'flash_started': True})
            run.usb.flash.side_effect = SetupError('Verify failed')
            run.usb.inspect_blank.side_effect = SetupError('Existing data')
            with self.assertRaisesRegex(SetupError, 'Existing data'):
                run.prepare_flash(stage)
            run.usb.flash.assert_called_once_with(stage / 'littlefs.bin', verify_only=True)

    def test_finished_flash_has_no_write_even_after_bundle_cleanup(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            run = self.make_workflow(stage, {'flash_started': True, 'flashed': True})
            (stage / 'littlefs.bin').unlink()
            run.prepare_flash(stage)
            run.usb.flash.assert_not_called()

    def test_expired_assignment_reuses_its_original_backend_snapshot(self):
        with TemporaryDirectory() as folder:
            run = Workflow.__new__(Workflow)
            run.record = Path(folder) / 'journal.json'
            run.server = Mock()
            original = 'e26e84c1-23b4-4a29-8dc0-6eecc3362f81'
            retry = UUID('a1909ba0-2367-4700-8e32-8e00840eddb1')
            run.run = {'assignment': {'operation_id': original}}
            reads = Mock(side_effect=[
                {'commands': [{'id': original, 'state': 'EXPIRED', 'can_retry_provisioning': True}]},
                {'commands': []},
                {'commands': [{'id': str(retry), 'state': 'DEVICE_CONFIRMED'}]},
            ])
            with patch('tools.setup_wizard.workflow.uuid4', return_value=retry):
                run.commission(reads, 9, 'anchor', 'ANCHOR-01', 7, 'PORTAL')
            run.server.cockpit.request.assert_called_once_with('/api/v1/commands', {
                'operation_id': str(retry), 'retry_command_id': original, 'kind': 'PROVISION', 'gateway_id': 9,
            })


if __name__ == '__main__':
    unittest.main()
