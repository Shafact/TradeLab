"""
src/importers/detect.py — CSV format detection.
"""
import csv
import io
import os


def sniff_format(csv_path):
    """Return (format_string, headers) after inspecting the first non-empty header row.

    Raises ValueError for files that clearly aren't importable CSVs.
    """
    if not os.path.isfile(csv_path):
        raise ValueError(f"File not found: {csv_path}")

    # Reject non-CSV extensions early
    _, ext = os.path.splitext(csv_path)
    if ext.lower() not in ('.csv', '.tsv', '.txt', ''):
        raise ValueError(
            f"Unsupported file type '{ext}'. Expected a .csv file."
        )

    # Reject empty / tiny files
    size = os.path.getsize(csv_path)
    if size == 0:
        raise ValueError("File is empty.")
    if size < 20:
        raise ValueError("File is too small to be a valid CSV.")

    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        for line in f:
            stripped = line.strip()
            if stripped and not stripped.startswith('"The '):
                header_line = stripped
                break
        else:
            return 'unknown', []

    try:
        headers = [h.strip().lower() for h in next(csv.reader(io.StringIO(header_line)))]
    except StopIteration:
        return 'unknown', []

    hs = set(headers)

    # Manual template: has date + symbol + side + quantity and NO brokerage-
    # specific markers. Detection is last-resort so a Fidelity/Robinhood CSV
    # that happens to have `side`/`quantity` columns (unusual) still routes
    # to its brokerage-specific importer via the checks below.
    manual_required = {'date', 'symbol', 'side', 'price', 'quantity'}

    # Fidelity all-accounts: has both "account" and "account number" columns
    if 'run date' in hs and 'account number' in hs and 'account' in hs:
        return 'fidelity_all', headers

    # Fidelity single-account
    if 'run date' in hs and 'action' in hs:
        return 'fidelity', headers

    if ('action' in hs and 'security description' in hs) or 'account number' in hs:
        return 'fidelity', headers

    # Robinhood
    if 'activity date' in hs or ('instrument' in hs and 'trans code' in hs):
        return 'robinhood', headers

    # Manual template — last resort. Must have the core trade columns.
    if manual_required.issubset(hs):
        return 'manual', headers

    return 'unknown', headers
