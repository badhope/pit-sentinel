@echo off
cd /d "%~dp0"
if "%PORT%"=="" set PORT=8000
if "%HOST%"=="" set HOST=127.0.0.1
echo 基坑哨兵完整程序启动中：http://%HOST%:%PORT%
python -m uvicorn app:app --host %HOST% --port %PORT%
pause