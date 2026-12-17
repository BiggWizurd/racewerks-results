@echo off
cd /d "%~dp0"
title Derek voice for Merlin
set PYTHONIOENCODING=utf-8
echo Starting Merlin's Derek voice (Chatterbox). The first start takes about 30 seconds.
"%LOCALAPPDATA%\RaceWerksVoiceLab\venv\Scripts\python.exe" rw_voice_server.py
pause
