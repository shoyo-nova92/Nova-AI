param(
    [ValidateRange(1, 64)][int]$Jobs = 4,
    [switch]$Run,
    [switch]$Text,
    [switch]$Voice
)
$ErrorActionPreference = 'Stop'
$novaRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if ($Text -and $Voice) { throw 'Choose either -Text or -Voice.' }
$novaBuildName = 'build-release'
$novaBuild = Join-Path $novaRoot $novaBuildName
$novaBin = if ($env:NOVA_MSYS2_BIN) { $env:NOVA_MSYS2_BIN } else { 'C:\msys64\ucrt64\bin' }
foreach ($tool in @('cmake.exe', 'ninja.exe', 'c++.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $novaBin $tool) -PathType Leaf)) {
        throw "Missing UCRT64 tool: $tool. Set NOVA_MSYS2_BIN to your MSYS2 UCRT64 bin directory."
    }
}
$novaActive = @(Get-CimInstance Win32_Process -Filter "Name='Nova.exe'" |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($novaBuild + '\', [StringComparison]::OrdinalIgnoreCase) })
if ($novaActive.Count) { throw 'Close the selected Nova window or press Q in its terminal before rebuilding.' }
$novaOriginalPath = $env:PATH
try {
    $env:PATH = $novaBin + ';' + $env:PATH
    & (Join-Path $novaBin 'cmake.exe') -S $novaRoot -B $novaBuild -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
    if ($LASTEXITCODE -ne 0) { throw 'NOVA configuration failed; nothing was launched.' }
    & (Join-Path $novaBin 'cmake.exe') --build $novaBuild --target Nova --parallel $Jobs
    if ($LASTEXITCODE -ne 0) { throw 'NOVA build failed; nothing was launched.' }
    Write-Host "Current source built successfully: $novaBuild\Nova.exe"
    if ($Run) {
        & (Join-Path $PSScriptRoot 'Start-Nova.ps1') -BuildDirectory $novaBuildName -Text:$Text -Voice:$Voice
    }
} finally { $env:PATH = $novaOriginalPath }
