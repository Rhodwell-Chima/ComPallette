"""Protocol v3 wire signing, verification, and packet builders matching ComPallete firmware & Django."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any

PROTOCOL_VERSION = 3
DISCOVERY_PROTOCOL_VERSION = 2
MAX_WIRE_BYTES = 2048
MAX_CONTROL_BODY_BYTES = 1536

SENSOR_CHANNELS = (
    "temperature_c",
    "humidity_pct",
    "pressure_pa",
    "gas_resistance_ohm",
    "co_ppm",
    "battery_v",
    "motion",
)

QUEUE_DIAGNOSTIC_FIELDS = (
    "priority_count",
    "priority_bytes",
    "priority_capacity",
    "storage_full",
    "storage_degraded",
    "fs_total_bytes",
    "fs_used_bytes",
    "temporary_count",
    "corrupt_count",
    "foreign_count",
    "routine_coalesced",
    "routine_discarded",
    "routine_rejected",
    "control_rejected",
    "priority_rejected",
    "routine_memory_rejected",
    "routine_capacity_rejected",
    "routine_invalid",
)


def now_ms() -> int:
    return int(time.time() * 1000)


def generate_nonce() -> str:
    """Return a 32-character lowercase hexadecimal nonce."""
    return secrets.token_hex(16)


def generate_device_key_hex() -> str:
    """Return a 256-bit (64-char hex) pre-shared device key."""
    return secrets.token_hex(32)


def decode_key_hex(key_hex: str) -> bytes:
    if not isinstance(key_hex, str) or len(key_hex) != 64:
        raise ValueError("Device key must be 64 hexadecimal characters.")
    key = bytes.fromhex(key_hex)
    if len(key) != 32:
        raise ValueError("Device key must decode to 32 bytes.")
    return key


def sign_control_body(body: dict[str, Any], key_bytes: bytes) -> dict[str, str]:
    """Sign a control-plane JSON body matching Django's device_trust.sign()."""
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_CONTROL_BODY_BYTES:
        raise ValueError("Control body exceeds 1536 bytes.")
    mac = hmac.new(key_bytes, encoded.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"signed_body": encoded, "mac": mac}


def verify_control_frame(frame: dict[str, Any], key_bytes: bytes) -> dict[str, Any]:
    """Verify a signed control frame and return its parsed body."""
    if not isinstance(frame, dict):
        raise TypeError("Control frame must be a JSON object.")
    encoded = frame.get("signed_body")
    mac = frame.get("mac")
    if not isinstance(encoded, str) or not isinstance(mac, str) or len(mac) != 64:
        raise ValueError("Invalid control frame fields.")
    encoded_bytes = encoded.encode("utf-8")
    if len(encoded_bytes) > MAX_CONTROL_BODY_BYTES:
        raise ValueError("Control frame exceeds 1536 bytes.")
    expected_mac = hmac.new(key_bytes, encoded_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_mac, mac.lower()):
        raise ValueError("Control frame HMAC verification failed.")
    body = json.loads(encoded)
    if not isinstance(body, dict):
        raise TypeError("Control frame body must be a JSON object.")
    return body


def sign_operational_frame(
    body: dict[str, Any] | str,
    hardware_id: str,
    key_bytes: bytes,
) -> tuple[dict[str, Any], bytes, str]:
    """Wrap and HMAC-sign an operational v3 event body.

    Returns (frame_dict, raw_utf8_bytes, body_digest_hex).
    """
    if isinstance(body, str):
        encoded = body
    else:
        encoded = json.dumps(body, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    body_bytes = encoded.encode("utf-8")
    if len(body_bytes) > MAX_WIRE_BYTES:
        raise ValueError(f"Signed operational body ({len(body_bytes)} bytes) exceeds {MAX_WIRE_BYTES} byte limit.")
    mac = hmac.new(key_bytes, body_bytes, hashlib.sha256).hexdigest()
    body_digest = hashlib.sha256(body_bytes).hexdigest()
    frame = {
        "ver": PROTOCOL_VERSION,
        "hardware_id": hardware_id,
        "signed_body": encoded,
        "mac": mac,
    }
    raw = json.dumps(frame, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) > MAX_WIRE_BYTES:
        raise ValueError(f"Operational frame ({len(raw)} bytes) exceeds {MAX_WIRE_BYTES} byte limit.")
    return frame, raw, body_digest


def verify_persistence_receipt(
    receipt: dict[str, Any],
    *,
    expected_installation: str,
    expected_hardware: str,
    expected_sender: str,
    expected_event_type: str,
    expected_seq: int,
    expected_body_digest: str,
    key_bytes: bytes,
) -> bool:
    """Verify backend receipt identity and, for priority events, the HMAC persistence proof."""
    if not isinstance(receipt, dict):
        return False
    if (
        receipt.get("status") != "ok"
        or receipt.get("installation_id") != expected_installation
        or receipt.get("node_id") != expected_sender
        or receipt.get("event_type") != expected_event_type
        or receipt.get("seq") != expected_seq
        or receipt.get("body_digest") != expected_body_digest
    ):
        return False

    if expected_event_type not in ("ALERT", "LOCAL_ACK"):
        return True

    proof = receipt.get("persistence_receipt")
    if not isinstance(proof, dict) or proof.get("hardware_id") != expected_hardware:
        return False
    try:
        body = verify_control_frame(proof, key_bytes)
    except (ValueError, TypeError):
        return False

    return body == {
        "kind": "PERSISTENCE_RECEIPT",
        "status": "PERSISTED",
        "installation_id": expected_installation,
        "hardware_id": expected_hardware,
        "sender": expected_sender,
        "event_type": expected_event_type,
        "seq": expected_seq,
        "body_digest": expected_body_digest,
    }


def default_queue_diagnostics(
    *,
    priority_count: int = 0,
    priority_bytes: int = 0,
    priority_capacity: int = 120,
    storage_full: bool = False,
    storage_degraded: bool = False,
    fs_total_bytes: int | None = 1_572_864,
    fs_used_bytes: int | None = 98_304,
    routine_coalesced: int = 0,
    routine_discarded: int = 0,
) -> dict[str, int | bool | None]:
    """Build a complete 18-field QueueDiagnostics object with strict int/bool/None types."""
    return {
        "priority_count": int(priority_count),
        "priority_bytes": int(priority_bytes),
        "priority_capacity": int(priority_capacity),
        "storage_full": bool(storage_full),
        "storage_degraded": bool(storage_degraded),
        "fs_total_bytes": int(fs_total_bytes) if fs_total_bytes is not None else None,
        "fs_used_bytes": int(fs_used_bytes) if fs_used_bytes is not None else None,
        "temporary_count": 0,
        "corrupt_count": 0,
        "foreign_count": 0,
        "routine_coalesced": int(routine_coalesced),
        "routine_discarded": int(routine_discarded),
        "routine_rejected": 0,
        "control_rejected": 0,
        "priority_rejected": 0,
        "routine_memory_rejected": 0,
        "routine_capacity_rejected": 0,
        "routine_invalid": 0,
    }


def _base_operational_envelope(
    *,
    installation_id: str,
    hardware_id: str,
    sender_id: str,
    role: str,
    boot_nonce: str,
    event_type: str,
    seq: int,
    zone: str,
    uptime_ms: int,
    captured_at_ms: int | None,
    clock_quality: str = "SIGNED_SYNC",
    anchor: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if clock_quality not in ("SIGNED_SYNC", "UNSYNCHRONIZED"):
        raise ValueError("clock_quality must be SIGNED_SYNC or UNSYNCHRONIZED.")
    if clock_quality == "SIGNED_SYNC":
        if captured_at_ms is None:
            captured_at_ms = now_ms()
    else:
        captured_at_ms = None

    envelope: dict[str, Any] = {
        "ver": PROTOCOL_VERSION,
        "installation_id": installation_id,
        "hardware_id": hardware_id,
        "sender": sender_id,
        "role": role,
        "boot_nonce": boot_nonce,
        "type": event_type,
        "seq": int(seq),
        "zone": zone or "UNASSIGNED",
        "uptime": int(uptime_ms),
        "capture_uptime_ms": int(uptime_ms),
        "captured_at_ms": int(captured_at_ms) if captured_at_ms is not None else None,
        "clock_quality": clock_quality,
    }
    if role == "WEARABLE" and anchor is not None:
        envelope["anchor"] = anchor
    return envelope


def build_telemetry_frame(
    *,
    installation_id: str,
    hardware_id: str,
    key_bytes: bytes,
    sender_id: str,
    role: str,
    boot_nonce: str,
    seq: int,
    zone: str,
    uptime_ms: int,
    captured_at_ms: int | None,
    temp_c: float = 27.5,
    humidity_pct: float = 68.0,
    pressure_pa: float = 101325.0,
    gas_resistance_ohm: float = 52000.0,
    gas_valid: bool = True,
    warming: bool = False,
    has_co: bool = False,
    co_ppm: float = 12.0,
    battery_v: float = 3.92,
    battery_pct: float = 84.0,
    fall_detected: bool = False,
    is_simulated: bool = False,
    fault_env: bool = False,
    fault_motion: bool = False,
    fault_battery: bool = False,
    anchor: dict[str, Any] | None = None,
    clock_quality: str = "SIGNED_SYNC",
) -> tuple[dict[str, Any], bytes, str]:
    """Build and sign a canonical v3 TELEMETRY frame."""
    env = _base_operational_envelope(
        installation_id=installation_id,
        hardware_id=hardware_id,
        sender_id=sender_id,
        role=role,
        boot_nonce=boot_nonce,
        event_type="TELEMETRY",
        seq=seq,
        zone=zone,
        uptime_ms=uptime_ms,
        captured_at_ms=captured_at_ms,
        clock_quality=clock_quality,
        anchor=anchor,
    )

    fault_mask = (1 if fault_motion else 0) | (2 if fault_env else 0) | (4 if fault_battery else 0)
    env_ok = not fault_env
    batt_ok = not fault_battery
    motion_ok = not fault_motion
    overall_ok = env_ok and batt_ok and motion_ok

    payload: dict[str, Any] = {
        "gas_valid": bool(gas_valid and env_ok and not has_co),
        "warming": bool(warming and env_ok),
        "fall": bool(fall_detected),
        "sim": bool(is_simulated),
        "ok": bool(overall_ok),
        "sensor_fault_mask": fault_mask,
        "sensor_health": {
            "temperature_c": bool(env_ok and not has_co),
            "humidity_pct": bool(env_ok and not has_co),
            "pressure_pa": bool(env_ok and not has_co),
            "gas_resistance_ohm": bool(env_ok and not has_co and gas_valid),
            "co_ppm": bool(env_ok and has_co),
            "battery_v": bool(batt_ok),
            "motion": bool(motion_ok),
        },
    }
    if env_ok and not has_co:
        payload["temp"] = round(float(temp_c), 2)
        payload["hum"] = round(float(humidity_pct), 2)
        payload["press"] = round(float(pressure_pa), 1)
        if gas_valid:
            payload["gas_res"] = round(float(gas_resistance_ohm), 1)
    if env_ok and has_co:
        payload["co"] = round(float(co_ppm), 1)
    if batt_ok:
        payload["batt"] = round(float(battery_v), 2)
        payload["batt_pct"] = round(float(battery_pct), 1)

    env["payload"] = payload
    return sign_operational_frame(env, hardware_id, key_bytes)


def build_heartbeat_frame(
    *,
    installation_id: str,
    hardware_id: str,
    key_bytes: bytes,
    sender_id: str,
    role: str,
    boot_nonce: str,
    seq: int,
    zone: str,
    uptime_ms: int,
    captured_at_ms: int | None,
    free_heap: int = 184320,
    mesh_nodes: int = 4,
    battery_v: float | None = 3.92,
    battery_pct: float | None = 84.0,
    queue_diag: dict[str, int | bool | None] | None = None,
    persistence_degraded: bool = False,
    anchor: dict[str, Any] | None = None,
    clock_quality: str = "SIGNED_SYNC",
) -> tuple[dict[str, Any], bytes, str]:
    """Build and sign a v3 HEARTBEAT frame with full SINCE_BOOT diagnostics."""
    env = _base_operational_envelope(
        installation_id=installation_id,
        hardware_id=hardware_id,
        sender_id=sender_id,
        role=role,
        boot_nonce=boot_nonce,
        event_type="HEARTBEAT",
        seq=seq,
        zone=zone,
        uptime_ms=uptime_ms,
        captured_at_ms=captured_at_ms,
        clock_quality=clock_quality,
        anchor=anchor,
    )
    diagnostics: dict[str, Any] = {
        "scope": "SINCE_BOOT",
        "boot_nonce": boot_nonce,
        "reset_reason": 1,
        "sample_max_gap_ms": 22,
        "sample_missed": 0,
        "sample_late": 0,
        "event_overflows": 0,
        "snapshot_misses": 0,
        "sensor_stack_free": 4096,
        "watchdog_registered": True,
        "watchdog_error": 0,
        "watchdog_failures": 0,
        "persistence_degraded": bool(persistence_degraded),
        "queue": queue_diag if queue_diag is not None else default_queue_diagnostics(),
    }
    payload: dict[str, Any] = {
        "heap": int(free_heap),
        "nodes": int(mesh_nodes),
        "diagnostics": diagnostics,
    }
    if battery_v is not None:
        payload["batt"] = round(float(battery_v), 2)
    if battery_pct is not None:
        payload["batt_pct"] = round(float(battery_pct), 1)
    env["payload"] = payload
    return sign_operational_frame(env, hardware_id, key_bytes)


def build_alert_frame(
    *,
    installation_id: str,
    hardware_id: str,
    key_bytes: bytes,
    sender_id: str,
    role: str,
    boot_nonce: str,
    seq: int,
    zone: str,
    uptime_ms: int,
    captured_at_ms: int | None,
    severity: str,
    code: str,
    details: str,
    trigger_value: float = 1.0,
    anchor: dict[str, Any] | None = None,
    clock_quality: str = "SIGNED_SYNC",
) -> tuple[dict[str, Any], bytes, str]:
    """Build and sign a v3 ALERT frame."""
    env = _base_operational_envelope(
        installation_id=installation_id,
        hardware_id=hardware_id,
        sender_id=sender_id,
        role=role,
        boot_nonce=boot_nonce,
        event_type="ALERT",
        seq=seq,
        zone=zone,
        uptime_ms=uptime_ms,
        captured_at_ms=captured_at_ms,
        clock_quality=clock_quality,
        anchor=anchor,
    )
    env["payload"] = {
        "severity": severity,
        "code": code[:32],
        "details": details[:180],
        "val": round(max(0.0, float(trigger_value)), 2),
    }
    return sign_operational_frame(env, hardware_id, key_bytes)


def build_local_ack_frame(
    *,
    installation_id: str,
    hardware_id: str,
    key_bytes: bytes,
    sender_id: str,
    role: str,
    boot_nonce: str,
    seq: int,
    zone: str,
    uptime_ms: int,
    captured_at_ms: int | None,
    cleared_alarms: int,
    held_ms: int = 2000,
    cleared_event_sequences: list[int] | None = None,
    anchor: dict[str, Any] | None = None,
    clock_quality: str = "SIGNED_SYNC",
) -> tuple[dict[str, Any], bytes, str]:
    """Build and sign a v3 LOCAL_ACK frame (physical 2s button hold)."""
    env = _base_operational_envelope(
        installation_id=installation_id,
        hardware_id=hardware_id,
        sender_id=sender_id,
        role=role,
        boot_nonce=boot_nonce,
        event_type="LOCAL_ACK",
        seq=seq,
        zone=zone,
        uptime_ms=uptime_ms,
        captured_at_ms=captured_at_ms,
        clock_quality=clock_quality,
        anchor=anchor,
    )
    refs = [int(s) for s in (cleared_event_sequences or []) if int(s) > 0][:2]
    env["payload"] = {
        "cleared": int(cleared_alarms) & 0xFF,
        "held_ms": int(held_ms),
        "device": sender_id,
        "cleared_event_sequences": refs,
    }
    return sign_operational_frame(env, hardware_id, key_bytes)


def build_prov_req_packet(
    *,
    installation_id: str,
    hardware_id: str,
    chip_mac: str,
    key_bytes: bytes,
    boot_nonce: str,
    sync_nonce: str,
    seq: int,
    uptime_ms: int,
    mesh_id: int = 2408359146,
    fw_ver: str = "3.0.0-sim",
    battery_v: float = 3.94,
    bme_ok: bool = True,
    mq_ok: bool = False,
    mpu_ok: bool = True,
) -> tuple[dict[str, Any], bytes]:
    """Build a discovery v2 PROV_REQ beacon carrying a signed TIME_REQUEST."""
    clock_req_body = {
        "kind": "TIME_REQUEST",
        "installation_id": installation_id,
        "hardware_id": hardware_id,
        "boot_nonce": boot_nonce,
        "sync_nonce": sync_nonce,
    }
    packet = {
        "installation_id": installation_id,
        "ver": DISCOVERY_PROTOCOL_VERSION,
        "type": "PROV_REQ",
        "seq": int(seq),
        "sender": f"PROV-{hardware_id}",
        "role": "UNASSIGNED",
        "zone": "UNASSIGNED",
        "uptime": int(uptime_ms),
        "payload": {
            "chip_mac": chip_mac,
            "chip_id": hardware_id,
            "mesh_id": int(mesh_id),
            "fw_ver": fw_ver,
            "batt": round(float(battery_v), 2),
            "bme_ok": bool(bme_ok),
            "mq_ok": bool(mq_ok),
            "mpu_ok": bool(mpu_ok),
            "clock_request": sign_control_body(clock_req_body, key_bytes),
        },
    }
    raw = json.dumps(packet, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) > MAX_WIRE_BYTES:
        raise ValueError("PROV_REQ frame exceeds 2048 bytes.")
    return packet, raw


def build_gateway_receipt(
    *,
    installation_id: str,
    command_id: str,
    node_id: str,
) -> bytes:
    body = {
        "kind": "GATEWAY_RECEIPT",
        "installation_id": installation_id,
        "command_id": command_id,
        "node_id": node_id,
        "state": "GATEWAY_RECEIVED",
    }
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def build_command_result_frame(
    *,
    installation_id: str,
    hardware_id: str,
    key_bytes: bytes,
    boot_nonce: str,
    node_id: str,
    command_id: str,
    state: str = "DEVICE_CONFIRMED",
) -> bytes:
    if state not in ("DEVICE_CONFIRMED", "REJECTED"):
        raise ValueError("Device command result state must be DEVICE_CONFIRMED or REJECTED.")
    body = {
        "kind": "COMMAND_RESULT",
        "installation_id": installation_id,
        "hardware_id": hardware_id,
        "boot_nonce": boot_nonce,
        "node_id": node_id,
        "command_id": command_id,
        "state": state,
    }
    frame = {"hardware_id": hardware_id, **sign_control_body(body, key_bytes)}
    return json.dumps(frame, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
