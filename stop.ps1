# stop.ps1 — Stop the TradeLab server
$Port = 8765
$procs = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
         Where-Object State -eq "Listen" |
         Select-Object -ExpandProperty OwningProcess -Unique

if (-not $procs) {
    Write-Host "TradeLab is not running."
    exit 0
}

foreach ($procId in $procs) {
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
}
Write-Host "TradeLab stopped."
