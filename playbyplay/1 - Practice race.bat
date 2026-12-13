@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo A made-up 12 lap race, sped up 20x, called out loud. Takes about a minute.
py -3 rw_caster.py --sim --voice
pause
