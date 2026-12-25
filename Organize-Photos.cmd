@echo off
cd /d "%~dp0"
if exist state\photos\by-date\pause.txt ren state\photos\by-date\pause.txt pause-%RANDOM%-%RANDOM%.txt
.tools\session\Scripts\python.exe -I -u Photos\organize.py
pause
