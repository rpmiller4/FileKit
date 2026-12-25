@echo off
cd /d "%~dp0"
.tools\session\Scripts\python.exe -I Messages\report.py
pause
