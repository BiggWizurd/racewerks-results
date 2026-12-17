@echo off
cd /d "%~dp0"
py rw_highlights.py --back
timeout /t 4 >nul
