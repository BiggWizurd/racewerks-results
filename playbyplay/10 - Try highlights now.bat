@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Merlin introduces the last race and plays its clips in OBS right now.
py rw_caster.py --voice --try-highlights
pause
