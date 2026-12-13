@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Records a practice race's commentary to "Practice race commentary.wav" in this folder.
py rw_caster.py --save-audio
pause
