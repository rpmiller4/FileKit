@echo off
cd /d "%~dp0"
dotnet run --project Photos -c Release -- archive status
pause
