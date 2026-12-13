# ComPallete tools

The Python distribution is `compallette-tools`. Scripts stay at `tools/<name>.py` and use the same `tools.*` imports in a checkout and a wheel. The setup wizard shares its logic in `tools/setup_wizard/` and selects the Windows or Linux adapter at runtime. Release assets stay beside the adapters.

## Install from the repository root

Use Python 3.10 or newer. These examples install both desktop commands and the developer checks in a virtual environment. They use the environment's executables directly, so activation is optional.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".\tools[dev,setup,qr]"
.\.venv\Scripts\compallette-setup --help
.\.venv\Scripts\compallette-softap-qr --help
```

**Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e './tools[dev,setup,qr]'
.venv/bin/compallette-setup --help
.venv/bin/compallette-softap-qr --help
```

For a smaller install, use `python -m pip install ./tools` with the environment's Python. The base distribution needs only the standard library. Choose extras as needed, for example `python -m pip install "./tools[qr]"`. The `setup` extra adds pyserial, `qr` adds pyserial and qrcode, `kit` adds pyserial and PyInstaller, and `dev` adds build, pytest and Ruff. Tk comes from the Python distribution or OS (often `python3-tk` on Debian/Ubuntu).

## Run the tools

Use the environment's executable paths above or activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or `. .venv/bin/activate` in a Linux shell. From the repository root, these examples show the installed commands and some source invocations.

```sh
compallette-setup --kit "path/to/extracted-kit" --profile "path/to/site.json"
compallette-softap-qr
compallette-check-pilot-partitions --root .
compallette-inspect-priority-archive --help
python -m tools.compallette_setup --help
python tools/softap_qr_viewer.py --help
python tools/simulate_mesh.py --duration 2
```

Replace the example paths before running setup. Use `python tools/<script>.py --help` for each script's arguments. Help requires no desktop, connected device, credentials or running services.

| Tool | Host and prerequisites |
| --- | --- |
| `check_pilot_partitions.py` | Windows and Linux. Reads firmware source and three generated `build/pilot-baseline-*/partitions.csv` files. Use `--root` for a different checkout. Missing or incompatible inputs produce a blocked report. |
| `inspect_priority_archive.py` | Windows and Linux. Provide an extracted local archive and `--expected-installation UUID`. Links, reparse points and network paths are refused. |
| `simulate_mesh.py`, `mock_backend.py` | Windows and Linux. Simulation runs offline by default. The mock server binds to loopback. Use only synthetic data. |
| `benchmark_load.py` | Windows and Linux. Requires an isolated test backend, commissioned fixtures and a protected gateway key. |
| `install_gateway_broker_password.py` | Windows and Linux. Use a private directory with appropriate ACLs or Unix permissions. Hashing requires `mosquitto_passwd` on PATH or `--mosquitto-passwd`. |
| `softap_qr_viewer.py` | Windows and Linux desktops with Tk, `qr` and serial access to an ESP32 in setup mode. Close other serial clients. Select the serial device, for example `COM4` or `/dev/ttyACM0`. |
| `compallette_setup.py` | x86-64 Windows or Linux desktop with Tk, `setup`, serial access, a matching kit, site profile, certificates, network and Docker images. Windows uses Docker Desktop in Linux container mode. Linux needs X11/XWayland, a local rootful Docker Engine and Compose 2.24.4+. |
| `build_setup_kit.py` | Run `python -m tools.build_setup_kit --help` in a checkout on the target x86-64 OS. Requires Tk, `kit`, built firmware, native binaries and Docker images or a matching image manifest. See the [Windows](../docs/setup-wizard-kit.md) and [Linux](../docs/setup-wizard-linux.md) release guides. |
| `run_native_tests.py` | Checkout with GCC/G++, OpenSSL development files and ArduinoJson headers. Use a compatible GNU toolchain on Windows. Pass `--arduinojson-include` or set `ARDUINOJSON_INCLUDE` for nonstandard paths. |
| `mqtt_command_probe.py`, `mqtt_recovery_probe.py` | Isolated backend environment only. Use the backend's Python 3.12 environment and [locked requirements](../backend/django/requirements.lock), with `backend/django` on `PYTHONPATH`. Requires the verification database, worker, TLS broker and prepared fixtures described in the [integration guide](../docs/api-integration-repair.md). |
| `verify_pilot_bootstrap.py` | Runs inside the disposable Linux backend container with fixed `/results` and `/tmp` paths and PostgreSQL 16. |
| `verify_pilot_restore.py` | Host-side [recovery lab](../docs/pilot-backup-restore.md) only. Requires a checkout, Git, Docker with Linux containers, a protected workspace and the prepared isolated fixtures. Without `--run` it only prints a preview. |
| `verify_firmware.ps1`, `verify_pilot_delivery.ps1` | Windows PowerShell helpers with Windows-specific prerequisites. |
| [`usb_ppp_probe/`](usb_ppp_probe/README.md) | Separate ESP-IDF C firmware project. Its PPP procedure needs a Linux host or suitable WSL/VM, USB passthrough and the target hardware. |

## NixOS on x86-64

Use the locked flake from a tracked checkout with flakes enabled. The existing `setup-wizard` package and default package provide **both** commands. The flake app launches setup with the Nix store tools. The QR viewer is a second executable in that package.

```sh
nix build .#setup-wizard
./result/bin/compallette-softap-qr --help
nix run .#setup-wizard -- --kit /path/to/extracted-kit --profile /path/to/site.json
```

For an extracted Linux kit, use `nix build path:/path/to/extracted-kit/nix#setup-wizard`. Keep site files and credentials outside the flake source. The [Linux setup guide](../docs/setup-wizard-linux.md) covers `nixosModules.setup-wizard`, serial permissions and Docker access. The portable PyInstaller kit and the native Nix launcher have different runtime requirements.

## Developer checks

With `dev,setup,qr` installed and the environment active, run these commands from the repository root.

```sh
python -m ruff check tools
python -m ruff format --check tools
python -m pytest -q tools/tests tests/test_setup_wizard.py tests/test_linux_setup_wizard.py tests/test_softap_qr_viewer.py
python -m build --outdir dist/tools tools
python -I tools/tests/check_install.py
```

Ruff lints all Python tools. The formatter excludes the legacy files listed in `pyproject.toml` to keep unrelated formatting changes separate. The [Windows/Linux workflow](../.github/workflows/tools-python.yml) also runs the offline analyzer, credential, guarded lab and loopback gateway tests. It checks all four entry points and a synthetic archive after both editable and wheel installation. The full archive test suite uses Python 3.11+ unittest features. These checks do not exercise live commissioning or prove hardware compatibility.
