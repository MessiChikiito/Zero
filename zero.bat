@echo off
setlocal
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
  echo [ZERO] No se encontro el entorno virtual en venv\Scripts\python.exe
  echo [ZERO] Crea uno con: python -m venv venv ^&^& venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

if /i "%~1"=="--catalog" (
  start "" /b "venv\Scripts\pythonw.exe" -m tools.voice_catalog_tester
  exit /b 0
)

start "" /b "venv\Scripts\pythonw.exe" "zero_chat.py" %*
exit /b 0
