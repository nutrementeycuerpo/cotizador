@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Cotizador (desarrollo)
echo.
echo  Modo desarrollo: http://localhost:8000
echo  La pagina se recarga sola al guardar cambios en app\ o static\.
echo.
set COTIZADOR_DEV=1
start "" /b cmd /c "timeout /t 3 >nul & start http://localhost:8000"
.venv\Scripts\python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
pause
