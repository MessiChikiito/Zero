<#
.SYNOPSIS
    Instala o repara Zero en este equipo.

.DESCRIPTION
    Crea el entorno venv313 con el Python de python.org, instala las dependencias,
    registra la tarea de inicio con Windows y crea los accesos directos.
    Es idempotente: se puede ejecutar varias veces.

.EXAMPLE
    .\install.ps1
    .\install.ps1 -Repair
    .\install.ps1 -NoShortcuts -Quiet
#>
param(
    [switch]$Repair,
    [switch]$NoShortcuts,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$venv = Join-Path $root "venv313"
$venvPython = Join-Path $venv "Scripts\python.exe"
$statePath = Join-Path $root "install-state.json"

function Write-Step([string]$text) {
    if (-not $Quiet) { Write-Host "[ZERO] $text" }
}

function Fail([string]$text) {
    Write-Host "[ZERO] ERROR: $text" -ForegroundColor Red
    exit 1
}

function Find-PythonOrg {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($version in @("3.13", "3.12", "3.11")) {
            $path = & py "-$version" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $path) { $candidates += $path.Trim() }
        }
    }
    foreach ($name in @("python", "python3")) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($command -and $command.Source) { $candidates += $command.Source }
    }
    foreach ($candidate in $candidates) {
        if ($candidate -and $candidate -notmatch "WindowsApps") { return $candidate }
    }
    return $null
}

Write-Step "Zero en $root"

if (-not (Test-Path $venvPython)) {
    $python = Find-PythonOrg
    if (-not $python) {
        Fail "No encontre un Python de python.org. Instalalo desde https://www.python.org/downloads/ y vuelve a ejecutar este script."
    }
    Write-Step "Creando venv313 con $python"
    if (-not $Quiet) { & $python -m venv $venv } else { & $python -m venv $venv | Out-Null }
    if (-not (Test-Path $venvPython)) { Fail "No se pudo crear venv313." }
} else {
    Write-Step "venv313 ya existe"
}

$requirements = Join-Path $root "requirements.txt"
$hash = (Get-FileHash $requirements -Algorithm SHA256).Hash
$installed = $null
if ((Test-Path $statePath) -and -not $Repair) {
    try { $installed = (Get-Content $statePath -Raw | ConvertFrom-Json).requirements } catch { $installed = $null }
}

if ($installed -ne $hash -or $Repair) {
    Write-Step "Instalando dependencias (puede tardar unos minutos)"
    if (-not $Quiet) {
        & $venvPython -m pip install --upgrade pip
        & $venvPython -m pip install -r $requirements
    } else {
        & $venvPython -m pip install --quiet --upgrade pip | Out-Null
        & $venvPython -m pip install --quiet -r $requirements | Out-Null
    }
    if ($LASTEXITCODE -ne 0) { Fail "pip no pudo instalar las dependencias. Revisa tu conexion o ejecuta con -Repair." }
} else {
    Write-Step "Dependencias al dia (usa -Repair para reinstalarlas)"
}

$arguments = @("tools\autostart.py", "install")
if ($NoShortcuts) { $arguments += "--no-shortcuts" }
Write-Step "Registrando el inicio con Windows"
& $venvPython @arguments
if ($LASTEXITCODE -ne 0) { Fail "No se pudo registrar el inicio con Windows." }

@{
    requirements = $hash
    python = $venvPython
    installed = (Get-Date).ToString("s")
} | ConvertTo-Json | Set-Content -Path $statePath -Encoding UTF8

Write-Step "Listo."
if (-not $Quiet) {
    Write-Host ""
    Write-Host "  Abrir Zero:      .\zero.bat"
    Write-Host "  Comprobar:       .\install.ps1 -Quiet   (o tools\autostart.py status)"
    Write-Host "  Desinstalar:     .\uninstall.ps1"
    Write-Host ""
}
exit 0
