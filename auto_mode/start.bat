@echo off
cd /d "%~dp0.."
.venv\Scripts\python.exe -m auto_mode.watch
pause
