@echo off
cd /d "%~dp0"
py -3 analytics.py --loop
pause
