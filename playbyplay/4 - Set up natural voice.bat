@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
py rw_caster.py --setup-azure
pause
