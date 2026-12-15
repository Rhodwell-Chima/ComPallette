"""Exercise the actual desktop protocol against an in-memory serial peer."""

from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
import sys
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from tools.gateway_enrollment import certificates as ca
from tools.gateway_enrollment.device import Board, fingerprint
from tools.setup_wizard.kit import SetupError

PORT = SimpleNamespace(device="COM7", vid=0x1A86, pid=0x55D3, location="1", serial_number="abc")
INSTALL = "6cb490b5-fdeb-4372-a197-a93ca7b5e92e"
BOARD = Board(
    "AB1234",
    "GW-TEST",
    "GATEWAY",
    True,
    True,
    False,
    "PRODUCTION MESH",
    "Already enrolled",
    fingerprint(PORT),
    False,
    1,
    INSTALL,
    1,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Peer:
    def __init__(self):
        self.files = {"device-trust.json": b"existing", "gateway-credentials.json": b"login", "alert.evt": b"event"}
        self.original = self.files.copy()
        self.pem = {"mqtt": "x" * 1944, "http": "y" * 1948}
        self.incoming = bytearray()
        self.commits = []
        self.connected = BOARD
        self.failure = None
        self.frames = []

    @contextmanager
    def open(self, port):
        assert port == PORT.device
        yield (
            self,
            dict(hardware=self.connected.hardware, enrolled=True, ca_version=1, installation=INSTALL),
            self.connected.connection,
        )

    def request(self, action, credentials, fields):
        assert action == "certificates" and fields["node_id"] == BOARD.node
        if self.failure == "denied":
            raise SetupError("Not authorized")
        return dict(
            hostname="server.local",
            hashes={k: digest(v.encode()) for k, v in self.pem.items()},
            pem=self.pem,
            signature="a" * 64,
        )

    def write(self, frame):
        assert len(frame) <= 220
        parts = frame.decode().split()
        self.frames.append(parts[0])
        if parts[0] == "ca-info-v1":
            result = dict(
                status="ok",
                hardware=BOARD.hardware,
                site=1,
                **{k: digest(self.files[k]) if k in self.files else "missing" for k in ca.SLOTS},
            )
        elif parts[0] == "ca-begin-v1":
            assert parts[1:] == [digest(self.pem[k].encode()) for k in ca.SLOTS] + ["a" * 64]
            self.incoming.clear()
            result = dict(status="started")
        elif parts[0] == "ca-data-v1":
            assert int(parts[2]) == len(self.incoming)
            self.incoming.extend(bytes.fromhex(parts[3]))
            result = dict(status="chunk", offset=0 if self.failure == "offset" else len(self.incoming))
        else:
            assert parts[0] == "ca-commit-v1"
            slot = parts[1]
            if self.failure == slot:
                raise SetupError("Disconnected")
            assert self.incoming.decode() == self.pem[slot]
            self.files[slot] = bytes(self.incoming)
            self.commits.append(slot)
            self.incoming.clear()
            result = dict(status="saved", sha256=digest(self.files[slot]))
            if self.failure == "corrupt":
                self.files[slot] = b"bad"
        self.line = b"CA1 " + json.dumps(result).encode() + b"\r\n"

    def read_until(self, *_):
        return self.line

    def run(self, review=None):
        return ca.synchronize(self, {}, BOARD, INSTALL, 1, lambda _: None, review)


@pytest.fixture
def peer(monkeypatch):
    device = Peer()
    monkeypatch.setattr(ca, "connection", device.open)
    return device


def test_install_verify_and_skip_unchanged(peer):
    review = peer.run()
    assert review.changes == ["mqtt", "http"]
    assert peer.frames == ["ca-info-v1"]
    done = peer.run(review)
    assert done.changes == []
    assert peer.commits == ["mqtt", "http"]
    assert peer.frames[-1] == "ca-info-v1"
    assert peer.run().changes == []
    assert all(peer.files[name] == value for name, value in peer.original.items())
    peer.pem["http"] = "z" * 1800
    assert peer.run(peer.run()).changes == []
    assert peer.commits == ["mqtt", "http", "http"]


def test_disconnect_and_resume(peer):
    peer.failure = "http"
    with pytest.raises(SetupError, match="Disconnected"):
        peer.run(peer.run())
    assert peer.commits == ["mqtt"]
    peer.failure = None
    assert peer.run(peer.run()).changes == []
    assert peer.commits == ["mqtt", "http"]


@pytest.mark.parametrize("problem", ["denied", "offset", "corrupt", "swapped", "changed", "site"])
def test_fail_closed(peer, problem):
    review = peer.run()
    peer.failure = problem
    if problem == "swapped":
        peer.connected = replace(BOARD, hardware="AAAAAA")
    if problem == "changed":
        peer.files["http"] = b"different"
    with pytest.raises(SetupError):
        ca.synchronize(peer, {}, BOARD, INSTALL, 2 if problem == "site" else 1, lambda _: None, review)
    assert all(peer.files[name] == value for name, value in peer.original.items())
    if problem != "corrupt":
        assert not peer.commits


@pytest.mark.skipif(sys.platform != "win32", reason="Tk desktop integration")
@pytest.mark.parametrize("automatic", [True, False])
def test_enrolled_desktop_does_not_regenerate_credentials(peer, monkeypatch, desktop, automatic):
    import tkinter as tk
    from tools.gateway_enrollment import app
    from pathlib import Path

    monkeypatch.setattr(app, "serial_ports", lambda: {PORT.device: PORT})
    monkeypatch.setattr(app, "read_board", lambda _: BOARD)
    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        ui = app.Assistant(root, Path.cwd())
        ui.automatic.set(automatic)
        ui.backend.session = lambda _: dict(
            sites=[dict(id=2, name="Other"), dict(id=1, name="Test")], installation=INSTALL
        )
        ui.backend.request = peer.request

        def wait_for(condition):
            end = monotonic() + 6
            while not condition():
                assert monotonic() < end, ui.message["text"]
                root.update()
                sleep(0.01)

        wait_for(lambda: ui.board)
        ui.user.insert(0, "test")
        ui.password.insert(0, "synthetic")
        ui.login.invoke()
        wait_for(lambda: ui.comparison and not ui.busy)
        assert ui.sites.current() == 1
        if not automatic:
            assert not peer.commits
            assert ui.action["text"] == "Install & verify certificates"
            ui.action.invoke()
            wait_for(lambda: not ui.busy)
        assert ui.action["text"] == "Verify again"
        assert ui.facts["HTTPS certificate"]["text"] == "Verified"
        assert peer.commits == ["mqtt", "http"] and ui.review is None
    finally:
        for timer in root.tk.call("after", "info"):
            root.after_cancel(timer)
        root.destroy()
