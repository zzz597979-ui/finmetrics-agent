@echo off
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" app.py --review --open
) else if exist "D:\Python312\python.exe" (
 "D:\Python312\python.exe" app.py --review --open
) else (
 py -3.12 app.py --review --open
)
pause
