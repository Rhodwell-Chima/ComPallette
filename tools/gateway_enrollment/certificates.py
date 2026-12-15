"""Authenticated CA comparison and resumable, slot-specific USB publication."""

from dataclasses import dataclass
import hashlib
import json
import re

from tools.setup_wizard.kit import require

from .device import connection, exchange

SLOTS = ("mqtt", "http")
LABELS = {"mqtt": "MQTT", "http": "HTTPS"}
ERRORS = {
    "memory": "Insufficient free memory on the gateway.",
    "not_ready": "Check gateway enrollment and the LittleFS mount.",
    "unauthorized": "The board rejected authorization. Refresh the device.",
    "invalid_ca": "The board rejected the certificate.",
    "digest_mismatch": "USB checksum mismatch. Refresh and retry.",
    "low_space": "Not enough free space to preserve the queue reserve.",
    "storage_error": "LittleFS write or readback failed. Refresh to check both files.",
    "expired": "USB session expired. Refresh and retry.",
}


@dataclass(frozen=True)
class Comparison:
    hostname: str
    current: dict
    expected: dict

    @property
    def changes(self):
        return [slot for slot in SLOTS if self.current[slot] != self.expected[slot]]

    def label(self, slot):
        if slot not in self.changes:
            return "Verified"
        return "Missing" if self.current[slot] == "missing" else "Different"


def command(stream, text, expected):
    line = exchange(stream, text.encode("ascii"), "CA1 ", timeout=6)[-1]
    response = json.loads(line[4:])
    require(isinstance(response, dict), "Invalid USB certificate response.")
    state = response.get("status")
    require(state == expected, ERRORS.get(state, "Unexpected certificate response. Refresh and retry."))
    return response


def send(stream, slot, pem, expected, report):
    data = pem.encode("ascii")
    require(
        0 < len(data) <= 4096 and hashlib.sha256(data).hexdigest() == expected, "Server certificate digest mismatch."
    )
    for offset in range(0, len(data), 80):
        chunk = data[offset : offset + 80]
        result = command(stream, f"ca-data-v1 {slot} {offset} {chunk.hex()}", "chunk")
        require(result.get("offset") == offset + len(chunk), "Unexpected USB offset. Refresh and retry.")
        report(f"Transferring {LABELS[slot]} CA   •   {offset + len(chunk)} / {len(data)} bytes")
    result = command(stream, f"ca-commit-v1 {slot}", "saved")
    require(result.get("sha256") == expected, "Certificate readback failed. Refresh and retry.")


def synchronize(backend, credentials, board, installation, site, report, review=None):
    """No writes during automatic inspection. An explicit sync binds to both reviewed hashes."""
    require(board.gateway and board.ca_version == 1, "Update the gateway sketch to enable USB certificates.")
    require(
        board.installation == installation and board.site == site,
        "Select the gateway's enrolled site and installation.",
    )
    with connection(board.connection[0]) as (stream, info, identity):
        require(
            identity == board.connection
            and info.get("hardware") == board.hardware
            and info.get("enrolled") is True
            and info.get("installation") == installation
            and info.get("ca_version") == 1,
            "Device changed. Refresh and review the gateway.",
        )

        def compare(authorize):
            status = command(stream, "ca-info-v1", "ok")
            require(
                status.get("hardware") == board.hardware and status.get("site") == site,
                "Gateway identity changed. Refresh first.",
            )
            current = {slot: status[slot] for slot in SLOTS}
            fields = dict(
                site=site,
                installation=installation,
                node_id=board.node,
                hardware=board.hardware,
                status=status,
                authorize=authorize,
            )
            if authorize:
                require(current == review.current, "The board's certificates changed. Refresh before installing.")
                fields["expected"] = review.expected
            result = backend.request("certificates", credentials, fields)
            hashes = result["hashes"]
            require(all(re.fullmatch("[a-f0-9]{64}", hashes[slot]) for slot in SLOTS), "Invalid server digests.")
            return Comparison(result["hostname"], current, hashes), result

        comparison, response = compare(review is not None)
        if review is None or not comparison.changes:
            return comparison
        require(comparison == review, "Site certificates changed. Refresh first.")
        signature = response["signature"]
        require(re.fullmatch("[a-f0-9]{64}", signature), "Missing certificate authorization.")
        command(stream, f"ca-begin-v1 {review.expected['mqtt']} {review.expected['http']} {signature}", "started")
        for slot in comparison.changes:
            send(stream, slot, response["pem"][slot], review.expected[slot], report)
        report("Reading both files back and authenticating the gateway response…")
        verified, _ = compare(False)
        require(
            not verified.changes and verified.expected == review.expected,
            "Certificate verification incomplete. Refresh to resume.",
        )
        return verified
