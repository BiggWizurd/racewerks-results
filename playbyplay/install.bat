@echo off
cd /d "%~dp0"
echo Installing what the RaceWerks caster needs...
py -3 -m pip install --upgrade -r requirements.txt
if errorlevel 1 (
  echo.
  echo Something went wrong. Is Python installed? See SETUP.md, part 1.
) else (
  echo.
  echo All set. Next, double-click "1 - Practice race.bat".
)
pause
