@echo off
setlocal
cd /d "%~dp0"
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8090"
python main.py serve --host 127.0.0.1 --port 8090
if errorlevel 1 pause
