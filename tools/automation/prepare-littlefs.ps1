<#
.SYNOPSIS
    Automates ESP32 LittleFS inspection, backup, image creation, and flashing over USB (SETUP.md Section 3.4).

.DESCRIPTION
    Implements the Section 3.4 workflow from SETUP.md with automatic Arduino ESP32 tool discovery,
    ESP32 serial port detection, partition table parsing, safety checks, private working directory
    isolation, LittleFS backup with SHA-256 verification, image building via mklittlefs, and
    confirmation-gated flashing via esptool (without --erase-all).

.PARAMETER Port
    Serial port (e.g. COM3). If omitted, available serial ports are discovered and ESP32 devices are highlighted.

.PARAMETER WorkDir
    Private directory outside the repository for partition dumps, backups, and generated images.
    Defaults to "$env:LOCALAPPDATA\ComPallete\littlefs-maintenance\<timestamp>".

.PARAMETER DataDir
    Directory containing files to pack into the LittleFS image.
    Defaults to "<WorkDir>\littlefs-data" (created empty if absent, suitable for trust-init).

.PARAMETER PartitionLabel
    Partition label to target in the decoded partition table. Defaults to "spiffs".

.PARAMETER InspectOnly
    Read MAC, decode partition table, validate target partition, and back up LittleFS without building or flashing.

.PARAMETER BackupOnly
    Alias for -InspectOnly.

.PARAMETER SkipBackup
    Skip backing up the existing LittleFS partition (not recommended for in-service devices).

.PARAMETER Yes
    Skip interactive confirmation prompts (still validates all safety checks).

.PARAMETER AllowRepoWorkDir
    Allow WorkDir inside the repository (not recommended; backups may contain device secrets).

.PARAMETER Esp32PackageRoot
    Override Arduino ESP32 package root (defaults to "$env:LOCALAPPDATA\Arduino15\packages\esp32").

.PARAMETER EsptoolPath
    Override path to esptool.exe.

.PARAMETER GenEsp32PartPath
    Override path to gen_esp32part.exe.

.PARAMETER MkLittleFsPath
    Override path to mklittlefs.exe.

.EXAMPLE
    .\tools\automation\prepare-littlefs.ps1

.EXAMPLE
    .\tools\automation\prepare-littlefs.ps1 -Port COM3 -InspectOnly

.EXAMPLE
    .\tools\automation\prepare-littlefs.ps1 -Port COM3 -DataDir "C:\private\littlefs-data" -Yes
#>

[CmdletBinding()]
param(
    [string]$Port = '',
    [string]$WorkDir = '',
    [string]$DataDir = '',
    [string]$PartitionLabel = 'spiffs',
    [switch]$InspectOnly,
    [switch]$BackupOnly,
    [switch]$SkipBackup,
    [switch]$Yes,
    [switch]$AllowRepoWorkDir,
    [string]$Esp32PackageRoot = '',
    [string]$EsptoolPath = '',
    [string]$GenEsp32PartPath = '',
    [string]$MkLittleFsPath = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$PARTITION_TABLE_OFFSET = '0x8000'
$PARTITION_TABLE_SIZE = 0x1000 # 4096 bytes
$LITTLEFS_BLOCK_SIZE = 4096
$LITTLEFS_PAGE_SIZE = 256

# Known USB-to-Serial / Native ESP32 USB VIDs
$KNOWN_ESP_VIDS = @{
    '303A' = 'Espressif Native USB / JTAG'
    '10C4' = 'Silicon Labs CP210x'
    '1A86' = 'WCH CH340/CH341/CH9102'
    '0403' = 'FTDI USB-UART'
    '239A' = 'Adafruit'
}

function Write-Section {
    param([string]$Title)
    Write-Host ""
    Write-Host "=== $Title ===" -ForegroundColor Cyan
}

function Write-StepInfo {
    param([string]$Message)
    Write-Host "  [INFO] $Message" -ForegroundColor Gray
}

function Write-StepWarn {
    param([string]$Message)
    Write-Host "  [WARN] $Message" -ForegroundColor Yellow
}

function Write-StepOk {
    param([string]$Message)
    Write-Host "  [OK]   $Message" -ForegroundColor Green
}

function ConvertFrom-VersionString {
    param([string]$Name)
    if ($Name -match '(\d+)\.(\d+)\.(\d+)') {
        return [version]"$($Matches[1]).$($Matches[2]).$($Matches[3])"
    }
    if ($Name -match '(\d+)\.(\d+)') {
        return [version]"$($Matches[1]).$($Matches[2]).0"
    }
    return [version]'0.0.0'
}

function Resolve-ArduinoTool {
    param(
        [string]$ExplicitPath,
        [string]$ToolName,
        [string]$SearchRoot,
        [string]$ExeName
    )

    if ($ExplicitPath) {
        if (-not (Test-Path -LiteralPath $ExplicitPath -PathType Leaf)) {
            throw "Specified $ToolName path does not exist: $ExplicitPath"
        }
        return (Resolve-Path -LiteralPath $ExplicitPath).Path
    }

    if (Test-Path -LiteralPath $SearchRoot -PathType Container) {
        $candidates = @(
            Get-ChildItem -LiteralPath $SearchRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object { ConvertFrom-VersionString $_.Name } -Descending |
            ForEach-Object {
                $candidate = Join-Path $_.FullName $ExeName
                if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
            }
        )
        if ($candidates.Count -gt 0) {
            return $candidates[0]
        }
    }

    # Fallback: check nested tools folder under each version dir (e.g. hardware\esp32\<ver>\tools\gen_esp32part.exe)
    if (Test-Path -LiteralPath $SearchRoot -PathType Container) {
        $nested = @(
            Get-ChildItem -LiteralPath $SearchRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object { ConvertFrom-VersionString $_.Name } -Descending |
            ForEach-Object {
                $candidate = Join-Path (Join-Path $_.FullName 'tools') $ExeName
                if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
            }
        )
        if ($nested.Count -gt 0) {
            return $nested[0]
        }
    }

    # Final fallback: PATH
    $inPath = Get-Command $ExeName -ErrorAction SilentlyContinue
    if ($inPath) {
        return $inPath.Source
    }

    throw "Could not find $ToolName ($ExeName) under '$SearchRoot' or PATH. Install Arduino ESP32 board support or pass the explicit tool path."
}

function Get-AvailableSerialPorts {
    $portsByName = @{}

    # Primary: Win32_PnPEntity for rich USB VID/PID and friendly names
    try {
        $pnpPorts = Get-CimInstance -ClassName Win32_PnPEntity -Filter "PNPClass = 'Ports'" -ErrorAction SilentlyContinue
        foreach ($dev in $pnpPorts) {
            if ($dev.Name -match '\((COM\d+)\)') {
                $com = $Matches[1].ToUpperInvariant()
                $vid = ''
                $usbPid = ''
                if ($dev.DeviceID -match 'VID_([0-9A-Fa-f]{4})') { $vid = $Matches[1].ToUpperInvariant() }
                if ($dev.DeviceID -match 'PID_([0-9A-Fa-f]{4})') { $usbPid = $Matches[1].ToUpperInvariant() }

                $isEsp = $KNOWN_ESP_VIDS.ContainsKey($vid) -or ($dev.Name -match 'ESP32|CP210|CH340|CH343|CH9102|USB Serial|JTAG')
                $vendorNote = if ($vid -and $KNOWN_ESP_VIDS.ContainsKey($vid)) { $KNOWN_ESP_VIDS[$vid] } else { '' }

                $portsByName[$com] = [PSCustomObject]@{
                    Port        = $com
                    Name        = $dev.Name
                    VID         = $vid
                    PID         = $usbPid
                    VendorHint  = $vendorNote
                    IsLikelyEsp = [bool]$isEsp
                }
            }
        }
    } catch {
        # Ignore CIM failure and fall back to .NET SerialPort
    }

    # Fallback / supplement from .NET SerialPort
    foreach ($name in [System.IO.Ports.SerialPort]::GetPortNames()) {
        $com = $name.Trim().ToUpperInvariant()
        if ($com -and -not $portsByName.ContainsKey($com)) {
            $portsByName[$com] = [PSCustomObject]@{
                Port        = $com
                Name        = "$com (Serial Port)"
                VID         = ''
                PID         = ''
                VendorHint  = ''
                IsLikelyEsp = $false
            }
        }
    }

    return @(
        $portsByName.Values | Sort-Object `
            @{ Expression = { $_.IsLikelyEsp }; Descending = $true },
            @{ Expression = { if ($_.Port -match 'COM(\d+)') { [int]$Matches[1] } else { 9999 } }; Ascending = $true }
    )
}

function Select-TargetPort {
    param([string]$RequestedPort)

    $ports = @(Get-AvailableSerialPorts)
    if ($ports.Count -eq 0) {
        throw "No serial ports detected. Connect the ESP32 with a USB data cable, check Device Manager -> Ports, and close any conflicting apps."
    }

    if ($RequestedPort) {
        $normalized = $RequestedPort.Trim().ToUpperInvariant()
        if ($normalized -match '^\d+$') { $normalized = "COM$normalized" }
        $match = $ports | Where-Object { $_.Port -eq $normalized } | Select-Object -First 1
        if (-not $match) {
            $availableList = ($ports | ForEach-Object { $_.Port }) -join ', '
            throw "Requested port '$normalized' was not found. Available ports: $availableList"
        }
        return $match
    }

    Write-Host "  Detected serial ports:" -ForegroundColor White
    for ($i = 0; $i -lt $ports.Count; $i++) {
        $p = $ports[$i]
        $tag = if ($p.IsLikelyEsp) { '[ESP32/USB]' } else { '[Other]    ' }
        $vidPid = if ($p.VID) { " (VID:$($p.VID) PID:$($p.PID))" } else { '' }
        $color = if ($p.IsLikelyEsp) { 'Green' } else { 'Gray' }
        Write-Host ("    [{0}] {1} {2,-6} - {3}{4}" -f ($i + 1), $tag, $p.Port, $p.Name, $vidPid) -ForegroundColor $color
    }

    $espPorts = @($ports | Where-Object { $_.IsLikelyEsp })
    if ($ports.Count -eq 1) {
        $chosen = $ports[0]
        Write-StepInfo "Auto-selected only available port: $($chosen.Port)"
        return $chosen
    }

    if ($espPorts.Count -eq 1 -and $Yes) {
        Write-StepInfo "Auto-selected single likely ESP32 port: $($espPorts[0].Port)"
        return $espPorts[0]
    }

    if ($Yes) {
        throw "Multiple serial ports found ($(( $ports.Port ) -join ', ')). Re-run with -Port COMx when using -Yes."
    }

    $defaultIdx = if ($espPorts.Count -ge 1) {
        [array]::IndexOf($ports, $espPorts[0]) + 1
    } else {
        1
    }

    while ($true) {
        $reply = Read-Host "  Select port number [1-$($ports.Count)] (default $defaultIdx)"
        if ([string]::IsNullOrWhiteSpace($reply)) {
            return $ports[$defaultIdx - 1]
        }
        $num = 0
        if ([int]::TryParse($reply.Trim(), [ref]$num) -and $num -ge 1 -and $num -le $ports.Count) {
            return $ports[$num - 1]
        }
        Write-StepWarn "Invalid selection '$reply'. Enter a number between 1 and $($ports.Count)."
    }
}

function ConvertTo-ByteCount {
    param([string]$RawValue)

    $text = $RawValue.Trim()
    if ($text -match '^(0[xX][0-9a-fA-F]+|[0-9]+)([kKmM]?)$') {
        $digits = $Matches[1]
        $unit = $Matches[2].ToUpperInvariant()
        $baseValue = if ($digits.StartsWith('0x', [System.StringComparison]::OrdinalIgnoreCase)) {
            [Convert]::ToInt64($digits.Substring(2), 16)
        } else {
            [int64]$digits
        }
        $multiplier = switch ($unit) {
            'K' { 1024L }
            'M' { 1048576L }
            default { 1L }
        }
        return $baseValue * $multiplier
    }
    throw "Cannot parse byte size/offset value: '$RawValue'"
}

function Read-PartitionTableCsv {
    param([string]$CsvPath)

    $lines = Get-Content -LiteralPath $CsvPath -Encoding UTF8
    $rows = @()
    $lineNo = 0
    foreach ($rawLine in $lines) {
        $lineNo++
        $clean = ($rawLine -split '#', 2)[0].Trim()
        if (-not $clean) { continue }

        $parts = @($clean -split ',' | ForEach-Object { $_.Trim() })
        if ($parts.Count -lt 5 -or $parts.Count -gt 6) {
            throw "Partition CSV line $lineNo has unexpected column count ($($parts.Count)): $rawLine"
        }

        $offsetBytes = ConvertTo-ByteCount $parts[3]
        $sizeBytes = ConvertTo-ByteCount $parts[4]
        $flagsRaw = if ($parts.Count -eq 6) { $parts[5] } else { '' }
        $flags = @($flagsRaw -split ':' | Where-Object { $_ })

        $rows += [PSCustomObject]@{
            Label       = $parts[0]
            Type        = $parts[1].ToLowerInvariant()
            SubType     = $parts[2].ToLowerInvariant()
            OffsetHex   = ('0x{0:X}' -f $offsetBytes)
            OffsetBytes = $offsetBytes
            SizeBytes   = $sizeBytes
            SizeKiB     = [math]::Round($sizeBytes / 1024, 2)
            Flags       = $flags
            Encrypted   = ($flags -contains 'encrypted')
            ReadOnly    = ($flags -contains 'readonly')
        }
    }

    if ($rows.Count -eq 0) {
        throw "Decoded partition table CSV is empty: $CsvPath"
    }
    return $rows
}

function Invoke-ExternalTool {
    param(
        [string]$Executable,
        [string[]]$Arguments,
        [string]$FailureContext
    )

    # PowerShell 5.1 treats native stderr lines as terminating errors when $ErrorActionPreference = 'Stop'.
    # Temporarily switch to 'Continue' so informational stderr (e.g. gen_esp32part.exe) is captured cleanly
    # and success/failure is determined by $LASTEXITCODE.
    $prevErrorAction = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $rawOutput = & $Executable @Arguments 2>&1
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevErrorAction
    }

    $lines = @(
        $rawOutput | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) {
                $_.ToString()
            } else {
                "$_"
            }
        }
    )
    $detail = ($lines -join [Environment]::NewLine).Trim()

    if ($exitCode -ne 0) {
        if ($detail -match 'PermissionError|Access is denied|could not open port|port is busy|in use') {
            throw "$FailureContext (exit $exitCode): Serial port appears busy or inaccessible. Close Serial Monitor / other terminals and retry.`n$detail"
        }
        throw "$FailureContext (exit $exitCode):`n$detail"
    }
    return $detail
}

function Test-PathInsideRepo {
    param([string]$CandidatePath, [string]$RepoRoot)
    $resolvedCandidate = [System.IO.Path]::GetFullPath($CandidatePath).TrimEnd('\', '/')
    $resolvedRepo = [System.IO.Path]::GetFullPath($RepoRoot).TrimEnd('\', '/')
    return $resolvedCandidate.Equals($resolvedRepo, [System.StringComparison]::OrdinalIgnoreCase) -or
           $resolvedCandidate.StartsWith($resolvedRepo + '\', [System.StringComparison]::OrdinalIgnoreCase) -or
           $resolvedCandidate.StartsWith($resolvedRepo + '/', [System.StringComparison]::OrdinalIgnoreCase)
}

# --- Main Execution ---
$effectiveInspectOnly = $InspectOnly -or $BackupOnly
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

Write-Section '1. Locating ESP32 Tools'
if (-not $Esp32PackageRoot) {
    if (-not $env:LOCALAPPDATA) {
        throw 'LOCALAPPDATA is not set. Pass -Esp32PackageRoot or explicit tool paths.'
    }
    $Esp32PackageRoot = Join-Path $env:LOCALAPPDATA 'Arduino15\packages\esp32'
}

$esptool = Resolve-ArduinoTool -ExplicitPath $EsptoolPath -ToolName 'esptool' `
    -SearchRoot (Join-Path $Esp32PackageRoot 'tools\esptool_py') -ExeName 'esptool.exe'
$partitionTool = Resolve-ArduinoTool -ExplicitPath $GenEsp32PartPath -ToolName 'gen_esp32part' `
    -SearchRoot (Join-Path $Esp32PackageRoot 'hardware\esp32') -ExeName 'gen_esp32part.exe'
$mklittlefs = Resolve-ArduinoTool -ExplicitPath $MkLittleFsPath -ToolName 'mklittlefs' `
    -SearchRoot (Join-Path $Esp32PackageRoot 'tools\mklittlefs') -ExeName 'mklittlefs.exe'

Write-StepOk "esptool:       $esptool"
Write-StepOk "gen_esp32part: $partitionTool"
Write-StepOk "mklittlefs:    $mklittlefs"

Write-Section '2. Discovering Serial Port'
$selectedPortInfo = Select-TargetPort -RequestedPort $Port
$targetPort = $selectedPortInfo.Port
Write-StepOk "Using serial port: $targetPort ($($selectedPortInfo.Name))"

Write-Section '3. Preparing Private Working Directory'
if (-not $WorkDir) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $baseAppData = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $env:TEMP }
    $WorkDir = Join-Path $baseAppData "ComPallete\littlefs-maintenance\$stamp-$targetPort"
}
$resolvedWorkDir = [System.IO.Path]::GetFullPath($WorkDir)
if ((Test-PathInsideRepo -CandidatePath $resolvedWorkDir -RepoRoot $repoRoot) -and -not $AllowRepoWorkDir) {
    throw "Refusing to store backups and images inside the repository ('$resolvedWorkDir'). Use a private folder outside the repo (or pass -AllowRepoWorkDir to override)."
}
New-Item -ItemType Directory -Path $resolvedWorkDir -Force | Out-Null
Write-StepOk "Working directory: $resolvedWorkDir"

Write-Section '4. Reading Device MAC & Partition Table'
$macOutput = Invoke-ExternalTool -Executable $esptool -Arguments @('--port', $targetPort, 'read-mac') `
    -FailureContext "Failed to read MAC from $targetPort"

$chipId = ''
$macAddress = ''
if ($macOutput -match 'MAC:\s*([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})') {
    $macAddress = $Matches[1].ToUpperInvariant()
    $macBytes = $macAddress -split ':'
    $chipId = ($macBytes[3..5] -join '').ToUpperInvariant()
    Write-StepOk "Device MAC: $macAddress  |  Hardware Chip ID: $chipId"
} else {
    Write-StepWarn "Could not parse MAC address from esptool output; continuing."
    Write-Host $macOutput
}

$partBin = Join-Path $resolvedWorkDir 'partition-table.bin'
$partCsv = Join-Path $resolvedWorkDir 'partition-table.csv'

$null = Invoke-ExternalTool -Executable $esptool `
    -Arguments @('--port', $targetPort, 'read-flash', $PARTITION_TABLE_OFFSET, "$PARTITION_TABLE_SIZE", $partBin) `
    -FailureContext "Failed to read partition table from $targetPort"

if (-not (Test-Path -LiteralPath $partBin) -or (Get-Item -LiteralPath $partBin).Length -ne $PARTITION_TABLE_SIZE) {
    throw "Partition table binary is missing or not $PARTITION_TABLE_SIZE bytes: $partBin"
}

$partBytes = [System.IO.File]::ReadAllBytes($partBin)
$hasValidMagic = ($partBytes.Length -ge 2) -and ($partBytes[0] -eq 0xAA) -and ($partBytes[1] -eq 0x50)
if (-not $hasValidMagic) {
    $isAllErased = $true
    foreach ($b in $partBytes) {
        if ($b -ne 0xFF) {
            $isAllErased = $false
            break
        }
    }
    if ($isAllErased) {
        throw "Flash at $PARTITION_TABLE_OFFSET on $targetPort is blank/erased (all 0xFF) — no ESP32 partition table is present. Upload the ComPallete firmware first (SETUP.md Section 3.3), or verify that $targetPort is the right board."
    }
    $firstBytesHex = ($partBytes[0..7] | ForEach-Object { $_.ToString('X2') }) -join ' '
    throw "Data at $PARTITION_TABLE_OFFSET on $targetPort is not a valid ESP32 binary partition table (expected magic 'AA 50', got '$firstBytesHex'). Check that firmware is flashed with a standard 0x8000 partition table and flash encryption is not enabled."
}

$null = Invoke-ExternalTool -Executable $partitionTool -Arguments @($partBin, $partCsv) `
    -FailureContext 'Failed to decode partition-table.bin'

$partitions = Read-PartitionTableCsv -CsvPath $partCsv
Write-Host ""
$partitions | Format-Table Label, Type, SubType, OffsetHex, SizeBytes, SizeKiB, Encrypted, ReadOnly -AutoSize

$matchingRows = @($partitions | Where-Object { $_.Label -eq $PartitionLabel -and $_.Type -eq 'data' })
if ($matchingRows.Count -eq 0) {
    $labels = ($partitions | ForEach-Object { "$($_.Label)($($_.Type)/$($_.SubType))" }) -join ', '
    throw "No 'data' partition labeled '$PartitionLabel' found. Found: $labels. Check board partition scheme (see docs/pilot-goal-d-bench-checks.md)."
}
if ($matchingRows.Count -gt 1) {
    throw "Multiple 'data' partitions labeled '$PartitionLabel' found; cannot safely auto-select."
}

$targetPart = $matchingRows[0]
if ($targetPart.Encrypted) {
    throw "Target partition '$PartitionLabel' is marked encrypted. Stopping per SETUP.md safety rules."
}
if ($targetPart.ReadOnly) {
    throw "Target partition '$PartitionLabel' is marked readonly. Stopping."
}
if ($targetPart.OffsetBytes -lt 0x9000 -or ($targetPart.OffsetBytes % 0x1000) -ne 0) {
    throw "Target partition offset $($targetPart.OffsetHex) is reserved or not 4 KiB aligned."
}
if ($targetPart.SizeBytes -le 0 -or ($targetPart.SizeBytes % $LITTLEFS_BLOCK_SIZE) -ne 0) {
    throw "Target partition size $($targetPart.SizeBytes) is invalid or not aligned to $LITTLEFS_BLOCK_SIZE-byte blocks."
}

Write-StepOk "Target partition '$($targetPart.Label)': offset=$($targetPart.OffsetHex), size=$($targetPart.SizeBytes) bytes ($($targetPart.SizeKiB) KiB)"

$backupPath = Join-Path $resolvedWorkDir 'littlefs-before.bin'
$backupHash = ''
if (-not $SkipBackup) {
    Write-Section '5. Backing Up Existing LittleFS Partition'
    Write-StepInfo "Reading $($targetPart.SizeBytes) bytes from $($targetPart.OffsetHex)..."
    $null = Invoke-ExternalTool -Executable $esptool `
        -Arguments @('--port', $targetPort, 'read-flash', $targetPart.OffsetHex, "$($targetPart.SizeBytes)", $backupPath) `
        -FailureContext 'LittleFS backup read failed'

    if (-not (Test-Path -LiteralPath $backupPath) -or (Get-Item -LiteralPath $backupPath).Length -ne $targetPart.SizeBytes) {
        throw "LittleFS backup is incomplete (expected $($targetPart.SizeBytes) bytes)."
    }
    $backupHash = (Get-FileHash -LiteralPath $backupPath -Algorithm SHA256).Hash
    Write-StepOk "Backup saved: $backupPath"
    Write-StepOk "Backup SHA-256: $backupHash"
} else {
    Write-StepWarn 'Skipping LittleFS backup (-SkipBackup was specified).'
}

if ($effectiveInspectOnly) {
    Write-Section 'Inspection Complete'
    Write-StepOk "No flash writes were performed (-InspectOnly)."
    Write-StepInfo "Artifacts saved in: $resolvedWorkDir"
    exit 0
}

Write-Section '6. Building LittleFS Image'
if (-not $DataDir) {
    $DataDir = Join-Path $resolvedWorkDir 'littlefs-data'
}
$resolvedDataDir = [System.IO.Path]::GetFullPath($DataDir)
if (-not (Test-Path -LiteralPath $resolvedDataDir -PathType Container)) {
    New-Item -ItemType Directory -Path $resolvedDataDir -Force | Out-Null
    Write-StepInfo "Created empty data directory (clean filesystem for trust-init): $resolvedDataDir"
}

$stagedFiles = @(Get-ChildItem -LiteralPath $resolvedDataDir -Force)
if ($stagedFiles.Count -eq 0) {
    Write-StepInfo "Data directory is empty; building a blank LittleFS image (ready for trust-init enrollment)."
} else {
    Write-StepInfo "Packing $($stagedFiles.Count) item(s) from: $resolvedDataDir"
    foreach ($item in $stagedFiles) {
        Write-Host "    - $($item.Name)" -ForegroundColor Gray
    }
}

$newImagePath = Join-Path $resolvedWorkDir 'littlefs-new.bin'
$null = Invoke-ExternalTool -Executable $mklittlefs `
    -Arguments @('-c', $resolvedDataDir, '-b', "$LITTLEFS_BLOCK_SIZE", '-p', "$LITTLEFS_PAGE_SIZE", '-s', "$($targetPart.SizeBytes)", $newImagePath) `
    -FailureContext 'LittleFS image build failed'

if (-not (Test-Path -LiteralPath $newImagePath) -or (Get-Item -LiteralPath $newImagePath).Length -ne $targetPart.SizeBytes) {
    throw "LittleFS image build failed or size does not match $($targetPart.SizeBytes) bytes."
}

$listOutput = Invoke-ExternalTool -Executable $mklittlefs `
    -Arguments @('-l', '-b', "$LITTLEFS_BLOCK_SIZE", '-p', "$LITTLEFS_PAGE_SIZE", '-s', "$($targetPart.SizeBytes)", $newImagePath) `
    -FailureContext 'LittleFS image listing failed'

Write-StepOk "Built image: $newImagePath ($($targetPart.SizeBytes) bytes)"
Write-Host "  Image contents:" -ForegroundColor White
$listOutput.TrimEnd() -split "`r?`n" | ForEach-Object { Write-Host "    $_" -ForegroundColor Gray }

Write-Section '7. Confirm & Flash LittleFS'
Write-Host "  Port:           $targetPort"
if ($chipId) { Write-Host "  Chip ID / MAC:  $chipId ($macAddress)" }
Write-Host "  Partition:      $($targetPart.Label) @ $($targetPart.OffsetHex) ($($targetPart.SizeBytes) bytes)"
if ($backupHash) { Write-Host "  Backup SHA-256: $backupHash" }
Write-Host "  Image:          $newImagePath"
Write-StepWarn 'Writing LittleFS replaces the entire filesystem partition (application and NVS are preserved).'

if (-not $Yes) {
    $confirm = Read-Host "  Type YES to write LittleFS to $targetPort at $($targetPart.OffsetHex)"
    if ($confirm -cne 'YES') {
        Write-StepWarn 'Aborted by user before flashing. No changes were written to the device.'
        exit 0
    }
}

$null = Invoke-ExternalTool -Executable $esptool `
    -Arguments @('--port', $targetPort, 'write-flash', $targetPart.OffsetHex, $newImagePath) `
    -FailureContext 'LittleFS write or verification failed'

Write-StepOk "LittleFS flashed successfully to $targetPort at $($targetPart.OffsetHex)."
Write-StepInfo "Next: Reopen Serial Monitor at 115200 baud and run 'trust' to confirm LittleFS mounts."
