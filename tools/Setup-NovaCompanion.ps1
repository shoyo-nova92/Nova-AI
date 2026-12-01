param([switch]$Rotate)
$ErrorActionPreference = 'Stop'
$novaRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$novaPython = Join-Path $novaRoot '.venv-win\Scripts\python.exe'
$novaPairing = Join-Path $novaRoot 'config\companion.local.json'
if (-not (Test-Path -LiteralPath $novaPython -PathType Leaf)) { throw 'Create Nova’s Windows Python environment first (see README.md).' }
& $novaPython -m pip install 'websockets==15.0.1'
if ($LASTEXITCODE -ne 0) { throw 'Could not install the companion dependency.' }
if ($Rotate -or -not (Test-Path -LiteralPath $novaPairing -PathType Leaf)) {
    $novaSecret = & $novaPython -I -c 'import secrets; print(secrets.token_hex(32))'
    if ($LASTEXITCODE -ne 0 -or $novaSecret -cnotmatch '^[a-f0-9]{64}$') { throw 'Could not generate a pairing code.' }
    New-Item -ItemType Directory -Force (Split-Path -Parent $novaPairing) | Out-Null
    if (-not (Test-Path -LiteralPath $novaPairing -PathType Leaf)) {
        New-Item -ItemType File -Path $novaPairing | Out-Null
    }
    $novaAccount = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    & icacls.exe $novaPairing /inheritance:r /grant:r "*${novaAccount}:(F)" '*S-1-5-18:(F)' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not restrict the pairing file ACL. Keep this file private and fix its Windows permissions before continuing.' }
    @{secret=$novaSecret} | ConvertTo-Json -Compress | Set-Content -LiteralPath $novaPairing -Encoding ascii
}
$novaCode = (Get-Content -LiteralPath $novaPairing -Raw | ConvertFrom-Json).secret
Write-Host 'Open brave://extensions in your normal Brave profile. Enable Developer mode, click Load unpacked, and select:'
Write-Host (Join-Path $novaRoot 'companion')
Write-Host 'Paste this code in the Nova Companion popup and click Connect. Treat it as a password:'
Write-Host $novaCode
