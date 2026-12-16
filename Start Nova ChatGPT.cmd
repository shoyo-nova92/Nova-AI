@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\Start-Nova.ps1" -Text
if errorlevel 1 pause
