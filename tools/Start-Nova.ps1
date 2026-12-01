param(
    [string]$BuildDirectory = 'build-release',
    [switch]$Text,
    [switch]$Voice,
    [switch]$Overlay
)
$ErrorActionPreference = 'Stop'
if (@($Text, $Voice, $Overlay).Where({ $_ }).Count -gt 1) { throw 'Choose one Nova mode.' }
$novaRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$novaExecutable = Join-Path $novaRoot (Join-Path $BuildDirectory 'Nova.exe')
if (-not (Test-Path -LiteralPath $novaExecutable -PathType Leaf)) { throw "Build not found: $novaExecutable" }
$novaProcesses = @(Get-CimInstance Win32_Process -Filter "Name='Nova.exe'")
if ($novaProcesses | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($novaRoot + '\', [StringComparison]::OrdinalIgnoreCase) }) {
    throw 'Close the running Nova window or press Q in its terminal before opening another instance.'
}
# The detached helper survives Nova. Restart only this checkout's Python helper,
# after confirming its parent application is no longer running.
$novaHelper = Join-Path $novaRoot 'python\browser_agent.py'
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($novaHelper) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction Stop }
$novaOriginalLocation = Get-Location
$novaOriginalPath = $env:PATH
try {
    Set-Location -LiteralPath $novaRoot
    $novaBin = if ($env:NOVA_MSYS2_BIN) { $env:NOVA_MSYS2_BIN } else { 'C:\msys64\ucrt64\bin' }
    $env:PATH = $novaBin + ';' + $env:PATH
    if ($Text) { & $novaExecutable --text }
    elseif ($Voice) { & $novaExecutable --voice }
    else { & $novaExecutable }
    if ($LASTEXITCODE -ne 0) { throw 'Nova exited with an error.' }
} finally {
    $env:PATH = $novaOriginalPath
    Set-Location -LiteralPath $novaOriginalLocation
}
