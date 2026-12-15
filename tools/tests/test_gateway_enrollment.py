"""No connected hardware, Docker or real enrollment files required."""

from dataclasses import replace
import json
from pathlib import Path
import sys
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.gateway_enrollment import backend, device, storage, workflow
from tools.setup_wizard.kit import SetupError

INSTALL = "6cb490b5-fdeb-4372-a197-a93ca7b5e92e"
PORT = SimpleNamespace(device="COM7", vid=0x303A, pid=0x1001, serial_number="test", location="usb-1")
INFO = dict(status="ok", hardware="AB12CD", enrolled=False, mesh=False)
TRUST = """Enrollment State : INACTIVE
Hardware Chip ID : AB12CD
Node ID / Role   : PROV-AB12CD (WEARABLE)
Commissioned     : NO
LittleFS Storage : 896 KB total, 8 KB used (spiffs)
/device-trust    : NOT FOUND
/gateway-cred    : NOT FOUND
/mqtt-ca.pem     : EXISTS
Local check      : UNENROLLED - use trust-init for enrollment requirements""".splitlines()
STATUS = ["Node ID       : PROV-AB12CD (WEARABLE)", "Active Mode   : SOFTAP SETUP (Captive Portal)"]
BUFFER = ["[CLI] Delivery retention is inactive; inspect provisioning and trust state."]
LOGIN = dict(username="test", password="synthetic-password")


def board():
    return device.parse(INFO, TRUST, STATUS, BUFFER, device.fingerprint(PORT))


def test_usb_selection_and_diagnostics(monkeypatch):
    assert device.automatic_port({"COM9": SimpleNamespace(device="COM9", vid=0x1A86, pid=0x55D3)}) == "COM9"
    assert device.automatic_port({"COM7": PORT}) == "COM7"
    assert not device.automatic_port({"COM7": PORT, "COM8": PORT})
    assert not device.automatic_port({"COM8": SimpleNamespace(vid=1, pid=1)})
    stream = Mock()
    lines = ["SETUP1 " + json.dumps(INFO), *TRUST, *STATUS, *BUFFER]
    stream.read_until.side_effect = [
        b"SET",
        b"UP1 " + json.dumps(INFO).encode() + b"\n",
        *[(line + "\r\n").encode() for line in lines[1:]],
    ]
    context = Mock()
    context.__enter__ = Mock(return_value=stream)
    context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(device.serial, "Serial", lambda **_: context)
    monkeypatch.setattr(device, "serial_ports", lambda: {"COM7": PORT})
    assert device.read_board("COM7") == board()
    assert [call.args[0].strip() for call in stream.write.call_args_list] == [
        b"setup-info-v1",
        b"trust",
        b"status",
        b"buffer",
    ]
    context.__exit__.assert_called_once()
    with pytest.raises(SetupError):
        device.read_board("COM9")


def test_refuses_incomplete_inconsistent_or_existing_device():
    for data, lines in [(INFO, TRUST[:-1]), (dict(INFO, hardware="AAAAAA"), TRUST)]:
        with pytest.raises(SetupError):
            device.parse(data, lines, STATUS, BUFFER, ())
    for info, trust, queue in [
        (dict(INFO, enrolled=True), TRUST, BUFFER),
        (INFO, [*TRUST[:4], "LittleFS Storage : NOT MOUNTED"], BUFFER),
        (INFO, [s.replace("NOT FOUND", "EXISTS") for s in TRUST], BUFFER),
        (INFO, TRUST, ["Queued Packets : 2 (Priority: 2 | Standard: 0)"]),
        (dict(INFO, mesh=True), TRUST, BUFFER),
    ]:
        assert device.parse(info, trust, STATUS, queue, ()).blocked


def test_compose_boundary(tmp_path, monkeypatch):
    module = tmp_path / backend.COMMAND
    module.parent.mkdir(parents=True)
    module.touch()
    (tmp_path / ".env").touch()
    run = Mock(
        side_effect=[
            "db\nbackend\n",
            json.dumps(dict(sites=[{"id": 1}], installation=INSTALL)),
            '{"state":"pending"}',
            '{"error":"Refused."}',
        ]
    )
    monkeypatch.setattr(backend, "execute", run)
    service = backend.Backend(tmp_path)
    assert service.session(LOGIN)["installation"] == INSTALL
    assert service.request("inspect", LOGIN, folder=tmp_path)["state"] == "pending"
    with pytest.raises(SetupError, match="Refused"):
        service.request("prepare", LOGIN, folder=tmp_path)
    for call in run.call_args_list[1:]:
        args = call.args[0]
        assert "--no-deps" in args and "--rm" in args and "-T" in args
        assert "synthetic-password" not in str(args)
        assert json.loads(call.kwargs["input_data"]) == LOGIN
    assert "/run/gateway-export:ro" in str(run.call_args_list[2])
    assert "/run/gateway-export:rw" in str(run.call_args_list[3])


def test_swapped_board_or_failed_protection_stops_generation(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    service = Mock()
    service.request.return_value = {"state": "new"}
    review = workflow.inspect(service, LOGIN, board(), INSTALL, 1, "GW-AB12CD", "clock.test")
    monkeypatch.setattr(workflow, "read_board", lambda _: replace(board(), hardware="FFF111"))
    with pytest.raises(SetupError, match="changed"):
        workflow.prepare(service, LOGIN, review, Mock())
    monkeypatch.setattr(workflow, "read_board", lambda _: board())
    monkeypatch.setattr(storage.windows, "protect", Mock(side_effect=SetupError("ACL failed")))
    with pytest.raises(SetupError, match="ACL failed"):
        workflow.prepare(service, LOGIN, review, Mock())
    assert service.request.call_count == 1


def test_export_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    folder = storage.export_path(INSTALL, 1, "AB12CD")
    folder.mkdir(parents=True)
    assert storage.export_path(INSTALL, 1, "AB12CD") == folder
    (folder.parent / INSTALL).mkdir()
    with pytest.raises(SetupError, match="Multiple"):
        storage.export_path(INSTALL, 1, "AB12CD")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop integration")
def test_desktop_flow(tmp_path, monkeypatch, desktop):
    import tkinter as tk
    from tools.gateway_enrollment import app

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(app, "serial_ports", lambda: {"COM7": PORT})
    monkeypatch.setattr(app, "read_board", lambda _: board())
    monkeypatch.setattr(workflow, "read_board", lambda _: board())
    acl = Mock()
    monkeypatch.setattr(storage.windows, "protect", acl)

    def fake_request(action, credentials, fields, folder):
        assert credentials == LOGIN
        if action == "inspect":
            return {"state": "new"}
        assert action == "prepare"
        for name in ("device-trust.json", "gateway-credentials.json", "enrollment-summary.json"):
            (folder / name).touch()
        return dict(
            state="verified",
            registration=7,
            summary=dict(
                hardware_id="AB12CD",
                site_id=1,
                installation_id=INSTALL,
                gateway_id="GW-AB12CD",
                operation=folder.name,
                credential_version=1,
                status="credentials_prepared",
            ),
        )

    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        ui = app.Assistant(root, Path.cwd())
        ui.backend.session = lambda _: dict(sites=[dict(id=1, name="Pilot")], installation=INSTALL)
        ui.backend.request = fake_request

        def wait_for(predicate):
            end = monotonic() + 6
            while not predicate():
                assert monotonic() < end, ui.message.cget("text")
                root.update()
                sleep(0.01)

        wait_for(lambda: ui.board)
        assert str(ui.action["state"]) == "disabled"
        ui.user.insert(0, LOGIN["username"])
        ui.password.insert(0, LOGIN["password"])
        ui.login.invoke()
        wait_for(lambda: ui.review)
        assert ui.node.get() == "GW-AB12CD"
        assert ui.password.get() == ""
        ui.action.invoke()
        wait_for(lambda: ui.done)
        assert ui.done == 7 and acl.call_count == 2
        assert "Credentials prepared" in ui.message["text"]
        ui.action.invoke()
        assert not ui.board and not ui.review
    finally:
        for timer in root.tk.call("after", "info"):
            root.after_cancel(timer)
        root.destroy()
