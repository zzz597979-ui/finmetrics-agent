@echo off
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" deepseek_start.py --formal
) else if exist "D:\Python312\python.exe" (
 "D:\Python312\python.exe" deepseek_start.py --formal
) else (
 py -3.12 deepseek_start.py --formal
)
pause
