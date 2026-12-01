$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv-ocr'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    py -3.13 -m venv $venv
    if ($LASTEXITCODE) { throw 'Could not create the OCR Python environment.' }
}
& $python -m pip install paddleocr==3.7.0 paddlepaddle==3.3.1
if ($LASTEXITCODE) { throw 'Could not install OCR dependencies.' }
& $python -I (Join-Path $root 'python\nova_ocr.py') --warmup
if ($LASTEXITCODE) { throw 'OCR setup check failed.' }
