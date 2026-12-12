# ComPallete Setup Wizard kit

The wizard runs on a prepared Windows x64 site PC with Docker Desktop in Linux container mode. It commissions one generic ESP32 or generic ESP32-S3 board at a time. The automated release uses the audited 4 MB `huge_app` layout. For Feather, existing boards with no wizard record, or unsupported flash layouts, use [Manual setup](../SETUP.md). Wired hardware, preloaded images, and prepared LAN services are prerequisites for timing a setup run.

The portable Linux kit and native NixOS package use the same firmware, image archive, and site profile. See [ComPallete Setup on Linux](setup-wizard-linux.md).

## Prepare the release bundle

1. On a Windows build machine, install Python 3.11 or later with Tk and install `pyserial==3.5` and PyInstaller. Use the Arduino-ESP32 3.3.12 toolchain and libraries in [Manual setup](../SETUP.md). Compile both generic profiles from the source revision being packaged. The compile-only `tools/verify_firmware.ps1 -Profile esp32 -Task wizard` and `-Profile s3 -Task wizard` commands produce `build/pilot-baseline-esp32` and `build/pilot-baseline-s3`.
2. Build the Django and Cockpit images tagged `compallette-django:<revision>` and `compallette-cockpit:<revision>` using the repository Compose builds and `COMPALLETTE_BUILD_REVISION`. Pull the exact PostgreSQL and Mosquitto digests in the Compose files. Package only source-matched builds. Use a vetted Espressif 5.3.1 Windows tool directory, the Arduino 4.0.2 `mklittlefs.exe`, and the Windows `mosquitto_passwd.exe` from the release-compatible Mosquitto distribution. Keep the tool directories intact while packaging so required DLLs can be copied.
3. From the repository root, build the kit. Set the PowerShell variables to your actual tool locations and release revision before running this example.

   ```powershell
   python -m pip install pyserial==3.5 pyinstaller==6.22.3
   python -m tools.build_setup_kit --revision $revision `
     --esp32-build build/pilot-baseline-esp32 --s3-build build/pilot-baseline-s3 `
     --esptool-dir $esptoolDirectory --mklittlefs $mklittlefs --mosquitto-passwd $mosquittoPasswd `
     --output build/setup-kit --export-images
   ```

   Distribute the complete kit folder and the generated Docker image archive through the site's trusted release channel. The wizard verifies the manifest's file hashes and Docker image IDs. Keep the manifest with the release it describes.

## Prepare the site PC

- Install and start Docker Desktop and the board's USB driver. Preload the archive using `docker --context desktop-linux image load -i compallette-images.tar` before the operator's timed run. Ports 80, 443, and 8883 must be available on the PC and reachable on the site LAN as needed. The PC needs a reserved address and a LAN hostname that resolves to it from the gateway. Let the gateway reach a compatible local NTP server over UDP 123.
- Copy the example from `deploy/setup-wizard.example.json` to a private site folder as `site.json`. Replace the sample site, hostname, NTP host, network name and channel, gateway ID, and zone choices with the actual site values. Use a protected 2.4 GHz uplink on the same channel as the mesh. Keep the Wi-Fi password and administrator password out of the profile.
- From that private folder, supply the six certificate and key paths in the profile. The HTTPS certificate must contain the LAN hostname and its CA must be trusted by Windows browsers. The broker certificate must contain both the LAN hostname and `mqtt`. Keep private keys and the site folder under the site administrator's custody.
- Connect a wired, blank board on USB. On a generic ESP32-S3 board with separate USB connectors, use its native USB connector so the wizard can reach the firmware's USB CDC console after flashing. Close Serial Monitor. Launch `ComPallete Setup.exe`, choose the site profile, and click **Check device**. Review the chip ID and site, enter the requested credentials, and click **Start setup**. Use **Add device** after the first gateway is verified. The app stores the site installation and resumable device records in the current user's Local AppData.

## Timing and release acceptance

Time **Start setup** to verified **Ready** in at least five fresh runs per supported board profile. Exercise first-time operators on gateway, wearable, and anchor setup without terminal work or coaching. Record the preparation and form-entry durations separately. Capture per-stage timings through **Copy diagnostics**, and record real persisted ingestion alongside the result. Every timed acceptance run must finish under 120 seconds before the release can advertise that target.

Use disposable boards and isolated test data for interrupted writes, duplicate attempts, incorrect Wi-Fi credentials, TLS and NTP failure, offline gateways, and expired commissioning commands. Verify operator authorization, hardware binding, and preservation of existing flash and site data. If interrupted flash contents cannot be verified against the prepared image, the wizard preserves them for manual recovery. Setup completion verifies communications and commissioning. Physical sensor and site acceptance still follow the project's pilot procedures.

## Preview verification

- Built both generic firmware profiles, packaged the Windows x64 application, and checked the hashes and image tags in the two release archives.
- On Windows, verified PostgreSQL migration and repeat bootstrap, HTTPS Cockpit login, LittleFS image creation, and Mosquitto TLS activation in an isolated test stack. Simulated a signed gateway heartbeat and signed wearable and anchor discovery, commissioning confirmation, and persisted events.
- The physical USB, radio, and beginner timing trials remain open. The software smoke test did not measure the under-two-minute acceptance target.
