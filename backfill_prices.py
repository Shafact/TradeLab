#!/usr/bin/env python3
"""
Backfill daily_prices table with historical closing prices for all symbols
across their full position date ranges.

Queries positions to determine each symbol's needed date range
(earliest open_date → latest close_date or today), checks what's already
cached in daily_prices, and fetches only the missing dates from Yahoo Finance.

Usage:
    python backfill_prices.py          # backfill all symbols
    python backfill_prices.py AAPL     # backfill specific symbol(s)
    python backfill_prices.py --dry    # show what would be fetched without fetching

Zero external dependencies — Python 3 stdlib only.
"""

import json
import os
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "trades.db")

YAHOO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36"
}

BENCHMARK_SYMBOL = (
    os.environ.get('TJ_BENCHMARK_SYMBOL', 'SPY').strip().upper() or 'SPY'
)


def _ensure_benchmark_in_ranges(conn, ranges):
    row = conn.execute(
        "SELECT MIN(substr(open_date,1,10)) FROM positions"
    ).fetchone()
    earliest = row[0] if row else None
    if not earliest:
        return
    today = datetime.now().strftime('%Y-%m-%d')
    prior = ranges.get(BENCHMARK_SYMBOL)
    if prior:
        earliest = min(prior[0], earliest)
        latest = max(prior[1], today)
    else:
        latest = today
    ranges[BENCHMARK_SYMBOL] = (earliest, latest)


def get_symbol_date_ranges(conn):
    """
    Returns dict: { symbol: (earliest_date, latest_date) }
    earliest = earliest open_date across all positions for that symbol
    latest   = latest close_date, or today if any position is still open
    """
    today = datetime.now().strftime('%Y-%m-%d')
    rows = conn.execute("""
        SELECT symbol,
               MIN(substr(open_date, 1, 10)) as earliest,
               MAX(CASE WHEN close_date IS NULL OR close_date = ''
                        THEN ? ELSE substr(close_date, 1, 10) END) as latest
        FROM positions
        GROUP BY symbol
        ORDER BY symbol
    """, (today,)).fetchall()
    result = {}
    today = datetime.now().strftime('%Y-%m-%d')
    for r in rows:
        earliest = r[1]
        latest = r[2] or today
        if earliest:
            result[r[0]] = (earliest, latest)
    return result


def get_cached_dates(conn, symbol):
    """Returns set of date strings already in daily_prices for this symbol.
    Checks both DB symbol (e.g. BRK.B) and Yahoo symbol (e.g. BRK-B)."""
    rows = conn.execute(
        "SELECT date FROM daily_prices WHERE symbol=?", (symbol,)
    ).fetchall()
    dates = {r[0] for r in rows}
    # Also check Yahoo-style symbol (dots → hyphens)
    ysym = symbol.replace('.', '-')
    if ysym != symbol:
        rows2 = conn.execute(
            "SELECT date FROM daily_prices WHERE symbol=?", (ysym,)
        ).fetchall()
        dates |= {r[0] for r in rows2}
    return dates


def weekdays_in_range(from_date, to_date):
    """Returns list of YYYY-MM-DD strings for weekdays in [from_date, to_date]."""
    result = []
    dt = datetime.strptime(from_date, '%Y-%m-%d')
    end = datetime.strptime(to_date, '%Y-%m-%d')
    while dt <= end:
        if dt.weekday() < 5:
            result.append(dt.strftime('%Y-%m-%d'))
        dt += timedelta(days=1)
    return result


def yahoo_symbol(symbol):
    """Convert DB symbol to Yahoo symbol (dots → hyphens)."""
    return symbol.replace('.', '-')


def fetch_prices_from_yahoo(symbol, from_date, to_date):
    """
    Fetch daily OHLCV from Yahoo Finance for a date range.
    Phase 7: returns list of (date_str, open, high, low, close, volume) tuples.
    Missing individual fields come through as None (defensive against Yahoo
    returning short sub-arrays for thinly-traded tickers).
    """
    ysym = yahoo_symbol(symbol)
    fd = datetime.strptime(from_date, '%Y-%m-%d')
    td = datetime.strptime(to_date, '%Y-%m-%d') + timedelta(days=1)
    period1 = int(fd.timestamp())
    period2 = int(td.timestamp())

    url = (
        f"https://query2.finance.yahoo.com/v8/finance/chart/"
        f"{urllib.parse.quote(ysym)}?interval=1d"
        f"&period1={period1}&period2={period2}"
    )
    req = urllib.request.Request(url, headers=YAHOO_HEADERS)

    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read())

    result = data.get("chart", {}).get("result")
    if not result or not result[0].get("timestamp"):
        return []

    first = result[0]
    timestamps = first.get("timestamp") or []
    quote_arr  = (first.get("indicators", {}) or {}).get("quote", [{}]) or [{}]
    quote      = quote_arr[0] or {}
    opens  = quote.get("open",   []) or []
    highs  = quote.get("high",   []) or []
    lows   = quote.get("low",    []) or []
    closes = quote.get("close",  []) or []
    vols   = quote.get("volume", []) or []

    prices = []
    for i, ts in enumerate(timestamps):
        close = closes[i] if i < len(closes) else None
        if close is None:
            continue                                           # skip rows with no close
        o  = opens[i]  if i < len(opens)  else None
        h  = highs[i]  if i < len(highs)  else None
        lo = lows[i]   if i < len(lows)   else None
        v  = vols[i]   if i < len(vols)   else None
        d  = datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d')
        prices.append((d, o, h, lo, close, v))
    return prices


def backfill_symbol(conn, symbol, from_date, to_date, dry_run=False):
    """
    Backfill daily_prices for one symbol. Returns (fetched, skipped, errors).
    """
    # Include one extra day before the range for prior-day reference prices
    ref_date = datetime.strptime(from_date, '%Y-%m-%d') - timedelta(days=7)
    extended_from = ref_date.strftime('%Y-%m-%d')

    needed = weekdays_in_range(extended_from, to_date)
    cached = get_cached_dates(conn, symbol)

    missing = [d for d in needed if d not in cached]

    if not missing:
        return 0, len(needed), 0

    if dry_run:
        print(f"  Would fetch {len(missing)} dates "
              f"({missing[0]} → {missing[-1]})")
        return len(missing), len(needed) - len(missing), 0

    # Fetch in chunks to avoid Yahoo rate limits / huge requests
    # Yahoo handles up to ~2 years per request comfortably
    CHUNK_DAYS = 365
    fetched_total = 0
    errors = 0

    i = 0
    while i < len(missing):
        chunk_start = missing[i]
        # Find the end of this chunk
        chunk_end_idx = min(i + CHUNK_DAYS - 1, len(missing) - 1)
        chunk_end = missing[chunk_end_idx]

        try:
            prices = fetch_prices_from_yahoo(symbol, chunk_start, chunk_end)
            new_count = 0
            for date_str, o, h, lo, close_price, v in prices:
                # Store under the DB symbol (not Yahoo symbol). Phase 7: write
                # the full OHLCV tuple. INSERT OR IGNORE preserves the
                # incremental-backfill contract — existing rows are not
                # updated here; run tools/backfill_ohlc.py for the eager path.
                cur = conn.execute(
                    "INSERT OR IGNORE INTO daily_prices "
                    "(symbol, date, close_price, open, high, low, volume, fetched_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (symbol, date_str, close_price, o, h, lo, v,
                     datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                )
                if cur.rowcount > 0:
                    new_count += 1
            conn.commit()
            fetched_total += new_count
            # Brief pause to be polite to Yahoo
            time.sleep(0.5)
        except Exception as e:
            print(f"  ERROR fetching {symbol} {chunk_start}→{chunk_end}: {e}")
            errors += 1
            time.sleep(2)

        i = chunk_end_idx + 1

    return fetched_total, len(needed) - len(missing), errors


def backfill_all(quiet=False):
    """Backfill all missing historical prices. Called from import pipeline."""
    if not os.path.exists(DB_PATH):
        return

    conn = sqlite3.connect(DB_PATH)
    ranges = get_symbol_date_ranges(conn)
    _ensure_benchmark_in_ranges(conn, ranges)
    if not ranges:
        conn.close()
        return

    today = datetime.now().strftime('%Y-%m-%d')
    fetched_total = 0
    errors_total = 0

    for symbol, (earliest, latest) in sorted(ranges.items()):
        if latest > today:
            latest = today
        try:
            fetched, cached, errors = backfill_symbol(conn, symbol, earliest, latest)
            fetched_total += fetched
            errors_total += errors
            if fetched > 0 and not quiet:
                tag = ' [benchmark]' if symbol == BENCHMARK_SYMBOL else ''
                print(f"  Backfilled {symbol}{tag}: {fetched} prices")
        except Exception as e:
            errors_total += 1
            print(f"  ERROR backfilling {symbol}: {e}")
            continue

    if fetched_total > 0 and not quiet:
        count = conn.execute("SELECT COUNT(*) FROM daily_prices").fetchone()[0]
        print(f"  Price backfill complete: {fetched_total} new prices "
              f"({count} total cached)")
    elif not quiet:
        print("  Price cache up to date.")

    conn.close()


def main():
    dry_run = '--dry' in sys.argv
    specific_symbols = [a for a in sys.argv[1:] if not a.startswith('--')]

    if not os.path.exists(DB_PATH):
        print(f"Database not found: {DB_PATH}")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)

    # Get all symbol date ranges from positions
    ranges = get_symbol_date_ranges(conn)

    if specific_symbols:
        ranges = {s: ranges[s] for s in specific_symbols if s in ranges}
        missing = [s for s in specific_symbols if s not in ranges]
        if missing:
            print(f"Symbols not found in positions: {', '.join(missing)}")

    if not ranges:
        print("No symbols to backfill.")
        conn.close()
        return

    today = datetime.now().strftime('%Y-%m-%d')
    print(f"{'DRY RUN — ' if dry_run else ''}Backfilling daily prices for "
          f"{len(ranges)} symbols")
    print(f"{'='*60}")

    total_fetched = 0
    total_cached = 0
    total_errors = 0

    for symbol, (earliest, latest) in sorted(ranges.items()):
        # Cap latest at today
        if latest > today:
            latest = today
        print(f"\n{symbol}: {earliest} → {latest}")

        fetched, cached, errors = backfill_symbol(
            conn, symbol, earliest, latest, dry_run
        )
        total_fetched += fetched
        total_cached += cached
        total_errors += errors

        if not dry_run:
            print(f"  Fetched: {fetched}, Already cached: {cached}"
                  + (f", Errors: {errors}" if errors else ""))
        else:
            print(f"  Already cached: {cached}")

    print(f"\n{'='*60}")
    print(f"Done. Fetched: {total_fetched}, Already cached: {total_cached}, "
          f"Errors: {total_errors}")

    # Show final row count
    count = conn.execute("SELECT COUNT(*) FROM daily_prices").fetchone()[0]
    print(f"Total rows in daily_prices: {count}")

    conn.close()


if __name__ == '__main__':
    main()
