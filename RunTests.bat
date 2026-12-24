@echo off
cd /d "%~dp0"
py -3 -m unittest -v
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
