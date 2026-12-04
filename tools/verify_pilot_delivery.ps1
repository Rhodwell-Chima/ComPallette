param(
    [string]$BrokerName = 'compallete-d5-mqtt',
    [string]$FixtureDirectory = '',
    [string]$Output = '',
    [switch]$Run
)

# Parent invokes this launcher. It never starts/reloads brokers, migrates or resets databases.
$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $FixtureDirectory) { $FixtureDirectory = Join-Path $workspace 'build/goal-d5' }
$fixture = (Resolve-Path -LiteralPath $FixtureDirectory).Path
$config = Get-Content -LiteralPath (Join-Path $fixture 'fixture-config.json') -Raw | ConvertFrom-Json
if (-not $Output) { $Output = Join-Path $fixture ("result-" + $config.run_id + '.json') }
if (Test-Path -LiteralPath $Output) { throw 'Result exists; do not overwrite evidence or reuse run fixtures.' }
if (-not $Run) {
    Write-Output 'Prepared launcher only. Parent may pass -Run after broker, migrations and fixture review.'
    return
}

$networkText = & docker network inspect compallete-pilot-verification --format '{{json .Internal}}'
if ($LASTEXITCODE -ne 0 -or $networkText -ne 'true') { throw 'Expected isolated internal network.' }
$brokerText = & docker inspect $BrokerName --format '{{json .}}'
if ($LASTEXITCODE -ne 0) { throw 'Parent-owned isolated broker is required.' }
$broker = $brokerText | ConvertFrom-Json
if (-not $broker.State.Running -or
    @($broker.NetworkSettings.Networks.PSObject.Properties.Name).Count -ne 1 -or
    -not $broker.NetworkSettings.Networks.PSObject.Properties['compallete-pilot-verification']) {
    throw 'Broker must run exclusively on the isolated verification network.'
}
if (@($broker.NetworkSettings.Ports.PSObject.Properties | Where-Object { $null -ne $_.Value }).Count) {
    throw 'Broker has published ports.'
}
$mount = @($broker.Mounts | Where-Object { $_.Destination -eq '/verification' })
$fixturePath = $fixture.Replace('\', '/').TrimEnd('/').ToLowerInvariant()
$mountPath = if ($mount.Count -eq 1) { ([string]$mount[0].Source).Replace('\', '/').TrimEnd('/').ToLowerInvariant() } else { '' }
if ($mount.Count -ne 1 -or $mount[0].RW -or $mountPath -cne $fixturePath) {
    throw 'Broker must use the reviewed goal-d5 fixture directory read-only at /verification.'
}
$runner = 'compallete-d5-runner-' + [Guid]::NewGuid().ToString('N').Substring(0, 12)
$arguments = @('run', '--rm', '--name', $runner, '--network', "container:$BrokerName",
    '--read-only', '--tmpfs', '/tmp:rw,exec',
    '--mount', "type=bind,source=$workspace,target=/workspace,readonly",
    '--mount', "type=bind,source=$fixture,target=/verification,readonly",
    '--env-file', (Join-Path $fixture 'fixture.env'), '--env', 'PYTHONPATH=/workspace/backend/django',
    '-w', '/workspace/backend/django', 'compallete-platform-test:latest',
    'python', 'manage.py', 'verify_pilot_delivery', '--expected-installation',
    $config.guards.installation_id, '--output', '/tmp/goal-d5-result.json')
$captured = @(& docker @arguments)
$result = $LASTEXITCODE
$json = @($captured | Where-Object { $_ -match '^\{"context":' })
if ($json.Count -ne 1) { throw 'No single bounded JSON result returned; inspect the command error. No artifact overwritten.' }
$null = $json[0] | ConvertFrom-Json
[IO.File]::WriteAllText([IO.Path]::GetFullPath($Output), $json[0] + [Environment]::NewLine)
Write-Output "Isolated D5 exit=$result; result=$Output"
if ($result -ne 0) { throw 'Isolated delivery verification failed; inspect the saved JSON result.' }
