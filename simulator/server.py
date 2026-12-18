"""Local HTTP control server & UI host for the ComPallette ESP32 Simulator."""

from __future__ import annotations

import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .engine import SimulatorEngine

UI_DIR = Path(__file__).resolve().parent / "ui"
MAX_REQUEST_BODY = 65536


class SimulatorHttpServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], engine: SimulatorEngine, ui_dir: Path = UI_DIR):
        self.engine = engine
        self.ui_dir = ui_dir.resolve()
        super().__init__(server_address, SimulatorRequestHandler)


class SimulatorRequestHandler(BaseHTTPRequestHandler):
    server: SimulatorHttpServer

    def log_message(self, format: str, *args: Any) -> None:
        return None

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path) -> None:
        resolved = path.resolve()
        try:
            resolved.relative_to(self.server.ui_dir)
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
            return
        if not resolved.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        mime, _ = mimetypes.guess_type(str(resolved))
        data = resolved.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return {}
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length.") from exc
        if length < 0 or length > MAX_REQUEST_BODY:
            raise ValueError("Request body exceeds maximum size.")
        if length == 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        loaded = json.loads(raw)
        if not isinstance(loaded, dict):
            raise TypeError("JSON body must be an object.")
        return loaded

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/state":
            self._send_json(HTTPStatus.OK, self.server.engine.get_state())
            return

        if path == "/api/logs":
            qs = parse_qs(parsed.query)
            since = 0
            if qs.get("since"):
                try:
                    since = int(qs["since"][0])
                except ValueError:
                    since = 0
            self._send_json(HTTPStatus.OK, {"logs": self.server.engine.get_logs(since_id=since)})
            return

        if path == "/" or path == "/index.html":
            self._send_file(self.server.ui_dir / "index.html")
            return

        if path.startswith("/"):
            rel = path.lstrip("/")
            if rel in ("styles.css", "app.js"):
                self._send_file(self.server.ui_dir / rel)
                return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        engine = self.server.engine

        try:
            body = self._read_json_body()
        except (ValueError, TypeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        try:
            if path == "/api/engine/start":
                engine.start()
                self._send_json(HTTPStatus.OK, engine.get_state())
                return

            if path == "/api/engine/pause":
                engine.pause()
                self._send_json(HTTPStatus.OK, engine.get_state())
                return

            if path == "/api/engine/config":
                self._send_json(HTTPStatus.OK, engine.update_config(body))
                return

            if path == "/api/connection/test":
                self._send_json(HTTPStatus.OK, engine.test_connection())
                return

            if path == "/api/gateway/uplink":
                cut = bool(body.get("cut", False))
                self._send_json(HTTPStatus.OK, engine.set_uplink_cut(cut))
                return

            if path == "/api/gateway/heartbeat":
                res = engine.send_gateway_heartbeat()
                self._send_json(HTTPStatus.OK, {"result": res, "state": engine.get_state()})
                return

            if path == "/api/gateway/flush":
                flushed = engine.flush_queue()
                self._send_json(HTTPStatus.OK, {"flushed": flushed, "state": engine.get_state()})
                return

            if path == "/api/pending/spawn":
                hw = body.get("hardware_id")
                self._send_json(HTTPStatus.OK, engine.spawn_pending_node(str(hw) if hw else None))
                return

            m = re.fullmatch(r"/api/pending/([^/]+)/enroll-key", path)
            if m:
                hw_id = unquote(m.group(1))
                self._send_json(HTTPStatus.OK, engine.pre_enroll_pending_key(hw_id))
                return

            m = re.fullmatch(r"/api/pending/([^/]+)/beacon", path)
            if m:
                hw_id = unquote(m.group(1))
                res = engine.send_pending_beacon(hw_id)
                self._send_json(HTTPStatus.OK, {"result": res, "state": engine.get_state()})
                return

            m = re.fullmatch(r"/api/wearables/([^/]+)/update", path)
            if m:
                node_id = unquote(m.group(1))
                self._send_json(HTTPStatus.OK, engine.update_wearable(node_id, body))
                return

            m = re.fullmatch(r"/api/wearables/([^/]+)/action", path)
            if m:
                node_id = unquote(m.group(1))
                action = str(body.get("action", ""))
                res = engine.perform_wearable_action(node_id, action)
                self._send_json(HTTPStatus.OK, {"result": res, "state": engine.get_state()})
                return

            m = re.fullmatch(r"/api/anchors/([^/]+)/update", path)
            if m:
                node_id = unquote(m.group(1))
                self._send_json(HTTPStatus.OK, engine.update_anchor(node_id, body))
                return

            m = re.fullmatch(r"/api/scenarios/([^/]+)", path)
            if m:
                scenario = unquote(m.group(1))
                node_id = body.get("node_id")
                out = engine.run_scenario(scenario, node_id=str(node_id) if node_id else None)
                self._send_json(HTTPStatus.OK, {"scenario": out, "state": engine.get_state()})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown device: {exc}"})
        except (ValueError, TypeError, RuntimeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def create_server(
    engine: SimulatorEngine,
    *,
    host: str = "127.0.0.1",
    port: int = 8787,
    ui_dir: Path = UI_DIR,
) -> SimulatorHttpServer:
    return SimulatorHttpServer((host, int(port)), engine, ui_dir=ui_dir)
