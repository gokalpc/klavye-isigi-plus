@echo off
cd /d "%~dp0"
where pythonw >nul 2>&1 && (start "" pythonw klavye_isigi_plus.py) || (py -3 klavye_isigi_plus.py)
