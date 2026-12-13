@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo A made-up 12 lap race, sped up 10x, called out loud. Takes about two minutes.
py rw_caster.py --sim --sim-speed 10 --voice
pause
