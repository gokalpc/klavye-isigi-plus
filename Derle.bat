@echo off
cd /d "%~dp0"
echo PyInstaller kuruluyor ve .exe uretiliyor...
py -3 -m pip install pyinstaller
py -3 -m PyInstaller --onefile --noconsole --name KlavyeIsigiPlus klavye_isigi_plus.py
echo.
echo Bitti: dist\KlavyeIsigiPlus.exe
pause
