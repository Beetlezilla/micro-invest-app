@echo off
rem Dependency vulnerability scan - runs at every login (see SECURITY.md)
cd /d "%~dp0.."
if not exist logs mkdir logs
echo audit run %date% %time% > "logs\pip-audit-last.txt"
".venv\Scripts\python.exe" -m pip_audit >> "logs\pip-audit-last.txt" 2>&1
