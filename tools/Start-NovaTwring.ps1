param(
    [string]$ProfileDirectory,
    [string]$Name = 'Nova PC'
)
$ErrorActionPreference = 'Stop'
$novaRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if ($ProfileDirectory) {
    if (-not [IO.Path]::IsPathRooted($ProfileDirectory)) {
        $ProfileDirectory = Join-Path $novaRoot $ProfileDirectory
    }
    $env:CORD_CONNECT_CONFIG_DIR = [IO.Path]::GetFullPath($ProfileDirectory)
}
$node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source
$nodeVersion = & $node --version
if ($nodeVersion -notmatch '^v(\d+)\.' -or [int]$Matches[1] -lt 20) { throw 'Twring requires Node.js 20 or newer.' }

$downloadDirectory = Join-Path $novaRoot 'logs\twring'
$connector = Join-Path $downloadDirectory 'twring-connect.mjs'
if (-not (Test-Path -LiteralPath $connector -PathType Leaf)) {
    New-Item -ItemType Directory -Path $downloadDirectory -Force | Out-Null
    $download = $connector + '.download'
    try {
        Invoke-WebRequest -Uri 'https://twring.com/downloads/twring-connect.mjs' -OutFile $download
        Move-Item -LiteralPath $download -Destination $connector
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download }
    }
}

$pairingDirectory = if ($env:CORD_CONNECT_CONFIG_DIR) { $env:CORD_CONNECT_CONFIG_DIR } else {
    Join-Path $env:APPDATA 'cord-connect'
}
$pairing = Join-Path $pairingDirectory 'config.json'
if (Test-Path -LiteralPath $pairing -PathType Leaf) {
    Write-Host 'Twring already has a pairing on this PC. Start Nova normally to bring it online.'
    return
}

Write-Host 'Scan the code in Twring. Once linked, press Ctrl+C and start Nova normally.'
$label = if ($Name -eq 'Nova PC') { 'Nova' } else { $Name }
& $node $connector --cwd $novaRoot --agents custom --command 'node tools/nova-twring-command.mjs' --command-label $label --name $Name
exit $LASTEXITCODE
