@echo off
cd /d "%~dp0"
rem Opens the button box with no black console window.
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw rw_buttonbox.py
  exit /b
)
py rw_buttonbox.py
if errorlevel 1 pause
