# ComPallete tools

The Python distribution is `compallette-tools`. Scripts stay at `tools/<name>.py` and use the same `tools.*` imports in a checkout and a wheel. The setup wizard shares its logic in `tools/setup_wizard/` and selects the Windows or Linux adapter at runtime. Release assets stay beside the adapters.

Choose your starting point.

- **Try the tools without hardware.** [Install Python tools](#install-from-the-repository-root), then [run a local simulation](#run-a-local-simulation).
- **Join an ESP32 setup network.** [Use the QR viewer](#join-the-setup-network-by-qr). This requires a board already running the portal firmware.
- **Commission a blank board.** [Prepare the site and launch the wizard](#commission-a-device-with-a-prepared-kit). A packaged desktop kit includes Python. You can skip the Python installation when using its bundled launcher.
- **Run offline checks or build a release.** See [offline checks](#inspect-local-files), the [component guide](#component-guide) and [developer checks](#developer-checks).

## Install from the repository root

Start in the folder containing `tools/`, `tests/` and `flake.nix`. For a fresh checkout, install Git and run these commands once in either shell.

```sh
git clone https://github.com/Rhodwell-Chima/ComPallette.git
cd ComPallette
```

Use Python 3.10 or newer. These examples install both desktop commands and the developer checks in a virtual environment. An editable install (`-e`) uses the files in this checkout. Repeat the install after changing the package metadata or dependencies.

**Windows PowerShell**

Install 64-bit Python with pip and Tcl/Tk enabled. If only the Windows Python launcher is available, substitute `py -3` for `python` in the first two commands.

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".\tools[dev,setup,qr]"
.\.venv\Scripts\python -m pip check
.\.venv\Scripts\compallette-setup --help
.\.venv\Scripts\compallette-softap-qr --help
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, keep using `.\.venv\Scripts\python.exe` and `.\.venv\Scripts\compallette-setup.exe` or the corresponding executable for each command. No policy change is needed.

**Linux**

Install Python, venv, pip and Tk through your distribution. On Debian or Ubuntu, use `sudo apt install python3 python3-venv python3-pip python3-tk`. On NixOS, use the [native package](#nixos-on-x86-64) for the desktop commands.

```sh
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install -e './tools[dev,setup,qr]'
.venv/bin/python -m pip check
.venv/bin/compallette-setup --help
.venv/bin/compallette-softap-qr --help
. .venv/bin/activate
```

On either platform, `pip check` should report no broken requirements. Both help commands should print usage without opening a window. For desktop use, run `python -m tkinter` in the activated environment and close the test window. A missing `_tkinter` means the selected Python needs Tk support. A display error on Linux means you need a graphical session with X11 or XWayland.

For a smaller install, use `python -m pip install ./tools` with the environment's Python. The base distribution needs only the standard library. Choose extras as needed, for example `python -m pip install "./tools[qr]"`. The `setup` extra adds pyserial, `qr` adds pyserial and qrcode, `kit` adds pyserial and PyInstaller, and `dev` adds build, pytest and Ruff. Tk comes from the Python distribution or OS (often `python3-tk` on Debian/Ubuntu).

## Run a local simulation

The remaining Python examples assume an activated environment. In each new terminal, return to the repository root and run `.\.venv\Scripts\Activate.ps1` in PowerShell or `. .venv/bin/activate` on Linux. Run `deactivate` when finished.

1. Run `python tools/simulate_mesh.py --duration 2`. You should see simulated wearable telemetry followed by a completion message. This sends no network requests.
2. To test HTTP delivery, start `python tools/mock_backend.py --port 8080` in one terminal. It listens on the local machine only.
3. In a second terminal, run the following command and watch the first terminal for incoming telemetry.

```sh
python tools/simulate_mesh.py --duration 10 --interval 1 --forward-to http://127.0.0.1:8080
```

4. Open `http://127.0.0.1:8080/api/v1/status` and confirm that `telemetry_count` increased. The simulator continues when delivery fails, so its completion message alone cannot confirm receipt. Stop the mock server with **Ctrl+C**. If port 8080 is busy, change it in all three places.

## Join the setup network by QR

1. Connect the ESP32 with a USB data cable. Close Serial Monitor and any other program using the port. Put the board in setup mode as described in the [manual setup guide](../SETUP.md).
2. Run `compallette-softap-qr` or `python tools/softap_qr_viewer.py`. Choose **Rescan ports** and select the device, for example `COM4` on Windows or `/dev/ttyACM0` on Linux.
3. Enable **Native USB CDC** for the ESP32-S3 native USB connector. Leave it unchecked for a USB-to-serial bridge. Click **Show / Refresh Wi-Fi QR**.
4. Scan the code with your phone, accept the Wi-Fi prompt and open `http://192.168.4.1` if the portal does not appear. The code contains the temporary password. Keep it private and refresh after a restart.

If the port is missing, check **Device Manager → Ports** and the USB driver on Windows. On Linux, run `python -m serial.tools.list_ports -v` and check permissions with `ls -l /dev/ttyACM0` using the actual device path. Ask the administrator for access to its group (often `dialout` or `uucp`) and sign out and back in after a group change. Run the tools as the operator.

## Commission a device with a prepared kit

Use the matching x86-64 kit, its image archive and a blank generic 4 MB ESP32 or ESP32-S3. For Feather boards or devices containing existing data, follow [manual setup](../SETUP.md). Installing the Python package alone does not provide firmware, service images or site credentials.

1. **Prepare Docker.** On Windows start Docker Desktop in Linux container mode. On Linux use a local rootful Docker Engine and Compose 2.24.4 or newer. Extract the kit and run the commands for your OS from the folder containing `compallette-images.tar`. Load the archive once per release.

   **Windows PowerShell**

   ```powershell
   docker --context desktop-linux info --format '{{.OSType}}'
   docker --context desktop-linux compose version
   docker --context desktop-linux image load -i compallette-images.tar
   ```

   **Linux**

   ```sh
   docker info --format '{{.OSType}}'
   docker compose version
   docker image load -i compallette-images.tar
   ```

   The first command should print `linux`. On NixOS the native launcher also supports standalone `docker-compose`.
2. **Prepare the site.** Copy `deploy/setup-wizard.example.json` from the kit to a private folder as `site.json`. Set the site, gateway ID, zones, LAN hostname, NTP server, Wi-Fi and mesh names, and shared 2.4 GHz channel. Provide the six HTTPS and MQTT certificate, key and CA paths under that folder. Keep passwords out of the file. Check DNS, time service and ports 80, 443 and 8883 using the [Windows](../docs/setup-wizard-kit.md#prepare-the-site-pc) or [Linux](../docs/setup-wizard-linux.md#prepare-the-site) checklist.
3. **Launch one copy.** From the extracted folder run `& ".\ComPallete Setup.exe"` on Windows or `./compallette-setup` on Linux. For a Python installation, use the command below with your actual paths. The source equivalent is `python -m tools.compallette_setup` with the same arguments.

   ```sh
   compallette-setup --kit "path/to/extracted-kit" --profile "path/to/site.json"
   ```

4. **Check the board.** Connect one device, choose the kit and profile if needed, select the USB port and click **Check device**. Verify the chip, gateway and site before continuing. For an S3, use the native USB connector and confirm the generic board model only if it matches.
5. **Set up the gateway first.** Enter the requested administrator and Wi-Fi credentials, then click **Start setup**. This step writes firmware and enrollment data. Keep the device connected. Wait for **Ready**, which requires authenticated data from the current boot. Use **Open Cockpit** to inspect the site.
6. **Add devices.** Use **Add device** for each wearable or anchor. Select the role, enter the device ID and choose a zone for an anchor. If interrupted, reconnect the same board and retry with the original selections. Preserve the setup records in `%LOCALAPPDATA%\ComPallete Setup` or `$XDG_STATE_HOME/compallette-setup` (default `~/.local/state/compallette-setup`).

## Inspect local files

Run the partition check from the checkout. For the archive check, replace the example path and UUID with the extracted tree and its original installation ID.

```sh
compallette-check-pilot-partitions --root .
compallette-inspect-priority-archive "path/to/extracted-tree" --expected-installation "11111111-1111-4111-8111-111111111111"
```

Both commands write JSON to standard output. Check the exit code immediately with `$LASTEXITCODE` in PowerShell or `echo $?` on Linux.

- The partition checker returns 0 for a static pass or 1 if blocked. Inspect each profile's `reasons`. The known Feather layout lacks the requested `spiffs` label.
- The archive inspector expects a `priority` directory or a tree containing one. Exit 0 means clean, 1 means review required and 2 means refused or incomplete. Keep the original files. This inventory cannot establish authenticity or justify erasing a device.

## Component guide

Run `python tools/<script>.py --help` from the checkout for each script's arguments. Help requires no desktop, connected device, credentials or running services.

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
./result/bin/compallette-softap-qr
nix run .#setup-wizard -- --kit /path/to/extracted-kit --profile /path/to/site.json
```

For an extracted Linux kit, use `nix build path:/path/to/extracted-kit/nix#setup-wizard`. Keep site files and credentials outside the flake source. The [Linux setup guide](../docs/setup-wizard-linux.md) covers `nixosModules.setup-wizard`, serial permissions and Docker access. The portable PyInstaller kit and the native Nix launcher have different runtime requirements.

## Developer checks

To compile the native suites, install the toolchain in the component guide, then run `python tools/run_native_tests.py --arduinojson-include "path/to/ArduinoJson/src"`. The directory must contain both `ArduinoJson.h` and `ArduinoJson.hpp`. Review the JSON results for each suite.

To prepare a desktop release, install `python -m pip install -e "./tools[kit]"` on the target OS. Run `python -m tools.build_setup_kit --help` and follow the [Windows release recipe](../docs/setup-wizard-kit.md#prepare-the-release-bundle) or [Linux release recipe](../docs/setup-wizard-linux.md#build-a-portable-release). The builder combines the frozen wizard, matching firmware, host binaries and image identifiers in a new output directory. Linux kits also carry the locked flake in `nix/`. A Python wheel contains the Python modules and console commands only.

With `dev,setup,qr` installed and the environment active, run these commands from the repository root.

```sh
python -m ruff check tools
python -m ruff format --check tools
python -m pytest -q tools/tests tests/test_setup_wizard.py tests/test_linux_setup_wizard.py tests/test_softap_qr_viewer.py
python -I tools/tests/check_install.py
python -m build --outdir dist/tools tools
```

The first smoke check uses the editable install. To test the built wheel, use the following commands in a disposable development environment. They replace the editable package and keep its installed dependencies. Use a fresh output directory if `dist/tools` already contains older builds.

```sh
python -m pip install --force-reinstall --no-deps --no-index --only-binary=:all: --find-links dist/tools compallette-tools
python -m pip check
python -I tools/tests/check_install.py
python -m pip install -e "./tools[dev,setup,qr]"
```

Ruff lints all Python tools. The formatter excludes the legacy files listed in `pyproject.toml` to keep unrelated formatting changes separate. The [Windows/Linux workflow](../.github/workflows/tools-python.yml) also runs the offline analyzer, credential, guarded lab and loopback gateway tests. It checks all four entry points and a synthetic archive after both editable and wheel installation. The full archive test suite uses Python 3.11+ unittest features. These checks do not exercise live commissioning or prove hardware compatibility.
