@echo off
cd /d "%~dp0"
if not exist state\photos\pause.txt echo Pause between volumes>state\photos\pause.txt
echo Pause requested. Finish the current volume and its verification first.
