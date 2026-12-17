@echo off
cd /d "%~dp0"
rem A pretend race so you can try the buttons without iRacing.
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw rw_buttonbox.py --demo
  exit /b
)
py rw_buttonbox.py --demo
if errorlevel 1 pause
