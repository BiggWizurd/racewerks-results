@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
py -m pip install --quiet --upgrade obsws-python
py rw_caster.py --setup-obs
pause
