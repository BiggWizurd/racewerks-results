@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo A made-up qualifying and 12 lap race, sped up 10x, called out loud. Takes about three minutes.
py rw_caster.py --sim --sim-quali --sim-speed 10 --voice
pause
