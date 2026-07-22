# Micro Invest — GitHub background sync
#
# 1. Commits and pushes local changes to the PRIVATE code repo
#    (https://github.com/Beetlezilla/micro-invest-engine).
# 2. Mirrors website/ into the PUBLIC GitHub Pages repo
#    (https://github.com/Beetlezilla/micro-invest). website/ in this
#    project is the source of truth — edits made directly on GitHub to
#    the public repo will be overwritten on the next sync.
#
# Registered as scheduled task "MicroInvest GitHub Sync" (hourly, at logon).
# Log: logs\github-sync.log (gitignored).

$ErrorActionPreference = 'Continue'
$proj = Split-Path $PSScriptRoot -Parent
$logDir = Join-Path $proj 'logs'
$logFile = Join-Path $logDir 'github-sync.log'

if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
if ((Test-Path $logFile) -and ((Get-Item $logFile).Length -gt 1MB)) { Clear-Content $logFile }

function Write-Log($msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $msg" | Out-File $logFile -Append -Encoding utf8
}

Write-Log '--- sync run started ---'
Set-Location $proj

# ---------- 1. private code repo ----------
$null = & git pull --rebase --autostash origin main 2>&1
if ($LASTEXITCODE -ne 0) {
    $null = & git rebase --abort 2>&1
    Write-Log 'WARN: pull --rebase failed (offline or conflict) - skipping code push this run'
} else {
    $null = & git add -A 2>&1
    $dirty = & git status --porcelain
    if ($dirty) {
        $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm'
        $null = & git commit -m "auto-sync: $stamp" -m 'Automated background sync (scheduled task).' 2>&1
        Write-Log "code: committed $(($dirty | Measure-Object).Count) changed file(s)"
    }
    $ahead = & git rev-list --count origin/main..HEAD
    if ([int]$ahead -gt 0) {
        $null = & git push origin main 2>&1
        if ($LASTEXITCODE -eq 0) { Write-Log "code: pushed $ahead commit(s) to micro-invest-engine" }
        else { Write-Log 'WARN: code push failed - will retry next run' }
    } else {
        Write-Log 'code: nothing to push'
    }
}

# ---------- 2. public website repo (GitHub Pages) ----------
$siteDir = Join-Path $env:LOCALAPPDATA 'microinvest-site-sync'
if (-not (Test-Path (Join-Path $siteDir '.git'))) {
    $null = & git clone --depth 1 https://github.com/Beetlezilla/micro-invest.git $siteDir 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Log 'WARN: site clone failed - skipping site sync'; Write-Log '--- sync run finished ---'; exit 0 }
}
$null = & git -C $siteDir fetch origin main 2>&1
$null = & git -C $siteDir reset --hard origin/main 2>&1
$null = robocopy (Join-Path $proj 'website') $siteDir /MIR /XD .git /NFL /NDL /NJH /NJS
$null = & git -C $siteDir add -A 2>&1
$siteDirty = & git -C $siteDir status --porcelain
if ($siteDirty) {
    $null = & git -C $siteDir commit -m "Sync landing page from engine repo ($(Get-Date -Format 'yyyy-MM-dd'))" 2>&1
    $null = & git -C $siteDir push origin main 2>&1
    if ($LASTEXITCODE -eq 0) { Write-Log 'site: pushed landing page update to micro-invest (Pages)' }
    else { Write-Log 'WARN: site push failed - will retry next run' }
} else {
    Write-Log 'site: no changes'
}

Write-Log '--- sync run finished ---'
