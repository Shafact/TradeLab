#!/usr/bin/env python3
"""
Rebuild OHLCV for already-cached dates that are missing open/high/low/volume.

Phase 7 / OHLCV Price History — optional eager migration. Targets every
daily_prices row where any of open / high / low / volume is NULL, re-fetches
the full OHLCV tuple from Yahoo Finance, and UPDATEs the row. close_price
is preserved — we never overwrite a cached close on this path.

Stdlib only. Reuses fetch_prices_from_yahoo() + yahoo_symbol() from
backfill_prices.py so the parse logic stays single-sourced.

Usage:
  python tools/backfill_ohlc.py              # rebuild every incomplete symbol
  python tools/backfill_ohlc.py --symbol AAPL   # single symbol
  python tools/backfill_ohlc.py --dry-run    # show what would be rewritten
"""
import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH  = os.path.join(BASE_DIR, "trades.db")

# Make project root importable so we can reuse the parse helper + migration.
sys.path.insert(0, BASE_DIR)
from backfill_prices import fetch_prices_from_yahoo  # noqa: E402
from src.db import init_db  # noqa: E402

CHUNK_DAYS = 180  # match backfill_prices.py chunking for Yahoo range requests


def incomplete_rows(conn, symbol=None):
    """Return {symbol: [sorted dates]} for rows with any NULL OHLCV field."""
    q = ("SELECT symbol, date FROM daily_prices "
         "WHERE (open IS NULL OR high IS NULL OR low IS NULL OR volume IS NULL)")
    params = ()
    if symbol:
        q += " AND symbol = ?"
        params = (symbol,)
    q += " ORDER BY symbol, date"
    by_sym = {}
    for row in conn.execute(q, params):
        by_sym.setdefault(row[0], []).append(row[1])
    return by_sym


def _chunk_dates(dates, days=CHUNK_DAYS):
    """Break a sorted list of YYYY-MM-DD strings into (start, end) tuples whose
    date spans do not exceed `days`. A single request to Yahoo for the span
    is sufficient — the server will fill in holidays as gaps."""
    if not dates:
        return []
    chunks = []
    start = dates[0]
    start_dt = datetime.strptime(start, '%Y-%m-%d')
    end = start
    for d in dates[1:]:
        d_dt = datetime.strptime(d, '%Y-%m-%d')
        if (d_dt - start_dt).days > days:
            chunks.append((start, end))
            start = d
            start_dt = d_dt
        end = d
    chunks.append((start, end))
    return chunks


def rebuild_symbol(conn, symbol, dates, dry_run=False):
    """Fetch + UPDATE for one symbol. Returns (updated, errors).
    In dry-run mode, skip the Yahoo fetch entirely — we already know from
    incomplete_rows() which rows would be rewritten, so no network round-trip
    is needed. `updated` returns len(dates) as the would-be count."""
    if not dates:
        return 0, 0
    if dry_run:
        return len(dates), 0
    date_set = set(dates)
    chunks = _chunk_dates(dates)
    updated, errors = 0, 0
    for start, end in chunks:
        try:
            prices = fetch_prices_from_yahoo(symbol, start, end)
        except Exception as e:
            errors += 1
            print(f"  {symbol}: fetch failed for {start}..{end}: {e}")
            time.sleep(2)
            continue
        for d, o, h, lo, close, v in prices:
            if d not in date_set:
                continue
            # WHERE guard: only update if any field is still NULL. Protects
            # against a concurrent writer that populated the row between the
            # SELECT and the UPDATE.
            cur = conn.execute(
                "UPDATE daily_prices SET open=?, high=?, low=?, volume=? "
                "WHERE symbol=? AND date=? AND "
                "(open IS NULL OR high IS NULL OR low IS NULL OR volume IS NULL)",
                (o, h, lo, v, symbol, d)
            )
            updated += cur.rowcount
        time.sleep(0.5)  # same rate-limit as backfill_prices
    return updated, errors


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--symbol', help='limit to one symbol')
    ap.add_argument('--dry-run', action='store_true',
                    help='show what would be rewritten without UPDATEing')
    args = ap.parse_args()

    if not os.path.exists(DB_PATH):
        print(f"ERROR: {DB_PATH} not found")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # Ensure the schema migration has run before querying the new columns.
    # Idempotent — no-op on an already-migrated database.
    init_db(conn)
    try:
        by_sym = incomplete_rows(conn, args.symbol)
        if not by_sym:
            print("No rows need OHLCV rebuild.")
            return

        total_symbols = len(by_sym)
        total_updated, total_errors = 0, 0
        for sym, dates in by_sym.items():
            print(f"{sym}: {len(dates)} dates to rebuild")
            u, e = rebuild_symbol(conn, sym, dates, args.dry_run)
            total_updated += u
            total_errors  += e
            if not args.dry_run:
                conn.commit()

        verb = "Would rebuild" if args.dry_run else "Rebuilt"
        print(f"{verb} OHLCV for {total_symbols} symbols, "
              f"{total_updated} dates ({total_errors} errors)")
    finally:
        conn.close()


if __name__ == '__main__':
    main()
