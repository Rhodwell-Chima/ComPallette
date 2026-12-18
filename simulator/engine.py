"""Virtual ESP32 fleet engine: Protocol v3 signing, priority offline queue, and demo scenarios."""

from __future__ import annotations

import contextlib
import json
import random
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .bootstrap import enroll_pending_device_key
from .docker_env import write_private_json
from .protocol import (
    build_alert_frame,
    build_command_result_frame,
    build_gateway_receipt,
    build_heartbeat_frame,
    build_local_ack_frame,
    build_prov_req_packet,
    build_telemetry_frame,
    decode_key_hex,
    default_queue_diagnostics,
    generate_device_key_hex,
    generate_nonce,
    now_ms,
    verify_control_frame,
    verify_persistence_receipt,
)
from .transports import HttpTransport, MqttTransport, TransportResult, mqtt_available

PRIORITY_CAPACITY = 120
ROUTINE_CAPACITY = 50
ANCHOR_HEARTBEAT_INTERVAL_S = 12.0
PROV_BEACON_INTERVAL_S = 6.0
MAX_LOG_ENTRIES = 250


@dataclass(slots=True)
class QueuedFrame:
    queue_id: str
    sender_id: str
    hardware_id: str
    event_type: str
    seq: int
    is_priority: bool
    raw_bytes: bytes
    body_digest: str
    key_bytes: bytes
    captured_at_ms: int | None
    kind: str = "OPERATIONAL"  # OPERATIONAL or PROV_REQ
    summary: str = ""
    attempts: int = 0


class PriorityOfflineQueue:
    """Bounded store-and-forward queue mirroring ComPallete OfflineBuffer preemption."""

    def __init__(self, priority_capacity: int = PRIORITY_CAPACITY, routine_capacity: int = ROUTINE_CAPACITY):
        self.priority_capacity = priority_capacity
        self.routine_capacity = routine_capacity
        self._priority: deque[QueuedFrame] = deque()
        self._routine: deque[QueuedFrame] = deque()
        self.routine_discarded = 0
        self.routine_coalesced = 0
        self.priority_rejected = 0
        self.storage_degraded = False

    def push(self, item: QueuedFrame) -> bool:
        if item.is_priority:
            if len(self._priority) >= self.priority_capacity:
                self.priority_rejected += 1
                self.storage_degraded = True
                return False
            self._priority.append(item)
            return True
        if len(self._routine) >= self.routine_capacity:
            self._routine.popleft()
            self.routine_discarded += 1
        self._routine.append(item)
        return True

    def peek_next(self) -> QueuedFrame | None:
        if self._priority:
            return self._priority[0]
        if self._routine:
            return self._routine[0]
        return None

    def remove(self, queue_id: str) -> None:
        for bucket in (self._priority, self._routine):
            for idx, item in enumerate(bucket):
                if item.queue_id == queue_id:
                    del bucket[idx]
                    return

    def contains(self, queue_id: str) -> bool:
        return any(item.queue_id == queue_id for bucket in (self._priority, self._routine) for item in bucket)

    def count_priority(self) -> int:
        return len(self._priority)

    def count_routine(self) -> int:
        return len(self._routine)

    def priority_bytes(self) -> int:
        return sum(len(item.raw_bytes) for item in self._priority)

    def diagnostics(self) -> dict[str, int | bool | None]:
        p_bytes = self.priority_bytes()
        r_bytes = sum(len(item.raw_bytes) for item in self._routine)
        return default_queue_diagnostics(
            priority_count=len(self._priority),
            priority_bytes=p_bytes,
            priority_capacity=self.priority_capacity,
            storage_full=len(self._priority) >= self.priority_capacity,
            storage_degraded=self.storage_degraded,
            fs_total_bytes=1_572_864,
            fs_used_bytes=98_304 + p_bytes + r_bytes,
            routine_coalesced=self.routine_coalesced,
            routine_discarded=self.routine_discarded,
        )

    def summary_list(self) -> list[dict[str, Any]]:
        items = list(self._priority) + list(self._routine)
        return [
            {
                "queue_id": item.queue_id,
                "sender_id": item.sender_id,
                "event_type": item.event_type,
                "seq": item.seq,
                "is_priority": item.is_priority,
                "bytes": len(item.raw_bytes),
                "captured_at_ms": item.captured_at_ms,
                "attempts": item.attempts,
            }
            for item in items[:25]
        ]


@dataclass
class VirtualGateway:
    node_id: str
    hardware_id: str
    key_hex: str
    credential: str
    zone_code: str
    next_seq: int = 1
    boot_nonce: str = field(default_factory=generate_nonce)
    uplink_cut: bool = False
    last_heartbeat_at: float = 0.0
    last_receipt_at_ms: int | None = None
    last_error: str = ""


@dataclass
class VirtualAnchor:
    node_id: str
    hardware_id: str
    key_hex: str
    zone_code: str
    zone_name: str
    next_seq: int = 1
    boot_nonce: str = field(default_factory=generate_nonce)
    online: bool = True
    last_heartbeat_at: float = 0.0
    last_heartbeat_ms: int | None = None


@dataclass
class VirtualWearable:
    node_id: str
    hardware_id: str
    key_hex: str
    personnel_name: str
    profile: str = "bme688"  # "bme688" | "mq7_legacy"
    zone_code: str = "UNASSIGNED"
    anchor_id: str = ""
    link_state: str = "CURRENT"
    hop: int = 1
    rssi: int = -58
    next_seq: int = 1
    boot_nonce: str = field(default_factory=generate_nonce)
    online: bool = True
    sim_flag: bool = False
    auto_drift: bool = True
    temp_c: float = 27.8
    humidity_pct: float = 68.5
    pressure_pa: float = 101325.0
    gas_resistance_ohm: float = 54000.0
    co_ppm: float = 11.0
    gas_valid: bool = True
    warming: bool = False
    battery_v: float = 3.94
    battery_pct: float = 86.0
    fall_detected: bool = False
    fault_env: bool = False
    fault_motion: bool = False
    fault_battery: bool = False
    active_alert_sequences: list[int] = field(default_factory=list)
    cycle_count: int = 0
    last_sent_at_ms: int | None = None


@dataclass
class PendingVirtualNode:
    hardware_id: str
    chip_mac: str
    key_hex: str
    boot_nonce: str = field(default_factory=generate_nonce)
    sync_nonce: str = field(default_factory=generate_nonce)
    next_seq: int = 1
    status: str = "DISCOVERING"  # DISCOVERING | GATEWAY_RECEIVED | COMMISSIONED | REJECTED
    clock_synced: bool = False
    key_preenrolled: bool = False
    commissioned_node_id: str = ""
    commissioned_role: str = ""
    commissioned_zone: str = ""
    last_beacon_at: float = 0.0
    last_error: str = ""


class SimulatorEngine:
    """Thread-safe virtual ESP32 mesh simulation controller."""

    def __init__(
        self,
        profile: dict[str, Any],
        *,
        profile_path: Path | None = None,
        project_root: Path | None = None,
        transport_factory: Callable[[dict[str, Any], Callable[[dict[str, Any]], None]], Any] | None = None,
    ):
        self.profile = profile
        self.profile_path = profile_path
        self.project_root = project_root or Path.cwd()
        self._transport_factory = transport_factory
        self._lock = threading.RLock()
        self._flush_lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self.installation_id: str = profile["installation_id"]
        self.site: dict[str, Any] = dict(profile["site"])
        self.zones: list[dict[str, Any]] = list(profile.get("zones", []))
        self.physical_nodes: list[dict[str, Any]] = list(profile.get("physical_nodes", []))
        self.warnings: list[str] = list(profile.get("warnings", []))
        self.compose_file: str = profile.get("compose_file", "docker-compose.yml")
        self.transport_cfg: dict[str, Any] = dict(profile.get("transport", {}))

        gw = profile["gateway"]
        self.gateway = VirtualGateway(
            node_id=gw["node_id"],
            hardware_id=gw["hardware_id"],
            key_hex=gw["key_hex"],
            credential=gw["credential"],
            zone_code=gw["zone_code"],
            next_seq=int(gw.get("next_seq", 1)),
        )
        self.anchors: dict[str, VirtualAnchor] = {
            a["node_id"]: VirtualAnchor(
                node_id=a["node_id"],
                hardware_id=a["hardware_id"],
                key_hex=a["key_hex"],
                zone_code=a["zone_code"],
                zone_name=a.get("zone_name", a["zone_code"]),
                next_seq=int(a.get("next_seq", 1)),
            )
            for a in profile.get("anchors", [])
        }
        self.wearables: dict[str, VirtualWearable] = {}
        for idx, w in enumerate(profile.get("wearables", [])):
            self.wearables[w["node_id"]] = VirtualWearable(
                node_id=w["node_id"],
                hardware_id=w["hardware_id"],
                key_hex=w["key_hex"],
                personnel_name=w.get("personnel_name", w["node_id"]),
                profile=w.get("profile", "bme688"),
                zone_code=w.get("zone_code", self.gateway.zone_code),
                anchor_id=w.get("anchor_id", ""),
                next_seq=int(w.get("next_seq", 1)),
                temp_c=round(27.2 + idx * 0.6, 1),
                humidity_pct=round(66.0 + idx * 3.0, 1),
                gas_resistance_ohm=round(56000.0 - idx * 3500.0, 1),
                battery_v=round(4.02 - idx * 0.06, 2),
                battery_pct=round(92.0 - idx * 5.0, 1),
            )
        self.pending_nodes: dict[str, PendingVirtualNode] = {}
        self.queue = PriorityOfflineQueue()
        self.running = False
        self.tick_interval_s = 3.0
        self.boot_time_monotonic = time.monotonic()
        self._logs: deque[dict[str, Any]] = deque(maxlen=MAX_LOG_ENTRIES)
        self._log_seq = 0
        self._queue_seq = 0
        self._stats = {
            "sent_ok": 0,
            "sent_failed": 0,
            "receipts_verified": 0,
            "deduplicated": 0,
            "commands_confirmed": 0,
        }
        self._last_persist_at = 0.0
        self._transport = self._build_transport()

    def _build_transport(self):
        if self._transport_factory is not None:
            return self._transport_factory(self.transport_cfg, self._handle_async_command)

        mode = str(self.transport_cfg.get("mode", "https")).lower()
        if mode == "mqtt":
            return MqttTransport(
                host=self.transport_cfg.get("mqtt_host", "127.0.0.1"),
                port=int(self.transport_cfg.get("mqtt_port", 8883)),
                gateway_id=self.gateway.node_id,
                gateway_credential=self.gateway.credential,
                ca_cert=self.transport_cfg.get("mqtt_ca_cert") or self.transport_cfg.get("ca_cert"),
                insecure_tls=bool(self.transport_cfg.get("insecure_tls", False)),
                on_command=self._handle_async_command,
            )

        return HttpTransport(
            base_url=self.transport_cfg.get("backend_url", "https://127.0.0.1"),
            gateway_id=self.gateway.node_id,
            gateway_credential=self.gateway.credential,
            ca_cert=self.transport_cfg.get("ca_cert"),
            connect_host=self.transport_cfg.get("connect_host"),
            connect_port=self.transport_cfg.get("connect_port"),
            insecure_tls=bool(self.transport_cfg.get("insecure_tls", False)),
        )

    def _uptime_ms(self) -> int:
        return max(100, int((time.monotonic() - self.boot_time_monotonic) * 1000))

    def _append_log(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._log_seq += 1
            entry["id"] = self._log_seq
            entry["ts_ms"] = now_ms()
            self._logs.append(entry)

    def _find_anchor_for_zone(self, zone_code: str) -> VirtualAnchor | None:
        for anchor in self.anchors.values():
            if anchor.zone_code == zone_code:
                return anchor
        return None

    def _anchor_context_for(self, wearable: VirtualWearable) -> dict[str, Any] | None:
        if wearable.link_state == "UNKNOWN" or not wearable.anchor_id:
            return None
        anchor = self.anchors.get(wearable.anchor_id)
        zone_code = anchor.zone_code if anchor else wearable.zone_code
        return {
            "id": wearable.anchor_id,
            "zone": zone_code,
            "state": wearable.link_state,
            "hop": int(wearable.hop),
            "rssi": int(wearable.rssi),
        }

    def _enqueue_frame(
        self,
        *,
        sender_id: str,
        hardware_id: str,
        event_type: str,
        seq: int,
        raw_bytes: bytes,
        body_digest: str,
        key_bytes: bytes,
        captured_at_ms: int | None,
        kind: str = "OPERATIONAL",
        summary: str = "",
    ) -> QueuedFrame:
        with self._lock:
            self._queue_seq += 1
            item = QueuedFrame(
                queue_id=f"q-{self._queue_seq}",
                sender_id=sender_id,
                hardware_id=hardware_id,
                event_type=event_type,
                seq=seq,
                is_priority=event_type in ("ALERT", "LOCAL_ACK"),
                raw_bytes=raw_bytes,
                body_digest=body_digest,
                key_bytes=key_bytes,
                captured_at_ms=captured_at_ms,
                kind=kind,
                summary=summary,
            )
            pushed = self.queue.push(item)
            if not pushed:
                self._append_log({
                    "event_type": event_type,
                    "sender_id": sender_id,
                    "hardware_id": hardware_id,
                    "seq": seq,
                    "ok": False,
                    "status_code": 0,
                    "error": "Priority queue full (120/120); event rejected.",
                    "receipt_verified": False,
                    "queued": True,
                })
                raise RuntimeError("Priority queue capacity reached.")
            return item

    def _deliver_item(self, item: QueuedFrame) -> bool:
        with self._lock:
            transport = self._transport
            gw_cut = self.gateway.uplink_cut
        if gw_cut:
            return False

        item.attempts += 1
        if item.kind == "PROV_REQ":
            res: TransportResult = transport.send_prov_req(item.raw_bytes)
        else:
            res = transport.send_event(item.raw_bytes)

        verified_proof = False
        recorded = False
        deduplicated = False
        control_payload = None
        err = res.error

        if res.ok and isinstance(res.body, dict):
            recorded = bool(res.body.get("recorded", False))
            deduplicated = bool(res.body.get("deduplicated", False))
            control_payload = res.body.get("control")
            if item.kind == "PROV_REQ":
                verified_proof = res.body.get("status") == "ok" and bool(res.body.get("discovered"))
            else:
                verified_proof = verify_persistence_receipt(
                    res.body,
                    expected_installation=self.installation_id,
                    expected_hardware=item.hardware_id,
                    expected_sender=item.sender_id,
                    expected_event_type=item.event_type,
                    expected_seq=item.seq,
                    expected_body_digest=item.body_digest,
                    key_bytes=item.key_bytes,
                )
                if not verified_proof and not err:
                    err = "Backend receipt or persistence_receipt HMAC proof verification failed."
        elif not err:
            err = f"Transport rejected frame ({res.status_code})"

        remove_from_queue = False
        if res.ok and verified_proof:
            remove_from_queue = True
        elif not res.ok and 400 <= res.status_code < 500 and res.status_code not in (401, 403, 408, 429):
            # Permanent schema/validation error: drop so head-of-line doesn't stall queue.
            remove_from_queue = True

        with self._lock:
            if remove_from_queue:
                self.queue.remove(item.queue_id)
            if res.ok and verified_proof:
                self._stats["sent_ok"] += 1
                self._stats["receipts_verified"] += 1
                if deduplicated:
                    self._stats["deduplicated"] += 1
                self.gateway.last_receipt_at_ms = now_ms()
                self.gateway.last_error = ""
                if item.sender_id in self.wearables:
                    self.wearables[item.sender_id].last_sent_at_ms = now_ms()
                elif item.sender_id in self.anchors:
                    self.anchors[item.sender_id].last_heartbeat_ms = now_ms()
            else:
                self._stats["sent_failed"] += 1
                self.gateway.last_error = err

        try:
            frame_preview = json.loads(item.raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            frame_preview = {}

        self._append_log({
            "event_type": item.event_type,
            "sender_id": item.sender_id,
            "hardware_id": item.hardware_id,
            "seq": item.seq,
            "transport": res.transport,
            "ok": bool(res.ok and verified_proof),
            "status_code": res.status_code,
            "recorded": recorded,
            "deduplicated": deduplicated,
            "receipt_verified": verified_proof,
            "latency_ms": res.latency_ms,
            "summary": item.summary,
            "error": err,
            "request_frame": frame_preview,
            "response_body": res.body,
        })

        if control_payload:
            self._handle_control_payload(control_payload)

        return bool(res.ok and verified_proof)

    def flush_queue(self, max_items: int = 64) -> int:
        """Flush queued frames in strict priority-before-routine order."""
        flushed = 0
        with self._flush_lock:
            for _ in range(max_items):
                with self._lock:
                    if self.gateway.uplink_cut:
                        break
                    nxt = self.queue.peek_next()
                if nxt is None:
                    break
                ok = self._deliver_item(nxt)
                if ok:
                    flushed += 1
                else:
                    # If still in queue (transient outage / auth / proof failure), stop flushing.
                    with self._lock:
                        still_head = self.queue.peek_next()
                    if still_head and still_head.queue_id == nxt.queue_id:
                        break
        return flushed

    def _emit_queued(self, item: QueuedFrame, *, flush_now: bool = True) -> dict[str, Any]:
        with self._lock:
            uplink_cut = self.gateway.uplink_cut
        if uplink_cut:
            self._append_log({
                "event_type": item.event_type,
                "sender_id": item.sender_id,
                "hardware_id": item.hardware_id,
                "seq": item.seq,
                "transport": self.transport_cfg.get("mode", "https").upper(),
                "ok": False,
                "status_code": 0,
                "recorded": False,
                "deduplicated": False,
                "receipt_verified": False,
                "queued": True,
                "summary": f"[BUFFERED OFFLINE] {item.summary}",
                "error": "Gateway uplink cut; retained in priority store-and-forward queue.",
                "request_frame": json.loads(item.raw_bytes.decode("utf-8")),
                "response_body": None,
            })
            return {"queued": True, "delivered": False}
        if flush_now:
            self.flush_queue()
        with self._lock:
            delivered = not self.queue.contains(item.queue_id)
        return {"queued": not delivered, "delivered": delivered}

    def _handle_async_command(self, control: dict[str, Any]) -> None:
        self._handle_control_payload(control)

    def _handle_control_payload(self, control: dict[str, Any]) -> None:
        if not isinstance(control, dict):
            return
        hw_id = control.get("hardware_id")
        if not isinstance(hw_id, str) or not hw_id:
            return

        with self._lock:
            key_hex = None
            boot_nonce = ""
            pending = self.pending_nodes.get(hw_id)
            if pending:
                key_hex = pending.key_hex
                boot_nonce = pending.boot_nonce
            else:
                for w in self.wearables.values():
                    if w.hardware_id == hw_id:
                        key_hex = w.key_hex
                        boot_nonce = w.boot_nonce
                        break
                if key_hex is None:
                    for a in self.anchors.values():
                        if a.hardware_id == hw_id:
                            key_hex = a.key_hex
                            boot_nonce = a.boot_nonce
                            break
                if key_hex is None and self.gateway.hardware_id == hw_id:
                    key_hex = self.gateway.key_hex
                    boot_nonce = self.gateway.boot_nonce

        if not key_hex:
            return

        try:
            body = verify_control_frame(control, decode_key_hex(key_hex))
        except (ValueError, TypeError) as exc:
            self._append_log({
                "event_type": "CONTROL",
                "sender_id": hw_id,
                "hardware_id": hw_id,
                "seq": 0,
                "ok": False,
                "status_code": 0,
                "error": f"Control verification failed: {exc}",
                "receipt_verified": False,
            })
            return

        if body.get("installation_id") != self.installation_id or body.get("hardware_id") != hw_id:
            return

        kind = body.get("kind")
        if kind == "TIME_RESPONSE" and pending is not None:
            try:
                server_time_ms = int(body.get("server_time_ms", 0))
            except (TypeError, ValueError):
                return
            if body.get("sync_nonce") == pending.sync_nonce and server_time_ms >= 1_700_000_000_000:
                with self._lock:
                    pending.clock_synced = True
                self._append_log({
                    "event_type": "TIME_SYNC",
                    "sender_id": f"PROV-{hw_id}",
                    "hardware_id": hw_id,
                    "seq": 0,
                    "ok": True,
                    "status_code": 200,
                    "receipt_verified": True,
                    "summary": "Signed clock TIME_RESPONSE verified.",
                    "response_body": body,
                })
            return

        if kind in ("PROVISION", "DIAGNOSTIC"):
            if body.get("boot_nonce") != boot_nonce:
                return
            cmd_id = str(body.get("command_id", ""))
            node_id = str(body.get("node_id", ""))
            payload = body.get("payload") or {}

            with self._lock:
                transport = self._transport
                if pending is not None:
                    pending.status = "GATEWAY_RECEIVED"

            gw_receipt = build_gateway_receipt(
                installation_id=self.installation_id,
                command_id=cmd_id,
                node_id=node_id,
            )
            transport.send_command_result(gw_receipt)

            key_bytes = decode_key_hex(key_hex)
            confirm_bytes = build_command_result_frame(
                installation_id=self.installation_id,
                hardware_id=hw_id,
                key_bytes=key_bytes,
                boot_nonce=boot_nonce,
                node_id=node_id,
                command_id=cmd_id,
                state="DEVICE_CONFIRMED",
            )
            res = transport.send_command_result(confirm_bytes)
            confirmed = bool(res.ok and isinstance(res.body, dict) and res.body.get("state") == "DEVICE_CONFIRMED")

            with self._lock:
                if confirmed:
                    self._stats["commands_confirmed"] += 1
                    if kind == "PROVISION" and pending is not None:
                        role = str(payload.get("role", "WEARABLE"))
                        zone_code = str(payload.get("zone", "UNASSIGNED"))
                        pending.status = "COMMISSIONED"
                        pending.commissioned_node_id = node_id
                        pending.commissioned_role = role
                        pending.commissioned_zone = zone_code
                        if role == "ANCHOR":
                            self.anchors[node_id] = VirtualAnchor(
                                node_id=node_id,
                                hardware_id=hw_id,
                                key_hex=key_hex,
                                zone_code=zone_code,
                                zone_name=zone_code,
                                next_seq=max(pending.next_seq, 10),
                                boot_nonce=boot_nonce,
                            )
                        else:
                            default_anchor = self._find_anchor_for_zone(zone_code)
                            if default_anchor is None and self.anchors:
                                default_anchor = next(iter(self.anchors.values()))
                            self.wearables[node_id] = VirtualWearable(
                                node_id=node_id,
                                hardware_id=hw_id,
                                key_hex=key_hex,
                                personnel_name=node_id,
                                profile="bme688",
                                zone_code=default_anchor.zone_code if default_anchor else zone_code,
                                anchor_id=default_anchor.node_id if default_anchor else "",
                                next_seq=max(pending.next_seq, 10),
                                boot_nonce=boot_nonce,
                            )
                        del self.pending_nodes[hw_id]
                elif pending is not None:
                    pending.last_error = res.error or "Confirmation rejected"

            self._append_log({
                "event_type": f"CMD_{kind}",
                "sender_id": node_id,
                "hardware_id": hw_id,
                "seq": 0,
                "transport": res.transport,
                "ok": confirmed,
                "status_code": res.status_code,
                "receipt_verified": confirmed,
                "latency_ms": res.latency_ms,
                "summary": f"{kind} command {cmd_id[:8]} -> {'DEVICE_CONFIRMED' if confirmed else res.error}",
                "response_body": res.body,
            })
            if confirmed:
                self.persist_profile()

    def send_gateway_heartbeat(self) -> dict[str, Any]:
        with self._lock:
            gw = self.gateway
            gw.next_seq += 1
            seq = gw.next_seq
            gw.last_heartbeat_at = time.monotonic()
            captured = now_ms()
            peer_count = sum(1 for a in self.anchors.values() if a.online) + sum(
                1 for w in self.wearables.values() if w.online
            )
            _, raw, digest = build_heartbeat_frame(
                installation_id=self.installation_id,
                hardware_id=gw.hardware_id,
                key_bytes=decode_key_hex(gw.key_hex),
                sender_id=gw.node_id,
                role="GATEWAY",
                boot_nonce=gw.boot_nonce,
                seq=seq,
                zone=gw.zone_code,
                uptime_ms=self._uptime_ms(),
                captured_at_ms=captured,
                mesh_nodes=peer_count,
                battery_v=None,
                battery_pct=None,
                queue_diag=self.queue.diagnostics(),
                persistence_degraded=self.queue.storage_degraded,
            )
            item = self._enqueue_frame(
                sender_id=gw.node_id,
                hardware_id=gw.hardware_id,
                event_type="HEARTBEAT",
                seq=seq,
                raw_bytes=raw,
                body_digest=digest,
                key_bytes=decode_key_hex(gw.key_hex),
                captured_at_ms=captured,
                summary=f"Gateway heartbeat (priority_q={self.queue.count_priority()})",
            )
        return self._emit_queued(item)

    def send_anchor_heartbeat(self, anchor_id: str) -> dict[str, Any]:
        with self._lock:
            anchor = self.anchors[anchor_id]
            anchor.next_seq += 1
            seq = anchor.next_seq
            anchor.last_heartbeat_at = time.monotonic()
            captured = now_ms()
            key_bytes = decode_key_hex(anchor.key_hex)
            _, raw, digest = build_heartbeat_frame(
                installation_id=self.installation_id,
                hardware_id=anchor.hardware_id,
                key_bytes=key_bytes,
                sender_id=anchor.node_id,
                role="ANCHOR",
                boot_nonce=anchor.boot_nonce,
                seq=seq,
                zone=anchor.zone_code,
                uptime_ms=self._uptime_ms(),
                captured_at_ms=captured,
                mesh_nodes=len(self.wearables) + len(self.anchors),
                battery_v=4.10,
                battery_pct=96.0,
            )
            item = self._enqueue_frame(
                sender_id=anchor.node_id,
                hardware_id=anchor.hardware_id,
                event_type="HEARTBEAT",
                seq=seq,
                raw_bytes=raw,
                body_digest=digest,
                key_bytes=key_bytes,
                captured_at_ms=captured,
                summary=f"Anchor heartbeat @ {anchor.zone_code}",
            )
        return self._emit_queued(item)

    def send_wearable_telemetry(self, node_id: str, *, apply_drift: bool = False) -> dict[str, Any]:
        with self._lock:
            w = self.wearables[node_id]
            if apply_drift and w.auto_drift:
                w.temp_c = round(max(18.0, min(42.0, w.temp_c + random.uniform(-0.2, 0.2))), 1)
                w.humidity_pct = round(max(30.0, min(95.0, w.humidity_pct + random.uniform(-0.6, 0.6))), 1)
                w.pressure_pa = round(max(95000.0, min(105000.0, w.pressure_pa + random.uniform(-12.0, 12.0))), 1)
                if not w.fall_detected and w.gas_resistance_ohm > 12000.0:
                    w.gas_resistance_ohm = round(max(15000.0, min(120000.0, w.gas_resistance_ohm + random.uniform(-450.0, 450.0))), 0)
                if w.profile == "mq7_legacy" and not w.fall_detected and w.co_ppm < 24.0:
                    w.co_ppm = round(max(2.0, min(23.0, w.co_ppm + random.uniform(-0.4, 0.4))), 1)
                w.battery_v = round(max(3.25, w.battery_v - 0.002), 3)
                w.battery_pct = round(max(5.0, ((w.battery_v - 3.0) / 1.2) * 100.0), 1)

            w.next_seq += 1
            seq = w.next_seq
            captured = now_ms()
            key_bytes = decode_key_hex(w.key_hex)
            anchor_ctx = self._anchor_context_for(w)
            has_co = w.profile == "mq7_legacy"
            _, raw, digest = build_telemetry_frame(
                installation_id=self.installation_id,
                hardware_id=w.hardware_id,
                key_bytes=key_bytes,
                sender_id=w.node_id,
                role="WEARABLE",
                boot_nonce=w.boot_nonce,
                seq=seq,
                zone=w.zone_code,
                uptime_ms=self._uptime_ms(),
                captured_at_ms=captured,
                temp_c=w.temp_c,
                humidity_pct=w.humidity_pct,
                pressure_pa=w.pressure_pa,
                gas_resistance_ohm=w.gas_resistance_ohm,
                gas_valid=w.gas_valid,
                warming=w.warming,
                has_co=has_co,
                co_ppm=w.co_ppm,
                battery_v=w.battery_v,
                battery_pct=w.battery_pct,
                fall_detected=w.fall_detected,
                is_simulated=w.sim_flag,
                fault_env=w.fault_env,
                fault_motion=w.fault_motion,
                fault_battery=w.fault_battery,
                anchor=anchor_ctx,
            )
            metric_label = f"CO {w.co_ppm} ppm" if has_co else f"T={w.temp_c}°C Gas={int(w.gas_resistance_ohm)}Ω"
            item = self._enqueue_frame(
                sender_id=w.node_id,
                hardware_id=w.hardware_id,
                event_type="TELEMETRY",
                seq=seq,
                raw_bytes=raw,
                body_digest=digest,
                key_bytes=key_bytes,
                captured_at_ms=captured,
                summary=f"{metric_label} @ {w.zone_code} ({w.link_state}, hop={w.hop})",
            )
        return self._emit_queued(item)

    def send_wearable_heartbeat(self, node_id: str) -> dict[str, Any]:
        with self._lock:
            w = self.wearables[node_id]
            w.next_seq += 1
            seq = w.next_seq
            captured = now_ms()
            key_bytes = decode_key_hex(w.key_hex)
            anchor_ctx = self._anchor_context_for(w)
            _, raw, digest = build_heartbeat_frame(
                installation_id=self.installation_id,
                hardware_id=w.hardware_id,
                key_bytes=key_bytes,
                sender_id=w.node_id,
                role="WEARABLE",
                boot_nonce=w.boot_nonce,
                seq=seq,
                zone=w.zone_code,
                uptime_ms=self._uptime_ms(),
                captured_at_ms=captured,
                mesh_nodes=len(self.anchors) + 1,
                battery_v=None if w.fault_battery else w.battery_v,
                battery_pct=None if w.fault_battery else w.battery_pct,
                queue_diag=default_queue_diagnostics(priority_capacity=12, priority_count=0),
                anchor=anchor_ctx,
            )
            item = self._enqueue_frame(
                sender_id=w.node_id,
                hardware_id=w.hardware_id,
                event_type="HEARTBEAT",
                seq=seq,
                raw_bytes=raw,
                body_digest=digest,
                key_bytes=key_bytes,
                captured_at_ms=captured,
                summary=f"Wearable heartbeat (batt={w.battery_v}V)",
            )
        return self._emit_queued(item)

    def trigger_wearable_alert(
        self,
        node_id: str,
        *,
        severity: str,
        code: str,
        details: str,
        trigger_value: float = 1.0,
        mark_fall: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            w = self.wearables[node_id]
            if mark_fall:
                w.fall_detected = True
            w.next_seq += 1
            seq = w.next_seq
            w.active_alert_sequences = (w.active_alert_sequences + [seq])[-2:]
            captured = now_ms()
            key_bytes = decode_key_hex(w.key_hex)
            anchor_ctx = self._anchor_context_for(w)
            _, raw, digest = build_alert_frame(
                installation_id=self.installation_id,
                hardware_id=w.hardware_id,
                key_bytes=key_bytes,
                sender_id=w.node_id,
                role="WEARABLE",
                boot_nonce=w.boot_nonce,
                seq=seq,
                zone=w.zone_code,
                uptime_ms=self._uptime_ms(),
                captured_at_ms=captured,
                severity=severity,
                code=code,
                details=details,
                trigger_value=trigger_value,
                anchor=anchor_ctx,
            )
            item = self._enqueue_frame(
                sender_id=w.node_id,
                hardware_id=w.hardware_id,
                event_type="ALERT",
                seq=seq,
                raw_bytes=raw,
                body_digest=digest,
                key_bytes=key_bytes,
                captured_at_ms=captured,
                summary=f"[{severity}] {code} @ {w.zone_code}",
            )
        return self._emit_queued(item)

    def trigger_local_ack(self, node_id: str, held_ms: int = 2000) -> dict[str, Any]:
        with self._lock:
            w = self.wearables[node_id]
            w.fall_detected = False
            w.next_seq += 1
            seq = w.next_seq
            refs = list(w.active_alert_sequences)
            w.active_alert_sequences.clear()
            captured = now_ms()
            key_bytes = decode_key_hex(w.key_hex)
            anchor_ctx = self._anchor_context_for(w)
            _, raw, digest = build_local_ack_frame(
                installation_id=self.installation_id,
                hardware_id=w.hardware_id,
                key_bytes=key_bytes,
                sender_id=w.node_id,
                role="WEARABLE",
                boot_nonce=w.boot_nonce,
                seq=seq,
                zone=w.zone_code,
                uptime_ms=self._uptime_ms(),
                captured_at_ms=captured,
                cleared_alarms=0x03,
                held_ms=held_ms,
                cleared_event_sequences=refs,
                anchor=anchor_ctx,
            )
            item = self._enqueue_frame(
                sender_id=w.node_id,
                hardware_id=w.hardware_id,
                event_type="LOCAL_ACK",
                seq=seq,
                raw_bytes=raw,
                body_digest=digest,
                key_bytes=key_bytes,
                captured_at_ms=captured,
                summary=f"2s physical button ack (refs={refs or 'none'})",
            )
        return self._emit_queued(item)

    def update_anchor(self, anchor_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        send_hb = False
        with self._lock:
            anchor = self.anchors[anchor_id]
            if "online" in patch:
                anchor.online = bool(patch["online"])
            if patch.get("heartbeat"):
                send_hb = True
        if send_hb:
            self.send_anchor_heartbeat(anchor_id)
        return self.get_state()

    def update_wearable(self, node_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            w = self.wearables[node_id]
            if "zone_code" in patch:
                new_zone = str(patch["zone_code"])
                w.zone_code = new_zone
                if "anchor_id" not in patch:
                    matched = self._find_anchor_for_zone(new_zone)
                    if matched:
                        w.anchor_id = matched.node_id
            if "anchor_id" in patch:
                w.anchor_id = str(patch["anchor_id"])
                if "zone_code" not in patch and w.anchor_id in self.anchors:
                    w.zone_code = self.anchors[w.anchor_id].zone_code
            if "link_state" in patch:
                link_state = str(patch["link_state"])
                if link_state not in {"CURRENT", "TRANSITIONING", "AMBIGUOUS", "LAST_KNOWN", "UNKNOWN"}:
                    raise ValueError(f"Invalid link_state: {link_state}")
                w.link_state = link_state
            if "profile" in patch:
                profile = str(patch["profile"])
                if profile not in {"bme688", "mq7_legacy"}:
                    raise ValueError(f"Invalid profile: {profile}")
                w.profile = profile
            if "hop" in patch:
                hop = int(patch["hop"])
                if hop < 1:
                    raise ValueError("hop must be >= 1.")
                w.hop = hop
            if "rssi" in patch:
                w.rssi = int(patch["rssi"])
            for float_field in (
                "temp_c",
                "humidity_pct",
                "pressure_pa",
                "gas_resistance_ohm",
                "co_ppm",
                "battery_v",
                "battery_pct",
            ):
                if float_field in patch:
                    setattr(w, float_field, float(patch[float_field]))
            if "battery_v" in patch and "battery_pct" not in patch:
                w.battery_pct = round(max(0.0, min(100.0, ((w.battery_v - 3.0) / 1.2) * 100.0)), 1)
            for bool_field in (
                "online",
                "sim_flag",
                "auto_drift",
                "gas_valid",
                "warming",
                "fall_detected",
                "fault_env",
                "fault_motion",
                "fault_battery",
            ):
                if bool_field in patch:
                    setattr(w, bool_field, bool(patch[bool_field]))
        return self.get_state()

    def perform_wearable_action(self, node_id: str, action: str) -> dict[str, Any]:
        if action == "telemetry":
            return self.send_wearable_telemetry(node_id)
        if action == "heartbeat":
            return self.send_wearable_heartbeat(node_id)
        if action == "panic_sos":
            return self.trigger_wearable_alert(
                node_id,
                severity="CRITICAL",
                code="PANIC_SOS",
                details="Physical SOS panic button pressed on virtual wearable",
                trigger_value=1.0,
            )
        if action == "man_down":
            res = self.trigger_wearable_alert(
                node_id,
                severity="CRITICAL",
                code="MAN_DOWN",
                details="Free-fall + impact + stillness confirmed by IMU",
                trigger_value=2.85,
                mark_fall=True,
            )
            self.send_wearable_telemetry(node_id)
            return res
        if action == "gas_critical":
            with self._lock:
                w = self.wearables[node_id]
                if w.profile == "mq7_legacy":
                    w.co_ppm = 72.5
                    code = "GAS_CO_CRITICAL"
                    val = w.co_ppm
                    details = f"Critical CO concentration {w.co_ppm} ppm (>50 ppm) in {w.zone_code}"
                else:
                    w.gas_resistance_ohm = 4800.0
                    code = "GAS_ANOMALY_CRIT"
                    val = w.gas_resistance_ohm
                    details = f"Severe BME688 VOC/gas resistance drop ({int(w.gas_resistance_ohm)} Ω) in {w.zone_code}"
            res = self.trigger_wearable_alert(
                node_id,
                severity="CRITICAL",
                code=code,
                details=details,
                trigger_value=val,
            )
            self.send_wearable_telemetry(node_id)
            return res
        if action == "gas_warning":
            with self._lock:
                w = self.wearables[node_id]
                if w.profile == "mq7_legacy":
                    w.co_ppm = 31.0
                    code = "GAS_CO_WARNING"
                    val = w.co_ppm
                    details = f"Elevated CO {w.co_ppm} ppm (>=25 ppm) in {w.zone_code}"
                else:
                    w.gas_resistance_ohm = 14500.0
                    code = "GAS_ANOMALY_WARN"
                    val = w.gas_resistance_ohm
                    details = f"Elevated VOC / gas resistance drop ({int(w.gas_resistance_ohm)} Ω) in {w.zone_code}"
            res = self.trigger_wearable_alert(
                node_id,
                severity="WARNING",
                code=code,
                details=details,
                trigger_value=val,
            )
            self.send_wearable_telemetry(node_id)
            return res
        if action == "low_battery":
            with self._lock:
                w = self.wearables[node_id]
                w.battery_v = 3.22
                w.battery_pct = 12.0
            res = self.trigger_wearable_alert(
                node_id,
                severity="WARNING",
                code="LOW_BATTERY",
                details="Li-Ion cell below 3.35V threshold (3.22V)",
                trigger_value=3.22,
            )
            self.send_wearable_telemetry(node_id)
            return res
        if action == "local_ack":
            res = self.trigger_local_ack(node_id, held_ms=2000)
            self.send_wearable_telemetry(node_id)
            return res
        raise ValueError(f"Unsupported wearable action: {action}")

    def spawn_pending_node(self, hardware_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            used_hw = (
                set(self.pending_nodes)
                | {w.hardware_id for w in self.wearables.values()}
                | {a.hardware_id for a in self.anchors.values()}
                | {self.gateway.hardware_id}
            )
            if not hardware_id:
                idx = len(self.pending_nodes) + 1
                while f"SIMNEW{idx:02d}" in used_hw:
                    idx += 1
                hardware_id = f"SIMNEW{idx:02d}"
            else:
                hardware_id = hardware_id.strip()
                if not re.fullmatch(r"SIM[A-Za-z0-9_-]{1,13}", hardware_id):
                    raise ValueError("Custom hardware_id must start with SIM and be 4-16 [A-Za-z0-9_-] characters.")
                if hardware_id in used_hw:
                    raise ValueError(f"Hardware ID {hardware_id} is already in use.")
            suffix = abs(hash(hardware_id)) % 256
            mac = f"24:6F:28:53:{suffix:02X}:{(len(self.pending_nodes) + 17) % 256:02X}"
            node = PendingVirtualNode(
                hardware_id=hardware_id,
                chip_mac=mac,
                key_hex=generate_device_key_hex(),
            )
            self.pending_nodes[hardware_id] = node
        self.send_pending_beacon(hardware_id)
        return self.get_state()

    def send_pending_beacon(self, hardware_id: str) -> dict[str, Any]:
        with self._lock:
            node = self.pending_nodes[hardware_id]
            node.next_seq += 1
            seq = node.next_seq
            node.last_beacon_at = time.monotonic()
            key_bytes = decode_key_hex(node.key_hex)
            _, raw = build_prov_req_packet(
                installation_id=self.installation_id,
                hardware_id=node.hardware_id,
                chip_mac=node.chip_mac,
                key_bytes=key_bytes,
                boot_nonce=node.boot_nonce,
                sync_nonce=node.sync_nonce,
                seq=seq,
                uptime_ms=self._uptime_ms(),
            )
            item = self._enqueue_frame(
                sender_id=f"PROV-{node.hardware_id}",
                hardware_id=node.hardware_id,
                event_type="PROV_REQ",
                seq=seq,
                raw_bytes=raw,
                body_digest="",
                key_bytes=key_bytes,
                captured_at_ms=now_ms(),
                kind="PROV_REQ",
                summary=f"Uncommissioned beacon PROV-{node.hardware_id}",
            )
        return self._emit_queued(item)

    def pre_enroll_pending_key(self, hardware_id: str) -> dict[str, Any]:
        with self._lock:
            node = self.pending_nodes[hardware_id]
            key_hex = node.key_hex
            site_id = int(self.site["id"])
        enroll_pending_device_key(
            self.project_root,
            site_id=site_id,
            hardware_id=hardware_id,
            key_hex=key_hex,
            compose_file=self.compose_file,
        )
        with self._lock:
            if hardware_id in self.pending_nodes:
                self.pending_nodes[hardware_id].key_preenrolled = True
        self.send_pending_beacon(hardware_id)
        return self.get_state()

    def set_uplink_cut(self, cut: bool) -> dict[str, Any]:
        with self._lock:
            self.gateway.uplink_cut = bool(cut)
        if not cut:
            self.flush_queue()
            with self._lock:
                drained = self.queue.peek_next() is None
            if drained:
                self.send_gateway_heartbeat()
        return self.get_state()

    def run_scenario(self, name: str, node_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            if not self.wearables:
                raise ValueError("No virtual wearables available.")
            target_id = node_id if node_id and node_id in self.wearables else next(iter(self.wearables))

        if name == "nominal_shift":
            self.set_uplink_cut(False)
            with self._lock:
                anchor_list = list(self.anchors.values())
                for anc in anchor_list:
                    anc.online = True
                for idx, w in enumerate(self.wearables.values()):
                    w.online = True
                    w.fall_detected = False
                    w.fault_env = False
                    w.fault_motion = False
                    w.fault_battery = False
                    w.sim_flag = False
                    w.link_state = "CURRENT"
                    w.hop = 1
                    w.rssi = -56
                    w.temp_c = round(26.8 + idx * 0.5, 1)
                    w.humidity_pct = 65.0
                    w.pressure_pa = 101325.0
                    w.gas_resistance_ohm = 58000.0
                    w.co_ppm = 9.5
                    w.battery_v = 3.96
                    w.battery_pct = 88.0
                    if anchor_list:
                        anc = anchor_list[idx % len(anchor_list)]
                        w.anchor_id = anc.node_id
                        w.zone_code = anc.zone_code
                anchor_ids = list(self.anchors)
                wearable_ids = list(self.wearables)
            for anc_id in anchor_ids:
                self.send_anchor_heartbeat(anc_id)
            self.send_gateway_heartbeat()
            for w_id in wearable_ids:
                self.send_wearable_telemetry(w_id)
            return {"scenario": name, "target": target_id}

        if name == "zone_transition":
            self.set_uplink_cut(False)
            with self._lock:
                anchor_list = list(self.anchors.values())
                w = self.wearables[target_id]
                w.online = True
                next_anc = anchor_list[0] if anchor_list else None
                for i, anc in enumerate(anchor_list):
                    if anc.node_id == w.anchor_id:
                        next_anc = anchor_list[(i + 1) % len(anchor_list)]
                        break
                w.link_state = "TRANSITIONING"
                w.hop = 1
                w.rssi = -79
                if next_anc is not None:
                    next_anc.online = True
            self.send_wearable_telemetry(target_id)
            if next_anc is not None:
                self.send_anchor_heartbeat(next_anc.node_id)
                with self._lock:
                    w = self.wearables[target_id]
                    w.anchor_id = next_anc.node_id
                    w.zone_code = next_anc.zone_code
                    w.link_state = "CURRENT"
                    w.hop = 1
                    w.rssi = -54
                self.send_wearable_telemetry(target_id)
            return {"scenario": name, "target": target_id}

        if name == "underground_emergency":
            self.set_uplink_cut(False)
            with self._lock:
                w = self.wearables[target_id]
                w.online = True
                w.fault_env = False
                w.fault_motion = False
                w.fall_detected = True
                if w.profile == "mq7_legacy":
                    w.co_ppm = 68.0
                else:
                    w.gas_resistance_ohm = 5200.0
            self.perform_wearable_action(target_id, "man_down")
            return {"scenario": name, "target": target_id}

        if name == "local_ack_clear":
            self.set_uplink_cut(False)
            with self._lock:
                w = self.wearables[target_id]
                w.fall_detected = False
                w.gas_resistance_ohm = 54000.0
                w.co_ppm = 10.0
            self.perform_wearable_action(target_id, "local_ack")
            return {"scenario": name, "target": target_id}

        if name == "outage_priority_replay":
            self.set_uplink_cut(True)
            self.send_wearable_telemetry(target_id)
            self.send_wearable_telemetry(target_id)
            self.perform_wearable_action(target_id, "panic_sos")
            return {"scenario": name, "target": target_id, "priority_queued": self.queue.count_priority()}

        if name == "spawn_commissioning":
            self.set_uplink_cut(False)
            self.spawn_pending_node()
            return {"scenario": name}

        raise ValueError(f"Unknown scenario: {name}")

    def test_connection(self) -> dict[str, Any]:
        with self._lock:
            transport = self._transport
            uplink_cut = self.gateway.uplink_cut
        if isinstance(transport, HttpTransport):
            health = transport.check_health()
        else:
            health = TransportResult(ok=True, status_code=200, body={"status": "mqtt_configured"}, transport="MQTT")
        hb_res = {"queued": True, "delivered": False} if uplink_cut else self.send_gateway_heartbeat()
        return {
            "health_ok": health.ok,
            "health_status": health.status_code,
            "health_body": health.body,
            "health_error": health.error,
            "uplink_cut": uplink_cut,
            "gateway_heartbeat": hb_res,
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        rebuild = False
        with self._lock:
            if "tick_interval_s" in patch:
                self.tick_interval_s = max(0.5, min(30.0, float(patch["tick_interval_s"])))
            if "transport_mode" in patch:
                mode = str(patch["transport_mode"]).lower()
                if mode not in ("https", "http", "mqtt"):
                    raise ValueError("Unsupported transport mode.")
                if mode == "mqtt" and not mqtt_available() and self._transport_factory is None:
                    raise RuntimeError("paho-mqtt is not installed; install paho-mqtt or use HTTPS transport.")
                self.transport_cfg["mode"] = mode
                rebuild = True
            if "insecure_tls" in patch:
                self.transport_cfg["insecure_tls"] = bool(patch["insecure_tls"])
                rebuild = True
            if rebuild:
                old = self._transport
                self._transport = self._build_transport()
                old.close()
        self._wake_event.set()
        return self.get_state()

    def start(self) -> None:
        with self._lock:
            if self.running and self._thread is not None and self._thread.is_alive():
                return
            self.running = True
            self._stop_event.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run_loop, name="compallette-sim-loop", daemon=True)
                self._thread.start()
        self._wake_event.set()

    def pause(self) -> None:
        with self._lock:
            self.running = False
        self._wake_event.set()
        self.persist_profile()

    def stop(self) -> None:
        with self._lock:
            self.running = False
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self.persist_profile()
        with contextlib.suppress(OSError, RuntimeError):
            self._transport.close()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                is_running = self.running
                interval = self.tick_interval_s
                gw_cut = self.gateway.uplink_cut
            if is_running:
                try:
                    self._tick_once(flush=not gw_cut)
                except (OSError, ValueError, RuntimeError, KeyError) as exc:
                    self._append_log({
                        "event_type": "ENGINE",
                        "sender_id": self.gateway.node_id,
                        "hardware_id": self.gateway.hardware_id,
                        "seq": 0,
                        "ok": False,
                        "status_code": 0,
                        "error": f"Simulation tick error: {exc}",
                        "receipt_verified": False,
                    })
                if time.monotonic() - self._last_persist_at >= 15.0:
                    self.persist_profile()
                    self._last_persist_at = time.monotonic()
            self._wake_event.wait(timeout=interval if is_running else 0.5)
            self._wake_event.clear()

    def _tick_once(self, *, flush: bool = True) -> None:
        now_mono = time.monotonic()
        with self._lock:
            anchor_ids = [
                a.node_id
                for a in self.anchors.values()
                if a.online and (now_mono - a.last_heartbeat_at >= ANCHOR_HEARTBEAT_INTERVAL_S)
            ]
            gw_due = now_mono - self.gateway.last_heartbeat_at >= ANCHOR_HEARTBEAT_INTERVAL_S
            wearable_ids = [w.node_id for w in self.wearables.values() if w.online]
            pending_ids = [
                p.hardware_id
                for p in self.pending_nodes.values()
                if p.status == "DISCOVERING" and (now_mono - p.last_beacon_at >= PROV_BEACON_INTERVAL_S)
            ]

        for anc_id in anchor_ids:
            self.send_anchor_heartbeat(anc_id)
        if gw_due:
            self.send_gateway_heartbeat()
        for w_id in wearable_ids:
            with self._lock:
                self.wearables[w_id].cycle_count += 1
                hb_due = self.wearables[w_id].cycle_count % 5 == 0
            self.send_wearable_telemetry(w_id, apply_drift=True)
            if hb_due:
                self.send_wearable_heartbeat(w_id)
        for hw_id in pending_ids:
            self.send_pending_beacon(hw_id)
        if flush:
            self.flush_queue()

    def persist_profile(self) -> None:
        if self.profile_path is None:
            return
        with self._lock:
            updated = json.loads(json.dumps(self.profile))
            updated["transport"] = dict(self.transport_cfg)
            updated["gateway"]["next_seq"] = self.gateway.next_seq
            updated["anchors"] = [
                {
                    "node_id": a.node_id,
                    "hardware_id": a.hardware_id,
                    "key_hex": a.key_hex,
                    "zone_code": a.zone_code,
                    "zone_name": a.zone_name,
                    "next_seq": a.next_seq,
                }
                for a in self.anchors.values()
            ]
            updated["wearables"] = [
                {
                    "node_id": w.node_id,
                    "hardware_id": w.hardware_id,
                    "key_hex": w.key_hex,
                    "personnel_name": w.personnel_name,
                    "profile": w.profile,
                    "zone_code": w.zone_code,
                    "anchor_id": w.anchor_id,
                    "next_seq": w.next_seq,
                }
                for w in self.wearables.values()
            ]
            self.profile = updated
        write_private_json(self.profile_path, updated)

    def get_state(self) -> dict[str, Any]:
        """Return sanitized UI state (never exposes gateway credentials or commissioned keys)."""
        with self._lock:
            return {
                "running": self.running,
                "tick_interval_s": self.tick_interval_s,
                "installation_id": self.installation_id,
                "site": self.site,
                "zones": self.zones,
                "physical_nodes": self.physical_nodes,
                "warnings": self.warnings,
                "transport": {
                    "mode": self.transport_cfg.get("mode", "https"),
                    "backend_url": self.transport_cfg.get("backend_url", ""),
                    "connect_host": self.transport_cfg.get("connect_host", ""),
                    "connect_port": self.transport_cfg.get("connect_port", 443),
                    "insecure_tls": bool(self.transport_cfg.get("insecure_tls", False)),
                    "mqtt_available": mqtt_available() or self._transport_factory is not None,
                },
                "gateway": {
                    "node_id": self.gateway.node_id,
                    "hardware_id": self.gateway.hardware_id,
                    "zone_code": self.gateway.zone_code,
                    "next_seq": self.gateway.next_seq,
                    "uplink_cut": self.gateway.uplink_cut,
                    "last_receipt_at_ms": self.gateway.last_receipt_at_ms,
                    "last_error": self.gateway.last_error,
                    "queue": self.queue.diagnostics(),
                    "queued_items": self.queue.summary_list(),
                },
                "anchors": [
                    {
                        "node_id": a.node_id,
                        "hardware_id": a.hardware_id,
                        "zone_code": a.zone_code,
                        "zone_name": a.zone_name,
                        "next_seq": a.next_seq,
                        "online": a.online,
                        "last_heartbeat_ms": a.last_heartbeat_ms,
                    }
                    for a in self.anchors.values()
                ],
                "wearables": [
                    {
                        k: v
                        for k, v in asdict(w).items()
                        if k != "key_hex"
                    }
                    for w in self.wearables.values()
                ],
                "pending_nodes": [
                    asdict(p) for p in self.pending_nodes.values()
                ],
                "stats": dict(self._stats),
            }

    def get_logs(self, since_id: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return [entry for entry in self._logs if entry["id"] > since_id]
