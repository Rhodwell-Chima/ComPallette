"""Offline tests only: synthetic files, no device/runtime/network/subprocess I/O."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import inspect_priority_archive as inspector


INSTALLATION = "11111111-1111-4111-8111-111111111111"
FOREIGN = "22222222-2222-4222-8222-222222222222"
SECRET = "PRIVATE-PAYLOAD-AND-KEY-MUST-NOT-APPEAR"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode_record(wire, installation=INSTALLATION, key=None, body_digest=None, event_type=3):
    """Independent fixture serialization transcribed from PriorityStore::encode.

    Fixed arrays are 37/65/65/65 bytes, length uint16 little endian. SHA-256
    covers prefix + type + exact wire, excluding the checksum array itself.
    No HMAC is involved in this format.
    """
    key = key or digest(b"fixture-logical-identity")
    body_digest = body_digest or digest(wire)
    prefix = (b"CPQ1" + len(wire).to_bytes(2, "little") + installation.encode("ascii") + b"\0" +
              key.encode("ascii") + b"\0" + body_digest.encode("ascii") + b"\0")
    checksum = digest(prefix + bytes([event_type]) + wire).encode("ascii")
    return prefix + checksum + b"\0" + bytes([event_type]) + wire, key


def event_record(installation=INSTALLATION, sender="TEST-1", seq=17, kind="ALERT", extra=None):
    body = {"installation_id": installation, "sender": sender, "seq": seq,
            "type": kind, "hardware_id": "ABC123", "private": SECRET}
    body.update(extra or {})
    signed = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    wire = json.dumps({"ver": 3, "signed_body": signed, "mac": SECRET},
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    key = digest(f"{installation}|{sender}|{kind}|{seq}".encode("utf-8"))
    return encode_record(wire, installation, key, digest(signed.encode("utf-8")),
                         {"ALERT": 3, "LOCAL_ACK": 4}[kind])


def checksum_again(record):
    return record[:173] + digest(record[:173] + record[238:]).encode() + b"\0" + record[238:]


class ArchiveInspectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "archive"
        self.priority = self.root / "priority"
        self.priority.mkdir(parents=True)
        for owner, name in ((subprocess, "run"), (subprocess, "Popen"),
                            (os, "system"), (socket, "socket")):
            self.enterContext(patch.object(owner, name, side_effect=AssertionError("External I/O forbidden")))

    def put(self, record, key, directory=None, suffix=".evt"):
        directory = directory or self.priority
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (key + suffix)
        path.write_bytes(record)
        return path

    def snapshot(self):
        result = {}
        for path in self.root.rglob("*"):
            info = path.lstat()
            if stat.S_ISREG(info.st_mode):
                result[path.relative_to(self.root).as_posix()] = (
                    path.read_bytes(), info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        return result

    def inspect(self, **kwargs):
        before = self.snapshot()
        try:
            return inspector.inspect_archive(self.root, INSTALLATION, **kwargs)
        finally:
            self.assertEqual(self.snapshot(), before, "Inspector changed input bytes or file metadata")

    def test_known_native_maximum_frame_fixture(self):
        # Exact maximumFrame()/identity(1) from test_priority_store_crypto.cpp:
        # UTF-8 cafe, literal escaped quotes/newline/backslashes, then x padding.
        prefix = bytes.fromhex("7b2266697874757265223a22636166c3a9205c2271756f7465645c22205c6e205c5c20")
        wire = prefix + b"x" * (2048 - len(prefix) - 2) + b'"}'
        key = "dcac8364cb35855ecd4bf1c7d089e3894bf5ce13951a9308ad8015909aebbfa4"
        body = "81a684798e3920090c3a3034e3b26c0456b555fef2b3ac2f1b5e664a6b558114"
        record, _ = encode_record(wire, key=key, body_digest=body)
        self.assertEqual(len(record), 2287)
        self.assertEqual(record[173:238],
                         b"2bb6111200d3b2f322ef4d43e21c14c267e230ae712eb0120e61772c2c3c338b\0")
        self.assertEqual(digest(record), "7adb9ab7c477a5b4e9ea5a71a24ab32023cbb6ed9aa93f925c368a5107225aa4")
        self.put(record, key)
        report = self.inspect()
        item = report["records"][0]
        self.assertEqual(item["classification"], "committed")
        self.assertTrue(item["storage_valid"])
        self.assertEqual(item["wire_sha256"], body)
        self.assertEqual(item["event_consistency"]["status"], "UNAVAILABLE")
        self.assertEqual(report["status"], "REVIEW_REQUIRED")  # Native wire is opaque, not signed v3.

    def test_signed_body_consistency_is_not_authentication_or_custody(self):
        record, key = event_record(sender="café-1")
        self.put(record, key)
        report = self.inspect()
        self.assertEqual(report["status"], "CLEAN")
        self.assertEqual(report["authentication"], "NOT_VERIFIED")
        self.assertEqual(report["sequence_high_water_custody"]["status"], "UNKNOWN")
        self.assertEqual(report["device_acquisition_complete"], "UNKNOWN")
        self.assertEqual(report["records"][0]["event_consistency"]["sequence"], 17)
        serialized = json.dumps(report)
        for private in (SECRET, "café-1", "signed_body\"", "mac\""):
            self.assertNotIn(private, serialized)
        self.assertNotIn(str(self.root), serialized)

    def test_local_ack_numeric_type(self):
        record, key = event_record(kind="LOCAL_ACK")
        self.put(record, key)
        item = self.inspect()["records"][0]
        self.assertEqual(item["event_type"], 4)
        self.assertEqual(item["event_consistency"]["status"], "CONSISTENT")

    def test_malformed_truncated_and_tampered_records(self):
        valid, key = event_record()
        cases = {
            "empty": b"", "short": b"CPQ1", "magic": b"XXXX" + valid[4:],
            "truncated": valid[:-1], "extra": valid + b"x",
            "zero_length": valid[:4] + b"\0\0" + valid[6:],
            "too_long_length": valid[:4] + (2049).to_bytes(2, "little") + valid[6:],
            "wire_tamper": valid[:-1] + bytes([valid[-1] ^ 1]),
            "metadata_tamper": valid[:50] + b"a" + valid[51:],
            "key_terminator": valid[:107] + b"x" + valid[108:],
            "checksum_terminator": valid[:237] + b"x" + valid[238:],
            "zero_type": checksum_again(valid[:238] + b"\0" + valid[239:]),
            "uppercase_digest": checksum_again(valid[:43] + b"A" * 64 + valid[107:]),
            "embedded_nul": checksum_again(valid[:70] + b"\0" + valid[71:]),
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                self.put(data, key, self.root / name / "priority")
        report = self.inspect()
        self.assertEqual(report["counts"], {"corrupt": len(cases)})
        self.assertTrue(all(not item["storage_valid"] for item in report["records"]))

    def test_oversize_is_not_opened_or_hashed(self):
        key = "a" * 64
        self.put(b"x" * (inspector.MAX_RECORD_BYTES + 1), key)
        with patch.object(inspector.os, "open", side_effect=AssertionError("Oversize must not open")):
            item = self.inspect()["records"][0]
        self.assertEqual(item["reason"], "oversize_not_read")
        self.assertIsNone(item["file_sha256"])

    def test_bounded_read_size(self):
        record, key = event_record()
        self.put(record, key)
        original = inspector.os.fdopen
        sizes = []

        class Reader:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.stream.close()

            def fileno(self):
                return self.stream.fileno()

            def read(self, size):
                sizes.append(size)
                return self.stream.read(size)

        with patch.object(inspector.os, "fdopen", side_effect=lambda *a: Reader(original(*a))):
            self.inspect()
        self.assertEqual(sizes, [2288])

    def test_temp_valid_truncated_foreign_and_numbered_are_preserved(self):
        valid, key = event_record()
        foreign, foreign_key = event_record(installation=FOREIGN)
        self.put(valid, key, suffix=".tmp")
        self.put(valid, key, suffix=".1.tmp")
        self.put(valid[:100], key, suffix=".2.tmp")
        self.put(foreign, foreign_key, suffix=".tmp")
        report = self.inspect()
        self.assertEqual(report["counts"], {"temporary": 4})
        self.assertEqual(sum(item["storage_valid"] for item in report["records"]), 3)
        self.assertTrue(any(item.get("installation_matches") is False for item in report["records"]))
        self.assertEqual(report["status"], "REVIEW_REQUIRED")

    def test_foreign_committed_record(self):
        record, key = event_record(installation=FOREIGN)
        self.put(record, key)
        report = self.inspect()
        self.assertEqual(report["counts"], {"foreign": 1})
        self.assertEqual(report["records"][0]["installation_id"], FOREIGN)
        self.assertEqual(report["sequence_high_water_custody"]["status"], "UNKNOWN")

    def test_committed_path_key_mismatch(self):
        record, _ = event_record()
        self.put(record, "a" * 64)
        item = self.inspect()["records"][0]
        self.assertEqual(item["classification"], "corrupt")
        self.assertTrue(item["storage_valid"])
        self.assertEqual(item["reason"], "path_key_mismatch")

    def test_identical_copies_across_gateway_wearable_and_temp(self):
        record, key = event_record()
        self.put(record, key, self.root / "gateway" / "priority")
        self.put(record, key, self.root / "wearable" / "priority")
        report = self.inspect()
        self.assertEqual(report["status"], "CLEAN")
        self.assertEqual(report["reconciliation"][0]["status"], "IDENTICAL_COPIES")
        self.assertEqual(report["reconciliation"][0]["copies"], 2)
        self.put(record, key, suffix=".tmp")
        self.assertEqual(self.inspect()["reconciliation"][0]["copies"], 3)

    def test_same_identity_different_payload_is_conflict(self):
        first, key = event_record(extra={"private": "first"})
        second, same = event_record(extra={"private": "second"})
        self.assertEqual(key, same)
        self.put(first, key, self.root / "gateway" / "priority")
        self.put(second, key, self.root / "wearable" / "priority")
        report = self.inspect()
        self.assertEqual(report["status"], "REVIEW_REQUIRED")
        self.assertEqual(report["reconciliation"][0]["status"], "CONFLICT")

    def test_checksum_valid_but_body_or_identity_mismatch(self):
        valid, key = event_record()
        for name, record in {
            "body": valid[:108] + b"a" * 64 + valid[172:],
            "type": valid[:238] + b"\4" + valid[239:],
            "key": valid[:43] + b"b" * 64 + valid[107:],
        }.items():
            record = checksum_again(record)
            path_key = "b" * 64 if name == "key" else key
            self.put(record, path_key, self.root / name / "priority")
        report = self.inspect()
        self.assertTrue(all(item["storage_valid"] for item in report["records"]))
        self.assertTrue(all(item["event_consistency"]["status"] == "MISMATCH" for item in report["records"]))

    def test_ambiguous_or_invalid_wire_json_is_unavailable(self):
        signed = '{"installation_id":"' + INSTALLATION + '","sender":"TEST-1","seq":17,"type":"ALERT"}'
        wires = [b"not json", b"[1]", b'{"ver":3,"ver":3}',
                 json.dumps({"ver": 3, "signed_body": signed[:-1] + ',"seq":18}'}).encode(),
                 json.dumps({"ver": 3, "signed_body": signed.replace('17', 'true')}).encode(),
                 b'[' * 1800 + b']' * 10, b'\xff',
                 b'{"ver":NaN}', b'{"ver":3,"signed_body":"\\ud800"}']
        for index, wire in enumerate(wires):
            record, key = encode_record(wire, key=digest(str(index).encode()))
            self.put(record, key)
        report = self.inspect()
        self.assertTrue(all(item["storage_valid"] for item in report["records"]))
        self.assertTrue(all(item["event_consistency"]["status"] == "UNAVAILABLE" for item in report["records"]))

    def test_unrecognized_and_trust_files_are_never_read_or_echoed(self):
        (self.root / "device-trust.json").write_text(SECRET)
        (self.priority / (SECRET + ".json")).write_text(SECRET)
        with patch.object(inspector, "_read_bounded", side_effect=AssertionError("Must not read secrets")):
            report = self.inspect()
        self.assertEqual(report["outside_priority_files_not_read"], 1)
        self.assertEqual(report["counts"], {"unrecognized": 1})
        self.assertNotIn(SECRET, json.dumps(report))

    def test_non_uuid_storage_owner_is_not_echoed(self):
        owner = "s" * 36  # Production valid() checks length, not UUID syntax.
        record, key = encode_record(b"opaque", installation=owner)
        self.put(record, key)
        report = self.inspect()
        self.assertTrue(report["records"][0]["storage_valid"])
        self.assertIsNone(report["records"][0]["installation_id"])
        self.assertNotIn(owner, json.dumps(report))

    def test_sequence_custody_requires_explicit_evidence_and_detects_rollback(self):
        record, key = event_record(seq=257)
        self.put(record, key)
        self.assertEqual(self.inspect()["sequence_high_water_custody"]["status"], "UNKNOWN")
        path = self.root / "custody.json"
        evidence = {"installation_id": INSTALLATION, "devices": [
            {"hardware_id": "ABC123", "reserved_through": 256, "source_sha256": "a" * 64}]}
        path.write_text(json.dumps(evidence))
        report = self.inspect(sequence_high_water_evidence=path)
        custody = report["sequence_high_water_custody"]
        self.assertEqual(custody["status"], "SUPPLIED_UNVERIFIED")
        self.assertTrue(custody["devices"][0]["below_observed_sequence"])
        self.assertEqual(report["status"], "REVIEW_REQUIRED")
        evidence["devices"][0]["reserved_through"] = 512
        path.write_text(json.dumps(evidence))
        self.assertFalse(self.inspect(sequence_high_water_evidence=path)["sequence_high_water_custody"]
                         ["devices"][0]["below_observed_sequence"])

    def test_custody_evidence_for_one_device_does_not_invent_another(self):
        record, key = event_record()
        self.put(record, key)
        path = self.root / "custody.json"
        path.write_text(json.dumps({"installation_id": INSTALLATION, "devices": [
            {"hardware_id": "DEF456", "reserved_through": 512, "source_sha256": "a" * 64}]}))
        custody = self.inspect(sequence_high_water_evidence=path)["sequence_high_water_custody"]
        self.assertEqual(custody["status"], "PARTIAL")
        devices = {item["hardware_id"]: item for item in custody["devices"]}
        self.assertEqual(devices["ABC123"]["status"], "UNKNOWN")
        self.assertIsNone(devices["ABC123"]["reserved_through"])
        self.assertIsNone(devices["DEF456"]["observed_max_sequence"])

    def test_foreign_record_cannot_satisfy_expected_installation_custody(self):
        record, key = event_record(installation=FOREIGN, seq=999)
        self.put(record, key)
        path = self.root / "custody.json"
        path.write_text(json.dumps({"installation_id": INSTALLATION, "devices": [
            {"hardware_id": "ABC123", "reserved_through": 256, "source_sha256": "a" * 64}]}))
        custody = self.inspect(sequence_high_water_evidence=path)["sequence_high_water_custody"]
        self.assertIsNone(custody["devices"][0]["observed_max_sequence"])
        self.assertFalse(custody["devices"][0]["below_observed_sequence"])

    def test_network_device_paths_refused_before_filesystem_calls(self):
        with patch.object(Path, "lstat", side_effect=AssertionError("Remote path touched")):
            for path in (r"\\server\share\priority", "//server/share/priority", r"\\.\PhysicalDrive0"):
                with self.subTest(path=path), self.assertRaisesRegex(
                        inspector.InspectionRefused, "network_or_device_path"):
                    inspector.inspect_archive(path, INSTALLATION)

    def test_storage_checks_non_ascii_installation_as_opaque_bytes(self):
        record, key = encode_record(b"opaque")
        record = checksum_again(record[:6] + b"\xff" * 36 + record[42:])
        self.put(record, key)
        item = self.inspect()["records"][0]
        self.assertTrue(item["storage_valid"])
        self.assertEqual(item["classification"], "foreign")
        self.assertEqual(item["installation_sha256"], digest(b"\xff" * 36))
        self.assertIsNone(item["installation_id"])

    def test_invalid_custody_is_refused_without_disclosing_content(self):
        path = self.root / "custody.json"
        base = {"hardware_id": "ABC123", "reserved_through": 256, "source_sha256": "a" * 64}
        cases = [b"x" * (65536 + 1), SECRET.encode(), b'{"devices":[],"devices":[]}',
                 json.dumps({"installation_id": FOREIGN, "devices": [base]}).encode(),
                 json.dumps({"installation_id": INSTALLATION, "devices": [base, base]}).encode(),
                 json.dumps({"installation_id": INSTALLATION, "devices": [dict(base, reserved_through=True)]}).encode(),
                 json.dumps({"installation_id": INSTALLATION, "devices": [dict(base, raw_key=SECRET)]}).encode()]
        for data in cases:
            path.write_bytes(data)
            with self.subTest(size=len(data)):
                with self.assertRaises(ValueError):
                    self.inspect(sequence_high_water_evidence=path)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    code = inspector.main([str(self.root), "--expected-installation", INSTALLATION,
                                           "--sequence-high-water-evidence", str(path)])
                self.assertEqual(code, 2)
                self.assertNotIn(SECRET, output.getvalue())

    def test_parent_traversal_and_wrong_roots_refused(self):
        for path in (self.root / ".." / "archive", self.root / "missing"):
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                inspector.inspect_archive(path, INSTALLATION)
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(inspector.InspectionRefused, "no_priority_directory"):
            inspector.inspect_archive(empty, INSTALLATION)

    def test_links_reparse_and_special_files_refused_before_reads(self):
        linked = SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0)
        junction = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        for info in (linked, junction):
            self.assertTrue(inspector._linked(info))
            child = SimpleNamespace(name="untrusted", stat=lambda **kwargs: info)
            scan = unittest.mock.MagicMock()
            scan.__enter__.return_value = iter([child])
            with patch.object(inspector.os, "scandir", return_value=scan):
                with patch.object(inspector, "_read_bounded", side_effect=AssertionError("Link opened")):
                    with self.assertRaisesRegex(inspector.InspectionRefused, "symlink_or_reparse"):
                        inspector.inspect_archive(self.root, INSTALLATION)
        with self.assertRaises(inspector.InspectionRefused):
            inspector._regular(SimpleNamespace(st_mode=stat.S_IFIFO, st_file_attributes=0, st_nlink=1))

    def test_linked_ancestor_is_refused_without_resolving_it(self):
        original = Path.lstat

        def linked_parent(path):
            if path == self.root.parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return original(path)

        with patch.object(Path, "lstat", linked_parent):
            with self.assertRaisesRegex(inspector.InspectionRefused, "symlink_or_reparse"):
                inspector.inspect_archive(self.root, INSTALLATION)

    def test_hardlink_refused(self):
        record, key = event_record()
        path = self.put(record, key)
        alias = self.root / "alias"
        try:
            os.link(path, alias)
        except PermissionError:
            # Windows sandbox denies hardlink creation. Still exercise the real
            # traversal/refusal using the OS metadata of a multiply linked file.
            original = Path.lstat

            def multiply_linked(candidate):
                info = original(candidate)
                if candidate == path:
                    return SimpleNamespace(st_mode=info.st_mode, st_nlink=2, st_file_attributes=0)
                return info

            with patch.object(Path, "lstat", multiply_linked):
                with self.assertRaisesRegex(inspector.InspectionRefused, "linked_or_nonregular"):
                    inspector.inspect_archive(self.root, INSTALLATION)
            self.assertEqual(path.read_bytes(), record)
        else:
            with self.assertRaisesRegex(inspector.InspectionRefused, "linked_or_nonregular"):
                self.inspect()

    def test_detects_change_between_inventory_and_read(self):
        record, key = event_record()
        path = self.put(record, key)
        original = inspector._scan

        def changing(root):
            result = original(root)
            path.write_bytes(record + b"changed")
            return result

        with patch.object(inspector, "_scan", side_effect=changing):
            with self.assertRaisesRegex(inspector.InspectionRefused, "input_changed"):
                inspector.inspect_archive(self.root, INSTALLATION)

    def test_entry_record_and_depth_bounds_refuse_incomplete_inventory(self):
        record, key = event_record()
        self.put(record, key)
        for constant, value in (("MAX_ENTRIES", 1), ("MAX_RECORDS", 0), ("MAX_DEPTH", 0)):
            with self.subTest(limit=constant), patch.object(inspector, constant, value):
                with self.assertRaises(inspector.InspectionRefused):
                    self.inspect()

    def test_cli_json_exit_codes_and_read_only_opens(self):
        record, key = event_record()
        self.put(record, key)
        original = os.open
        modes = []

        def reading_only(path, flags, *args, **kwargs):
            modes.append(flags)
            self.assertFalse(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            return original(path, flags, *args, **kwargs)

        output = io.StringIO()
        with patch.object(inspector.os, "open", side_effect=reading_only), contextlib.redirect_stdout(output):
            self.assertEqual(inspector.main([str(self.root), "--expected-installation", INSTALLATION]), 0)
        self.assertTrue(modes)
        self.assertEqual(json.loads(output.getvalue())["status"], "CLEAN")
        self.assertNotIn(SECRET, output.getvalue())
        self.put(b"bad", "a" * 64)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(inspector.main([str(self.root), "--expected-installation", INSTALLATION]), 1)
            self.assertEqual(inspector.main([str(self.root), "--expected-installation", "invalid"]), 2)


if __name__ == "__main__":
    unittest.main()
