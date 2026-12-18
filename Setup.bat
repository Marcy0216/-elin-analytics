@echo off
cd /d "%~dp0"
py -3 --version || goto :error
if not exist settings.json copy settings.example.json settings.json >nul
notepad settings.json
pause
exit /b 0
:error
echo Install Python 3 from python.org, then try again.
pause
exit /b 1
