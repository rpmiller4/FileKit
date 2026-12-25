@echo off
cd /d "%~dp0"
if not exist state\photos\by-date mkdir state\photos\by-date
if not exist state\photos\by-date\pause.txt echo Pause after batch >state\photos\by-date\pause.txt
