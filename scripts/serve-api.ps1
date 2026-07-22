# Micro Invest — API server, MANUAL / DEBUG launcher (foreground, visible output)
#
# For production auto-start, the scheduled task "MicroInvest API Server" runs
# pythonw.exe directly (windowless, immune to console Ctrl-C signals) with
# uvicorn logging to logs\api-server.log via scripts\uvicorn-logging.json.
# Use THIS script only to run the server by hand in a terminal and watch it.
#
# The SQLCipher key in secrets\db.key is DPAPI-bound to THIS Windows user, so
# the server must run in this user's session (never as SYSTEM/service).

$ErrorActionPreference = 'Continue'
$proj = Split-Path $PSScriptRoot -Parent
Set-Location $proj

Write-Host 'Micro Invest API — foreground (Ctrl-C to stop). Config from secrets\.env.' -ForegroundColor Cyan
& "$proj\.venv\Scripts\python.exe" -m uvicorn `
    'microinvest.api.main:create_app' --factory `
    --host 127.0.0.1 --port 8000 --log-level info
