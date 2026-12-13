"""Inventory an already extracted CPQ1 archive, without modifying any input.

Usage: python -B tools/inspect_priority_archive.py ARCHIVE --expected-installation UUID
ARCHIVE is a priority directory or an extraction tree containing priority directories.
Only their immediate .evt/.tmp children are read; other files are counted, not read.
JSON goes to stdout only. File references are SHA-256 of relative POSIX paths so
untrusted names cannot disclose arbitrary text. No extraction/acquisition is done.

Optional --sequence-high-water-evidence FILE accepts exactly:
{"installation_id": UUID, "devices": [{"hardware_id": "ABC123",
 "reserved_through": 256, "source_sha256": "<64 lowercase hex>"}]}.
This is an explicit custody assertion, not authenticated or independently verified
NVS evidence. Observed event sequences never establish the reservation high-water.

CPQ1 layout/checksum follows ComPallete/PriorityStore.cpp encode/decode. Optional
event consistency follows OfflineBuffer::identityFor, not HMAC verification.
Exit 0: clean inspected inventory; 1: review required; 2: refused/incomplete scan.
Neither success nor checksums prove authenticity, complete device acquisition,
filesystem mounting, flash durability, power-loss behavior or release readiness.
Use a quiescent extraction: portable path/fstat checks detect ordinary changes,
but do not provide an atomic snapshot against hostile concurrent filesystem edits.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid


HEADER_BYTES = 239
MAX_WIRE_BYTES = 2048
MAX_RECORD_BYTES = HEADER_BYTES + MAX_WIRE_BYTES
MAX_ENTRIES = 10000
MAX_RECORDS = 4096
MAX_DEPTH = 16
MAX_EVIDENCE_BYTES = 65536
HEX = re.compile(r"[0-9a-f]{64}\Z")
HARDWARE = re.compile(r"[0-9A-F]{6}\Z")
LIMITS = [
    "Storage checksums and event consistency do not verify HMAC or authenticity.",
    "No acquisition completeness, mount, capacity, power-loss or release proof.",
    "Observed sequences do not establish reserved/emitted sequence high-water custody.",
    "Inputs must be a quiescent extraction; this is not an atomic filesystem snapshot.",
]


class InspectionRefused(ValueError):
    """A controlled reason code, never raw file content or an OS exception."""


class TooLarge(ValueError):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _linked(info):
    return (stat.S_ISLNK(info.st_mode) or
            bool(getattr(info, "st_file_attributes", 0) & 0x400))


def _safe_path(value):
    # Refuse UNC/network and Windows device namespaces before any filesystem I/O.
    if os.fspath(value).startswith(("\\\\", "//")):
        raise InspectionRefused("network_or_device_path_refused")
    path = Path(value)
    if ".." in path.parts:
        raise InspectionRefused("parent_traversal_refused")
    path = Path(os.path.abspath(path))
    if path.drive.startswith("\\\\"):
        raise InspectionRefused("network_or_device_path_refused")
    # Includes ancestors outside the extraction: resolving a symlink first would
    # hide it. Reparse-point refusal also covers Windows directory junctions.
    checked = []
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if _linked(info):
            raise InspectionRefused("symlink_or_reparse_point_refused")
        checked.append(info)
    resolved = path.resolve(strict=True)
    if resolved != path:
        # Windows TEMP can contain 8.3 aliases. Accept expansion only when
        # every component still identifies the same unlinked filesystem entry.
        if (os.name != "nt" or "~" not in str(path) or path.anchor != resolved.anchor
                or len(path.parts) != len(resolved.parts)):
            raise InspectionRefused("resolved_path_changed")
        for part, before in zip(reversed((resolved, *resolved.parents)), checked):
            after = part.lstat()
            if _linked(after) or not before.st_ino or not os.path.samestat(before, after):
                raise InspectionRefused("resolved_path_changed")
    return resolved


def _stamp(info):
    # Windows lstat/fstat expose different deprecated st_ctime semantics.
    # Identity, size, mtime, mode and link count agree across both interfaces.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_nlink)


def _regular(info):
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise InspectionRefused("linked_or_nonregular_file_refused")


def _read_bounded(path, maximum, expected):
    _safe_path(path)
    before = path.lstat()
    _regular(before)
    if _stamp(before) != _stamp(expected):
        raise InspectionRefused("input_changed")
    if before.st_size > maximum:
        raise TooLarge()
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        _regular(opened)
        if _stamp(opened) != _stamp(before):
            raise InspectionRefused("input_changed")
        data = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
    _safe_path(path)
    if (_stamp(after) != _stamp(before) or
            _stamp(path.lstat()) != _stamp(before) or len(data) != before.st_size):
        raise InspectionRefused("input_changed")
    if len(data) > maximum:
        raise TooLarge()
    return data


def _scan(root):
    files, snapshots = [], []
    pending = [(root, 0)]
    entries = priority_directories = 0
    while pending:
        directory, depth = pending.pop()
        _safe_path(directory)
        before = directory.lstat()
        if not stat.S_ISDIR(before.st_mode) or depth > MAX_DEPTH:
            raise InspectionRefused("directory_or_depth_limit")
        priority_directories += directory.name == "priority"
        snapshots.append((directory, before))
        with os.scandir(directory) as children:
            for child in children:
                entries += 1
                if entries > MAX_ENTRIES:
                    raise InspectionRefused("entry_limit")
                path = directory / child.name
                info = child.stat(follow_symlinks=False)
                if _linked(info):
                    raise InspectionRefused("symlink_or_reparse_point_refused")
                # Windows DirEntry caches zero inode/device/link-count fields.
                # lstat obtains the full identity used by the checked reader.
                info = path.lstat()
                if _linked(info):
                    raise InspectionRefused("symlink_or_reparse_point_refused")
                if stat.S_ISDIR(info.st_mode):
                    pending.append((path, depth + 1))
                else:
                    _regular(info)
                    files.append((path, info))
        if _stamp(directory.lstat()) != _stamp(before):
            raise InspectionRefused("input_changed")
    if not priority_directories:
        raise InspectionRefused("no_priority_directory")
    return sorted(files, key=lambda item: item[0].relative_to(root).as_posix()), snapshots


def _cstring(data, length, digest=False):
    if len(data) != length + 1 or data[-1:] != b"\0" or b"\0" in data[:-1]:
        raise ValueError("invalid_metadata")
    # Installation storage validation is length-only in PriorityStore::valid.
    # latin-1 preserves even non-ASCII bytes without exposing them in reports.
    value = data[:-1].decode("ascii" if digest else "latin-1")
    if digest and not HEX.fullmatch(value):
        raise ValueError("invalid_metadata")
    return value


def decode_record(data):
    """Decode only the production storage contract; wire bytes remain opaque."""
    if len(data) < HEADER_BYTES or data[:4] != b"CPQ1":
        raise ValueError("invalid_header")
    length = int.from_bytes(data[4:6], "little")
    if not 1 <= length <= MAX_WIRE_BYTES or len(data) != HEADER_BYTES + length:
        raise ValueError("invalid_length")
    installation = _cstring(data[6:43], 36)
    key = _cstring(data[43:108], 64, True)
    body_digest = _cstring(data[108:173], 64, True)
    checksum = _cstring(data[173:238], 64, True)
    event_type = data[238]
    if event_type == 0:
        raise ValueError("invalid_metadata")
    wire = data[HEADER_BYTES:]
    if sha256(data[:173] + bytes([event_type]) + wire) != checksum:
        raise ValueError("checksum_mismatch")
    return installation, key, body_digest, event_type, wire


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _json(data):
    return json.loads(data, object_pairs_hook=_unique_object,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite_json")))


def _event_consistency(wire, installation, key, body_digest, event_type):
    # Never emit arbitrary signed-body strings. Only validated numeric/hex/UUID
    # metadata and hashes of sender identifiers enter the shared JSON report.
    try:
        frame = _json(wire.decode("utf-8"))
        if not isinstance(frame, dict) or type(frame.get("ver")) is not int or frame["ver"] != 3:
            raise ValueError()
        signed = frame.get("signed_body")
        if not isinstance(signed, str) or "\0" in signed:
            raise ValueError()
        encoded = signed.encode("utf-8")
        body = _json(signed)
        if not isinstance(body, dict):
            raise ValueError()
        sender, kind, seq = body.get("sender"), body.get("type"), body.get("seq")
        if (not isinstance(sender, str) or "\0" in sender or
                not 1 <= len(sender.encode("utf-8")) <= 32 or
                type(seq) is not int or not 1 <= seq <= 2147483647 or
                kind not in ("ALERT", "LOCAL_ACK") or
                body.get("installation_id") != installation):
            raise ValueError()
        logical = f"{installation}|{sender}|{kind}|{seq}".encode("utf-8")
        matches = (sha256(encoded) == body_digest and sha256(logical) == key and
                   event_type == {"ALERT": 3, "LOCAL_ACK": 4}[kind])
        hardware = body.get("hardware_id")
        hardware = hardware if isinstance(hardware, str) and HARDWARE.fullmatch(hardware) else None
        return {"status": "CONSISTENT" if matches else "MISMATCH",
                "sequence": seq, "sender_sha256": sha256(sender.encode("utf-8")),
                "hardware_id": hardware, "signed_body_sha256": sha256(encoded)}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return {"status": "UNAVAILABLE"}


def _canonical_uuid(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("canonical_uuid_required")
    return value


def _custody(path, installation):
    if path is None:
        return {"status": "UNKNOWN", "devices": []}
    path = _safe_path(path)
    data = _read_bounded(path, MAX_EVIDENCE_BYTES, path.lstat())
    evidence = _json(data.decode("utf-8"))
    if (not isinstance(evidence, dict) or set(evidence) != {"installation_id", "devices"} or
            evidence["installation_id"] != installation or not isinstance(evidence["devices"], list) or
            not 1 <= len(evidence["devices"]) <= MAX_RECORDS):
        raise InspectionRefused("invalid_custody_evidence")
    devices, seen = [], set()
    for device in evidence["devices"]:
        if (not isinstance(device, dict) or
                set(device) != {"hardware_id", "reserved_through", "source_sha256"} or
                not isinstance(device["hardware_id"], str) or not HARDWARE.fullmatch(device["hardware_id"]) or
                device["hardware_id"] in seen or type(device["reserved_through"]) is not int or
                not 0 <= device["reserved_through"] <= 2147483647 or
                not isinstance(device["source_sha256"], str) or not HEX.fullmatch(device["source_sha256"])):
            raise InspectionRefused("invalid_custody_evidence")
        seen.add(device["hardware_id"])
        devices.append(dict(device, status="SUPPLIED_UNVERIFIED"))
    return {"status": "SUPPLIED_UNVERIFIED", "document_sha256": sha256(data),
            "devices": sorted(devices, key=lambda item: item["hardware_id"])}


def inspect_archive(archive, expected_installation, sequence_high_water_evidence=None):
    """Return bounded metadata. Refusal means no complete inventory was produced."""
    _canonical_uuid(expected_installation)
    root = _safe_path(archive)
    files, snapshots = _scan(root)
    custody = _custody(sequence_high_water_evidence, expected_installation)
    records, groups = [], defaultdict(list)
    outside = 0
    for path, info in files:
        if path.parent.name != "priority":
            outside += 1
            continue
        if len(records) >= MAX_RECORDS:
            raise InspectionRefused("record_limit")
        record = {"path_sha256": sha256(path.relative_to(root).as_posix().encode("utf-8")),
                  "size_bytes": info.st_size, "file_sha256": None,
                  "classification": "unrecognized", "storage_valid": False}
        records.append(record)
        temporary = path.name.endswith(".tmp")
        if not temporary and not path.name.endswith(".evt"):
            record["reason"] = "unrecognized_extension_not_read"
            continue
        record["classification"] = "temporary" if temporary else "corrupt"
        try:
            data = _read_bounded(path, MAX_RECORD_BYTES, info)
            record["file_sha256"] = sha256(data)
            installation, key, body_digest, event_type, wire = decode_record(data)
        except TooLarge:
            record["reason"] = "oversize_not_read"
            continue
        except (ValueError, UnicodeError) as error:
            if isinstance(error, InspectionRefused):
                raise
            record["reason"] = str(error) if str(error) in {
                "invalid_header", "invalid_length", "invalid_metadata", "checksum_mismatch"
            } else "invalid_metadata"
            continue
        owner_matches = installation == expected_installation
        # Production valid() accepts any 36 non-NUL bytes. Avoid exposing them
        # unless they are a canonical UUID; their hash still identifies custody.
        try:
            public_installation = _canonical_uuid(installation)
        except ValueError:
            public_installation = None
        record.update(storage_valid=True, installation_id=public_installation,
                      installation_sha256=sha256(installation.encode("latin-1")),
                      installation_matches=owner_matches, event_key=key,
                      body_digest=body_digest, event_type=event_type, wire_sha256=sha256(wire))
        expected_name = (re.fullmatch(re.escape(key) + r"(?:\.[0-9]+)?\.tmp", path.name)
                         if temporary else path.name == key + ".evt")
        if not expected_name:
            record["reason"] = "path_key_mismatch"
        elif not temporary:
            record["classification"] = "committed" if owner_matches else "foreign"
        record["event_consistency"] = _event_consistency(wire, installation, key, body_digest, event_type)
        groups[(installation, key)].append(record)
    reconciliation = []
    for (_, key), members in sorted(groups.items()):
        if len(members) > 1:
            signatures = {(item["body_digest"], item["event_type"], item["wire_sha256"]) for item in members}
            reconciliation.append({"event_key": key,
                                   "installation_sha256": members[0]["installation_sha256"],
                                   "status": "IDENTICAL_COPIES" if len(signatures) == 1 else "CONFLICT",
                                   "copies": len(members), "paths": [item["path_sha256"] for item in members]})
    observed = defaultdict(int)
    for record in records:
        event = record.get("event_consistency", {})
        if record.get("installation_matches") and event.get("status") == "CONSISTENT" and event.get("hardware_id"):
            observed[event["hardware_id"]] = max(observed[event["hardware_id"]], event["sequence"])
    supplied = {device["hardware_id"] for device in custody["devices"]}
    for hardware in sorted(set(observed) - supplied):
        custody["devices"].append({"hardware_id": hardware, "status": "UNKNOWN",
                                   "reserved_through": None, "source_sha256": None})
    if supplied and set(observed) - supplied:
        custody["status"] = "PARTIAL"
    custody["devices"].sort(key=lambda item: item["hardware_id"])
    for device in custody["devices"]:
        maximum = observed.get(device["hardware_id"])
        device["observed_max_sequence"] = maximum
        device["below_observed_sequence"] = (maximum is not None and device["reserved_through"] is not None
                                              and device["reserved_through"] < maximum)
    # Validate the entire inventory again, including files deliberately not read.
    for path, before in snapshots + files:
        _safe_path(path)
        if _stamp(path.lstat()) != _stamp(before):
            raise InspectionRefused("input_changed")
    review = (any(item["classification"] != "committed" or "reason" in item or
                  item.get("event_consistency", {}).get("status") != "CONSISTENT" for item in records) or
              any(item["status"] == "CONFLICT" for item in reconciliation) or
              any(item["below_observed_sequence"] for item in custody["devices"]))
    return {"format": "CPQ1_OFFLINE_INVENTORY_V1", "status": "REVIEW_REQUIRED" if review else "CLEAN",
            "expected_installation": expected_installation, "inventory_complete_for_scanned_tree": True,
            "device_acquisition_complete": "UNKNOWN", "authentication": "NOT_VERIFIED",
            "counts": dict(sorted(Counter(item["classification"] for item in records).items())),
            "outside_priority_files_not_read": outside, "records": records,
            "reconciliation": reconciliation, "sequence_high_water_custody": custody, "limits": LIMITS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="Existing extracted tree containing priority directories")
    parser.add_argument("--expected-installation", required=True)
    parser.add_argument("--sequence-high-water-evidence", help="Explicit custody assertions; never inferred")
    args = parser.parse_args(argv)
    try:
        report = inspect_archive(args.archive, args.expected_installation, args.sequence_high_water_evidence)
    except (OSError, ValueError, RecursionError) as error:
        report = {"format": "CPQ1_OFFLINE_INVENTORY_V1", "status": "REFUSED",
                  "inventory_complete_for_scanned_tree": False,
                  "reason": str(error) if isinstance(error, InspectionRefused) else "invalid_or_unreadable_input",
                  "limits": LIMITS}
    print(json.dumps(report, sort_keys=True, ensure_ascii=True, allow_nan=False))
    return {"CLEAN": 0, "REVIEW_REQUIRED": 1, "REFUSED": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
