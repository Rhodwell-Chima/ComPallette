import unittest
from unittest.mock import Mock, patch

from tools import softap_qr_viewer as viewer


SSID_LINE = b"  |-- SoftAP SSID    : Compallette-Setup-ABC123\n"
PASSWORD_LINE = b"  |-- Setup Password : Test1234AbCd (temporary; shown only on serial)\n"
URL_LINE = b"  |-- Portal URL     : http://192.168.4.1\r\n"
HEADER = viewer.PORTAL_HEADER.encode("ascii") + b"\r\n"
CREDENTIALS = viewer.Credentials("Compallette-Setup-ABC123", "Test1234AbCd")


class PortalResponseTests(unittest.TestCase):
    def test_accepts_complete_block_with_interleaved_logs_and_split_reads(self):
        parser = viewer.PortalResponse()
        response = HEADER + SSID_LINE + b"I (50) CP_SENSOR: Ready\r\n" + PASSWORD_LINE + URL_LINE
        events = [event for byte in response for event in parser.feed(bytes([byte]))]
        self.assertEqual(events, [CREDENTIALS])

    def test_never_combines_fields_from_separate_blocks(self):
        parser = viewer.PortalResponse()
        self.assertEqual(list(parser.feed(SSID_LINE + HEADER + SSID_LINE)), [])
        self.assertEqual(list(parser.feed(HEADER + PASSWORD_LINE + URL_LINE)), [])

    def test_rejects_missing_password_and_invalid_portal_url(self):
        parser = viewer.PortalResponse()
        self.assertEqual(list(parser.feed(HEADER + SSID_LINE + URL_LINE)), [])
        wrong_url = URL_LINE.replace(b"192.168.4.1", b"192.168.4.2")
        self.assertEqual(list(parser.feed(HEADER + SSID_LINE + PASSWORD_LINE + wrong_url)), [])

    def test_inactive_and_restart_discard_pending_credentials(self):
        for signal, outcome in (
            (b"[CLI] Captive portal is not active. Run 'setup'\n", "inactive"),
            (b"\x1b[0;32mI (5) CP_BOOT: Firmware starting; reset_reason=1\x1b[0m\n", "restart"),
        ):
            with self.subTest(outcome=outcome):
                parser = viewer.PortalResponse()
                self.assertEqual(list(parser.feed(HEADER + SSID_LINE + signal + PASSWORD_LINE + URL_LINE)),
                                 [outcome])

    def test_recovers_after_overlong_serial_line(self):
        parser = viewer.PortalResponse()
        response = b"x" * 600 + HEADER + SSID_LINE + PASSWORD_LINE + URL_LINE
        self.assertEqual(list(parser.feed(response)), [])
        self.assertEqual(list(parser.feed(HEADER + SSID_LINE + PASSWORD_LINE + URL_LINE)), [CREDENTIALS])

    def test_wifi_payload_escapes_reserved_characters(self):
        credentials = viewer.Credentials('q;",x:', r'ab\c')
        self.assertEqual(viewer.wifi_payload(credentials), r'WIFI:T:WPA;S:q\;\"\,x\:;P:ab\\c;;')
        self.assertNotIn(credentials.password, repr(credentials))


class ViewerSerialTests(unittest.TestCase):
    def setUp(self):
        self.app = viewer.SetupViewer.__new__(viewer.SetupViewer)
        self.app.root = Mock()
        self.app.connection = Mock()
        self.app.serial = Mock(SerialException=OSError)
        self.app.parser = viewer.PortalResponse()
        self.app.clear_qr = Mock()
        self.app.show_qr = Mock()
        self.app.request_until = 15
        self.app.next_query = 10

    @patch.object(viewer, "monotonic", return_value=11)
    def test_queries_only_portal_and_displays_response(self, _clock):
        self.app.connection.read.return_value = HEADER + SSID_LINE + PASSWORD_LINE + URL_LINE
        self.app.poll()
        self.app.connection.write.assert_called_once_with(b"portal\n")
        self.app.show_qr.assert_called_once_with(CREDENTIALS)
        self.assertIsNone(self.app.request_until)

    @patch.object(viewer, "monotonic", return_value=15)
    def test_incomplete_response_clears_qr_on_timeout(self, _clock):
        self.app.connection.read.return_value = HEADER + SSID_LINE
        self.app.poll()
        self.app.connection.write.assert_not_called()
        self.app.show_qr.assert_not_called()
        self.app.clear_qr.assert_called_once()
        self.assertIsNone(self.app.request_until)

    @patch.object(viewer, "monotonic", return_value=11)
    def test_disconnect_clears_qr_and_drops_connection(self, _clock):
        self.app.connection.read.side_effect = OSError
        self.app.poll()
        self.assertIsNone(self.app.connection)
        self.app.clear_qr.assert_called_once()


if __name__ == "__main__":
    unittest.main()
