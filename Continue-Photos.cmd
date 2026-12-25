@echo off
cd /d "%~dp0"
if exist state\photos\pause.txt ren state\photos\pause.txt pause-%RANDOM%-%RANDOM%.txt
dotnet run --project Photos -c Release -- archive photos
pause
