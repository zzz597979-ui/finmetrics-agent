@echo off
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" run_c.py
) else if exist "D:\Python312\python.exe" (
 "D:\Python312\python.exe" run_c.py
) else (
 py -3.12 run_c.py
)
pause
