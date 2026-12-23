@echo off
cd /d "%~dp0"
title FinMetrics - DeepSeek Pilot A
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" pilot_a.py --live
) else if exist "D:\Python312\python.exe" (
 "D:\Python312\python.exe" pilot_a.py --live
) else (
 py -3.12 pilot_a.py --live
)
pause
