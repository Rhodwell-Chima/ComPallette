"""Hardware-independent checks for source launches and release staging."""

import subprocess
import sys
from pathlib import Path

import pytest

from tools import build_setup_kit, check_pilot_partitions, inspect_priority_archive
from tools.setup_wizard import platforms

TOOLS = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("script", sorted(path.name for path in TOOLS.glob("*.py") if path.name != "__init__.py"))
def test_direct_help_without_installation(script, tmp_path):
    # Ignore PYTHONPATH, editable installs, third-party dependencies and the caller's cwd.
    result = subprocess.run(
        [sys.executable, "-I", "-S", TOOLS / script, "--help"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=20,
    )
    assert b"--help" in result.stdout


def test_staged_nix_launchers(tmp_path):
    for name, source in build_setup_kit.nix_sources().items():
        build_setup_kit.copy(source, tmp_path / name)
    staged = tmp_path / "nix"
    for name in ("flake.nix", "flake.lock", "tools/__init__.py", "tools/setup_wizard/linux/package.nix"):
        assert (staged / name).is_file()
    for module in ("tools.compallette_setup", "tools.softap_qr_viewer"):
        subprocess.run([sys.executable, "-E", "-S", "-m", module, "--help"], cwd=staged, check=True, timeout=20)


def test_installed_partition_checker_uses_working_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(
        check_pilot_partitions, "__file__", str(tmp_path / "site-packages/tools/check_pilot_partitions.py")
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(check_pilot_partitions, "audit", lambda root: {"exit_status": int(root != Path.cwd())})
    assert check_pilot_partitions.main([]) == 0


def test_unsupported_wizard_platform(monkeypatch):
    monkeypatch.setattr(sys, "platform", "unsupported")
    with pytest.raises(ValueError, match="Windows and Linux"):
        platforms.current()


def test_short_name_cannot_redirect_archive(monkeypatch, tmp_path):
    original = tmp_path / "ARCHIV~1"
    other = tmp_path / "archive elsewhere"
    original.mkdir()
    other.mkdir()
    monkeypatch.setattr(Path, "resolve", lambda self, **kwargs: other)
    with pytest.raises(inspect_priority_archive.InspectionRefused, match="resolved_path_changed"):
        inspect_priority_archive.inspect_archive(original, "11111111-1111-4111-8111-111111111111")
