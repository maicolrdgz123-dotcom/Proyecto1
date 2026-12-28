@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo No se encontro el entorno virtual .venv.
    exit /b 1
)

if not exist "logs" mkdir "logs"
".venv\Scripts\python.exe" archivar_ventas.py >> "logs\depuracion_ventas.log" 2>&1
exit /b %ERRORLEVEL%
