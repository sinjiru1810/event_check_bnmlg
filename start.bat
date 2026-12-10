@echo off
chcp 65001 >nul
cd /d "%~dp0"
title BINUS Maya Room Check

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python tidak ditemukan di PATH.
  echo Install Python 3.10+ lalu jalankan ulang file ini.
  pause
  exit /b 1
)

python -c "import fastapi, playwright, requests" >nul 2>nul
if errorlevel 1 (
  echo [INFO] Install dependency pertama kali...
  python -m pip install -r requirements.txt
  if errorlevel 1 goto :fail
  python -m playwright install chromium
  if errorlevel 1 goto :fail
)

echo.
echo ============================================================
echo   BINUS Maya Room Check
echo   Buka di browser: http://127.0.0.1:8000/login
echo   Tekan CTRL+C untuk menghentikan server.
echo ============================================================
echo.
python web/app.py
goto :eof

:fail
echo [ERROR] Gagal install dependency.
pause
