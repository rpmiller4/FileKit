@echo off
cd /d "%~dp0"
dotnet run --project Photos -c Release -- archive map
if errorlevel 1 pause
