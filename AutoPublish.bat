@echo off
cd /d "%~dp0"
echo Public aggregate data will be committed and pushed to the configured Git remote.
echo Raw logs and the local database are not uploaded.
pause
py -3 analytics.py --loop --publish
pause
