# ComPallette Beginner Setup Guide (Hardware to Software)

This guide walks a first-time user through setting up **ComPallette** from scratch — starting with physical ESP32 hardware wiring, moving to the server stack, flashing firmware, commissioning the first Gateway Bridge, and onboarding Wearables and Stationary Anchors.

For architectural details and verification status, see [README.md](README.md).

---

## Before You Start: How the System Works

Every ComPallette deployment has four layers that must be set up in order:

```
[Wearable Tag] ──(ESP32 Mesh, 1 hop)──> [Stationary Anchor] ──(ESP32 Mesh)──> [Gateway Bridge] ──(Wi-Fi + TLS)──> [Surface Server]
 (Miner/Asset)                            (Fixed Zone)                          (Mesh-to-IP)                       (Django + DB + UI)
```

1. **Surface Server**: Runs PostgreSQL, the Django REST backend, the Watchdog worker, the React Cockpit UI, and (optionally) the Mosquitto MQTT/TLS broker.
2. **Gateway Bridge**: An ESP32 node connected to both the `painlessMesh` radio network and your 2.4 GHz Wi-Fi router. **You must set up at least one Gateway before Wearables or Anchors can be discovered and commissioned.**
3. **Stationary Anchors**: Fixed ESP32 nodes mounted in physical zones (e.g., tunnels or rooms). Wearables use direct 1-hop connections to anchors to determine their location.
4. **Wearables**: Mobile ESP32 tags with environmental, motion, and safety-button hardware.

---

## Part 1: Hardware Assembly & Wiring

### 1.1 Supported Boards

Firmware profiles are defined in `ComPallete/Config.h`:

- **`PROFILE_FEATHER_ESP32S3_BME`** *(auto-selected when compiling for Adafruit Feather ESP32-S3)* — Uses the onboard I2C battery fuel gauge (`MAX17048` / `LC709203F`) and expects an I2C `BME688` environmental sensor.
- **`PROFILE_GENERIC_ESP32S3`** *(requires explicit compiler flag during build)* — For generic ESP32-S3 DevKits with analog MQ-7 and resistor-divider battery sensing.
- **`PROFILE_GENERIC_ESP32`** *(default for classic ESP32)* — For classic WROOM / WROVER ESP32 boards.

### 1.2 Pinout Reference

Wire your peripherals according to the board you are using:

| Peripheral | Feather ESP32-S3 | Generic ESP32-S3 | Classic ESP32 | Wiring Notes |
|---|---|---|---|---|
| **I2C SDA** | `GPIO 3` | `GPIO 8` | `GPIO 21` | Connect to BME688 / MPU6050 `SDA` *(Feather powers STEMMA QT via `GPIO 7`)* |
| **I2C SCL** | `GPIO 4` | `GPIO 9` | `GPIO 22` | Connect to BME688 / MPU6050 `SCL` |
| **SOS Panic Button** | `GPIO 14` | `GPIO 14` | `GPIO 19` | Momentary push-button between GPIO and `GND` (active LOW, internal pull-up) |
| **Alarm ACK Button** | `GPIO 15` | `GPIO 12` | `GPIO 23` | Momentary push-button between GPIO and `GND` (hold 2s to clear local alarm) |
| **Active Piezo Buzzer** | `GPIO 18` | `GPIO 18` | `GPIO 18` | 3.3 V active piezo buzzer `+` to GPIO, `-` to `GND` |
| **Status LED** | `GPIO 13` | `GPIO 2` | `GPIO 2` | Onboard LED on most dev boards |
| **BOOT Setup Button** | `GPIO 0` | `GPIO 0` | `GPIO 0` | Onboard button; hold >= 3s to enter Wi-Fi setup portal |
| **MQ-7 Gas Sensor** *(analog)* | Disabled (`-1`) | `GPIO 4` | `GPIO 34` | Legacy analog CO sensor output (ADC1) |
| **Battery Voltage** | Onboard I2C gauge | `GPIO 5` | `GPIO 35` | 1:2 voltage divider (`100kΩ` + `100kΩ`) for 1S Li-Ion/LiPo (`3.0 V`–`4.2 V`) |

> **Important I2C addresses:** BME688 uses `0x77` (alternate `0x76`), and MPU6050 uses `0x68` (alternate `0x69`).
>
> **Important radio requirement:** The ESP32 Gateway has one 2.4 GHz radio shared between the mesh and your Wi-Fi router. **All mesh nodes must be configured to the exact same 2.4 GHz Wi-Fi channel as your router** (default `MESH_CHANNEL` in `ComPallete/Config.h` is `11`).

---

## Part 2: Server & Cockpit Setup (Software)

### 2.1 Prerequisites

Install on your host machine/server:
- **Docker** and **Docker Compose**
- **Git** (if cloning the repository)
- **Python 3** (for helper tools like `tools/install_gateway_broker_password.py` when using MQTT)

### 2.2 Choose Your Stack Mode

| Mode | Compose Files | When to Use |
|---|---|---|
| **Full Device Stack (HTTPS Cockpit + MQTTS device uplink)** | `docker-compose.yml` and `docker-compose.mqtt.yml` | End-to-end setup for real ESP32 devices. The gateway activation procedure requires a TLS broker login. |
| **Local UI/API Dev Stack (HTTP only)** | `docker-compose.dev.yml` | Local browser/API development on `localhost:3000` and `localhost:8000` without TLS certificates. *(Note: `docker-compose.dev.yml` does not mount `COMPALLETTE_DEVICE_KEY_DIR` or pass `COMPALLETTE_INSTALLATION_ID` by default, and production firmware rejects plaintext `http://` unless built with `-DALLOW_INSECURE_HTTP_RECOVERY=1`.)* |

For setting up real hardware devices, follow the **Production / Full Device Stack** steps below.

### 2.3 Configure `.env` and Protected Directories

1. Copy `.env.example` to `.env` in the repository root:
   ```bash
   cp .env.example .env
   ```
2. Create the required host directories for keys and TLS certificates:
   ```bash
   mkdir -p ./device-keys ./https-certs
   ```
   For the full device stack, prepare the protected broker directory before starting the overlay. Supply `certs/ca.crt`, `certs/server.crt`, and `certs/server.key`, and copy [the restricted ACL example](deploy/mosquitto/acl.example) to `acl`. The server certificate must cover both `mqtt` (used by the worker) and the hostname used by gateways. Use `mosquitto_passwd` to add `compallette-ingestion` to the broker's `passwords` file, and place the matching plaintext worker password in the separate protected `worker-password` file. The broker runs as UID `1883` and the worker must be able to read its password and CA mounts. See [deployment configuration](docs/platform-implementation.md).
3. Edit `.env` and fill in every required value:
   - `SECRET_KEY`: Random string of **at least 32 characters** (do not include the text `replace-with`).
   - `DEBUG=0`
   - `COMPALLETTE_BUILD_REVISION`: The Git SHA or immutable release version of the source being deployed.
   - `ALLOWED_HOSTS`: Comma-separated hostnames/IPs for the server (e.g., `localhost,192.168.1.50,compallette.local`).
   - `CSRF_TRUSTED_ORIGINS`: Exact `https://` origin(s) without trailing slash (e.g., `https://compallette.local,https://192.168.1.50`).
   - `POSTGRES_DB=compallette_db`
   - `POSTGRES_USER=compallette_user`
   - `POSTGRES_PASSWORD`: Strong database password.
   - `COMPALLETTE_INSTALLATION_ID`: A UUIDv4 (for example, `6cb490b5-fdeb-4372-a197-a93ca7b5e92e` to match the default in `ComPallete/Config.h`).
   - `COMPALLETTE_DEVICE_KEY_DIR=./device-keys`
   - `HTTPS_CERT_DIR=./https-certs` (must contain `fullchain.pem` and `privkey.pem` readable by Nginx UID `101`).
   - `SECURE_HSTS_SECONDS=0` (keep `0` until HTTPS certificate distribution is verified).
   - `MQTT_SECRETS_DIR=./mqtt-secrets` for the MQTT overlay. Keep `mosquitto_passwd` available on the host for Step 4.3.

> **NixOS / Linux quick setup:** Enable `virtualisation.docker.enable = true`, add your user to `extraGroups = [ "docker" "dialout" ]`, and open TCP ports `80`, `443`, and `8883` in `networking.firewall.allowedTCPPorts` (see [nixos.nix](tools/setup_wizard/linux/nixos.nix) for the desktop module). You can either copy [`.env.nixos.example`](.env.nixos.example) and provision `/var/lib/compallette/{device-keys,https-certs,mqtt-secrets}` manually with UIDs `10001`, `101`, and `1883`, or run the automated helper from the repository root:
> ```bash
> nix-shell -p openssl mosquitto --run "bash tools/setup_nixos.sh --start"
> ```
> Use `--reset-docker --start` to tear down and rebuild this project's Docker stack from scratch, or `--dry-run` to preview without changing anything.

### 2.4 Start Services, Run Migrations & Create Admin Account

Containers do not automatically migrate the database on startup. Run these commands from the repository root:

1. **Start the stack**:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.mqtt.yml up -d --build
   ```
2. **Apply database migrations**:
   ```bash
   docker compose --profile maintenance run --rm maintenance python manage.py migrate
   ```
3. **Bootstrap the initial empty Pilot Site and create your admin user**:
   ```bash
   docker compose --profile maintenance run --rm maintenance python manage.py bootstrap_pilot
   ```
   On an empty database, this creates the `ComPallette Operations` organisation and `PILOT` site, then prompts you to create a superuser. Use the site's actual numeric ID in the steps below. It is typically `1` on a fresh database.
4. **Verify deployment readiness**:
   ```bash
   docker compose --profile maintenance run --rm maintenance python manage.py check_deployment_readiness
   ```
   Confirm the JSON report contains `"ready": true`.

### 2.5 Create Zones in the Cockpit (Before Adding Anchors)

1. Open the React Cockpit in your browser at `https://<YOUR_SERVER_HOST>` and log in with your superuser account.
2. Create any physical **Zones** for your site (such as `SURFACE-PORTAL` or `LEVEL-1-STATION`). Zone codes must be **23 characters or fewer**.

---

## Part 3: Install Firmware Tools & Flash the ESP32s

### 3.1 Install Arduino Toolchain & Libraries

1. Install **Arduino IDE 2.x** or **Arduino CLI (`1.1.1+`)**.
2. Install the Espressif **ESP32 board package version `3.3.12`**.
3. Install the required libraries (via Library Manager or `arduino-cli lib install`):
   - `painlessMesh` (`1.5.7`)
   - `ArduinoJson` (`7.4.3`)
   - `Async TCP` (`3.6.1`)
   - `TaskScheduler` (`4.1.1`)
   - `Adafruit BME680 Library`
   - `Adafruit MPU6050`
   - `Adafruit BusIO`
   - `Adafruit Unified Sensor`

### 3.2 Check `ComPallete/Config.h` Before Compiling

Open `ComPallete/Config.h` and confirm:
- `MESH_PREFIX` (default `"MineMesh_Zambia"`) and `MESH_CHANNEL` (default `11` — must match your 2.4 GHz router's channel).
- `DEFAULT_INSTALLATION_ID` matches `COMPALLETTE_INSTALLATION_ID` in `.env`.
- `DEFAULT_SITE_ID` matches your site ID (`1` after `bootstrap_pilot`).
- `DEFAULT_NTP_HOST` points to your local NTP/server host (used by the Gateway to sync its clock for TLS).

### 3.3 Compile & Upload Firmware

Plug each ESP32 into your computer via a USB **data** cable, identify its serial port (e.g., `COM3` on Windows or `/dev/ttyACM0` on Linux), and run the matching commands from the repository root:

**Adafruit Feather ESP32-S3:**
```powershell
arduino-cli compile --warnings all --fqbn "esp32:esp32:adafruit_feather_esp32s3:DebugLevel=info" ComPallete
arduino-cli upload -p COM3 --fqbn "esp32:esp32:adafruit_feather_esp32s3:DebugLevel=info" ComPallete
```

**Generic ESP32-S3:**
```powershell
arduino-cli compile --warnings all --fqbn "esp32:esp32:esp32s3:PartitionScheme=huge_app,CDCOnBoot=cdc,DebugLevel=info" --build-property "compiler.cpp.extra_flags=-DACTIVE_HARDWARE_PROFILE=PROFILE_GENERIC_ESP32S3" ComPallete
arduino-cli upload -p COM3 --fqbn "esp32:esp32:esp32s3:PartitionScheme=huge_app,CDCOnBoot=cdc,DebugLevel=info" ComPallete
```

**Classic ESP32:**
```powershell
arduino-cli compile --warnings all --fqbn "esp32:esp32:esp32:PartitionScheme=huge_app,DebugLevel=info" ComPallete
arduino-cli upload -p COM3 --fqbn "esp32:esp32:esp32:PartitionScheme=huge_app,DebugLevel=info" ComPallete
```

> **Using Arduino IDE instead of CLI?** Select the same board and options as the matching CLI command. On the two generic profiles, use **Huge APP (3MB No OTA/1MB SPIFFS)** so the documented layout applies. For the generic ESP32-S3, use the CLI compile command if you have no way to pass its hardware-profile build flag in the IDE. Keep the full flash erase option disabled when preserving existing settings.

### 3.4 Check and Prepare LittleFS Over USB

For a normal code update, upload the sketch only. Keep the board profile, flash size and partition layout unchanged. Leave full flash erase disabled. Replacing LittleFS is a separate maintenance action.

Run `trust` at `115200` baud after uploading the firmware. A mounted filesystem reports total and used capacity. A fresh or unreadable partition can report `mount failed (-84)` and `LittleFS Storage : NOT MOUNTED`. The firmware leaves the partition contents intact on a mount failure, and enrollment requires a working mount.

**Mounted with both files missing** means there is no local enrollment. Used space includes filesystem overhead and may include other files. There is no reason to format a mounted partition just to enroll. Run `trust-init` alone to see the required inputs for the current role. If the chip was previously in service, first check the registered owner and [follow the maintenance procedure](docs/device-trust-maintenance.md).

The generic `huge_app` builds above use a partition labeled `spiffs`, which must contain a **LittleFS** image. The audited Feather default provides `ffat` and requires a compatible partition layout before enrollment or durable storage can work. See the [board partition audit](docs/pilot-goal-d-bench-checks.md#partition-findings-and-exact-sources).

Use these PowerShell steps for a new board, or after recovering and preserving the files needed from an existing board. A LittleFS write replaces the entire filesystem, including any existing credentials and queued events.

1. Close Serial Monitor. In this example the Arduino ESP32 package is `3.3.12` and the board is on `COM3`. Set `$port` to the actual port. Run the commands from a new private folder outside the repository.

   ```powershell
   $esp32 = "$env:LOCALAPPDATA\Arduino15\packages\esp32"
   $esptool = "$esp32\tools\esptool_py\5.3.1\esptool.exe"
   $partitionTool = "$esp32\hardware\esp32\3.3.12\tools\gen_esp32part.exe"
   $mklittlefs = "$esp32\tools\mklittlefs\4.0.2-db0513a\mklittlefs.exe"
   $port = 'COM3'

   & $esptool --port $port read-mac
   & $esptool --port $port read-flash 0x8000 0x1000 partition-table.bin
   if ($LASTEXITCODE -ne 0) { throw 'Partition table read failed.' }
   & $partitionTool partition-table.bin partition-table.csv
   if ($LASTEXITCODE -ne 0) { throw 'Partition table decode failed.' }
   Get-Content partition-table.csv
   ```

2. Match the last three MAC bytes to the device's chip ID. Find the unencrypted `spiffs` data row and use **its** offset and size below. The audited `huge_app` row has offset `0x310000` and size `896K` (917,504 bytes). Stop if the expected row is missing or encrypted. Back up the partition before considering a write.

   ```powershell
   $offset = '0x310000'   # Example. Use the value read from your device.
   $size = 917504         # Example. Use the size read from your device, in bytes.
   & $esptool --port $port read-flash $offset $size littlefs-before.bin
   if ($LASTEXITCODE -ne 0 -or (Get-Item littlefs-before.bin).Length -ne $size) {
       throw 'LittleFS backup is incomplete.'
   }
   Get-FileHash littlefs-before.bin -Algorithm SHA256
   ```

3. Keep the backup private. For an in-service device, follow the [queue and identity recovery procedure](docs/pilot-cutover-package.md#queue-export-and-identity-reconciliation) before replacing the partition. For a new device, create a private `littlefs-data` folder. Put the applicable files from Step 4.5 (gateway) or 5.2 (wearable/anchor) directly in that folder before building the image. If using `trust-init`, leave the enrollment JSON out of the image and enroll after the mount succeeds.

   ```powershell
   & $mklittlefs -c littlefs-data -b 4096 -p 256 -s $size littlefs-new.bin
   if ($LASTEXITCODE -ne 0 -or (Get-Item littlefs-new.bin).Length -ne $size) {
       throw 'LittleFS image build failed or the size is incorrect.'
   }
   & $mklittlefs -l -b 4096 -p 256 -s $size littlefs-new.bin
   ```

4. After checking the image file list and confirming the serial port, filesystem offset, and backup, write the image to that one offset. Leave `--erase-all` off to preserve the application and NVS partitions. Reopen Serial Monitor and run `trust` to confirm the mount.

   ```powershell
   & $esptool --port $port write-flash $offset littlefs-new.bin
   if ($LASTEXITCODE -ne 0) { throw 'LittleFS write or verification failed.' }
   ```

---

## Part 4: Commission Your First Device — The Gateway Bridge

### 4.1 Read the Gateway's Hardware Chip ID

1. Open a Serial Monitor at **`115200` baud** on the Gateway ESP32.
2. Press the board's Reset button (or type `trust` and press Enter).
3. Note the 6-character **Hardware Chip ID** printed in the startup banner (e.g., `A7C520`).

### 4.2 Register the Gateway in the Web Cockpit

**Windows shortcut for an ESP32 already running ComPallete.** [Prepare the credentials in the Gateway Enrollment Assistant](tools/README.md#prepare-gateway-credentials-on-windows). It can register a new gateway or resume a matching unfinished registration. After it verifies both files, skip manual registration and key generation. Follow the assistant guide for the broker, manual USB enrollment and activation steps.

These steps are for **new** hardware. If the chip already belongs to an assigned wearable, use [wearable retirement and gateway enrollment](docs/device-trust-maintenance.md#move-an-assigned-wearable-to-a-new-gateway) instead of registering the chip again.

1. Open the Web Cockpit → navigate to **Gateways** (`/gateways`).
2. Under **Register a gateway**:
   - **Gateway ID**: Enter an ID up to 23 characters using letters, digits, `_`, or `-` (e.g., `GW-SURFACE-01`).
   - **Hardware ID**: Enter the exact 6-character Chip ID from Step 4.1.
3. Click **Register**. The new gateway will show `Awaiting local credential installation`.

### 4.3 Generate Device Trust & Gateway Credentials

Run these commands on the Compose host. The `backend` service has write access to the key store. The standard `maintenance` service mounts it read-only. Replace the example site ID `1` if your site uses a different ID, and keep the host export directory outside the repository.

1. **Create the device cryptographic key (`device-trust.json`)**:
   ```bash
   docker compose exec backend mkdir -m 700 /tmp/gw-out
   docker compose exec backend python manage.py provision_device_trust \
     --hardware-id <CHIP_ID> \
     --site 1 \
     --output-directory /tmp/gw-out \
     --ntp-host <YOUR_NTP_OR_SERVER_HOST>
   ```
   This writes `<COMPALLETTE_DEVICE_KEY_DIR>/<CHIP_ID>.json` on the host and `device-trust.json` in the container's `/tmp/gw-out`. Use a reachable local NTP host for the gateway's TLS clock. The container's `/tmp` is temporary. Copy the exports to protected host storage before restarting the container.

2. **Prepare the gateway credentials and install the broker password**:
   - Use the numeric gateway registration ID from the database or the authenticated `GET /api/v1/gateways?site=1` response. Use the same site ID as above.
     ```bash
     docker compose exec backend python manage.py provision_gateway_credentials prepare \
       --gateway <GATEWAY_PK> \
       --actor <ADMIN_USERNAME> \
       --directory /tmp/gw-out
     ```
   - Export both bundles into a private directory on the host, then update the Mosquitto password file. If `MQTT_SECRETS_DIR` differs from `./mqtt-secrets`, use your configured path.
     ```bash
     install -d -m 700 "$HOME/compallette-gateway-enrollment"
     docker compose cp backend:/tmp/gw-out/device-trust.json "$HOME/compallette-gateway-enrollment/"
     docker compose cp backend:/tmp/gw-out/gateway-credentials.json "$HOME/compallette-gateway-enrollment/"
     python tools/install_gateway_broker_password.py \
       --bundle "$HOME/compallette-gateway-enrollment/gateway-credentials.json" \
       --password-file ./mqtt-secrets/passwords
     docker compose -f docker-compose.yml -f docker-compose.mqtt.yml up -d --no-deps --force-recreate mqtt
     ```
     Recreating the broker reloads the replaced password file and briefly disconnects MQTT clients. Keep the prepared container directory until gateway activation in Step 4.5.

### 4.4 Configure Network Settings on the Gateway ESP32

Enter SoftAP setup mode before changing the local role or ID. On a running node, `setup` clears the local assignment and reboots. It does not end the assignment in the backend. Use either the **Captive Portal** or the **Serial CLI**.

- **Option A — Captive Portal (Phone or Laptop)**:
  1. When unconfigured, the ESP32 creates a Wi-Fi network named `Compallette-Setup-<CHIP_ID>`. *(If it is already in mesh mode, hold `BOOT` (`GPIO 0`) for 3 seconds or type `setup` in Serial to enter portal mode.)*
  2. Join the setup Wi-Fi using either method:
     - **Scan a QR code (Windows laptop and phone).** Connect the ESP32 to the laptop with a USB data cable and close Serial Monitor. From the repository root, install the viewer dependencies once and launch it with Python 3.9 or newer:
       ```powershell
       python -m pip install pyserial==3.5 qrcode==8.2
       python tools/softap_qr_viewer.py
       ```
       Select the ESP32's COM port. Enable **Native USB CDC** if you're using the ESP32-S3's native USB connector. Leave it unchecked for a USB-to-serial bridge. Click **Show / Refresh Wi-Fi QR**, scan it with your phone camera, and accept the Wi-Fi join prompt. The QR contains the temporary setup password. Refresh it after restarting setup mode.
     - **Join manually.** Look at Serial Monitor for the temporary 12-character setup password (or type `portal`), then select the setup Wi-Fi network and enter that password.
  3. If the captive portal doesn't open automatically after joining, browse to `http://192.168.4.1`.
  4. Fill out the form:
     - **Operational Role**: `Shaft / Surface Gateway Bridge`
     - **Assigned Badge / Node ID**: `GW-SURFACE-01` (must match Step 4.2)
     - **Subterranean Anchor Zone**: Choose the Gateway's physical zone
     - **Mesh Network SSID**: Use the same mesh name on all ComPallete nodes. **Mesh Wi-Fi Channel** must match the router's 2.4 GHz channel.
     - **Uplink Wi-Fi SSID** & **Password**: Your 2.4 GHz Wi-Fi router credentials
     - **Backend URL**: `mqtts://<BROKER_CERTIFICATE_HOSTNAME>:8883` for normal operation. An `https://` URL selects HTTP recovery.
  5. Click **Save network settings**.

- **Option B — Serial CLI (`115200` baud)**:
  ```text
  role 2
  id GW-SURFACE-01
  zone SURFACE-PORTAL
  uplink <ROUTER_SSID> <ROUTER_PASSWORD>
  api mqtts://<HOST>:8883
  ```
  Run these commands after the setup portal starts. Verify `trust` shows the intended ID and gateway role before enrollment. The `id` and `role` commands leave enrollment files unchanged. `key` and `apikey` only report whether a credential is loaded.

  This CLI example uses the firmware's current mesh name and channel. Use the portal if you need to set them. The authenticated uplink uses the gateway credential loaded from LittleFS.

### 4.5 Enroll Local Trust & CA Certificate on LittleFS

**Already enrolled?** If `trust` shows `ENROLLED & ACTIVE`, use [USB certificate management](tools/README.md#install-or-verify-gateway-certificates-over-usb) to install or verify both CAs. This works on a commissioned gateway. Skip the filesystem image and `trust-init` steps. On older firmware, upload only the updated sketch using the same board and partition settings with full flash erase disabled. Check `trust` again. Do not use `setup`, `trust-wipe` or a filesystem upload for certificate maintenance.

For new boards with mounted LittleFS and matching serial enrollment defaults, you can also enroll with `trust-init` first, then install both CAs via USB. The following image procedure remains available for new boards and prepared file installations.

1. For a new gateway, put its exported `device-trust.json` and `gateway-credentials.json` in the root of the [LittleFS image](#34-check-and-prepare-littlefs-over-usb), along with the broker CA certificate named `mqtt-ca.pem`. Keep the registered gateway ID, hardware ID, site and installation consistent with both bundles. If preparing HTTPS recovery, also include the HTTPS CA as `http-ca.pem` (max 8 KiB).
2. Reboot and check `trust` for `ENROLLED & ACTIVE`, the correct ID and role, stored site, installation and `/mqtt-ca.pem`. On a fresh, CA-only image you can use `trust-init <64-hex-key> <gateway-credential>` after configuring role `2` and the registered ID. Use a private USB terminal with history and logging disabled. The serial command uses the `Config.h` installation, site and NTP defaults and writes credential version 1. Use the prepared files for other versions or different defaults. Successful serial enrollment restarts the board. This check confirms local files only.
3. Activate the gateway after installing its local files. Use the broker certificate hostname, which the `backend` container must be able to resolve and reach on port `8883`. The broker CA must also be readable inside that container. For the example secret directory:

   ```bash
   docker compose cp ./mqtt-secrets/certs/ca.crt backend:/tmp/gw-out/mqtt-ca.crt
   docker compose exec backend python manage.py provision_gateway_credentials activate \
     --gateway <GATEWAY_PK> \
     --actor <ADMIN_USERNAME> \
     --directory /tmp/gw-out \
     --broker-host <BROKER_CERTIFICATE_HOSTNAME> \
     --ca-file /tmp/gw-out/mqtt-ca.crt
   ```

4. If configured through the serial CLI, run `mesh` to reboot into **Production Mesh Mode**. The captive portal already reboots after saving. Run `wifi` to confirm `CONNECTED`. In the Cockpit, verify `Credentials installed` and fresh gateway communication after normal MQTT traffic arrives. `testpost` is for an explicitly configured HTTP recovery uplink.

---

## Part 5: Onboard Wearables & Stationary Anchors

Once your Gateway is active and connected, set up each Wearable or Anchor node as follows:

### 5.1 Flash Firmware & Get the Chip ID
1. Flash the ESP32 using the matching command from **Part 3**.
2. Open the Serial Monitor at **`115200` baud** and record the 6-character **Hardware Chip ID** (e.g., `B912E4`).

### 5.2 Install Device Trust (`device-trust.json`)
The server and the device must hold the exact same 256-bit (64-hex-character) key:

1. On the Compose host, generate the device's shared key. Replace the example site ID if needed. Use a separate protected output directory for each device.
   ```bash
   docker compose exec backend mkdir -m 700 /tmp/node-out-CHIP_ID
   docker compose exec backend python manage.py provision_device_trust \
     --hardware-id <CHIP_ID> \
     --site 1 \
     --output-directory /tmp/node-out-CHIP_ID
   install -d -m 700 "$HOME/compallette-node-enrollment/CHIP_ID"
   docker compose cp backend:/tmp/node-out-CHIP_ID/device-trust.json "$HOME/compallette-node-enrollment/CHIP_ID/"
   ```
   Replace `CHIP_ID` in the directory names with the actual chip ID as well.
2. On a fresh device, install its `device-trust.json` in the root of the [LittleFS image](#34-check-and-prepare-littlefs-over-usb) and reboot. For a fresh, mounted device with no enrollment files, check the role and firmware defaults first. In a private USB terminal with logging and history disabled, supply the 64-hex `key` from the exported file. Successful enrollment restarts the board.
   ```text
   trust-init <64-hex-key>
   ```
3. Type `trust` to verify it says `ENROLLED & ACTIVE`.

### 5.3 Join the Mesh for Automatic Discovery
1. On first boot, the device starts its SoftAP portal (`Compallette-Setup-<CHIP_ID>`).
2. Either:
   - Join the SoftAP with the [USB QR viewer or the serial password](#44-configure-network-settings-on-the-gateway-esp32). Open `http://192.168.4.1`, choose the intended **Operational Role**, and set the **Mesh Network SSID** and **Mesh Wi-Fi Channel** to match the gateway. Save the network settings.
   - Type `mesh` in the Serial CLI if the default mesh SSID and channel in `Config.h` already match your Gateway.
3. The node reboots in uncommissioned discovery mode and automatically sends signed `PROV_REQ` and `TIME_REQUEST` packets over the mesh to the Gateway.

### 5.4 Commission the Device in the Web Cockpit
1. In the Web Cockpit, go to **Gateways → Commission discovered hardware** and click **Commission Device**.
2. **Discovered Hardware**: Select `Chip #<CHIP_ID>` under your active Gateway.
3. **Device / Badge ID**: Enter a unique name (up to 23 chars `[A-Za-z0-9_-]`), e.g., `MINER-106` or `ANCHOR-LVL2`.
4. **Role**:
   - Choose **Wearable Miner Tag (`WEARABLE`)** for mobile tags.
   - Choose **Stationary Zone Anchor (`ANCHOR`)** for fixed infrastructure, and select its **Installation Zone**.
5. Leave **Device Secret Key (Optional)** blank to use the existing server key provisioned in Step 5.2.
6. Click **Commission Device**.
7. Watch **Gateways → Command history** for `DEVICE_CONFIRMED`, then confirm that the device appears as commissioned. A command can remain queued while the gateway or target is offline. Check the reported expiry if confirmation does not arrive.

### 5.5 Link Wearables to Personnel or Assets (Optional)
In the Web Cockpit, open **Personnel** or **Assets**, choose a person or asset, and assign your commissioned `WEARABLE` device so their live zone and alerts appear on the **Dashboard** and **Digital Twin**.

---

## Part 6: Quick Verification Checklist

### On the ESP32 Serial Monitor (`115200` baud)
- `trust` → `ENROLLED & ACTIVE` and the correct `Installation ID`. After a wearable or anchor receives signed time, confirm `Clock Status: SYNCHRONIZED`.
- `status` → `Active Mode: PRODUCTION MESH`, `Connected Peers` >= 1, and healthy sensor readings (`CO Gas`, `Temperature`, `Humidity`, `IMU Accel`, `Battery`).
- `buffer` → `Flash Storage: AVAILABLE (LittleFS Mounted)`, queued packets draining to `0`.

### In the Web Cockpit
- **Gateways**: Gateway shows `Credentials installed`; Command History shows `DEVICE_CONFIRMED`.
- **Devices**: Device shows `Commissioned` and current online/telemetry timestamps.

### Bench Safety Button Test
1. Press the **SOS** button (`GPIO 14` on S3, `GPIO 19` on Classic ESP32) → buzzer/LED activate and a `PANIC_SOS` incident appears in **Alerts**.
2. Hold the **ACK** button (`GPIO 15` on Feather S3, `GPIO 12` on Generic S3, `GPIO 23` on Classic ESP32) for **2 seconds** → the local buzzer/latch clears while the cockpit alert remains open until an operator resolves it with notes.

---

## Troubleshooting Quick Reference

| Symptom | Where to Check | Fix |
|---|---|---|
| **Device doesn't appear in Discovered Hardware** | Serial CLI: `status`, `trust` | Confirm `trust` says `ENROLLED & ACTIVE`, the device ran `mesh` (or saved portal settings), `MESH_CHANNEL` matches the router's 2.4 GHz channel, and the Gateway is `Credentials installed`. |
| **LittleFS reports `mount failed (-84)` or `NOT MOUNTED`** | Serial CLI: `trust` | Check the on-device partition table and back up the filesystem before any write. See [Step 3.4](#34-check-and-prepare-littlefs-over-usb). The portal and QR viewer can still work when LittleFS is unavailable. |
| **`trust-init` prints usage** | `trust`, `status` | With no arguments this only explains what to supply. Wearables and anchors require the device key. Gateways also require their own 32–63 character credential. |
| **Enrollment already present, partial or mismatched** | `trust`, `buffer` | Preserve the existing files and events. Check the chip, role, ID and protected bundles. Follow [device trust maintenance](docs/device-trust-maintenance.md) before attempting removal. |
| **Gateway Wi-Fi connects, but MQTT traffic never arrives** | Serial CLI: `wifi`, `api`; Cockpit: **Gateways** | Verify the `mqtts://` hostname, port, `/mqtt-ca.pem`, the gateway bundle's `ntp_host`, and broker activation. Use `testpost` only for an explicitly configured HTTP recovery uplink. |
| **QR viewer cannot read setup details** | USB viewer | Close Serial Monitor, pick the ESP32's COM port and correct USB mode, and confirm the board is in setup mode. Refresh after any restart. |
| **Can't see Serial output on ESP32-S3** | Arduino IDE / CLI options | Ensure `CDCOnBoot=cdc` (Generic S3) or Feather board profile is selected, use a data-capable USB cable, and connect at `115200` baud. |
| **Need to re-open the Wi-Fi setup portal** | Hardware / Serial CLI | Hold the onboard **`BOOT` (`GPIO 0`)** button for **3 seconds** and release, or type `setup` in the Serial CLI. |
