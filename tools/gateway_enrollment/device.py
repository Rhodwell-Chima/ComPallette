"""Read-only board identification and bounded USB command transport."""

from contextlib import contextmanager
import json
import re
from dataclasses import dataclass
from time import monotonic

import serial

from tools.setup_wizard.kit import SetupError, require
from tools.setup_wizard.usb import serial_ports

# USB bridge families used by common ESP32 dev kits. Other bridges need manual selection.
KNOWN_USB = {
    (0x10C4, 0xEA60),
    (0x1A86, 0x7523),
    (0x1A86, 0x55D3),
    (0x1A86, 0x55D4),
    (0x0403, 0x6001),
    (0x303A, 0x1001),
    (0x303A, 0x0002),
}


def automatic_port(ports):
    if len(ports) == 1:
        port = next(iter(ports.values()))
        if (port.vid, port.pid) in KNOWN_USB:
            return port.device
    return ""


def fingerprint(port):
    return (port.device, port.vid, port.pid, port.serial_number, port.location)


@dataclass(frozen=True)
class Board:
    hardware: str
    node: str
    role: str
    enrolled: bool
    mounted: bool
    ca: bool
    mode: str
    blocked: str
    connection: tuple
    http_ca: bool = False
    ca_version: int = 0
    installation: str = ""
    site: int = 0

    @property
    def gateway(self):
        return self.enrolled and self.mounted and self.role == "GATEWAY"


def field(lines, label):
    matches = [line.partition(":")[2].strip() for line in lines if line.partition(":")[0].strip() == label]
    require(len(matches) == 1 and matches[0], "Incomplete USB diagnostics. Refresh the device.")
    return matches[0]


def parse(info, trust, status, buffer, connection):
    hardware = field(trust, "Hardware Chip ID")
    require(
        re.fullmatch("[A-F0-9]{6}", hardware)
        and info.get("hardware") == hardware
        and info.get("status") == "ok"
        and type(info.get("enrolled")) is bool,
        "Inconsistent device identity. Reconnect the board.",
    )
    identity = field(trust, "Node ID / Role")
    match = re.fullmatch(r"([A-Za-z0-9_-]{1,23}) \((GATEWAY|ANCHOR|WEARABLE)\)", identity)
    require(match and field(status, "Node ID") == identity, "Unrecognized device role or ID.")
    mode = field(status, "Active Mode")
    mounted = bool(re.match(r"^(MOUNTED,|[0-9]+ KB total,)", field(trust, "LittleFS Storage")))
    ca = mounted and field(trust, "/mqtt-ca.pem") == "EXISTS"
    blocked = ""
    if info["enrolled"] or field(trust, "Enrollment State") != "INACTIVE":
        blocked = "Already enrolled. Preserve the existing credentials."
    elif not mounted:
        blocked = "LittleFS unavailable. Check partition and storage health before enrollment."
    elif (
        field(trust, "/device-trust") != "NOT FOUND"
        or field(trust, "/gateway-cred") != "NOT FOUND"
        or not field(trust, "Local check").startswith("UNENROLLED -")
    ):
        blocked = "Existing or incomplete enrollment detected. Inspect the original files."
    elif field(trust, "Commissioned") != "NO" or info.get("mesh") is not False or not mode.startswith("SOFTAP SETUP"):
        blocked = "Device already configured. Review its assignment before manual maintenance."
    elif not any("Delivery retention is inactive" in line for line in buffer):
        if not re.fullmatch(r"0 \(Priority: 0 \| Standard: 0\)", field(buffer, "Queued Packets")):
            blocked = "Retained packets detected. Reconcile queued events before enrollment."
        elif not re.fullmatch(r"0; corrupt=0 foreign=0", field(buffer, "Priority Bytes")):
            blocked = "Inspect retained priority data before enrollment."
    http_ca = any(
        line.strip().startswith("/http-ca.pem") and line.partition(":")[2].strip() == "EXISTS" for line in trust
    )
    site = next((line.partition(":")[2].strip() for line in trust if line.strip().startswith("Stored site")), "")
    return Board(
        hardware,
        match[1],
        match[2],
        info["enrolled"],
        mounted,
        ca,
        mode,
        blocked,
        connection,
        http_ca,
        info.get("ca_version", 0),
        info.get("installation", ""),
        int(site) if site.isdigit() else 0,
    )


def exchange(stream, command, end, timeout=3):
    stream.write(b"\n" + command + b"\n")
    lines = []
    pending = bytearray()
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        pending.extend(stream.read_until(b"\n", 2048))
        require(len(pending) <= 4096 and len(lines) < 256, "Unexpected USB response. Check the port.")
        if pending.endswith(b"\n"):
            line = pending.decode("utf-8", errors="replace").strip()
            pending.clear()
            lines.append(line)
            if line.startswith(end):
                return lines
    raise SetupError("No complete ComPallete reply. Check the firmware, USB cable and selected port.")


@contextmanager
def connection(port):
    device = serial_ports().get(port)
    require(device, "Reconnect the selected USB device.")
    try:
        with serial.Serial(port=None, baudrate=115200, timeout=0.15, write_timeout=1) as stream:
            stream.port = port
            stream.dtr = stream.rts = device.vid == 0x303A
            stream.open()
            stream.reset_input_buffer()
            # A USB bridge may reset the board when opened. Retry only the identity probe.
            for attempt in range(3):
                try:
                    response = exchange(stream, b"setup-info-v1", "SETUP1 ", 1.6)
                    break
                except SetupError:
                    if attempt == 2:
                        raise
            info = json.loads(response[-1][7:])
            require(
                isinstance(info, dict)
                and info.get("status") == "ok"
                and re.fullmatch("[0-9A-F]{6}", str(info.get("hardware", ""))),
                "Unrecognized ComPallete firmware.",
            )
            yield stream, info, fingerprint(device)
    except (OSError, serial.SerialException):
        raise SetupError("USB unavailable. Close Serial Monitor, reconnect the board and refresh.") from None
    except (ValueError, TypeError):
        raise SetupError("Invalid device response. Verify the firmware and refresh.") from None


def read_board(port):
    with connection(port) as (stream, info, identity):
        trust = exchange(stream, b"trust", "Local check")
        status = exchange(stream, b"status", "Active Mode")
        buffer = exchange(stream, b"buffer", ("Counter scope", "[CLI] Delivery retention is inactive"))
        return parse(info, trust, status, buffer, identity)
