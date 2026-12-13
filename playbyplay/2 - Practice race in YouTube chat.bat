@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Start a test live stream on YouTube first (it can be Unlisted).
set /p LINK=Paste the stream link here and press Enter: 
py -3 rw_caster.py --sim --sim-speed 5 --voice --youtube "%LINK%"
pause
