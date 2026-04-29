"""
src/importers/robinhood.py — Robinhood CSV importer.
"""
import csv
import os
from collections import defaultdict
from datetime import datetime

from src.db import get_conn, init_db, parse_float, make_hash
from src.importers.common import log, _resolve_duplicate

# Trans codes that represent trade executions (buy/sell).
_BUY_CODES  = ('BUY', 'SPUR', 'SPU')
_SELL_CODES = ('SELL', 'SSUR')

# Corporate-action / transfer-in codes. These land in `trades` with price=NULL
# so the position has an opening lot; user fills in cost basis via the Edit
# Trade modal. Auto-tagged so they're easy to find later.
#   CONV — Apex → RHS conversion (when Robinhood changed clearing firms in
#          Nov 2018). Each symbol row transfers an opening lot.
#   REC  — "Received" (spin-off / corporate action share receipt).
#   SPL  — Stock split. Positive qty = shares added post-split; negative qty
#          would be a reverse split (removes shares). Price is NULL; split
#          adjustment carries existing cost basis across the new share count.
_TRANSFER_IN_CODES = ('CONV', 'REC')
_SPLIT_CODES       = ('SPL',)

# Trans codes that cancel a prior trade. Robinhood emits these when an order
# is reversed on the same day (e.g., a partial fill that was cancelled and
# re-filled at a different price). The cancellation row carries the same
# quantity as the buy/sell it nullifies; we match on (symbol, qty, date).
_CANCEL_BUY_CODES  = ('BCXL',)
_CANCEL_SELL_CODES = ('SCXL',)


def _parse_row(row):
    """Normalize a DictReader row: lowercase keys, trim values, drop None keys."""
    return {k.strip().lower(): (v or '').strip()
            for k, v in row.items() if k is not None}


def _iso_date(date_raw):
    """MM/DD/YYYY → ISO with midnight UTC timestamp."""
    try:
        dt = datetime.strptime(date_raw, '%m/%d/%Y')
        return dt.strftime('%Y-%m-%dT%H:%M:%S+0000')
    except ValueError:
        return date_raw


def _resolve_cancellations(rows):
    """
    First pass — find BCXL / SCXL rows and mark the matching prior buy/sell as
    cancelled. Returns a set of row-indices to skip in the main insert pass.

    Matching rule: for each cancellation row at index i with (symbol, qty),
    walk backward to find the most recent un-cancelled-and-uninserted trade
    row at index j < i with the SAME symbol + qty + activity_date and the
    opposite sign (BCXL cancels a Buy, SCXL cancels a Sell). Both j and i
    get marked skipped.

    Robinhood's CSV chronology: cancellations always appear in the same CSV,
    on the same Activity Date as the trade they cancel. If no match is found
    the cancellation row is logged as UNMATCHED and skipped (no position
    change either way — safer than corrupting an unrelated trade).
    """
    to_skip = set()
    unmatched = []

    for i, row in enumerate(rows):
        code = row.get('trans code', '').upper()
        if code not in _CANCEL_BUY_CODES and code not in _CANCEL_SELL_CODES:
            continue

        target_codes = _BUY_CODES if code in _CANCEL_BUY_CODES else _SELL_CODES
        symbol = row.get('instrument', '').upper()
        qty_s  = row.get('quantity', '').replace(',', '')
        date_s = row.get('activity date', '')
        qty_f  = parse_float(qty_s)

        matched_j = None
        for j in range(i - 1, -1, -1):
            if j in to_skip:
                continue
            other = rows[j]
            if other.get('trans code', '').upper() not in target_codes:
                continue
            if other.get('instrument', '').upper() != symbol:
                continue
            if other.get('activity date', '') != date_s:
                continue
            other_qty = parse_float(other.get('quantity', '').replace(',', ''))
            if qty_f is None or other_qty is None:
                continue
            if abs(other_qty - qty_f) > 0.0001:
                continue
            matched_j = j
            break

        if matched_j is not None:
            to_skip.add(i)            # the cancellation row itself
            to_skip.add(matched_j)    # the trade it cancels
            log(f'Robinhood CANCEL: {code} at row {i + 1} cancelled '
                f'{rows[matched_j].get("trans code", "").upper()} at row '
                f'{matched_j + 1} ({symbol} {date_s} qty={qty_s})')
        else:
            to_skip.add(i)            # swallow the cancel so it can't mis-insert
            unmatched.append((i, code, symbol, date_s, qty_s))

    for idx, code, sym, d, q in unmatched:
        log(f'Robinhood UNMATCHED cancel: {code} row {idx + 1} '
            f'({sym} {d} qty={q}) — no prior trade in CSV matched; skipped')

    return to_skip


def import_robinhood(csv_path):
    """
    Import a Robinhood account activity CSV.
    Expected columns: Activity Date, Process Date, Settle Date, Instrument,
    Description, Trans Code, Quantity, Price, Amount
    Returns (inserted, skipped).
    """
    conn     = get_conn()
    init_db(conn)
    source   = os.path.basename(csv_path)
    inserted = skipped = 0

    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        rows = [_parse_row(r) for r in csv.DictReader(f)]

    # Pass 1: reconcile cancellations (BCXL / SCXL) against prior buys/sells.
    cancelled_idxs = _resolve_cancellations(rows)

    # Pass 2: insert surviving trade rows.
    hash_count: dict = defaultdict(int)

    for i, row in enumerate(rows):
        if i in cancelled_idxs:
            skipped += 1
            continue

        code   = row.get('trans code', '').upper()
        symbol = row.get('instrument', '').upper()
        if not symbol:
            continue

        # ── Classify the row ────────────────────────────────────────────
        # CONV / REC / SPL land as trades with price=NULL so the position
        # has an opening lot. Auto-tagged for easy follow-up in the UI.
        is_transfer = code in _TRANSFER_IN_CODES
        is_split    = code in _SPLIT_CODES

        if code in _BUY_CODES:
            side = 'buy'
        elif code in _SELL_CODES:
            side = 'sell'
        elif is_transfer:
            side = 'buy'                  # transfer-in always increases position
        elif is_split:
            # Positive qty = shares added; negative = reverse split (rare).
            qty_peek = parse_float(row.get('quantity', '').replace(',', ''))
            if qty_peek is None or qty_peek == 0:
                continue
            side = 'buy' if qty_peek > 0 else 'sell'
        else:
            continue

        date_raw = row.get('activity date', '')
        date_iso = _iso_date(date_raw)

        qty_s = row.get('quantity', '').replace(',', '')
        px_s  = row.get('price',    '').replace(',', '').replace('$', '')

        # Normalize qty to positive magnitude (matches Fidelity importer
        # behavior after the 2026-04-27 cross-source dedup fix).
        qty_f = parse_float(qty_s)
        if qty_f is not None:
            qty_f = abs(qty_f)
            qty_s = str(qty_f)

        # For transfer / split rows price may be empty string — that's fine,
        # parse_float returns None and we insert with price=NULL.
        px_f = parse_float(px_s) if px_s else None

        h = make_hash(date_raw, symbol, side, px_s, qty_s, source)
        hash_count[h] += 1
        if hash_count[h] > 1:
            h = f"{h}_{hash_count[h]}"
        if conn.execute('SELECT 1 FROM trades WHERE import_hash=?', (h,)).fetchone():
            skipped += 1
            continue

        date_day = date_iso[:10]

        # Auto-tag transfer-in / split rows so they're easy to find in the UI
        # and the user knows the cost basis needs to be filled in.
        #   CONV → tag 'transfer-in', note includes CUSIP for reference.
        #   REC  → tag 'transfer-in' (spin-off / share receipt).
        #   SPL  → tag 'stock-split'; no cost basis needed (split just
        #          re-denominates the existing lots' share count).
        row_tags = None
        row_notes = None
        if is_transfer:
            row_tags  = 'transfer-in'
            row_notes = ' '.join((row.get('description') or '').split()) or None
        elif is_split:
            row_tags  = 'stock-split'
            row_notes = ' '.join((row.get('description') or '').split()) or None

        existing = conn.execute("""
            SELECT id, date, symbol, side, quantity, price, brokerage, source_file, tags, notes
            FROM trades
            WHERE symbol=? AND side=?
              AND ABS(ABS(COALESCE(quantity,0)) - ?) < 0.0001
              AND ABS(COALESCE(price,0)    - ?) < 0.0001
              AND SUBSTR(date,1,10) = ?
        """, (symbol, side,
              qty_f if qty_f is not None else 0,
              px_f  if px_f  is not None else 0,
              date_day)).fetchone()

        if existing:
            new_row = dict(symbol=symbol, date_raw=date_raw, side=side,
                           qty=qty_s, price=px_s,
                           tags=row_tags, notes=row_notes)
            answer  = _resolve_duplicate(conn, existing, new_row, 'Robinhood')
            if answer == 'abort':
                log(f'ABORT by user at: {symbol} {date_raw} {side} qty={qty_s} px={px_s}')
                print('  Import aborted.')
                conn.close()
                return inserted, skipped
            elif answer == 'skip':
                skipped += 1
                continue

        conn.execute("""
            INSERT INTO trades
              (date,symbol,side,asset_type,price,quantity,commission,fees,
               tags,notes,account,brokerage,source_file,import_hash)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            date_iso, symbol, side, 'stock',
            px_f, qty_f, 0.0, 0.0,
            row_tags, row_notes,
            'robinhood', 'Robinhood', source, h,
        ))
        inserted += 1
        if is_transfer or is_split:
            log(f'Robinhood {code}: {symbol} {date_raw} qty={qty_s} '
                f'→ inserted with price=NULL, tag={row_tags!r}')

    conn.commit()
    print(f'  Robinhood: {inserted} inserted, {skipped} skipped')
    return inserted, skipped
