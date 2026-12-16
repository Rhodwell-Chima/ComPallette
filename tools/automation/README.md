# ComPallete Automation Scripts

PowerShell helpers that automate repetitive hardware-maintenance procedures from [SETUP.md](../../SETUP.md).

## `prepare-littlefs.ps1`

Automates **Section 3.4 — Check and Prepare LittleFS Over USB**:

1. **Tool discovery**: Locates the latest installed `esptool.exe`, `gen_esp32part.exe`, and `mklittlefs.exe` under `$env:LOCALAPPDATA\Arduino15\packages\esp32` (with optional explicit overrides).
2. **Port discovery**: Enumerates Windows serial ports (`Win32_PnPEntity` + `.NET SerialPort`), highlights likely ESP32 USB/UART adapters by VID/description, and lets you select a port (or pass `-Port COM3`).
3. **Private workspace isolation**: Stores partition dumps, backups, and generated images under `$env:LOCALAPPDATA\ComPallete\littlefs-maintenance\<timestamp>-<port>` by default, refusing to write inside the repository unless `-AllowRepoWorkDir` is passed.
4. **Device & partition inspection**: Reads the MAC address (deriving the 6-character Hardware Chip ID), dumps and decodes `partition-table.bin`, and validates that the target `spiffs` data partition exists, is unencrypted, and is properly aligned.
5. **Backup**: Reads the existing LittleFS partition to `littlefs-before.bin`, verifies exact byte length, and prints its SHA-256 hash.
6. **Build & flash**: Builds `littlefs-new.bin` from `-DataDir` (or an empty `littlefs-data` folder for `trust-init`), lists image contents with `mklittlefs -l`, and prompts for `YES` confirmation before flashing at the partition offset without `--erase-all`.

### Common Usage

Inspect MAC, partition table, and back up LittleFS without flashing:

```powershell
.\tools\automation\prepare-littlefs.ps1 -InspectOnly
```

Prepare and flash a blank LittleFS partition (for `trust-init` enrollment) on `COM3`:

```powershell
.\tools\automation\prepare-littlefs.ps1 -Port COM3
```

Pack specific provisioning files from a private directory and flash:

```powershell
.\tools\automation\prepare-littlefs.ps1 -Port COM3 -DataDir "C:\Users\you\private-littlefs-data"
```
