@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist "%~dp0PriceChecker.exe" (
  echo Не найден PriceChecker.exe. Распакуйте архив полностью.
  pause
  exit /b 1
)
start "" "%~dp0PriceChecker.exe"
exit /b 0
