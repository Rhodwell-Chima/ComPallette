"""Keep the reviewed USB identity, site and output operation together."""

from dataclasses import dataclass
from pathlib import Path
import re

from tools.setup_wizard.kit import NODE_ID, require

from .device import Board, read_board
from .storage import export_path, protect


@dataclass(frozen=True)
class Review:
    board: Board
    installation: str
    site: int
    node_id: str
    ntp_host: str
    folder: Path
    state: str

    def fields(self):
        return dict(
            installation=self.installation,
            site=self.site,
            hardware=self.board.hardware,
            node_id=self.node_id,
            ntp_host=self.ntp_host,
            operation=self.folder.name,
        )


def inspect(backend, credentials, board, installation, site, node_id, ntp_host, suggest=False):
    require(not board.blocked, board.blocked)
    require(NODE_ID.fullmatch(node_id), "Use 1–23 letters, digits, hyphens or underscores for the Gateway ID.")
    require(re.fullmatch(r"[A-Za-z0-9.:-]{1,253}", ntp_host), "Enter the NTP server hostname or address.")
    folder = export_path(installation, site, board.hardware)
    review = Review(board, installation, site, node_id, ntp_host, folder, "")
    result = backend.request("inspect", credentials, dict(review.fields(), suggest=suggest), folder)
    if suggest and "suggested_id" in result:
        return inspect(backend, credentials, board, installation, site, result["suggested_id"], ntp_host)
    require(result.get("state") in ("new", "pending", "verified"), "Unknown registration status.")
    return Review(board, installation, site, node_id, ntp_host, folder, result["state"])


def prepare(backend, credentials, review, report):
    report("Rechecking the USB device…")
    require(
        read_board(review.board.connection[0]) == review.board,
        "Device or enrollment state changed. Refresh before continuing.",
    )
    report("Protecting the export folder…")
    protect(review.folder)
    report("Verifying registration and preparing both credentials…")
    result = backend.request("prepare", credentials, dict(review.fields(), reviewed=review.state), review.folder)
    summary = dict(
        hardware_id=review.board.hardware,
        site_id=review.site,
        installation_id=review.installation,
        gateway_id=review.node_id,
        operation=review.folder.name,
        credential_version=1,
        status="credentials_prepared",
    )
    require(
        result.get("state") == "verified"
        and result.get("summary") == summary
        and all(
            (review.folder / name).is_file()
            for name in ("device-trust.json", "gateway-credentials.json", "enrollment-summary.json")
        ),
        "Export incomplete. Recheck the same device and original folder.",
    )
    return result["registration"]
