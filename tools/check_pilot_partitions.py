"""Offline, read-only screening of the three generated Arduino partition CSVs.

Only explicit offsets and app/data rows are supported; unsupported input blocks.
No mounting, formatting, hardware access, subprocesses, or output-file option.
"""
import argparse
import csv
import json
from pathlib import Path
import re


PROFILES = ("esp32", "s3", "feather")
SOURCE = "ComPallete/LittleFsPriorityStorage.cpp"
CAPACITY_SOURCE = "ComPallete/PriorityStore.cpp"
CAPACITY_HEADER = "ComPallete/PriorityStore.h"
MAX_INPUT_BYTES = 64 * 1024
FRAME_BYTES = 2048
RESERVE_BYTES = 128 * 1024
EVENTS = {"gateway": 120, "wearable": 12}
LIMITS = (
    "STATIC ONLY: CSV layout and source label screening; no physical hardware verification. "
    "Budgets are lower bounds: frame payloads plus 128 KiB free reserve only; exclude "
    "record headers, filesystem overhead, working space, and other files. "
    "Neither physical capacity, actual free space, mountability, on-flash contents, "
    "nor execution of firmware capacityReady() is verified. Its source arithmetic is checked "
    "separately from the payload lower bound. A fat/ffat name does not establish LittleFS support."
)
SUBTYPES = {
    0: {"factory": 0, "test": 0x20, **{f"ota_{i}": 0x10 + i for i in range(16)}},
    1: {"ota": 0, "phy": 1, "nvs": 2, "coredump": 3, "nvs_keys": 4,
        "efuse": 5, "undefined": 6, "esphttpd": 0x80, "fat": 0x81,
        "spiffs": 0x82, "littlefs": 0x83, "tee_ota": 0x90},
}


def read_input(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"missing/non-file input or path outside root: {relative}")
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError(f"input exceeds {MAX_INPUT_BYTES} bytes: {relative}")
    return raw.decode("utf-8-sig")


def number(value):
    """Arduino CSV decimal/hex bytes, with binary K/M multipliers."""
    match = re.fullmatch(r"(0[xX][0-9a-fA-F]+|[0-9]+)([kKmM]?)", value)
    if not match:
        raise ValueError("invalid or missing byte quantity")
    digits, unit = match.groups()
    return int(digits, 16 if digits.lower().startswith("0x") else 10) * {
        "": 1, "k": 1024, "m": 1024 * 1024,
    }[unit.lower()]


def code(value, names):
    result = names[value] if value in names else number(value)
    if not 0 <= result <= 255 or re.search(r"[kKmM]$", value):
        raise ValueError("invalid type/subtype")
    return result


def parse_csv(contents):
    rows = []
    for line_no, line in enumerate(contents.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            fields = [field.strip() for field in next(csv.reader([line], strict=True))]
            if len(fields) not in (5, 6):
                raise ValueError("expected five or six CSV fields")
            name, kind, subtype, offset, size = fields[:5]
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,16}", name):
                raise ValueError("invalid partition label (1..16 ASCII characters required)")
            kind = code(kind, {"app": 0, "data": 1})
            if kind not in SUBTYPES:
                raise ValueError("unsupported partition type; only app/data supported")
            subtype = code(subtype, SUBTYPES[kind])
            offset, size = number(offset), number(size)
            if offset < 0x9000 or offset % (0x10000 if kind == 0 else 0x1000):
                raise ValueError("offset is reserved or misaligned; explicit offsets required")
            if size <= 0 or offset + size > 2**32 or (kind == 0 and size % 0x1000):
                raise ValueError("size is zero, overflows 32-bit address space, or is misaligned")
            flags = fields[5].split(":") if len(fields) == 6 and fields[5] else []
            if any(flag not in ("encrypted", "readonly") for flag in flags):
                raise ValueError("unknown partition flag")
            if kind == 1 and subtype in (0, 3) and "readonly" in flags:
                raise ValueError("OTA/coredump partition cannot be readonly")
            if kind == 1 and subtype == 2 and size < 0x3000 and "readonly" not in flags:
                raise ValueError("read-write NVS must be at least 12 KiB")
            rows.append(dict(label=name, type=kind, subtype=subtype, offset_bytes=offset,
                             size_bytes=size, size_kib=size / 1024, flags=flags))
        except (ValueError, csv.Error) as exc:
            raise ValueError(f"line {line_no}: {exc}") from exc
    if not rows or len(rows) > 95:
        raise ValueError("CSV must contain 1..95 partitions")
    labels = set()
    for row in rows:
        if row["label"] in labels:
            raise ValueError(f"duplicate partition label: {row['label']}")
        labels.add(row["label"])
    ordered = sorted(rows, key=lambda row: row["offset_bytes"])
    for previous, current in zip(ordered, ordered[1:]):
        if previous["offset_bytes"] + previous["size_bytes"] > current["offset_bytes"]:
            raise ValueError(f"overlap: {previous['label']} and {current['label']}")
    if rows != ordered:
        raise ValueError("partition offsets must be in ascending CSV order")
    return rows


def source_label(source):
    # Deliberately narrow source shape, not a C++ evaluator: drift must block.
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    labels = re.findall(r'constexpr\s+const\s+char\s*\*\s*PartitionLabel\s*=\s*"([^"\\]+)"\s*;', source)
    calls = re.findall(r"LittleFS\s*\.\s*begin\s*\(([^()]*)\)", source)
    if (len(labels) != 1 or len(calls) != 1
            or re.sub(r"\s+", "", calls[0]) != "false,MountPath,10,PartitionLabel"
            or re.search(r"^\s*#\s*(if|else|elif|define|undef)", source, flags=re.M)):
        raise ValueError("unsupported/ambiguous source contract: require one explicit non-formatting LittleFS.begin")
    if labels[0] != "spiffs":
        raise ValueError("source label changed: expected 'spiffs' contract")
    return labels[0]


def capacity_screen(source, header):
    """Match the current source policy; this is not a C++ interpreter or mount test."""
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    header = re.sub(r"/\*.*?\*/|//[^\n]*", "", header, flags=re.S)
    compact = re.sub(r"\s+", "", source)
    declaration = re.sub(r"\s+", "", header)
    bodies = re.findall(r"bool\s+PriorityStore::capacityReady\(\)\s+const\s*\{(.*?)\n\}", source, re.S)
    expected_return = "returntotal>=limit*4096+ReserveBytes+2*WorkingMargin&&total-used>=ReserveBytes;"
    if (len(bodies) != 1 or expected_return not in re.sub(r"\s+", "", bodies[0])
            or "constexprsize_tWorkingMargin=16*1024;" not in compact
            or "constexprsize_tMaxFrameBytes=2048,MaxEvents=120,ReserveBytes=128*1024;" not in declaration
            or re.search(r"^\s*#\s*(if|else|elif|define|undef)", source + "\n" + header, re.M)):
        raise ValueError("unsupported capacityReady source policy; review firmware arithmetic")
    return {"bytes_per_event": 4096, "working_margin_bytes": 16 * 1024,
            "working_margins": 2, "reserve_bytes": RESERVE_BYTES}


def audit(root):
    root = Path(root).resolve()
    contract = {"path": SOURCE, "requested_label": None, "reasons": []}
    try:
        contract["requested_label"] = source_label(read_input(root, SOURCE))
        contract["capacity_policy"] = capacity_screen(read_input(root, CAPACITY_SOURCE),
                                                     read_input(root, CAPACITY_HEADER))
    except (OSError, UnicodeError, ValueError) as exc:
        contract["reasons"].append(str(exc))
    profiles = []
    for profile in PROFILES:
        relative = f"build/pilot-baseline-{profile}/partitions.csv"
        result = dict(profile=profile, path=relative, status="BLOCKED", reasons=[],
                      partitions=[], compatible=False, selected_partition_bytes=None,
                      lower_bound_budgets={}, firmware_capacity_screen={})
        try:
            result["partitions"] = parse_csv(read_input(root, relative))
            if contract["reasons"]:
                result["reasons"].append("source contract blocked; see source.reasons")
            else:
                selected = next((row for row in result["partitions"]
                                 if row["label"] == contract["requested_label"]), None)
                if selected is None:
                    result["reasons"].append("requested partition label 'spiffs' is missing; no ffat fallback")
                else:
                    result["selected_partition_bytes"] = selected["size_bytes"]
                    # Conservative layout policy: SPIFFS legacy label/subtype or
                    # explicit LittleFS subtype, never infer compatibility from FAT.
                    if selected["type"] != 1 or selected["subtype"] not in (0x82, 0x83):
                        result["reasons"].append("'spiffs' must be data with spiffs/littlefs subtype (0x82/0x83)")
                    elif selected["flags"]:
                        result["reasons"].append("LittleFS priority storage requires unencrypted, writable partition")
                    elif selected["size_bytes"] % 4096:
                        result["reasons"].append("LittleFS partition size must be a multiple of 4096 bytes")
                    else:
                        result["compatible"] = True
        except (OSError, UnicodeError, ValueError) as exc:
            result["reasons"].append(str(exc))
        for role, events in EVENTS.items():
            required = events * FRAME_BYTES + RESERVE_BYTES
            size = result["selected_partition_bytes"]
            fits = size >= required if size is not None else None
            result["lower_bound_budgets"][role] = dict(
                events=events, frame_bytes=FRAME_BYTES, payload_bytes=events * FRAME_BYTES,
                free_reserve_bytes=RESERVE_BYTES, required_bytes=required,
                required_kib=required / 1024, fits_selected_partition= fits)
            if fits is False:
                result["reasons"].append(f"{role} lower-bound budget requires {required} bytes, has {size}")
            policy = contract.get("capacity_policy")
            if policy is not None:
                capacity_required = (events * policy["bytes_per_event"] + policy["reserve_bytes"]
                                     + policy["working_margins"] * policy["working_margin_bytes"])
                passes = size >= capacity_required if size is not None else None
                result["firmware_capacity_screen"][role] = {
                    "required_bytes": capacity_required, "required_kib": capacity_required / 1024,
                    "fits_selected_partition": passes, "actual_free_space_verified": False}
                if passes is False:
                    result["reasons"].append(
                        f"{role} firmware capacity screen requires {capacity_required} bytes, has {size}")
        if not result["reasons"]:
            result["status"] = "STATIC_PASS"
        profiles.append(result)
    exit_status = int(any(profile["status"] != "STATIC_PASS" for profile in profiles))
    return dict(status="BLOCKED" if exit_status else "STATIC_PASS", exit_status=exit_status,
                source=contract, limits=LIMITS, profiles=profiles)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    checkout = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=checkout if (checkout / "ComPallete").is_dir() else Path.cwd(),
                        help="repository root (default: source checkout or, for a wheel, current directory)")
    args = parser.parse_args(argv)
    report = audit(args.root)
    print(json.dumps(report, indent=2))
    return report["exit_status"]


if __name__ == "__main__":
    raise SystemExit(main())
