@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo You'll hear British, Australian and American announcer voices read the same call.
py rw_caster.py --pick-voice
pause
