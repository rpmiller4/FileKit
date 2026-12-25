@echo off
cd /d "%~dp0"
.tools\session\Scripts\python.exe -I -u Messages\audit.py --history --dates --report
pause
