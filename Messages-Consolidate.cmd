@echo off
cd /d "%~dp0"
.tools\restore\Scripts\python.exe -I -u Messages\consolidate.py --inventory
pause
