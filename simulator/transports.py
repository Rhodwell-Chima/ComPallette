"""Cross-platform HTTPS REST and optional MQTT/TLS transports for ComPallette v3."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import queue
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


@dataclass(slots=True)
class TransportResult:
    ok: bool
    status_code: int
    body: dict[str, Any] | None = None
    raw_text: str = ""
    error: str = ""
    latency_ms: float = 0.0
    transport: str = "HTTP"


class _RoutedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host_header: str, connect_host: str, connect_port: int, *, timeout: float):
        super().__init__(host_header, port=connect_port, timeout=timeout)
        self._connect_host = connect_host
        self._connect_port = connect_port

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._connect_host, self._connect_port),
            self.timeout,
            self.source_address,
        )


class _RoutedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self,
        tls_host: str,
        connect_host: str,
        connect_port: int,
        *,
        context: ssl.SSLContext,
        timeout: float,
    ):
        super().__init__(tls_host, port=connect_port, timeout=timeout, context=context)
        self._connect_host = connect_host
        self._connect_port = connect_port

    def connect(self) -> None:
        sock = socket.create_connection(
            (self._connect_host, self._connect_port),
            self.timeout,
            self.source_address,
        )
        if self._tunnel_host:
            self.sock = sock
            self._tunnel()
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class HttpTransport:
    """Stdlib HTTP/HTTPS client supporting verified TLS with local TCP routing."""

    name = "HTTPS"

    def __init__(
        self,
        *,
        base_url: str,
        gateway_id: str,
        gateway_credential: str,
        ca_cert: str | None = None,
        connect_host: str | None = None,
        connect_port: int | None = None,
        insecure_tls: bool = False,
        timeout: float = 5.0,
    ):
        parsed = urlparse(base_url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"Unsupported backend base URL: {base_url}")
        self.base_url = base_url.rstrip("/")
        self.scheme = parsed.scheme
        self.tls_host = parsed.hostname
        self.base_path = parsed.path.rstrip("/")
        default_port = 443 if self.scheme == "https" else 80
        self.logical_port = parsed.port or default_port
        self.connect_host = connect_host or self.tls_host
        self.connect_port = int(connect_port or self.logical_port)
        self.host_header = (
            f"{self.tls_host}:{parsed.port}"
            if parsed.port and parsed.port != default_port
            else self.tls_host
        )
        self.gateway_id = gateway_id
        self.gateway_credential = gateway_credential
        self.ca_cert = ca_cert
        self.insecure_tls = insecure_tls
        self.timeout = timeout
        self.name = "HTTPS" if self.scheme == "https" else "HTTP"

    def _ssl_context(self) -> ssl.SSLContext:
        if self.insecure_tls:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            return ctx
        if self.ca_cert and Path(self.ca_cert).is_file():
            try:
                return ssl.create_default_context(cafile=self.ca_cert)
            except PermissionError as exc:
                raise ssl.SSLError(f"Cannot read CA certificate {self.ca_cert}: permission denied") from exc
        return ssl.create_default_context()

    def _request(self, method: str, path: str, body: bytes | None = None, *, auth: bool = True) -> TransportResult:
        started = time.perf_counter()
        target_path = f"{self.base_path}{path}"
        headers = {
            "Host": self.host_header,
            "Accept": "application/json",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        if auth:
            headers["X-Gateway-ID"] = self.gateway_id
            headers["X-API-Key"] = self.gateway_credential

        conn: http.client.HTTPConnection | None = None
        try:
            if self.scheme == "https":
                conn = _RoutedHTTPSConnection(
                    self.tls_host,
                    self.connect_host,
                    self.connect_port,
                    context=self._ssl_context(),
                    timeout=self.timeout,
                )
            else:
                conn = _RoutedHTTPConnection(
                    self.host_header,
                    self.connect_host,
                    self.connect_port,
                    timeout=self.timeout,
                )
            conn.request(method, target_path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            parsed: dict[str, Any] | None = None
            try:
                loaded = json.loads(raw) if raw else None
                if isinstance(loaded, dict):
                    parsed = loaded
            except ValueError:
                parsed = None
            ok = 200 <= resp.status < 300
            err = ""
            if not ok:
                err = (parsed or {}).get("error") or (parsed or {}).get("detail") or raw[:240] or f"HTTP {resp.status}"
            return TransportResult(
                ok=ok,
                status_code=resp.status,
                body=parsed,
                raw_text=raw,
                error=str(err),
                latency_ms=elapsed,
                transport=self.name,
            )
        except ssl.SSLError as exc:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            msg = str(exc)
            hint = ""
            if any(tok in msg.lower() for tok in ("verify_x509_strict", "key usage", "self-signed")):
                hint = " (check CA extensions or enable 'Skip TLS verify' for demo certs)"
            return TransportResult(
                ok=False,
                status_code=0,
                error=f"TLS verification error: {msg}{hint}",
                latency_ms=elapsed,
                transport=self.name,
            )
        except OSError as exc:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return TransportResult(
                ok=False,
                status_code=0,
                error=f"Connection error ({self.connect_host}:{self.connect_port}): {exc}",
                latency_ms=elapsed,
                transport=self.name,
            )
        finally:
            if conn is not None:
                with contextlib.suppress(OSError):
                    conn.close()

    def check_health(self) -> TransportResult:
        return self._request("GET", "/health/", auth=False)

    def send_event(self, raw_bytes: bytes) -> TransportResult:
        return self._request("POST", "/api/v1/events", raw_bytes)

    def send_prov_req(self, raw_bytes: bytes) -> TransportResult:
        return self._request("POST", "/api/v1/provision/request", raw_bytes)

    def send_command_result(self, payload_bytes: bytes) -> TransportResult:
        return self._request("POST", "/api/v1/provision/confirm", payload_bytes)

    def close(self) -> None:
        return None


def mqtt_available() -> bool:
    try:
        import paho.mqtt.client  # noqa: F401
        return True
    except ImportError:
        return False


class MqttTransport:
    """Optional TLS MQTT gateway transport matching compallette/v1/gateways/<id>/*."""

    name = "MQTT"

    def __init__(
        self,
        *,
        host: str,
        port: int = 8883,
        gateway_id: str,
        gateway_credential: str,
        ca_cert: str | None = None,
        insecure_tls: bool = False,
        timeout: float = 6.0,
        on_command: Callable[[dict[str, Any]], None] | None = None,
    ):
        try:
            import paho.mqtt.client as mqtt
        except ImportError as exc:
            raise RuntimeError(
                "paho-mqtt is not installed in this Python environment; use HTTPS transport or nix-shell simulator/shell.nix."
            ) from exc

        self._mqtt = mqtt
        self.host = host
        self.port = int(port)
        self.gateway_id = gateway_id
        self.gateway_credential = gateway_credential
        self.ca_cert = ca_cert
        self.insecure_tls = insecure_tls
        self.timeout = timeout
        self.on_command = on_command
        self.prefix = f"compallette/v1/gateways/{gateway_id}"
        self._lock = threading.Lock()
        self._publish_lock = threading.Lock()
        self._connected = threading.Event()
        self._subscribed = threading.Event()
        self._receipts: queue.Queue[dict[str, Any]] = queue.Queue()

        if hasattr(mqtt, "CallbackAPIVersion"):
            self._client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=gateway_id,
                protocol=mqtt.MQTTv311,
                clean_session=True,
            )
        else:
            self._client = mqtt.Client(client_id=gateway_id, clean_session=True, protocol=mqtt.MQTTv311)

        self._client.username_pw_set(gateway_id, gateway_credential)
        if ca_cert and Path(ca_cert).is_file():
            self._client.tls_set(ca_certs=ca_cert)
        else:
            self._client.tls_set()
        if insecure_tls:
            self._client.tls_insecure_set(True)

        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_subscribe = self._on_subscribe
        self._client.on_message = self._on_message
        self._started = False

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        failed = getattr(reason_code, "is_failure", False) or (isinstance(reason_code, int) and reason_code != 0)
        if failed:
            return
        self._connected.set()
        client.subscribe([(f"{self.prefix}/receipts", 1), (f"{self.prefix}/commands", 1)])

    def _on_disconnect(self, client, userdata, *args) -> None:
        self._connected.clear()
        self._subscribed.clear()

    def _on_subscribe(self, client, userdata, mid, granted_qos, properties=None) -> None:
        self._subscribed.set()

    def _on_message(self, client, userdata, msg) -> None:
        try:
            body = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(body, dict):
            return
        if msg.topic.endswith("/commands"):
            if self.on_command is not None:
                threading.Thread(
                    target=self.on_command,
                    args=(body,),
                    name="compallette-mqtt-cmd",
                    daemon=True,
                ).start()
            return
        if msg.topic.endswith("/receipts"):
            self._receipts.put(body)

    def ensure_connected(self) -> None:
        with self._lock:
            if not self._started:
                self._client.connect(self.host, self.port, keepalive=30)
                self._client.loop_start()
                self._started = True
        if not self._connected.wait(self.timeout) or not self._subscribed.wait(self.timeout):
            raise OSError(f"MQTT broker {self.host}:{self.port} did not become ready within {self.timeout}s.")

    def _publish_and_wait(self, channel: str, raw_bytes: bytes, matcher: Callable[[dict[str, Any]], bool]) -> TransportResult:
        started = time.perf_counter()
        try:
            with self._publish_lock:
                self.ensure_connected()
                info = self._client.publish(f"{self.prefix}/{channel}", raw_bytes, qos=1, retain=False)
                info.wait_for_publish(timeout=self.timeout)
                deadline = time.monotonic() + self.timeout
                requeue: list[dict[str, Any]] = []
                try:
                    while time.monotonic() < deadline:
                        remaining = max(0.05, deadline - time.monotonic())
                        try:
                            receipt = self._receipts.get(timeout=remaining)
                        except queue.Empty:
                            break
                        if matcher(receipt):
                            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
                            ok = receipt.get("status") == "ok"
                            err = "" if ok else str(receipt.get("reason") or receipt.get("error") or "MQTT rejection")
                            return TransportResult(
                                ok=ok,
                                status_code=200 if ok else 400,
                                body=receipt,
                                raw_text=json.dumps(receipt),
                                error=err,
                                latency_ms=elapsed,
                                transport=self.name,
                            )
                        requeue.append(receipt)
                finally:
                    for item in requeue:
                        self._receipts.put(item)
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return TransportResult(
                ok=False,
                status_code=504,
                error="Timed out waiting for MQTT ingestion receipt.",
                latency_ms=elapsed,
                transport=self.name,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return TransportResult(
                ok=False,
                status_code=0,
                error=f"MQTT error: {exc}",
                latency_ms=elapsed,
                transport=self.name,
            )

    def send_event(self, raw_bytes: bytes) -> TransportResult:
        digest = hashlib.sha256(raw_bytes).hexdigest()
        frame = json.loads(raw_bytes.decode("utf-8"))
        signed_body = frame.get("signed_body")
        body_digest = hashlib.sha256(signed_body.encode("utf-8")).hexdigest() if isinstance(signed_body, str) else ""
        parsed_body = json.loads(signed_body) if isinstance(signed_body, str) else frame

        def matches(receipt: dict[str, Any]) -> bool:
            if receipt.get("status") == "rejected":
                return receipt.get("frame_digest") == digest
            if body_digest and receipt.get("body_digest"):
                return receipt.get("body_digest") == body_digest
            return (
                receipt.get("node_id") == parsed_body.get("sender")
                and receipt.get("event_type") == parsed_body.get("type")
                and receipt.get("seq") == parsed_body.get("seq")
            )

        return self._publish_and_wait("events", raw_bytes, matches)

    def send_prov_req(self, raw_bytes: bytes) -> TransportResult:
        return self.send_event(raw_bytes)

    def send_command_result(self, payload_bytes: bytes) -> TransportResult:
        digest = hashlib.sha256(payload_bytes).hexdigest()
        payload = json.loads(payload_bytes.decode("utf-8"))
        command_id = payload.get("command_id")
        expected_state = payload.get("state")
        if (not command_id or not expected_state) and isinstance(payload.get("signed_body"), str):
            try:
                signed_inner = json.loads(payload["signed_body"])
                command_id = command_id or signed_inner.get("command_id")
                expected_state = expected_state or signed_inner.get("state")
            except ValueError:
                pass

        def matches(receipt: dict[str, Any]) -> bool:
            if receipt.get("status") == "rejected":
                return receipt.get("frame_digest") == digest
            return (
                receipt.get("command_id") == command_id
                and (expected_state is None or receipt.get("received_state") == expected_state)
            )

        return self._publish_and_wait("results", payload_bytes, matches)

    def close(self) -> None:
        if self._started:
            with contextlib.suppress(OSError, RuntimeError):
                self._client.disconnect()
            with contextlib.suppress(OSError, RuntimeError):
                self._client.loop_stop()
            self._started = False
