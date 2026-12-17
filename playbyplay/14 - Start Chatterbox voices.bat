@echo off
cd /d "%~dp0"
title Chatterbox voices for Merlin and Arthur
set PYTHONIOENCODING=utf-8
rem Voice models are already on this PC: don't check Hugging Face for updates
set HF_HUB_OFFLINE=1
echo Starting the Chatterbox voices (Merlin = Derek, Arthur = Ryan). The first start takes about 30 seconds.
"%LOCALAPPDATA%\RaceWerksVoiceLab\venv\Scripts\python.exe" rw_voice_server.py
pause
