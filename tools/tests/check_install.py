"""Run with python -I after installation so the checkout cannot supply missing modules."""

import json
import os
import subprocess
import sysconfig
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.setup_wizard import linux, platforms, windows
from tools.softap_qr_viewer import Credentials, qr_matrix


def main():
    entries = {ep.name: ep for ep in distribution("compallette-tools").entry_points if ep.group == "console_scripts"}
    assert set(entries) == {
        "compallette-enroll",
        "compallette-setup",
        "compallette-softap-qr",
        "compallette-check-pilot-partitions",
        "compallette-inspect-priority-archive",
    }
    assert platforms.current() is (windows if os.name == "nt" else linux)
    scripts = Path(sysconfig.get_path("scripts"))
    suffix = ".exe" if os.name == "nt" else ""
    with TemporaryDirectory() as directory:
        for name, entry in entries.items():
            assert callable(entry.load())
            executable = scripts / (name + suffix)
            result = subprocess.run([executable, "--help"], cwd=directory, capture_output=True, check=True, timeout=20)
            assert b"--help" in result.stdout, name

        priority = Path(directory) / "priority"
        priority.mkdir()
        (priority / "broken.evt").write_bytes(b"truncated")
        result = subprocess.run(
            [
                scripts / ("compallette-inspect-priority-archive" + suffix),
                "priority",
                "--expected-installation",
                "11111111-1111-4111-8111-111111111111",
            ],
            cwd=directory,
            capture_output=True,
            timeout=20,
        )
        assert result.returncode == 1 and json.loads(result.stdout)["counts"] == {"corrupt": 1}

    # Exercise the extra without opening Tk, a serial device or a network connection.
    import serial.tools.list_ports

    assert callable(serial.tools.list_ports.comports)
    matrix = qr_matrix(Credentials("test-network", "synthetic-only"))
    assert matrix and all(len(row) == len(matrix) for row in matrix)


if __name__ == "__main__":
    main()
