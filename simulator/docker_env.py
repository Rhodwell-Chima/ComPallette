"""Cross-platform (Windows & Linux/NixOS) Docker Compose & environment helpers."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def parse_dotenv(path: Path) -> dict[str, str]:
    """Parse a .env file cleanly on Windows (CRLF) and Linux (LF)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    raw = path.read_text(encoding="utf-8-sig")
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        quoted = re.match(r'^([\'"])(.*?)\1(?:\s+#.*)?$', val)
        if quoted:
            val = quoted.group(2)
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        if key:
            values[key] = val
    return values


def resolve_env_path(project_root: Path, raw_value: str) -> Path | None:
    text = raw_value.strip()
    if not text:
        return None
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = (project_root / candidate).resolve()
    return candidate


def resolve_https_ca_cert(project_root: Path, env: dict[str, str]) -> str | None:
    cert_dir = resolve_env_path(project_root, env.get("HTTPS_CERT_DIR", ""))
    if not cert_dir:
        return None
    for name in ("fullchain.pem", "ca.crt", "cert.pem"):
        candidate = cert_dir / name
        if candidate.is_file():
            return str(candidate)
    return None


def resolve_mqtt_ca_cert(project_root: Path, env: dict[str, str]) -> str | None:
    secrets_dir = resolve_env_path(project_root, env.get("MQTT_SECRETS_DIR", ""))
    if not secrets_dir:
        return None
    candidate = secrets_dir / "certs" / "ca.crt"
    if candidate.is_file():
        return str(candidate)
    return None


def pick_primary_host(allowed_hosts: str) -> str:
    """Pick the primary non-loopback hostname from ALLOWED_HOSTS if present."""
    hosts = [h.strip() for h in allowed_hosts.split(",") if h.strip()]
    for host in hosts:
        if host not in ("127.0.0.1", "localhost", "::1", "backend"):
            return host
    return hosts[0] if hosts else "127.0.0.1"


def _run_probe(cmd: list[str], cwd: Path) -> bool:
    try:
        proc = subprocess.run(
            [*cmd, "version"],
            cwd=str(cwd),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect_compose_command(project_root: Path, *, platform: str | None = None) -> list[str]:
    """Detect the local Docker Compose command on Windows or Linux/NixOS."""
    target = platform or sys.platform
    if target == "win32":
        candidates = [
            ["docker", "--context", "desktop-linux", "compose"],
            ["docker", "compose"],
        ]
    else:
        candidates = [
            ["docker", "compose"],
            ["docker-compose"],
        ]
    for cmd in candidates:
        if _run_probe(cmd, project_root):
            return cmd
    raise RuntimeError(
        "Docker Compose was not found or Docker daemon is unreachable. "
        "Start Docker Desktop (Windows) or docker.service (Linux/NixOS) and retry."
    )


def compose_running_services(
    project_root: Path,
    *,
    compose_file: str = "docker-compose.yml",
    compose_cmd: list[str] | None = None,
) -> set[str]:
    cmd = compose_cmd or detect_compose_command(project_root)
    proc = subprocess.run(
        [*cmd, "-f", compose_file, "ps", "--status", "running", "--services"],
        cwd=str(project_root),
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Unable to inspect Docker Compose services: {detail}")
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def compose_exec_backend_python(
    project_root: Path,
    script: str,
    payload: dict[str, Any],
    *,
    compose_file: str = "docker-compose.yml",
    compose_cmd: list[str] | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    """Execute a short Django script inside the running production backend container."""
    cmd = compose_cmd or detect_compose_command(project_root)
    running = compose_running_services(project_root, compose_file=compose_file, compose_cmd=cmd)
    if not {"backend", "db"} <= running:
        raise RuntimeError(
            f"Production services 'backend' and 'db' must be running in {compose_file}. "
            f"Currently running: {sorted(running) or 'none'}."
        )

    proc = subprocess.run(
        [*cmd, "-f", compose_file, "exec", "-T", "backend", "python", "-c", script],
        cwd=str(project_root),
        check=False,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Backend command failed (exit {proc.returncode}): {detail}")

    stdout = proc.stdout.strip()
    if not stdout:
        raise RuntimeError("Backend command produced no JSON output.")
    last_line = stdout.splitlines()[-1]
    try:
        result = json.loads(last_line)
    except ValueError as exc:
        raise RuntimeError(f"Backend command returned invalid JSON: {stdout[:300]}") from exc
    if not isinstance(result, dict):
        raise TypeError("Backend command response must be a JSON object.")
    if result.get("error"):
        raise RuntimeError(str(result["error"]))
    return result


def write_private_json(path: Path, data: dict[str, Any]) -> None:
    """Atomically write JSON with restrictive permissions on POSIX."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
