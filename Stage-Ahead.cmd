@echo off
cd /d "%~dp0"
.tools\session\Scripts\python.exe -I -u Photos\ahead.py
if errorlevel 1 pause
