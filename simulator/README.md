# ComPallette ESP32 Hardware & Mesh Simulator

Standalone, cross-platform (**Windows** & **Linux / NixOS**) ESP32 mesh simulator and browser Control UI targeting the **production Docker Compose stack** (`docker-compose.yml`).

- Speaks authentic **Protocol v3** (`ver: 3`, HMAC-SHA256 `signed_body`, `boot_nonce`, `SIGNED_SYNC` capture timestamps, BME688 & legacy MQ-7 telemetry, direct-anchor `hop=1` location context, 18-field `queue` diagnostics, `LOCAL_ACK` 2-second hold events, and `PROV_REQ` + `PROVISION` / `DIAGNOSTIC` control handshakes).
- Operates safely **alongside physical ESP32 hardware**: simulated devices always use `GW-SIM-*` / `SIM-*` / `SIM*` identifiers and their own isolated virtual gateway (`GW-SIM-01`). Physical gateways, physical nodes, personnel, and non-`SIM*` keys are never modified.
- **Zero mandatory third-party Python packages** for core HTTPS operation (pure Python 3.10+ stdlib). Optional `paho-mqtt` enables the TLS MQTT mode.

---

## 1. Prerequisites

1. Start the production Docker stack (`docker compose up -d`) and verify `backend`, `db`, and `frontend` are healthy and at least one **Site** + operator user exist in the Cockpit.
2. **Physical hardware (optional, mixed demo)**: Enroll and connect your physical ESP32 gateway/wearables normally through their physical gateway ID (e.g., `GW-SURFACE-01`).

---

## 2. Quickstart (Windows & NixOS / Linux)

### On Windows (PowerShell)
```powershell
# 1. Bootstrap virtual SIM-* nodes & keys in the running production Docker stack
python -m simulator bootstrap

# 2. Launch the Simulator Control UI (opens http://127.0.0.1:8787)
python -m simulator run --autostart --open
```

### On NixOS / Linux
You can run directly with system `python3` (HTTPS mode needs no extra packages), or enter `simulator/shell.nix` (includes `paho-mqtt` for optional MQTT TLS mode):

```sh
# Option A: Direct Python 3 (HTTPS v3)
python3 -m simulator bootstrap
python3 -m simulator run --autostart --open

# Option B: Nix shell (includes python3 + paho-mqtt)
nix-shell simulator/shell.nix --run "python3 -m simulator bootstrap"
nix-shell simulator/shell.nix --run "python3 -m simulator run --autostart --open"
```

> **Note on `.local` certificates / offline demo Wi-Fi**: `bootstrap` automatically reads `ALLOWED_HOSTS` and `HTTPS_CERT_DIR/fullchain.pem` from `.env`, then routes HTTPS connections to `127.0.0.1:443` while keeping TLS SNI/hostname verification anchored to your configured certificate hostname.

---

## 3. Recommended 5-Minute Presentation Flow

Open the **Production Cockpit** and the **Simulator Console** (`http://127.0.0.1:8787`) side by side:

1. **Test Connection & Normal Shift (`1. Normal Shift`)**
   - Point out physical hardware nodes running alongside `GW-SIM-01` and `SIM-W01..03`.
   - Show BME688 readings (`°C`, `%RH`, `Pa`, `Ω`) on `SIM-W01`/`SIM-W02` and legacy MQ-7 `CO ppm` on `SIM-W03` with `CURRENT` zone locations.
2. **Direct-Anchor Zone Tracking (`2. Zone Transition`)**
   - Demonstrate `TRANSITIONING` followed by `CURRENT` (`hop=1`), and toggle `hop=2` (Relay) to show ComPallette never assigns location from relays.
3. **Truthful Sensing (`Fault Env` toggle)**
   - Toggle `Fault Env` on a wearable to show the Cockpit explicitly flags unavailable channels instead of fabricating values.
4. **Emergency & Physical Acknowledge (`3. Underground Emergency` -> `4. Physical 2s Local Ack`)**
   - Trigger `Man Down` + gas anomaly, watch the `CRITICAL` banner appear in the Cockpit, inspect the verified `persistence_receipt` HMAC proof in the Simulator Wire Inspector, then clear it via `LOCAL_ACK`.
5. **Offline Store-and-Forward (`5. Outage + Priority Buffer`)**
   - Cut gateway uplink, buffer routine telemetry + a `CRITICAL` `PANIC_SOS` alert (`Priority Q: 1/120`), then click **Restore Gateway Uplink** and watch the priority alert preempt telemetry with its original `captured_at_ms`.
6. **Live Provisioning (`6. Spawn New Node`)** *(optional)*
   - Spawn `PROV-SIMNEW01`, click **Pre-Enroll Key in Docker** (or copy the 64-hex key into the Cockpit Commissioning modal), commission it in the Cockpit Gateways page, and watch the virtual node verify the signed `PROVISION` command and come online automatically.

---

## 4. Clean Teardown After Presentation

To archive virtual `SIM-*` devices and revoke `GW-SIM-01` + `SIM*.json` keys (preserving historical audit trails):
```sh
python -m simulator teardown
```

To permanently purge all `SIM-*` / `GW-SIM-*` data from the database while keeping physical hardware records intact:
```sh
python -m simulator teardown --purge
```

---

## 5. Optional: Using MQTT TLS Mode (`docker-compose.mqtt.yml`)

If you also run `docker-compose.mqtt.yml` and want `GW-SIM-01` to publish over `mqtts://127.0.0.1:8883`, add `GW-SIM-01` to your Mosquitto password file using the `credential` stored in `simulator/.state/profile.json` and restart `mqtt`, or use the default **HTTPS v3** transport which enters the exact same Django `ingest()` pipeline with zero broker changes.
