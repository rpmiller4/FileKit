@echo off
cd /d "%~dp0"
.tools\session\Scripts\python.exe -I Photos\progress.py
if errorlevel 1 pause
