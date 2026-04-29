#!/bin/bash
# update.sh — import new brokerage CSVs and refresh the dashboard
#
# Usage:
#   ./update.sh               — scan brokerage_raw_data/ and import all new files
#   ./update.sh <file.csv>    — import one specific file
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

HR="═══════════════════════════════════════"
DIV="───────────────────────────────────────"

echo "$HR"
echo " TradeLab Update"
echo "$HR"
echo ""

# ── Single-file mode ──────────────────────────────────────────────────────────
if [[ -n "${1-}" ]]; then
    CSV="$1"
    if [[ ! -f "$CSV" ]]; then
        echo "Error: file not found: $CSV"
        exit 1
    fi
    echo " File: $(basename "$CSV")"
    echo ""
    python3 import_daily.py "$CSV"
    echo ""
    echo "$HR"
    echo " Done. Open: http://localhost:8765"
    echo "$HR"
    exit 0
fi

# ── Auto mode: scan brokerage_raw_data/ ──────────────────────────────────────
RAW_DIR="$DIR/inputs"
LOG="$DIR/import_log.txt"

if [[ ! -d "$RAW_DIR" ]]; then
    echo " Error: inputs/ folder not found."
    exit 1
fi

# Collect CSV files sorted by name (chronological for YYYYQN naming)
# Use null-delimited pipeline for safety with spaces in filenames
all_csvs=()
while IFS= read -r -d '' f; do
    all_csvs+=("$f")
done < <(find "$RAW_DIR" -maxdepth 1 -name "*.csv" -print0 | sort -z)

if [[ ${#all_csvs[@]} -eq 0 ]]; then
    echo " No CSV files found in inputs/"
    echo " Put your brokerage export CSVs there and re-run."
    exit 0
fi

# Split into already-imported and pending
already=()
pending=()
for csv in "${all_csvs[@]}"; do
    base="$(basename "$csv")"
    if [[ -f "$LOG" ]] && grep -qE "(import|ingest) starting: $base" "$LOG" 2>/dev/null; then
        already+=("$base")
    else
        pending+=("$csv")
    fi
done

# Report already-imported files
if [[ ${#already[@]} -gt 0 ]]; then
    for name in "${already[@]}"; do
        echo " ✓ Already imported: $name"
    done
    echo ""
fi

if [[ ${#pending[@]} -eq 0 ]]; then
    echo " All files already imported. Nothing to do."
    echo " Open: http://localhost:8765"
    exit 0
fi

echo " ${#pending[@]} file(s) to import:"
for csv in "${pending[@]}"; do
    echo "   • $(basename "$csv")"
done
echo ""

# Import each pending file
total_inserted=0
total_skipped=0
files_done=0
errors=()

for csv in "${pending[@]}"; do
    base="$(basename "$csv")"
    label="${base%.csv}"

    printf " Importing %-44s" "$label..."

    # Capture output; --auto silently skips fuzzy duplicates
    if output=$(python3 import_daily.py --auto "$csv" 2>&1); then
        # Parse "Done — inserted: X, skipped: Y" from last output line
        inserted=0
        skipped=0
        if [[ "$output" =~ inserted:[[:space:]]*([0-9]+) ]]; then
            inserted="${BASH_REMATCH[1]}"
        fi
        if [[ "$output" =~ skipped:[[:space:]]*([0-9]+) ]]; then
            skipped="${BASH_REMATCH[1]}"
        fi
        total_inserted=$(( total_inserted + inserted ))
        total_skipped=$(( total_skipped + skipped ))
        files_done=$(( files_done + 1 ))
        echo "done  ($inserted inserted, $skipped skipped)"
    else
        echo "FAILED"
        errors+=("$base")
        # Print captured output for debugging
        echo "$output" | sed 's/^/   /'
    fi
done

echo ""
echo "$HR"
if [[ ${#errors[@]} -gt 0 ]]; then
    echo " Done with errors: $files_done succeeded, ${#errors[@]} failed"
    for e in "${errors[@]}"; do echo "   ✗ $e"; done
else
    echo " All done: $files_done file(s) imported, $total_inserted new trades added"
fi
echo " Open: http://localhost:8765"
echo "$HR"
