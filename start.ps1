$Port = 8765
$Url = "http://localhost:$Port"

# Find python
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" }
      elseif (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" }
      else { Write-Host "Error: python not found"; exit 1 }

# Check if already running
$running = $false
try {
    $r = Invoke-WebRequest -Uri $Url -TimeoutSec 1 -ErrorAction Stop
    $running = $true
} catch {}

if ($running) {
    Write-Host "TradeLab already running at $Url"
} else {
    # Redirect stdout/stderr to separate files under %TEMP% to avoid PowerShell's
    # "same target" restriction on RedirectStandardOutput + RedirectStandardError.
    $outLog = Join-Path $env:TEMP "TradeLab-out.log"
    $errLog = Join-Path $env:TEMP "TradeLab-err.log"
    Start-Process -NoNewWindow -FilePath $py -ArgumentList "server.py", "$Port" `
        -RedirectStandardOutput $outLog -RedirectStandardError $errLog
    Write-Host "TradeLab started at $Url"
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Milliseconds 300
        try {
            Invoke-WebRequest -Uri $Url -TimeoutSec 1 -ErrorAction Stop | Out-Null
            break
        } catch {}
    }
}

Start-Process $Url
