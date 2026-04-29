"""
src/importers/manual.py — Manual CSV template importer.

For trades that don't come from a supported brokerage export. Use the
`testdata/Manual_Template.csv` template (available from the dashboard's
Tools → Download Manual CSV Template menu) or build your own CSV with
the same column shape.

Expected header row (case-insensitive, extra columns ignored):
    date,symbol,side,price,quantity,account,commission,fees,
    asset_type,tags,notes

`date` accepts either `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS+0000`.
`side` must be `buy` or `sell`.
`commission`, `fees`, `asset_type`, `tags`, `notes` are optional.
All rows land in `trades` with brokerage='Manual'.
"""
import csv
import os
from collections import defaultdict
from datetime import datetime

from src.db import get_conn, init_db, parse_float, make_hash
from src.importers.common import log


MANUAL_BROK = 'Manual'


def _normalize_date(date_raw: str) -> str:
    """Accept YYYY-MM-DD, YYYY-MM-DDTHH:MM:SS, or YYYY-MM-DDTHH:MM:SS+0000.
    Returns the ISO form used elsewhere in the codebase."""
    s = (date_raw or '').strip()
    if not s:
        return s
    # Already in full ISO form — pass through.
    if 'T' in s and ('+' in s or 'Z' in s):
        return s.replace('Z', '+0000')
    # Date-only — extend to midnight UTC.
    try:
        dt = datetime.strptime(s[:10], '%Y-%m-%d')
        return dt.strftime('%Y-%m-%dT%H:%M:%S+0000')
    except ValueError:
        return s


def import_manual_csv(csv_path):
    """Parse a Manual template CSV and insert new rows. Returns (inserted, skipped)."""
    conn     = get_conn()
    init_db(conn)
    source   = os.path.basename(csv_path)
    inserted = skipped = 0

    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))

    # Normalize keys: lowercase + strip + treat spaces/underscores as the same.
    def _norm_key(k):
        return (k or '').strip().lower().replace(' ', '_')
    rows = [{_norm_key(k): (v or '').strip() for k, v in r.items() if k is not None}
            for r in rows]

    # Skip template comment rows (blank everywhere, or whose symbol starts with '#').
    rows = [r for r in rows
            if r.get('symbol') and not r.get('symbol', '').startswith('#')]
    rows.sort(key=lambda r: r.get('date', ''))

    hash_count: dict = defaultdict(int)

    log(f'Manual import starting: {source}')

    for row in rows:
        side = row.get('side', '').lower()
        if side not in ('buy', 'sell'):
            skipped += 1
            continue

        date_iso = _normalize_date(row.get('date', ''))
        symbol   = row.get('symbol', '').upper()
        if not symbol or not date_iso:
            skipped += 1
            continue

        # Use abs() on qty for consistency with Fidelity/Robinhood importers.
        qty_f = parse_float(row.get('quantity'))
        if qty_f is not None:
            qty_f = abs(qty_f)
        qty_s = str(qty_f) if qty_f is not None else ''
        px_s  = row.get('price', '')
        px_f  = parse_float(px_s)

        base_h = make_hash(date_iso, symbol, side, px_s, qty_s,
                           MANUAL_BROK, row.get('account', '') or 'manual')
        hash_count[base_h] += 1
        h = base_h if hash_count[base_h] == 1 else f'{base_h}_{hash_count[base_h]}'

        if conn.execute('SELECT 1 FROM trades WHERE import_hash=?', (h,)).fetchone():
            skipped += 1
            continue

        account  = row.get('account', '').strip() or 'manual'
        atype    = (row.get('asset_type', '').strip().lower() or 'stock')
        comm_f   = parse_float(row.get('commission')) or 0.0
        fees_f   = parse_float(row.get('fees'))       or 0.0
        currency = row.get('currency', '').strip().upper() or 'USD'

        conn.execute("""
            INSERT INTO trades
              (date,symbol,side,currency,asset_type,
               price,quantity,commission,fees,
               tags,notes,account,brokerage,source_file,import_hash)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            date_iso, symbol, side, currency, atype,
            px_f, qty_f, comm_f, fees_f,
            (row.get('tags')  or '').strip() or None,
            (row.get('notes') or '').strip() or None,
            account, MANUAL_BROK, source, h,
        ))
        inserted += 1

    conn.commit()
    log(f'Manual import done: {inserted} inserted, {skipped} skipped')
    conn.close()
    return inserted, skipped
