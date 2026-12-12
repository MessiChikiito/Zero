@echo off
setlocal
cd /d "%~dp0"

rem El Python de Microsoft Store impone su icono en la barra de tareas. Si existe
rem un entorno creado con el Python de python.org, se prefiere para que la barra
rem de tareas muestre el logo de Zero.
set "ZERO_PY=venv\Scripts\pythonw.exe"
if exist "venv312\Scripts\pythonw.exe" set "ZERO_PY=venv312\Scripts\pythonw.exe"
if exist "venv313\Scripts\pythonw.exe" set "ZERO_PY=venv313\Scripts\pythonw.exe"

if not exist "%ZERO_PY%" (
  echo [ZERO] No se encontro el entorno virtual en venv\Scripts\pythonw.exe
  echo [ZERO] Crea uno con: python -m venv venv ^&^& venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

if /i "%~1"=="--catalog" (
  start "" /b "%ZERO_PY%" -m tools.voice_catalog_tester
  exit /b 0
)

rem Diagnóstico: comprueba entorno, dependencias, API, micrófono y tarea de inicio.
if /i "%~1"=="doctor" call :zero_doctor
if /i "%~1"=="doctor" exit /b 0

start "" /b "%ZERO_PY%" "zero_chat.py" %*
exit /b 0

:zero_doctor
rem La sustitución evita el problema de expansión dentro de bloques ( ).
set "ZERO_CONSOLE_PY=%ZERO_PY:pythonw.exe=python.exe%"
if not exist "%ZERO_CONSOLE_PY%" set "ZERO_CONSOLE_PY=%ZERO_PY%"
"%ZERO_CONSOLE_PY%" -m tools.doctor
echo.
pause
exit /b 0
