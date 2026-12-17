@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo You'll hear every announcer voice that can sound excited read the same call.
py rw_caster.py --pick-voice
pause
