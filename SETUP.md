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
| **Production / Full Device Stack (HTTPS + optional MQTTS)** | `docker-compose.yml` (+ `docker-compose.mqtt.yml`) | Connecting real ESP32 hardware with device keys, TLS certificates, and watchdog monitoring. |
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
   *(If using MQTT/TLS, also create `./mqtt-secrets/certs` and an empty `./mqtt-secrets/passwords` file, plus `./mqtt-secrets/acl` based on `deploy/mosquitto/acl.example` and `./mqtt-secrets/worker-password`.)*
3. Edit `.env` and fill in every required value:
   - `SECRET_KEY`: Random string of **at least 32 characters** (do not include the text `replace-with`).
   - `DEBUG=0`
   - `COMPALLETTE_BUILD_REVISION`: Any non-empty version/git SHA string (e.g., `pilot-v1`). Do not use `development`, `unknown`, or `replace-with-source-revision`.
   - `ALLOWED_HOSTS`: Comma-separated hostnames/IPs for the server (e.g., `localhost,192.168.1.50,compallette.local`).
   - `CSRF_TRUSTED_ORIGINS`: Exact `https://` origin(s) without trailing slash (e.g., `https://compallette.local,https://192.168.1.50`).
   - `POSTGRES_DB=compallette_db`
   - `POSTGRES_USER=compallette_user`
   - `POSTGRES_PASSWORD`: Strong database password.
   - `COMPALLETTE_INSTALLATION_ID`: A UUIDv4 (for example, `6cb490b5-fdeb-4372-a197-a93ca7b5e92e` to match the default in `ComPallete/Config.h`).
   - `COMPALLETTE_DEVICE_KEY_DIR=./device-keys`
   - `HTTPS_CERT_DIR=./https-certs` (must contain `fullchain.pem` and `privkey.pem` readable by Nginx UID `101`).
   - `SECURE_HSTS_SECONDS=0` (keep `0` until HTTPS certificate distribution is verified).
   - `MQTT_SECRETS_DIR=./mqtt-secrets` (only needed if using `docker-compose.mqtt.yml`).

### 2.4 Start Services, Run Migrations & Create Admin Account

Containers do not automatically migrate the database on startup. Run these commands from the repository root:

1. **Start the stack**:
   ```bash
   docker compose up -d --build
   ```
   *(Add `-f docker-compose.mqtt.yml` if running the MQTT/TLS broker.)*
2. **Apply database migrations**:
   ```bash
   docker compose --profile maintenance run --rm maintenance python manage.py migrate
   ```
3. **Bootstrap the initial empty Pilot Site and create your admin user**:
   ```bash
   docker compose --profile maintenance run --rm maintenance python manage.py bootstrap_pilot
   ```
   This creates the `ComPallette Operations` organisation and `PILOT` site (ID `1`), then walks you through creating your superuser username and password.
4. **Verify deployment readiness**:
   ```bash
   docker compose --profile maintenance run --rm maintenance python manage.py check_deployment_readiness
   ```
   Confirm the JSON output ends with `"ready": true`.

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

> **Using Arduino IDE instead of CLI?** Open `ComPallete/ComPallete.ino`, select your board under **Tools > Board**, set **USB CDC On Boot** to `Enabled` (for ESP32-S3), set **Partition Scheme** to `Huge APP (3MB No OTA/1MB SPIFFS)` (or `Minimal SPIFFS`), set **Core Debug Level** to `Info`, pick your COM port, and click **Upload**.

---

## Part 4: Commission Your First Device — The Gateway Bridge

### 4.1 Read the Gateway's Hardware Chip ID

1. Open a Serial Monitor at **`115200` baud** on the Gateway ESP32.
2. Press the board's Reset button (or type `trust` and press Enter).
3. Note the 6-character **Hardware Chip ID** printed in the startup banner (e.g., `A7C520`).

### 4.2 Register the Gateway in the Web Cockpit

1. Open the Web Cockpit → navigate to **Gateways** (`/gateways`).
2. Under **Register a gateway**:
   - **Gateway ID**: Enter an ID up to 23 characters using letters, digits, `_`, or `-` (e.g., `GW-SURFACE-01`).
   - **Hardware ID**: Enter the exact 6-character Chip ID from Step 4.1.
3. Click **Register**. The new gateway will show `Awaiting local credential installation`.

### 4.3 Generate Device Trust & Gateway Credentials

Run these commands on the server (using the `backend` container or maintenance environment):

1. **Create the device cryptographic key (`device-trust.json`)**:
   ```bash
   docker exec -it compallette-backend-1 python manage.py provision_device_trust \
     --hardware-id <CHIP_ID> \
     --site 1 \
     --output-directory /tmp/gw-out \
     --ntp-host <YOUR_NTP_OR_SERVER_HOST>
   ```
   *(Replace `compallette-backend-1` with your actual backend container name if different.)*
   This writes `<COMPALLETTE_DEVICE_KEY_DIR>/<CHIP_ID>.json` on the server and `device-trust.json` in `/tmp/gw-out`.

2. **Prepare and activate Gateway broker credentials (for MQTTS via `docker-compose.mqtt.yml`)**:
   - **Prepare** the gateway bundle (use the numeric Gateway ID from the database or `/api/v1/gateways`):
     ```bash
     docker exec -it compallette-backend-1 python manage.py provision_gateway_credentials prepare \
       --gateway <GATEWAY_PK> \
       --actor <ADMIN_USERNAME> \
       --directory /tmp/gw-out
     ```
   - **Add the gateway password to Mosquitto** and restart the broker:
     ```bash
     python tools/install_gateway_broker_password.py \
       --bundle /tmp/gw-out/gateway-credentials.json \
       --password-file ./mqtt-secrets/passwords
     docker compose -f docker-compose.yml -f docker-compose.mqtt.yml restart mqtt
     ```
   - **Verify broker TLS and activate the gateway**:
     ```bash
     docker exec -it compallette-backend-1 python manage.py provision_gateway_credentials activate \
       --gateway <GATEWAY_PK> \
       --actor <ADMIN_USERNAME> \
       --directory /tmp/gw-out \
       --broker-host <BROKER_HOSTNAME> \
       --ca-file /run/secrets/ca.crt
     ```

### 4.4 Configure Network Settings on the Gateway ESP32

Choose either the **Captive Portal** or the **Serial CLI**:

- **Option A — Captive Portal (Phone or Laptop)**:
  1. When unconfigured, the ESP32 creates a Wi-Fi network named `Compallette-Setup-<CHIP_ID>`. *(If it is already in mesh mode, hold `BOOT` (`GPIO 0`) for 3 seconds or type `setup` in Serial to enter portal mode.)*
  2. Look at the Serial Monitor for the temporary 12-character setup password (or type `portal`).
  3. Connect your phone/laptop to that Wi-Fi network and browse to `http://192.168.4.1`.
  4. Fill out the form:
     - **Operational Role**: `Shaft / Surface Gateway Bridge`
     - **Assigned Badge / Node ID**: `GW-SURFACE-01` (must match Step 4.2)
     - **Subterranean Anchor Zone**: Choose the Gateway's physical zone
     - **Mesh Network SSID** & **Mesh Wi-Fi Channel**: Must match your router's 2.4 GHz channel
     - **Uplink Wi-Fi SSID** & **Password**: Your 2.4 GHz Wi-Fi router credentials
     - **Backend URL**: `mqtts://<HOST>:8883` (or `https://<HOST>`)
  5. Click **Save network settings**.

- **Option B — Serial CLI (`115200` baud)**:
  ```text
  role 2
  id GW-SURFACE-01
  zone SURFACE-PORTAL
  uplink <ROUTER_SSID> <ROUTER_PASSWORD>
  api mqtts://<HOST>:8883
  ```
  *(If using HTTPS REST rather than MQTTS, also set the credential with `key <GATEWAY_CREDENTIAL>`.)*

### 4.5 Enroll Local Trust & CA Certificate on LittleFS

1. Copy the 64-hex `key` from `device-trust.json` and the `credential` from `gateway-credentials.json`, then run in the Gateway's Serial CLI:
   ```text
   trust-init <64-hex-key> <gateway-credential>
   ```
2. Upload your CA certificate to the ESP32's LittleFS filesystem:
   - `/mqtt-ca.pem` if using `mqtts://...`
   - `/http-ca.pem` (max 8 KiB) if using `https://...`
3. Run `mesh` in the Serial CLI to reboot into **Production Mesh Mode**.
4. Verify in the Serial CLI:
   - `trust` → `Enrollment State : ENROLLED & ACTIVE`
   - `wifi` → `Wi-Fi Status  : CONNECTED`
   - `testpost` → sends an authenticated heartbeat to confirm the server accepts it.

---

## Part 5: Onboard Wearables & Stationary Anchors

Once your Gateway is active and connected, set up each Wearable or Anchor node as follows:

### 5.1 Flash Firmware & Get the Chip ID
1. Flash the ESP32 using the matching command from **Part 3**.
2. Open the Serial Monitor at **`115200` baud** and record the 6-character **Hardware Chip ID** (e.g., `B912E4`).

### 5.2 Install Device Trust (`device-trust.json`)
The server and the device must hold the exact same 256-bit (64-hex-character) key:

1. On the server, generate the key pair:
   ```bash
   docker exec -it compallette-backend-1 python manage.py provision_device_trust \
     --hardware-id <CHIP_ID> \
     --site 1 \
     --output-directory /tmp/node-out
   ```
2. Read the 64-hex `key` from `/tmp/node-out/device-trust.json`.
3. In the new device's Serial CLI, run:
   ```text
   trust-init <64-hex-key>
   ```
4. Type `trust` to verify it says `ENROLLED & ACTIVE`.

*(Alternatively, you can generate your own 64-hex key, run `trust-init <64-hex-key>` on the device, and paste that same key into the **Device Secret Key (Optional)** box when commissioning in the cockpit in Step 5.4.)*

### 5.3 Join the Mesh for Automatic Discovery
1. On first boot, the device starts its SoftAP portal (`Compallette-Setup-<CHIP_ID>`).
2. Either:
   - Connect to the SoftAP with the password shown in Serial, open `http://192.168.4.1`, verify the **Mesh Network SSID** (`MineMesh_Zambia`) and **Mesh Wi-Fi Channel** (matching your Gateway), and click **Save network settings**; **or**
   - Type `mesh` in the Serial CLI if the default mesh SSID and channel in `Config.h` already match your Gateway.
3. The node reboots in uncommissioned discovery mode and automatically sends signed `PROV_REQ` and `TIME_REQUEST` packets over the mesh to the Gateway.

### 5.4 Commission the Device in the Web Cockpit
1. In the Web Cockpit, go to **Devices** and click **Commission Device** (or go to **Gateways → Commission discovered hardware**).
2. **Discovered Hardware**: Select `Chip #<CHIP_ID>` under your active Gateway.
3. **Device / Badge ID**: Enter a unique name (up to 23 chars `[A-Za-z0-9_-]`), e.g., `MINER-106` or `ANCHOR-LVL2`.
4. **Role**:
   - Choose **Wearable Miner Tag (`WEARABLE`)** for mobile tags.
   - Choose **Stationary Zone Anchor (`ANCHOR`)** for fixed infrastructure, and select its **Installation Zone**.
5. **Device Secret Key (Optional)**: Leave blank if you ran `provision_device_trust` in Step 5.2; otherwise paste your custom 64-hex key.
6. Click **Commission Device**.
7. Watch **Gateways → Command history**: within seconds, the Gateway forwards the signed `PROVISION` command (valid for 300 seconds), the device confirms with `DEVICE_CONFIRMED`, saves its identity to NVS flash, and reboots into full **Production Mesh Mode**.

### 5.5 Link Wearables to Personnel or Assets (Optional)
In the Web Cockpit, open **Personnel** or **Assets**, choose a person or asset, and assign your commissioned `WEARABLE` device so their live zone and alerts appear on the **Dashboard** and **Digital Twin**.

---

## Part 6: Quick Verification Checklist

### On the ESP32 Serial Monitor (`115200` baud)
- `trust` → `ENROLLED & ACTIVE`, correct `Installation ID`, `Clock Status: SYNCHRONIZED`.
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
| **`trust-init` fails** | Serial CLI: `trust` | Ensure the key is **exactly 64 hex characters**, and for a Gateway also pass the 32–63 character gateway credential. If `/device-trust.json` already exists, run `trust-wipe` first (only if decommissioning/re-enrolling). |
| **Gateway Wi-Fi connects, but uploads fail** | Serial CLI: `wifi`, `testpost` | Verify `api` URL (`mqtts://` or `https://`), verify `/mqtt-ca.pem` or `/http-ca.pem` is on LittleFS, and check `DEFAULT_NTP_HOST` so TLS clock sync succeeds. |
| **Can't see Serial output on ESP32-S3** | Arduino IDE / CLI options | Ensure `CDCOnBoot=cdc` (Generic S3) or Feather board profile is selected, use a data-capable USB cable, and connect at `115200` baud. |
| **Need to re-open the Wi-Fi setup portal** | Hardware / Serial CLI | Hold the onboard **`BOOT` (`GPIO 0`)** button for **3 seconds** and release, or type `setup` in the Serial CLI. |
