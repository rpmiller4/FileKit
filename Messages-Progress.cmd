@echo off
cd /d "%~dp0"
.tools\session\Scripts\python.exe -I -u Messages\status.py
if errorlevel 1 pause
