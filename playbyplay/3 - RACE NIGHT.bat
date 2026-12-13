@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo RaceWerks live play-by-play
echo.
echo 1. Start your YouTube stream.
echo 2. Join the race session in iRacing on this PC (spectating is fine).
echo.
set /p LINK=Paste the stream link here and press Enter (or just press Enter for voice only): 
if "%LINK%"=="" (
  py -3 rw_caster.py --voice
) else (
  py -3 rw_caster.py --voice --youtube "%LINK%"
)
pause
