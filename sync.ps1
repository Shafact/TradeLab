# sync.ps1 — Pull latest, then commit and push any local changes.
# Usage: .\sync.ps1 "optional commit message"

$ErrorActionPreference = "Stop"

$Msg = if ($args.Count -ge 1) { $args[0] } else { "sync: $(Get-Date -Format 'yyyy-MM-dd HH:mm')" }

git pull --rebase origin main

$diff1 = git diff --quiet 2>&1; $d1 = $LASTEXITCODE
$diff2 = git diff --cached --quiet 2>&1; $d2 = $LASTEXITCODE

if ($d1 -eq 0 -and $d2 -eq 0) {
    Write-Host "Nothing to commit, already up to date."
    exit 0
}

git add -A
git commit -m $Msg
git push origin main
Write-Host "Done."
