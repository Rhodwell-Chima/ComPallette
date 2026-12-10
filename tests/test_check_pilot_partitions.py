"""Stdlib-only static audit tests; no hardware or installed packages required."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import check_pilot_partitions as audit


SOURCE = '''
constexpr const char* PartitionLabel = "spiffs";
bool LittleFsPriorityStorage::begin() {
  return LittleFS.begin(false, MountPath, 10, PartitionLabel);
}
'''
CAPACITY_SOURCE = '''
constexpr size_t WorkingMargin = 16 * 1024;
bool PriorityStore::capacityReady() const {
  return total >= limit * 4096 + ReserveBytes + 2 * WorkingMargin
    && total - used >= ReserveBytes;
}
'''
CAPACITY_HEADER = 'constexpr size_t MaxFrameBytes = 2048, MaxEvents = 120, ReserveBytes = 128 * 1024;'
VALID = '''# Name, Type, SubType, Offset, Size, Flags
nvs, data, nvs, 0x9000, 20K,
otadata, data, ota, 0xe000, 8K,
app0, app, ota_0, 0x10000, 3M,
spiffs, data, spiffs, 0x310000, 0xE0000,
coredump, data, coredump, 0x3f0000, 64K,
'''
FEATHER = '''# Generated Feather layout
nvs, data, nvs, 0x9000, 20K,
otadata, data, ota, 0xe000, 8K,
ota_0, app, ota_0, 0x10000, 2816K,
uf2, app, factory, 0x2d0000, 256K,
ffat, data, fat, 0x310000, 960K,
'''


class PartitionAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write(audit.SOURCE, SOURCE)
        self.write(audit.CAPACITY_SOURCE, CAPACITY_SOURCE)
        self.write(audit.CAPACITY_HEADER, CAPACITY_HEADER)
        for profile in audit.PROFILES:
            self.csv_path(profile).parent.mkdir(parents=True)
            self.csv_path(profile).write_text(VALID, encoding="utf-8")

    def write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")

    def csv_path(self, profile="esp32"):
        return self.root / f"build/pilot-baseline-{profile}/partitions.csv"

    def result(self, contents):
        self.csv_path().write_text(contents, encoding="utf-8")
        return audit.audit(self.root)["profiles"][0]

    def test_valid_profiles_and_real_byte_sizes(self):
        report = audit.audit(self.root)
        self.assertEqual(report["exit_status"], 0)
        self.assertEqual(report["source"]["requested_label"], "spiffs")
        for result in report["profiles"]:
            self.assertEqual(result["status"], "STATIC_PASS")
            self.assertTrue(result["compatible"])
            self.assertEqual(result["selected_partition_bytes"], 917504)
            self.assertEqual(result["partitions"][3]["size_kib"], 896)
        self.assertIn("no physical hardware verification", report["limits"])
        self.assertIn("filesystem overhead", report["limits"])
        self.assertIn("capacityReady()", report["limits"])

    def test_feather_label_mismatch_despite_large_fat_partition(self):
        self.csv_path("feather").write_text(FEATHER, encoding="utf-8")
        report = audit.audit(self.root)
        self.assertEqual(report["exit_status"], 1)
        result = report["profiles"][2]
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["compatible"])
        self.assertIsNone(result["selected_partition_bytes"])
        self.assertIn("label 'spiffs' is missing", result["reasons"][0])
        self.assertEqual(result["partitions"][-1]["size_bytes"], 983040)
        self.assertIsNone(result["lower_bound_budgets"]["gateway"]["fits_selected_partition"])

    def test_subtype_and_type_are_checked_not_just_name(self):
        for kind, subtype in (("data", "fat"), ("data", "nvs"), ("app", "factory")):
            with self.subTest(kind=kind, subtype=subtype):
                result = self.result(f"spiffs,{kind},{subtype},0x10000,512K\n")
                self.assertFalse(result["compatible"])
                self.assertIn("must be data", result["reasons"][0])
        for kind, subtype in (("data", "littlefs"), ("0x01", "0x82"), ("1", "131")):
            with self.subTest(kind=kind, subtype=subtype):
                self.assertEqual(self.result(f"spiffs,{kind},{subtype},0x10000,768K\n")["status"],
                                 "STATIC_PASS")

    def test_binary_units_hex_decimal_and_comments(self):
        for value, expected in (("960K", 983040), ("0xE0000", 917504),
                                ("917504", 917504), ("1M", 1048576),
                                ("2m", 2097152), ("8k", 8192), ("0x10K", 16384)):
            with self.subTest(value=value):
                self.assertEqual(audit.number(value), expected)
        result = self.result("\n# ignored\nspiffs,data,spiffs,65536,768K # inline\n")
        self.assertEqual(result["status"], "STATIC_PASS")

    def test_invalid_csvs_fail_closed_with_reasons(self):
        invalid = (
            ("", "1..95"),
            ("name,type", "fields"),
            ('"unterminated,data,spiffs,0x10000,512K', "line 1"),
            ("spiffs,data,spiffs,,512K", "missing byte quantity"),
            ("spiffs,data,spiffs,0x10000,0", "size is zero"),
            ("spiffs,data,spiffs,0x10000,-1", "byte quantity"),
            ("spiffs,data,spiffs,0x10000,1MB", "byte quantity"),
            ("spiffs,data,typo,0x10000,512K", "byte quantity"),
            ("spiffs,garbage,spiffs,0x10000,512K", "byte quantity"),
            ("spiffs,data,spiffs,0x10000,512K,unknown", "flag"),
            ("spiffs,data,spiffs,0x10000,512K,,extra", "fields"),
            ("spiffs,data,spiffs,0x10001,512K", "misaligned"),
            ("spiffs,data,spiffs,0x8000,512K", "reserved"),
            ("spiffs,data,spiffs,0x10000,0xffffffff", "overflows"),
            ("spiffs,data,spiffs,0x10000,512K\nspiffs,data,spiffs,0x90000,512K", "duplicate"),
            ("later,data,nvs,0x90000,16K\nspiffs,data,spiffs,0x10000,512K", "ascending"),
        )
        for contents, reason in invalid:
            with self.subTest(contents=contents):
                result = self.result(contents)
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIn(reason, " ".join(result["reasons"]))

    def test_malformed_input_content_is_not_echoed_in_shared_report(self):
        private_marker = "private-input-content-" + "f" * 64
        self.csv_path().write_text(
            f"spiffs,data,{private_marker},0x10000,768K", encoding="utf-8")
        report = audit.audit(self.root)
        self.assertEqual(report["exit_status"], 1)
        self.assertNotIn(private_marker, json.dumps(report))
        self.write(audit.SOURCE, SOURCE.replace('"spiffs"', f'"{private_marker}"'))
        self.assertNotIn(private_marker, json.dumps(audit.audit(self.root)))

    def test_overlap_in_any_csv_order_and_touching_boundaries(self):
        for contents in (
            "spiffs,data,spiffs,0x10000,512K\nother,data,nvs,0x80000,16K",
            "other,data,nvs,0x80000,16K\nspiffs,data,spiffs,0x10000,512K",
        ):
            self.assertIn("overlap", self.result(contents)["reasons"][0])
        self.assertEqual(self.result("spiffs,data,spiffs,0x10000,768K\nother,data,nvs,0xd0000,16K")
                         ["status"], "STATIC_PASS")

    def test_budget_arithmetic_and_exact_boundaries(self):
        result = self.result("spiffs,data,spiffs,0x10000,368K")
        gateway = result["lower_bound_budgets"]["gateway"]
        wearable = result["lower_bound_budgets"]["wearable"]
        self.assertEqual(gateway["payload_bytes"], 120 * 2048)
        self.assertEqual(gateway["free_reserve_bytes"], 131072)
        self.assertEqual(gateway["required_bytes"], 376832)
        self.assertEqual(wearable["required_bytes"], 155648)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["firmware_capacity_screen"]["gateway"]["required_bytes"], 655360)
        self.assertEqual(result["firmware_capacity_screen"]["wearable"]["required_bytes"], 212992)
        self.assertEqual(self.result("spiffs,data,spiffs,0x10000,640K")["status"], "STATIC_PASS")
        self.assertEqual(self.result("spiffs,data,spiffs,0x10000,636K")["status"], "BLOCKED")
        result = self.result("spiffs,data,spiffs,0x10000,364K")
        self.assertTrue(result["compatible"])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("gateway lower-bound budget", result["reasons"][0])
        result = self.result("spiffs,data,spiffs,0x10000,152K")
        self.assertTrue(result["lower_bound_budgets"]["wearable"]["fits_selected_partition"])
        result = self.result("spiffs,data,spiffs,0x10000,148K")
        self.assertFalse(result["lower_bound_budgets"]["wearable"]["fits_selected_partition"])

    def test_incompatible_flags_and_littlefs_geometry(self):
        for flags in ("encrypted", "readonly", "encrypted:readonly"):
            self.assertIn("unencrypted, writable", self.result(
                f"spiffs,data,spiffs,0x10000,512K,{flags}")["reasons"][0])
        self.assertIn("multiple of 4096", self.result(
            "spiffs,data,spiffs,0x10000,524287")["reasons"][0])

    def test_missing_and_oversize_inputs_and_unknown_source_block(self):
        self.csv_path().unlink()
        report = audit.audit(self.root)
        self.assertIn("missing/non-file", report["profiles"][0]["reasons"][0])
        self.assertEqual(report["profiles"][1]["status"], "STATIC_PASS")
        self.assertIn("exceeds", self.result("#" * (audit.MAX_INPUT_BYTES + 1))["reasons"][0])
        self.csv_path().write_bytes(b"\xff")
        self.assertEqual(audit.audit(self.root)["profiles"][0]["status"], "BLOCKED")
        for source in ("", SOURCE.replace('"spiffs"', '"ffat"'),
                       SOURCE.replace("begin(false", "begin(true"),
                       SOURCE + SOURCE, "#if MAYBE\n" + SOURCE + "#endif\n"):
            with self.subTest(source=source):
                self.write(audit.SOURCE, source)
                report = audit.audit(self.root)
                self.assertTrue(report["source"]["reasons"])
                self.assertTrue(all(p["status"] == "BLOCKED" for p in report["profiles"]))

    def test_firmware_capacity_policy_drift_blocks_instead_of_using_stale_constants(self):
        for path, changed in ((audit.CAPACITY_SOURCE, CAPACITY_SOURCE.replace("4096", "8192")),
                              (audit.CAPACITY_HEADER, CAPACITY_HEADER.replace("128 * 1024", "256 * 1024"))):
            with self.subTest(path=path):
                self.write(path, changed)
                report = audit.audit(self.root)
                self.assertTrue(report["source"]["reasons"])
                self.assertTrue(all(row["status"] == "BLOCKED" for row in report["profiles"]))
                self.write(audit.CAPACITY_SOURCE, CAPACITY_SOURCE)
                self.write(audit.CAPACITY_HEADER, CAPACITY_HEADER)

    def test_cli_json_exit_status_and_inputs_unchanged(self):
        self.csv_path("feather").write_text(FEATHER, encoding="utf-8")
        paths = [p for p in self.root.rglob("*") if p.is_file()]
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
        real_open = Path.open

        def read_only(path, mode="r", *args, **kwargs):
            self.assertEqual(mode, "rb")
            return real_open(path, mode, *args, **kwargs)

        console = io.StringIO()
        with patch.object(Path, "open", read_only), contextlib.redirect_stdout(console):
            exit_status = audit.main(["--root", str(self.root)])
        self.assertEqual(exit_status, 1)
        self.assertEqual(json.loads(console.getvalue())["exit_status"], exit_status)
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths})
        self.assertEqual(set(paths), {p for p in self.root.rglob("*") if p.is_file()})


if __name__ == "__main__":
    unittest.main()
