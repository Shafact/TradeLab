# update.ps1 - import new brokerage CSVs and refresh the dashboard
#
# Usage:
#   .\update.ps1                  - scan inputs/ and import all new files
#   .\update.ps1 <file.csv>       - import one specific file

$ErrorActionPreference = "Stop"

$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $Dir
try {

$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" }
      elseif (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" }
      else { Write-Host "Error: python not found"; exit 1 }

$HR = "=" * 39

Write-Host $HR
Write-Host " TradeLab Update"
Write-Host $HR
Write-Host ""

# -- Single-file mode ---------------------------------------------------------
if ($args.Count -ge 1) {
    $Csv = $args[0]
    if (-not (Test-Path $Csv)) {
        Write-Host "Error: file not found: $Csv"
        exit 1
    }
    Write-Host " File: $(Split-Path -Leaf $Csv)"
    Write-Host ""
    & $py import_daily.py $Csv
    Write-Host ""
    Write-Host $HR
    Write-Host " Done. Open: http://localhost:8765"
    Write-Host $HR
    exit 0
}

# -- Auto mode: scan inputs/ --------------------------------------------------
$RawDir = Join-Path $Dir "inputs"
$LogFile = Join-Path $Dir "import_log.txt"

if (-not (Test-Path $RawDir)) {
    Write-Host " Error: inputs/ folder not found."
    exit 1
}

$allCsvs = Get-ChildItem -Path $RawDir -Filter "*.csv" -File | Sort-Object Name

if ($allCsvs.Count -eq 0) {
    Write-Host " No CSV files found in inputs/"
    Write-Host " Put your brokerage export CSVs there and re-run."
    exit 0
}

# Split into already-imported and pending
$logContent = if (Test-Path $LogFile) { Get-Content $LogFile -Raw } else { "" }
$already = @()
$pending = @()

foreach ($csv in $allCsvs) {
    if ($logContent -match [regex]::Escape("import starting: $($csv.Name)")) {
        $already += $csv.Name
    } else {
        $pending += $csv
    }
}

if ($already.Count -gt 0) {
    foreach ($name in $already) {
        Write-Host " [x] Already imported: $name"
    }
    Write-Host ""
}

if ($pending.Count -eq 0) {
    Write-Host " All files already imported. Nothing to do."
    Write-Host " Open: http://localhost:8765"
    exit 0
}

Write-Host " $($pending.Count) file(s) to import:"
foreach ($csv in $pending) {
    Write-Host "   - $($csv.Name)"
}
Write-Host ""

# Import each pending file
$totalInserted = 0
$totalSkipped = 0
$filesDone = 0
$errors = @()

foreach ($csv in $pending) {
    $label = $csv.BaseName
    $pad = $label.PadRight(44)
    Write-Host -NoNewline " Importing $pad"

    try {
        $output = & $py import_daily.py --auto $csv.FullName 2>&1 | Out-String
        $inserted = 0
        $skipped = 0
        if ($output -match 'inserted:\s*(\d+)') { $inserted = [int]$Matches[1] }
        if ($output -match 'skipped:\s*(\d+)')  { $skipped  = [int]$Matches[1] }
        $totalInserted += $inserted
        $totalSkipped  += $skipped
        $filesDone++
        Write-Host ("done  ({0} inserted, {1} skipped)" -f $inserted, $skipped)
    } catch {
        Write-Host "FAILED"
        $errors += $csv.Name
        Write-Host "   $($_.Exception.Message)"
    }
}

Write-Host ""
Write-Host $HR
if ($errors.Count -gt 0) {
    Write-Host (" Done with errors: {0} succeeded, {1} failed" -f $filesDone, $errors.Count)
    foreach ($e in $errors) { Write-Host "   [!] $e" }
} else {
    Write-Host (" All done: {0} file(s) imported, {1} new trades added" -f $filesDone, $totalInserted)
}
Write-Host " Open: http://localhost:8765"
Write-Host $HR

} finally { Pop-Location }
