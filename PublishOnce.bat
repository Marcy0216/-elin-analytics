@echo off
cd /d "%~dp0"
echo This updates and publishes the aggregate data to the configured Git remote ONCE.
echo Raw logs and the local database are not uploaded.
pause
py -3 analytics.py --publish
if errorlevel 1 goto :error
echo Git publish completed. Check the Pages deployment on GitHub.
pause
exit /b 0
:error
echo Publish failed. Check the error above and the Git status.
pause
exit /b 1
