@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist "runs_v4\version.json" goto missing
if not exist "runs_v4\1\A_SELF.csv" goto missing
if not exist "runs_v4\1\SELF\" goto missing
if not exist "run_v4.py" goto missing
if exist "runs_v4\2\SELF\*.pending" (
  echo 发现待核对的调用记录，请核对后再继续。
  goto failed
)
set "runner=py -3.12"
if exist "D:\Python312\python.exe" set "runner=D:\Python312\python.exe"
if exist ".venv\Scripts\python.exe" set "runner=.venv\Scripts\python.exe"
%runner% -B -c "from pathlib import Path; from course_v4 import BANK,digest,read_json; lock=read_json('runs_v4/version.json'); files={p.name:digest(p) for p in [*Path('.').glob('*.py'),Path('bank_v4.json'),Path('dictionary.json'),Path('requirements.txt')]}; first=Path('runs_v4/1/SELF'); ok=files==lock['files'] and all((first/(q+'.json')).is_file() for q,t in BANK.items() if t['phase']==1); raise SystemExit(0 if ok else 1)"
if errorlevel 1 goto missing
%runner% -B run_v4.py --phase 2 --owner A
if errorlevel 1 goto failed
%runner% -B run_v4.py --phase 2 --owner A --live
if errorlevel 1 goto failed
echo 请核对本批结果，完成后交回 runs_v4\2\A_SELF.csv、runs_v4\2\SELF\ 和 runs_v4\version.json。
pause
exit /b 0
:missing
echo 请在首批正式运行目录启动，并核对冻结版本与首批记录。
:failed
pause
exit /b 1
