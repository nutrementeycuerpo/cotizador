@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Cotizador
if not exist .venv (
  echo Preparando el programa por primera vez...
  python -m venv .venv || (echo No se encontro Python. Instala Python 3.11+ desde python.org & pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\python -m pip install -r requirements.txt || (pause & exit /b 1)
)
echo.
echo  Cotizador listo en http://localhost:8000
echo  No cierres esta ventana mientras lo uses.
echo.
start "" /b cmd /c "timeout /t 3 >nul & start http://localhost:8000"
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
