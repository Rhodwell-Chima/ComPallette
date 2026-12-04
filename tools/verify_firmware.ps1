param(
    [ValidateSet('esp32', 's3', 'feather')][string]$Profile = 'esp32',
    [ValidatePattern('^[a-zA-Z0-9-]+$')][string]$Task = 'pilot',
    [string]$ArduinoCli = ''
)

# Compile only: this script never enumerates ports, uploads, erases or flashes.
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $ArduinoCli) {
    $cliCommand = Get-Command arduino-cli -ErrorAction SilentlyContinue
    if ($cliCommand) { $ArduinoCli = $cliCommand.Source }
    elseif ($env:LOCALAPPDATA) {
        $ArduinoCli = Join-Path $env:LOCALAPPDATA 'Programs/arduino-ide/resources/app/lib/backend/resources/arduino-cli.exe'
    }
}
if (-not (Test-Path -LiteralPath $ArduinoCli)) { throw 'Supply -ArduinoCli with the installed CLI path.' }
$target = switch ($Profile) {
    'esp32' { 'esp32:esp32:esp32:PartitionScheme=huge_app,DebugLevel=info' }
    's3' { 'esp32:esp32:esp32s3:PartitionScheme=huge_app,CDCOnBoot=cdc,DebugLevel=info' }
    'feather' { 'esp32:esp32:adafruit_feather_esp32s3:DebugLevel=info' }
}
$buildRoot = Join-Path $workspace 'build'
New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
$log = Join-Path $buildRoot "pilot-$Task-$Profile.log"
$manifest = Join-Path $buildRoot "pilot-$Task-$Profile.json"
$source = Get-ChildItem (Join-Path $workspace 'ComPallete') -Recurse -File |
    Where-Object { $_.Extension -in '.ino', '.cpp', '.h', '.c' } |
    Sort-Object FullName | ForEach-Object {
        @{ path = $_.FullName.Substring($workspace.Length + 1); sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    }
$arguments = @('compile', '--jobs', '4', '--warnings', 'all', '--fqbn', $target,
    '--build-path', (Join-Path $buildRoot "pilot-baseline-$Profile"))
if ($Profile -eq 's3') {
    $arguments += @('--build-property', 'compiler.cpp.extra_flags=-DACTIVE_HARDWARE_PROFILE=PROFILE_GENERIC_ESP32S3')
}
$arguments += (Join-Path $workspace 'ComPallete')
$started = [DateTimeOffset]::UtcNow.ToString('o')
& $ArduinoCli @arguments 2>&1 | Tee-Object -FilePath $log | Out-Null
$result = $LASTEXITCODE
$endSource = Get-ChildItem (Join-Path $workspace 'ComPallete') -Recurse -File |
    Where-Object { $_.Extension -in '.ino', '.cpp', '.h', '.c' } |
    Sort-Object FullName | ForEach-Object {
        @{ path = $_.FullName.Substring($workspace.Length + 1); sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    }
$sourceStable = ($source | ConvertTo-Json -Depth 3 -Compress) -eq ($endSource | ConvertTo-Json -Depth 3 -Compress)
if (-not $sourceStable) {
    Write-Warning 'Firmware changed during compilation; rerun before using this build as evidence.'
    if ($result -eq 0) { $result = 2 }
}
@{
    task = $Task; profile = $Profile; fqbn = $target; started_utc = $started
    completed_utc = [DateTimeOffset]::UtcNow.ToString('o'); exit_code = $result
    status = $(if ($result -eq 0) { 'PASS' } else { 'FAIL' })
    type = 'compile'; command = $ArduinoCli; arguments = $arguments; sources = @($source)
    source_stable = $sourceStable; completed_sources = @($endSource)
    physical_hardware_verified = $false
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $manifest -Encoding utf8
Write-Output "$Task $Profile exit=$result; log=$log; manifest=$manifest"
if ($result -ne 0) {
    Select-String -LiteralPath $log -Pattern 'error:|fatal error|undefined reference' | Select-Object -First 10
}
exit $result
