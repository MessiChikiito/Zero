<#
.SYNOPSIS
    Quita el inicio automático y los accesos directos de Zero.

.DESCRIPTION
    Por defecto conserva venv313 y tuyos ajustes (%LOCALAPPDATA%\Zero\).
    Usa -RemoveVenv o -RemoveSettings para borrarlos también.

.EXAMPLE
    .\uninstall.ps1
    .\uninstall.ps1 -RemoveVenv -RemoveSettings
#>
param(
    [switch]$RemoveVenv,
    [switch]$RemoveSettings,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Write-Step([string]$text) {
    if (-not $Quiet) { Write-Host "[ZERO] $text" }
}

$venvPython = Join-Path $root "venv313\Scripts\python.exe"
if (Test-Path $venvPython) {
    & $venvPython "tools\autostart.py" remove
} else {
    Write-Step "No hay venv313; se quitan solo los accesos directos"
    foreach ($path in @(
        (Join-Path $env:USERPROFILE "Desktop\Zero.lnk"),
        (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Zero.lnk")
    )) {
        if (Test-Path $path) { Remove-Item $path -Force }
    }
}

if ($RemoveVenv -and (Test-Path (Join-Path $root "venv313"))) {
    Write-Step "Borrando venv313"
    Remove-Item (Join-Path $root "venv313") -Recurse -Force
}

if ($RemoveSettings) {
    $settings = Join-Path $env:LOCALAPPDATA "Zero"
    if (Test-Path $settings) {
        Write-Step "Borrando ajustes en $settings"
        Remove-Item $settings -Recurse -Force
    }
}

Write-Step "Listo. Zero ya no se inicia con Windows."
exit 0
