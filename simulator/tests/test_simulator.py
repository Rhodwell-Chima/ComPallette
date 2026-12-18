"""Comprehensive tests for Protocol v3 simulator crypto, queue, engine, UI server, and Docker helpers."""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
import sys
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from simulator.bootstrap import (
    _BOOTSTRAP_SCRIPT,
    _ENROLL_PENDING_SCRIPT,
    _TEARDOWN_SCRIPT,
)
from simulator.docker_env import detect_compose_command, parse_dotenv, pick_primary_host
from simulator.engine import SimulatorEngine
from simulator.protocol import (
    MAX_WIRE_BYTES,
    QUEUE_DIAGNOSTIC_FIELDS,
    build_alert_frame,
    build_heartbeat_frame,
    build_telemetry_frame,
    decode_key_hex,
    generate_device_key_hex,
    generate_nonce,
    sign_control_body,
    sign_operational_frame,
    verify_control_frame,
    verify_persistence_receipt,
)
from simulator.server import create_server
from simulator.transports import HttpTransport, MqttTransport, TransportResult

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "operational-v3.json"


def _sample_profile(tmp_dir: Path) -> tuple[dict, Path]:
    gw_key = generate_device_key_hex()
    anc_key = generate_device_key_hex()
    w1_key = generate_device_key_hex()
    w2_key = generate_device_key_hex()
    profile = {
        "schema_version": 1,
        "installation_id": "22222222-2222-4222-8222-222222222222",
        "site": {"id": 1, "code": "PILOT", "name": "Pilot Site"},
        "zones": [
            {"id": 1, "code": "SIM-PORTAL", "name": "Surface Portal (Sim)", "is_hazardous": False},
            {"id": 2, "code": "SIM-STOPE", "name": "Level 3 Stope (Sim)", "is_hazardous": True},
        ],
        "transport": {
            "mode": "https",
            "backend_url": "https://compallete.local",
            "connect_host": "127.0.0.1",
            "connect_port": 443,
            "insecure_tls": False,
        },
        "gateway": {
            "node_id": "GW-SIM-01",
            "hardware_id": "SIMGW01",
            "key_hex": gw_key,
            "credential": "gw-secret-credential-for-tests-only-1234",
            "zone_code": "SIM-PORTAL",
            "next_seq": 10,
        },
        "anchors": [
            {
                "node_id": "SIM-ANC-01",
                "hardware_id": "SIMANC01",
                "key_hex": anc_key,
                "zone_code": "SIM-PORTAL",
                "zone_name": "Surface Portal (Sim)",
                "next_seq": 10,
            },
            {
                "node_id": "SIM-ANC-02",
                "hardware_id": "SIMANC02",
                "key_hex": anc_key,
                "zone_code": "SIM-STOPE",
                "zone_name": "Level 3 Stope (Sim)",
                "next_seq": 10,
            },
        ],
        "wearables": [
            {
                "node_id": "SIM-W01",
                "hardware_id": "SIMTAG01",
                "key_hex": w1_key,
                "personnel_name": "Moses Banda (Sim)",
                "profile": "bme688",
                "zone_code": "SIM-PORTAL",
                "anchor_id": "SIM-ANC-01",
                "next_seq": 10,
            },
            {
                "node_id": "SIM-W02",
                "hardware_id": "SIMTAG02",
                "key_hex": w2_key,
                "personnel_name": "Peter Mwape (Sim)",
                "profile": "mq7_legacy",
                "zone_code": "SIM-STOPE",
                "anchor_id": "SIM-ANC-02",
                "next_seq": 10,
            },
        ],
        "physical_nodes": [
            {
                "node_id": "GW-01",
                "hardware_id": "PHYSGW01",
                "role": "GATEWAY",
                "commissioned": True,
                "status": "ONLINE",
                "current_zone": "PORTAL",
            }
        ],
        "warnings": [],
    }
    profile_path = tmp_dir / "profile.json"
    profile_path.write_text(json.dumps(profile), encoding="utf-8")
    return profile, profile_path


class FakeBackendTransport:
    """In-memory Protocol v3 verifier mimicking Django operational ingestion & receipts."""

    name = "HTTPS"

    def __init__(self, profile: dict, *, on_command=None):
        self.installation_id = profile["installation_id"]
        self.keys: dict[str, bytes] = {
            profile["gateway"]["hardware_id"]: decode_key_hex(profile["gateway"]["key_hex"]),
        }
        for a in profile["anchors"]:
            self.keys[a["hardware_id"]] = decode_key_hex(a["key_hex"])
        for w in profile["wearables"]:
            self.keys[w["hardware_id"]] = decode_key_hex(w["key_hex"])
        self.events: list[dict] = []
        self.command_results: list[dict] = []
        self.discoveries: dict[str, dict] = {}
        self.tamper_next_receipt = False
        self.pending_control: dict | None = None
        self.on_command = on_command

    def register_key(self, hw_id: str, key_hex: str) -> None:
        self.keys[hw_id] = decode_key_hex(key_hex)

    def check_health(self) -> TransportResult:
        return TransportResult(ok=True, status_code=200, body={"status": "healthy"}, transport="HTTPS")

    def send_event(self, raw_bytes: bytes) -> TransportResult:
        assert len(raw_bytes) <= MAX_WIRE_BYTES
        frame = json.loads(raw_bytes.decode("utf-8"))
        assert set(frame) == {"ver", "hardware_id", "signed_body", "mac"}
        hw = frame["hardware_id"]
        key = self.keys[hw]
        encoded = frame["signed_body"].encode("utf-8")
        expected_mac = hmac.new(key, encoded, hashlib.sha256).hexdigest()
        assert hmac.compare_digest(expected_mac, frame["mac"])
        body = json.loads(encoded.decode("utf-8"))
        digest = hashlib.sha256(encoded).hexdigest()
        self.events.append(body)

        receipt = {
            "status": "ok",
            "node_id": body["sender"],
            "seq": body["seq"],
            "event_type": body["type"],
            "deduplicated": False,
            "recorded": True,
            "installation_id": self.installation_id,
            "body_digest": digest,
        }
        if body["type"] in ("ALERT", "LOCAL_ACK"):
            proof_body = {
                "kind": "PERSISTENCE_RECEIPT",
                "status": "PERSISTED",
                "installation_id": self.installation_id,
                "hardware_id": hw,
                "sender": body["sender"],
                "event_type": body["type"],
                "seq": body["seq"],
                "body_digest": digest,
            }
            proof = {"hardware_id": hw, **sign_control_body(proof_body, key)}
            if self.tamper_next_receipt:
                proof["mac"] = "0" * 64
                self.tamper_next_receipt = False
            receipt["persistence_receipt"] = proof

        if self.pending_control is not None:
            receipt["control"] = self.pending_control
            self.pending_control = None

        return TransportResult(ok=True, status_code=200, body=receipt, transport="HTTPS", latency_ms=1.2)

    def send_prov_req(self, raw_bytes: bytes) -> TransportResult:
        pkt = json.loads(raw_bytes.decode("utf-8"))
        hw = pkt["payload"]["chip_id"]
        self.discoveries[hw] = pkt
        clock_req = pkt["payload"]["clock_request"]
        key = self.keys.get(hw)
        reply = None
        if key is not None:
            req_body = verify_control_frame(clock_req, key)
            reply = {
                "hardware_id": hw,
                **sign_control_body(
                    {**req_body, "kind": "TIME_RESPONSE", "server_time_ms": 1_800_000_000_000},
                    key,
                ),
            }
        body = {
            "status": "ok",
            "node_id": pkt["sender"],
            "seq": pkt["seq"],
            "event_type": "PROV_REQ",
            "discovered": True,
            "quarantined": True,
        }
        if reply is not None:
            body["control"] = reply
        return TransportResult(
            ok=True,
            status_code=200,
            body=body,
            transport="HTTPS",
            latency_ms=1.0,
        )

    def send_command_result(self, payload_bytes: bytes) -> TransportResult:
        data = json.loads(payload_bytes.decode("utf-8"))
        self.command_results.append(data)
        if data.get("kind") == "GATEWAY_RECEIPT":
            return TransportResult(
                ok=True,
                status_code=200,
                body={"status": "ok", "command_id": data["command_id"], "state": "GATEWAY_RECEIVED"},
                transport="HTTPS",
            )
        hw = data["hardware_id"]
        body = verify_control_frame(data, self.keys[hw])
        return TransportResult(
            ok=True,
            status_code=200,
            body={"status": "ok", "command_id": body["command_id"], "state": body["state"]},
            transport="HTTPS",
        )

    def close(self) -> None:
        return None


class ProtocolTests(unittest.TestCase):
    def test_matches_firmware_known_answer_fixture(self) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        key = decode_key_hex(fixture["fixture_only_key"])
        frame, raw, digest = sign_operational_frame(fixture["signed_body"], "HW01", key)
        self.assertEqual(frame["mac"], fixture["mac"])
        self.assertEqual(digest, fixture["body_digest"])
        self.assertLessEqual(len(raw), MAX_WIRE_BYTES)
        self.assertEqual(set(frame), {"ver", "hardware_id", "signed_body", "mac"})

    def test_telemetry_bme688_and_fault_channel_truthfulness(self) -> None:
        key = decode_key_hex(generate_device_key_hex())
        nonce = generate_nonce()
        frame, raw, _ = build_telemetry_frame(
            installation_id="22222222-2222-4222-8222-222222222222",
            hardware_id="SIMTAG01",
            key_bytes=key,
            sender_id="SIM-W01",
            role="WEARABLE",
            boot_nonce=nonce,
            seq=1,
            zone="SIM-PORTAL",
            uptime_ms=5000,
            captured_at_ms=1_800_000_000_000,
            has_co=False,
            fault_env=True,
        )
        self.assertLessEqual(len(raw), MAX_WIRE_BYTES)
        body = json.loads(frame["signed_body"])
        payload = body["payload"]
        self.assertNotIn("co", payload)
        self.assertNotIn("temp", payload)
        self.assertNotIn("gas_res", payload)
        self.assertFalse(payload["sensor_health"]["temperature_c"])
        self.assertFalse(payload["sensor_health"]["gas_resistance_ohm"])
        self.assertTrue(payload["sensor_health"]["battery_v"])
        self.assertEqual(payload["sensor_fault_mask"], 2)

    def test_telemetry_mq7_legacy_emits_co_without_fake_bme(self) -> None:
        key = decode_key_hex(generate_device_key_hex())
        frame, _, _ = build_telemetry_frame(
            installation_id="22222222-2222-4222-8222-222222222222",
            hardware_id="SIMTAG02",
            key_bytes=key,
            sender_id="SIM-W02",
            role="WEARABLE",
            boot_nonce=generate_nonce(),
            seq=2,
            zone="SIM-STOPE",
            uptime_ms=6000,
            captured_at_ms=1_800_000_000_000,
            has_co=True,
            co_ppm=33.4,
        )
        payload = json.loads(frame["signed_body"])["payload"]
        self.assertEqual(payload["co"], 33.4)
        self.assertNotIn("temp", payload)
        self.assertNotIn("gas_res", payload)
        self.assertTrue(payload["sensor_health"]["co_ppm"])
        self.assertFalse(payload["sensor_health"]["temperature_c"])

    def test_heartbeat_queue_diagnostics_strict_types(self) -> None:
        key = decode_key_hex(generate_device_key_hex())
        frame, raw, _ = build_heartbeat_frame(
            installation_id="22222222-2222-4222-8222-222222222222",
            hardware_id="SIMGW01",
            key_bytes=key,
            sender_id="GW-SIM-01",
            role="GATEWAY",
            boot_nonce=generate_nonce(),
            seq=1,
            zone="SIM-PORTAL",
            uptime_ms=1000,
            captured_at_ms=1_800_000_000_000,
        )
        self.assertLessEqual(len(raw), MAX_WIRE_BYTES)
        q = json.loads(frame["signed_body"])["payload"]["diagnostics"]["queue"]
        self.assertEqual(set(q), set(QUEUE_DIAGNOSTIC_FIELDS))
        for bool_key in ("storage_full", "storage_degraded"):
            self.assertIs(type(q[bool_key]), bool)
        for int_key in set(QUEUE_DIAGNOSTIC_FIELDS) - {"storage_full", "storage_degraded", "fs_total_bytes", "fs_used_bytes"}:
            self.assertIs(type(q[int_key]), int)

    def test_persistence_receipt_verification_accepts_and_rejects_tamper(self) -> None:
        key = decode_key_hex(generate_device_key_hex())
        inst = "22222222-2222-4222-8222-222222222222"
        _, _, digest = build_alert_frame(
            installation_id=inst,
            hardware_id="SIMTAG01",
            key_bytes=key,
            sender_id="SIM-W01",
            role="WEARABLE",
            boot_nonce=generate_nonce(),
            seq=7,
            zone="SIM-PORTAL",
            uptime_ms=4000,
            captured_at_ms=1_800_000_000_000,
            severity="CRITICAL",
            code="PANIC_SOS",
            details="Help",
        )
        proof = sign_control_body(
            {
                "kind": "PERSISTENCE_RECEIPT",
                "status": "PERSISTED",
                "installation_id": inst,
                "hardware_id": "SIMTAG01",
                "sender": "SIM-W01",
                "event_type": "ALERT",
                "seq": 7,
                "body_digest": digest,
            },
            key,
        )
        receipt = {
            "status": "ok",
            "installation_id": inst,
            "node_id": "SIM-W01",
            "event_type": "ALERT",
            "seq": 7,
            "body_digest": digest,
            "persistence_receipt": {"hardware_id": "SIMTAG01", **proof},
        }
        self.assertTrue(
            verify_persistence_receipt(
                receipt,
                expected_installation=inst,
                expected_hardware="SIMTAG01",
                expected_sender="SIM-W01",
                expected_event_type="ALERT",
                expected_seq=7,
                expected_body_digest=digest,
                key_bytes=key,
            )
        )
        tampered = json.loads(json.dumps(receipt))
        tampered["persistence_receipt"]["mac"] = "f" * 64
        self.assertFalse(
            verify_persistence_receipt(
                tampered,
                expected_installation=inst,
                expected_hardware="SIMTAG01",
                expected_sender="SIM-W01",
                expected_event_type="ALERT",
                expected_seq=7,
                expected_body_digest=digest,
                key_bytes=key,
            )
        )


class EngineAndServerTests(unittest.TestCase):
    def test_outage_priority_preemption_and_receipt_proof_guard(self) -> None:
        with TemporaryDirectory() as tmp:
            profile, profile_path = _sample_profile(Path(tmp))
            fake = FakeBackendTransport(profile)
            engine = SimulatorEngine(
                profile,
                profile_path=profile_path,
                project_root=Path(tmp),
                transport_factory=lambda _cfg, _cb: fake,
            )
            try:
                engine.run_scenario("outage_priority_replay", node_id="SIM-W01")
                self.assertEqual(engine.queue.count_priority(), 1)
                self.assertEqual(engine.queue.count_routine(), 2)
                self.assertEqual(len(fake.events), 0)

                # Tamper first priority receipt -> item MUST remain in queue!
                fake.tamper_next_receipt = True
                engine.set_uplink_cut(False)
                self.assertEqual(engine.queue.count_priority(), 1)

                # Now let valid receipt return -> retried ALERT preempts TELEMETRY!
                flushed = engine.flush_queue()
                self.assertEqual(flushed, 3)
                self.assertEqual(engine.queue.count_priority(), 0)
                self.assertEqual(engine.queue.count_routine(), 0)
                self.assertEqual([e["type"] for e in fake.events], ["ALERT", "ALERT", "TELEMETRY", "TELEMETRY"])
                self.assertEqual(fake.events[0]["seq"], fake.events[1]["seq"])
                # Frozen original capture timestamps are preserved
                self.assertLessEqual(fake.events[1]["captured_at_ms"], fake.events[3]["captured_at_ms"] + 1000)
            finally:
                engine.stop()

    def test_all_scenarios_and_commissioning_handshake(self) -> None:
        with TemporaryDirectory() as tmp:
            profile, profile_path = _sample_profile(Path(tmp))
            fake = FakeBackendTransport(profile)
            engine = SimulatorEngine(
                profile,
                profile_path=profile_path,
                project_root=Path(tmp),
                transport_factory=lambda _cfg, _cb: fake,
            )
            try:
                for sc in ("nominal_shift", "zone_transition", "underground_emergency", "local_ack_clear"):
                    engine.run_scenario(sc, node_id="SIM-W01")
                types = [e["type"] for e in fake.events]
                self.assertIn("HEARTBEAT", types)
                self.assertIn("TELEMETRY", types)
                self.assertIn("ALERT", types)
                self.assertIn("LOCAL_ACK", types)

                # Spawn uncommissioned node -> verify TIME_RESPONSE -> deliver PROVISION command
                engine.spawn_pending_node("SIMNEW01")
                pending = engine.pending_nodes["SIMNEW01"]
                fake.register_key("SIMNEW01", pending.key_hex)
                engine.send_pending_beacon("SIMNEW01")
                self.assertTrue(engine.pending_nodes["SIMNEW01"].clock_synced)

                cmd_id = "11111111-1111-4111-8111-111111111111"
                cmd_body = {
                    "version": 2,
                    "installation_id": profile["installation_id"],
                    "boot_nonce": pending.boot_nonce,
                    "command_id": cmd_id,
                    "kind": "PROVISION",
                    "node_id": "SIM-W99",
                    "hardware_id": "SIMNEW01",
                    "issued_at_ms": 1_800_000_000_000,
                    "expires_at": 1_900_000_000,
                    "payload": {"role": "WEARABLE", "zone": "SIM-PORTAL"},
                }
                fake.pending_control = {
                    "hardware_id": "SIMNEW01",
                    "command_id": cmd_id,
                    "node_id": "SIM-W99",
                    **sign_control_body(cmd_body, decode_key_hex(pending.key_hex)),
                }
                engine.send_gateway_heartbeat()
                self.assertIn("SIM-W99", engine.wearables)
                self.assertNotIn("SIMNEW01", engine.pending_nodes)
                self.assertGreaterEqual(len(fake.command_results), 2)
                self.assertEqual(fake.command_results[0]["state"], "GATEWAY_RECEIVED")
            finally:
                engine.stop()

    def test_http_control_server_endpoints_and_secret_redaction(self) -> None:
        with TemporaryDirectory() as tmp:
            profile, profile_path = _sample_profile(Path(tmp))
            fake = FakeBackendTransport(profile)
            engine = SimulatorEngine(
                profile,
                profile_path=profile_path,
                project_root=Path(tmp),
                transport_factory=lambda _cfg, _cb: fake,
            )
            server = create_server(engine, host="127.0.0.1", port=0)

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urllib.request.urlopen(f"{base}/api/state", timeout=3) as resp:
                    raw_state = resp.read().decode("utf-8")
                    self.assertEqual(resp.status, 200)
                self.assertNotIn(profile["gateway"]["credential"], raw_state)
                self.assertNotIn(profile["wearables"][0]["key_hex"], raw_state)
                state = json.loads(raw_state)
                self.assertEqual(state["physical_nodes"][0]["node_id"], "GW-01")

                req = urllib.request.Request(
                    f"{base}/api/wearables/SIM-W01/action",
                    data=json.dumps({"action": "panic_sos"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    self.assertEqual(resp.status, 200)

                with urllib.request.urlopen(f"{base}/api/logs", timeout=3) as resp:
                    logs = json.loads(resp.read().decode("utf-8"))["logs"]
                self.assertTrue(any(item["event_type"] == "ALERT" and item["receipt_verified"] for item in logs))

                with urllib.request.urlopen(f"{base}/", timeout=3) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("VIRTUAL ESP32 FLEET", html)

                bad_req = urllib.request.Request(
                    f"{base}/api/engine/config",
                    data=b"[]",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req, timeout=3)
                self.assertEqual(ctx.exception.code, 400)
                ctx.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                engine.stop()

    def test_pause_start_reuses_single_thread(self) -> None:
        with TemporaryDirectory() as tmp:
            profile, profile_path = _sample_profile(Path(tmp))
            fake = FakeBackendTransport(profile)
            engine = SimulatorEngine(
                profile,
                profile_path=profile_path,
                project_root=Path(tmp),
                transport_factory=lambda _cfg, _cb: fake,
            )
            try:
                engine.start()
                first_thread = engine._thread
                self.assertIsNotNone(first_thread)
                engine.pause()
                engine.start()
                self.assertIs(engine._thread, first_thread)
                engine.pause()
                engine.start()
                self.assertIs(engine._thread, first_thread)
            finally:
                engine.stop()

    def test_verify_persistence_receipt_handles_non_dict_proof_safely(self) -> None:
        key = decode_key_hex(generate_device_key_hex())
        inst = "22222222-2222-4222-8222-222222222222"
        _, _, digest = build_alert_frame(
            installation_id=inst,
            hardware_id="SIMTAG01",
            key_bytes=key,
            sender_id="SIM-W01",
            role="WEARABLE",
            boot_nonce=generate_nonce(),
            seq=9,
            zone="SIM-PORTAL",
            uptime_ms=4000,
            captured_at_ms=1_800_000_000_000,
            severity="CRITICAL",
            code="PANIC_SOS",
            details="Help",
        )
        encoded = "[]"
        mac = hmac.new(key, encoded.encode("utf-8"), hashlib.sha256).hexdigest()
        receipt = {
            "status": "ok",
            "installation_id": inst,
            "node_id": "SIM-W01",
            "event_type": "ALERT",
            "seq": 9,
            "body_digest": digest,
            "persistence_receipt": {"hardware_id": "SIMTAG01", "signed_body": encoded, "mac": mac},
        }
        self.assertFalse(
            verify_persistence_receipt(
                receipt,
                expected_installation=inst,
                expected_hardware="SIMTAG01",
                expected_sender="SIM-W01",
                expected_event_type="ALERT",
                expected_seq=9,
                expected_body_digest=digest,
                key_bytes=key,
            )
        )

    def test_spawn_validation_wearable_sync_drift_and_emergency_fault_clear(self) -> None:
        with TemporaryDirectory() as tmp:
            profile, profile_path = _sample_profile(Path(tmp))
            profile["anchors"][0]["hardware_id"] = "SIMNEW01"
            fake = FakeBackendTransport(profile)
            engine = SimulatorEngine(
                profile,
                profile_path=profile_path,
                project_root=Path(tmp),
                transport_factory=lambda _cfg, _cb: fake,
            )
            try:
                # Skips SIMNEW01 already owned by virtual anchor
                engine.spawn_pending_node()
                self.assertNotIn("SIMNEW01", engine.pending_nodes)
                self.assertIn("SIMNEW02", engine.pending_nodes)

                with self.assertRaises(ValueError):
                    engine.spawn_pending_node("BADHW01")
                with self.assertRaises(ValueError):
                    engine.spawn_pending_node("SIM" + "A" * 14)

                # anchor_id change syncs zone_code; battery_v change updates battery_pct
                engine.update_wearable("SIM-W01", {"anchor_id": "SIM-ANC-02", "battery_v": 3.60})
                w1 = engine.wearables["SIM-W01"]
                self.assertEqual(w1.zone_code, "SIM-STOPE")
                self.assertEqual(w1.battery_pct, 50.0)

                with self.assertRaises(ValueError):
                    engine.update_wearable("SIM-W01", {"link_state": "BOGUS"})

                # Battery drift measurably lowers battery_v across ticks
                start_v = w1.battery_v
                for _ in range(5):
                    engine.send_wearable_telemetry("SIM-W01", apply_drift=True)
                self.assertLess(w1.battery_v, start_v)

                # underground_emergency clears prior fault_env so hazardous gas is transmitted
                engine.update_wearable("SIM-W01", {"fault_env": True})
                fake.events.clear()
                engine.run_scenario("underground_emergency", node_id="SIM-W01")
                telem = [e for e in fake.events if e["type"] == "TELEMETRY"][-1]
                self.assertFalse(engine.wearables["SIM-W01"].fault_env)
                self.assertIn("gas_res", telem["payload"])
                self.assertLess(telem["payload"]["gas_res"], 10000.0)
            finally:
                engine.stop()


class DockerEnvTests(unittest.TestCase):
    def test_dotenv_parsing_crlf_and_quotes(self) -> None:
        with TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_bytes(
                b"# comment\r\n"
                b"ALLOWED_HOSTS=127.0.0.1,compallete.local\r\n"
                b'SECRET_KEY="super-secret-value" # "quoted inline comment"\r\n'
                b"export HTTPS_CERT_DIR='./certs'\n"
            )
            parsed = parse_dotenv(env_path)
            self.assertEqual(parsed["ALLOWED_HOSTS"], "127.0.0.1,compallete.local")
            self.assertEqual(parsed["SECRET_KEY"], "super-secret-value")
            self.assertEqual(parsed["HTTPS_CERT_DIR"], "./certs")
            self.assertEqual(pick_primary_host(parsed["ALLOWED_HOSTS"]), "compallete.local")

    @patch("simulator.docker_env._run_probe")
    def test_cross_platform_compose_detection(self, probe) -> None:
        probe.side_effect = [True]
        self.assertEqual(
            detect_compose_command(ROOT, platform="win32"),
            ["docker", "--context", "desktop-linux", "compose"],
        )
        probe.side_effect = [False, True]
        self.assertEqual(
            detect_compose_command(ROOT, platform="linux"),
            ["docker-compose"],
        )

    def test_embedded_django_scripts_are_valid_python(self) -> None:
        setting_stmt = 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "compallette.settings")'
        for script in (_BOOTSTRAP_SCRIPT, _ENROLL_PENDING_SCRIPT, _TEARDOWN_SCRIPT):
            ast.parse(script)
            self.assertIn(setting_stmt, script)
            self.assertLess(script.index(setting_stmt), script.index("django.setup()"))
        self.assertIn('Q(hardware_id__startswith="SIM")', _TEARDOWN_SCRIPT)
        self.assertIn("AssetCustody.objects.filter", _TEARDOWN_SCRIPT)
        purge_section = _TEARDOWN_SCRIPT.split("    else:", 1)[1]
        self.assertLess(
            purge_section.index("IngestedEvent.objects.filter"),
            purge_section.index("DeviceAssignment.objects.filter"),
        )

    def test_mqtt_on_message_dispatches_commands_off_network_thread(self) -> None:
        paho_pkg = types.ModuleType("paho")
        paho_mqtt = types.ModuleType("paho.mqtt")
        paho_client_mod = types.ModuleType("paho.mqtt.client")

        class _FakeClient:
            def __init__(self, *args, **kwargs):
                self.on_connect = None
                self.on_disconnect = None
                self.on_subscribe = None
                self.on_message = None

            def username_pw_set(self, *args, **kwargs):
                return None

            def tls_set(self, *args, **kwargs):
                return None

            def tls_insecure_set(self, *args, **kwargs):
                return None

        paho_client_mod.Client = _FakeClient
        paho_client_mod.MQTTv311 = 4
        paho_mqtt.client = paho_client_mod
        paho_pkg.mqtt = paho_mqtt

        done = threading.Event()
        observed: list[tuple[int, dict]] = []

        def on_cmd(body: dict) -> None:
            observed.append((threading.get_ident(), body))
            done.set()

        with patch.dict(
            sys.modules,
            {"paho": paho_pkg, "paho.mqtt": paho_mqtt, "paho.mqtt.client": paho_client_mod},
        ):
            tr = MqttTransport(
                host="compallete.local",
                port=8883,
                gateway_id="GW-SIM-01",
                gateway_credential="cred",
                on_command=on_cmd,
            )
            caller_tid = threading.get_ident()
            msg = types.SimpleNamespace(
                topic="compallette/v1/gateways/GW-SIM-01/commands",
                payload=b'{"command_id":"abc"}',
            )
            tr._on_message(tr._client, None, msg)
            self.assertTrue(done.wait(timeout=2.0))
            self.assertEqual(len(observed), 1)
            self.assertNotEqual(observed[0][0], caller_tid)
            self.assertEqual(observed[0][1], {"command_id": "abc"})

    def test_http_transport_routed_loopback_headers(self) -> None:
        seen: list[dict] = []

        class _Stub(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return None

            def do_GET(self):
                seen.append({"method": "GET", "path": self.path, "host": self.headers.get("Host")})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"healthy"}')

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8")
                seen.append({
                    "method": "POST",
                    "path": self.path,
                    "host": self.headers.get("Host"),
                    "gw": self.headers.get("X-Gateway-ID"),
                    "key": self.headers.get("X-API-Key"),
                    "body": body,
                })
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok","recorded":true}')

        srv = HTTPServer(("127.0.0.1", 0), _Stub)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            transport = HttpTransport(
                base_url="http://compallete.local",
                gateway_id="GW-SIM-01",
                gateway_credential="cred-xyz",
                connect_host="127.0.0.1",
                connect_port=srv.server_port,
            )
            h = transport.check_health()
            self.assertTrue(h.ok)
            r = transport.send_event(b'{"ver":3}')
            self.assertTrue(r.ok)
            self.assertEqual(seen[0]["host"], "compallete.local")
            self.assertEqual(seen[1]["gw"], "GW-SIM-01")
            self.assertEqual(seen[1]["key"], "cred-xyz")
            self.assertEqual(seen[1]["path"], "/api/v1/events")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
