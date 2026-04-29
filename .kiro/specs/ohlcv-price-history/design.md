# Design Document: OHLCV Price History

## Overview

Phase 7 extends TradeLab's price cache from close-only to full OHLCV. The problem it solves is narrow and immediate — Day Exploration symbol cards have no reference to the day's market action, so users can't tell whether a trade was near the day's high, low, or middle. The fix is a TradingView-style market-data header row on every symbol card showing `O / H / L / C` plus absolute and percent change from the prior close. Yahoo's v8 endpoint already returns all five OHLCV fields in the same call the backend makes today — the backend just throws four of them away before inserting. Phase 7 is therefore three small changes in the backend (keep what Yahoo already gives us, persist it, expose it) plus one new rendering layer in the frontend (read it, display it).

The phase is deliberately additive end-to-end. No existing schema column is renamed. `close_price` stays the canonical close so every existing reader keeps working. The `daily_prices` table gains four nullable columns via `ALTER TABLE ADD COLUMN`, idempotent and migration-version-free. Existing rows keep `open / high / low / volume = NULL` and the UI falls back to `—` when any field is missing — a quiet, progressive upgrade. An opt-in `tools/backfill_ohlc.py` performs a one-shot eager rebuild for users who want complete history immediately.

Two files change in the Python backend: `src/db.py` for the schema migration, and `server.py` + `backfill_prices.py` for the Yahoo parse extension and the extended `/api/history` responses. One file changes in the frontend: `dashboard.html` gains a `fetchSymbolOHLC` helper and a new `buildOHLCVHeaderRow` renderer wired into `renderActionSymbolSection` and `renderHoldSymbolSection`. One new file is created: `tools/backfill_ohlc.py`. Zero new dependencies — `shutil`, `sqlite3`, `urllib`, `datetime`, `json` are all stdlib.

The design principles that govern every choice:

- **Additive only.** No rename, no drop, no column-type change. Old readers of `close_price` keep working with zero change.
- **Idempotent migration.** Running `init_db()` twice (three, ten times) on the same database is a no-op after the first pass. No version table, no separate runner.
- **Lazy default, eager opt-in.** Existing rows don't refetch unless the user explicitly asks.
- **Memoize in the frontend.** Fetch once per `(symbol, date)` per page lifetime. Panel reopens, filter changes, re-renders — never trigger a second Yahoo round-trip.
- **Cross-device compliance.** No `var()` in SVG presentation attributes, hex literals only where color matters.

## Architecture

### Data flow — render a Symbol_Card with OHLCV header

```mermaid
sequenceDiagram
    participant User
    participant Panel as Day_Exploration_Panel
    participant Card as Symbol_Card renderer
    participant Fetch as fetchSymbolOHLC
    participant Cache as memo Map<sym|date, Promise>
    participant Server as /api/history/{SYM}
    participant DB as daily_prices
    participant Yahoo as Yahoo v8 chart

    User->>Panel: openDayDetail('2024-03-15')
    Panel->>Card: renderActionSymbolSection(symData)
    Card->>Card: emit placeholder OHLCV row ("Loading…")
    Card->>Fetch: fetchSymbolOHLC('AAPL', '2024-03-15')
    Fetch->>Cache: get('AAPL|2024-03-15')
    alt cache miss
        Fetch->>Server: GET /api/history/AAPL?from=2024-03-05&to=2024-03-15
        Server->>DB: SELECT symbol,date,close_price,open,high,low,volume
        alt range fully cached
            DB-->>Server: rows[]
        else range has gaps
            Server->>Yahoo: GET /v8/finance/chart/AAPL?period1=...&period2=...
            Yahoo-->>Server: {indicators.quote[0]: {open,high,low,close,volume}}
            Server->>DB: INSERT OR IGNORE (symbol,date,close_price,open,high,low,volume,fetched_at)
            Server->>DB: SELECT * again to collect merged cached + fresh rows
            DB-->>Server: rows[]
        end
        Server-->>Fetch: { prices: [{date, open, high, low, close_price, volume}, ...] }
        Fetch->>Fetch: walk prices[] backward from target date, find priorClose
        Fetch->>Cache: set('AAPL|2024-03-15', resolvedPromise)
    end
    Fetch-->>Card: { open, high, low, close, volume, priorClose }
    Card->>Card: replace placeholder with OHLCV_Header_Row in place
```

### Schema migration shape

```
Before Phase 7:
┌─────────────────┐
│ daily_prices    │
├─────────────────┤
│ id (PK)         │
│ symbol          │
│ date            │
│ close_price     │  ← the only market-data column
│ fetched_at      │
└─────────────────┘

After Phase 7 (four additive columns):
┌─────────────────┐
│ daily_prices    │
├─────────────────┤
│ id (PK)         │
│ symbol          │
│ date            │
│ close_price     │  ← unchanged, canonical close
│ open    (NEW)   │
│ high    (NEW)   │
│ low     (NEW)   │
│ volume  (NEW)   │
│ fetched_at      │
└─────────────────┘

Migration runs on every init_db() via idempotent ADD COLUMN:
for col, decl in [('open', 'REAL'), ('high', 'REAL'),
                  ('low', 'REAL'), ('volume', 'INTEGER')]:
    if col not in existing_cols:  # from PRAGMA table_info
        conn.execute(f"ALTER TABLE daily_prices ADD COLUMN {col} {decl}")
```

### Existing-row compatibility matrix

| Row state after upgrade | `close_price` | OHLV cols | UI behavior |
|---|---|---|---|
| Pre-Phase-7 row, not yet refetched | non-null | NULL | OHLCV_Header_Row shows `O —  H —  L —  C 142.96  ±…` |
| Pre-Phase-7 row, refetched via import | non-null | non-null | Full `O N.NN  H N.NN  L N.NN  C N.NN  ±N.NN (±N.NN%)` |
| New row inserted after Phase 7 ships | non-null | non-null | Full OHLCV row rendered |
| New row with Yahoo partial (e.g. missing volume) | non-null | some NULL | Per-field `—` placeholder for missing ones only |
| No row at all (never fetched) | — | — | Fetch fires, row is created, Card renders |

## Components and Interfaces

### 1. Schema Migration — `src/db.py`

Add an idempotent `ALTER TABLE ADD COLUMN` block immediately after the existing `CREATE TABLE IF NOT EXISTS daily_prices` / index block in the schema-init sequence. The existing `SCHEMA` string in `src/db.py` stays unchanged for any brand-new database (CREATE TABLE handles a fresh install), but an idempotent Python-side migration handles existing databases.

**Implementation** (replaces the current end-of-`init_db()` body after `conn.executescript(SCHEMA)`):

```python
# Phase 7 — additive OHLCV columns. Idempotent: reads existing table_info,
# adds only missing columns, no-ops on a second run. No version tracking.
_OHLCV_COLS = (
    ('open',   'REAL'),
    ('high',   'REAL'),
    ('low',    'REAL'),
    ('volume', 'INTEGER'),
)
existing = {row['name'] for row in conn.execute("PRAGMA table_info(daily_prices)")}
for col, decl in _OHLCV_COLS:
    if col not in existing:
        conn.execute(f"ALTER TABLE daily_prices ADD COLUMN {col} {decl}")
conn.commit()
```

Why not put the new columns in the `CREATE TABLE IF NOT EXISTS` inside `SCHEMA`? Because SQLite honors the first `CREATE TABLE` for a given name — if the table already exists, `CREATE TABLE IF NOT EXISTS` silently skips and the new columns never land. The `ALTER TABLE ADD COLUMN` path is the only way to upgrade an existing database without a separate migration runner, and it's also safe for a brand-new database (the `existing` set is missing all four columns, so all four `ALTER`s fire).

**Alternative considered and rejected:** introducing a `schema_versions` table and tracking migration numbers. Overkill for one phase; every existing table in this repo was created via `CREATE TABLE IF NOT EXISTS` and no versioning exists anywhere else. Adding one now for four nullable columns would set a precedent the project doesn't want.

### 2. Backfill Script Extension — `backfill_prices.py`

Two targeted edits:

**Edit 1 — `fetch_prices_from_yahoo` yields five-tuples**:

```python
# Before (line ~142):
#     closes = result[0]["indicators"]["quote"][0]["close"]
#     prices = []
#     for ts, close in zip(timestamps, closes):
#         if close is not None:
#             d = datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d')
#             prices.append((d, close))
#     return prices

# After:
quote = result[0]["indicators"]["quote"][0]
opens   = quote.get("open",   [])
highs   = quote.get("high",   [])
lows    = quote.get("low",    [])
closes  = quote.get("close",  [])
vols    = quote.get("volume", [])
prices = []
for i, ts in enumerate(timestamps):
    close = closes[i] if i < len(closes) else None
    if close is None:                                # skip rows with no close
        continue
    o = opens[i]  if i < len(opens)  else None
    h = highs[i]  if i < len(highs)  else None
    lo = lows[i]  if i < len(lows)   else None
    v = vols[i]   if i < len(vols)   else None
    d = datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d')
    prices.append((d, o, h, lo, close, v))
return prices
```

Defensive `.get(..., [])` handles the edge case where Yahoo returns a malformed response missing one of the sub-arrays (rare, but we've seen it for thinly-traded tickers). Length checks protect against arrays of different lengths within a single response.

**Edit 2 — `backfill_symbol` INSERT statement**:

```python
# Before (line ~192):
#     cur = conn.execute(
#         "INSERT OR IGNORE INTO daily_prices "
#         "(symbol, date, close_price, fetched_at) VALUES (?, ?, ?, ?)",
#         (symbol, date_str, close_price,
#          datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
#     )

# After:
cur = conn.execute(
    "INSERT OR IGNORE INTO daily_prices "
    "(symbol, date, close_price, open, high, low, volume, fetched_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    (symbol, date_str, close_price, o, h, lo, v,
     datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
)
```

The unpacking loop `for date_str, close_price in prices:` becomes `for date_str, o, h, lo, close_price, v in prices:`. `INSERT OR IGNORE` semantics are preserved — if the `(symbol, date)` row already exists, we skip (per Requirement 2.5 — incremental backfill does not update existing rows).

### 3. OHLC Rebuild Script — `tools/backfill_ohlc.py` (new file)

Single-purpose CLI that performs the Eager_Migration. Same Yahoo parse logic as the extended `backfill_prices.py`, but an `UPDATE` instead of `INSERT`, and targets only rows with at least one NULL OHLCV field.

**File shape** (~180 lines total, roughly half reuses existing helpers):

```python
#!/usr/bin/env python3
"""
Rebuild OHLCV for already-cached dates that are missing open/high/low/volume.

Targets every daily_prices row where any of open, high, low, volume is NULL,
re-fetches the full OHLCV from Yahoo, and writes it back via UPDATE
(close_price is preserved — we never overwrite a cached close on this path).

Usage:
  python tools/backfill_ohlc.py              # rebuild every incomplete symbol
  python tools/backfill_ohlc.py --symbol AAPL   # single symbol
  python tools/backfill_ohlc.py --dry-run    # show what would be rewritten
"""
import argparse, os, sqlite3, sys, time, urllib.parse
from datetime import datetime

# Reuse the backfill helpers — the parse logic is identical after edit 1 above.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
from backfill_prices import fetch_prices_from_yahoo, yahoo_symbol

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH  = os.path.join(BASE_DIR, "trades.db")

def incomplete_rows(conn, symbol=None):
    """Returns dict { symbol: [sorted dates] } for rows with any NULL OHLCV."""
    q = ("SELECT symbol, date FROM daily_prices "
         "WHERE open IS NULL OR high IS NULL OR low IS NULL OR volume IS NULL")
    params = ()
    if symbol:
        q += " AND symbol = ?"
        params = (symbol,)
    q += " ORDER BY symbol, date"
    by_sym = {}
    for row in conn.execute(q, params):
        by_sym.setdefault(row[0], []).append(row[1])
    return by_sym

def rebuild_symbol(conn, symbol, dates, dry_run=False):
    """Chunks dates into ≤180-day windows (matching backfill_prices), fetches,
    UPDATEs each matched row. Returns (updated, errors)."""
    # chunk as backfill_prices does; omitted here for brevity — same pattern
    updated, errors = 0, 0
    date_set = set(dates)
    chunks = _chunk_by_range(dates, days=180)
    for start, end in chunks:
        try:
            prices = fetch_prices_from_yahoo(symbol, start, end)  # now yields 5-tuples
        except Exception as e:
            errors += 1
            print(f"  {symbol}: fetch failed for {start}..{end}: {e}")
            continue
        for d, o, h, lo, close, v in prices:
            if d not in date_set:
                continue
            if dry_run:
                updated += 1
                continue
            cur = conn.execute(
                "UPDATE daily_prices SET open=?, high=?, low=?, volume=? "
                "WHERE symbol=? AND date=? AND (open IS NULL OR high IS NULL "
                "OR low IS NULL OR volume IS NULL)",
                (o, h, lo, v, symbol, d)
            )
            updated += cur.rowcount
        time.sleep(0.5)  # same rate-limit as backfill_prices
    return updated, errors

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--symbol', help='limit to one symbol')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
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
    print(f"{verb} OHLCV for {total_symbols} symbols, {total_updated} dates "
          f"({total_errors} errors)")
    conn.close()

if __name__ == '__main__':
    main()
```

The `UPDATE ... WHERE ... (open IS NULL OR ...)` clause protects against a race where another writer populated the OHLCV between our SELECT and our UPDATE — if the row was already filled by the time we get to it, the UPDATE matches zero rows and `rowcount` is 0.

### 4. History Endpoint Extension — `server.py`

Two targeted edits in `_proxy_history` and its helpers:

**Edit 1 — cache SELECT includes new columns**:

```python
# Before (line ~339 and ~374):
#     "SELECT close_price FROM daily_prices WHERE symbol=? AND date=?"

# After:
"SELECT close_price, open, high, low, volume FROM daily_prices "
"WHERE symbol=? AND date=?"
```

Similarly the nearest-prior fallback SQL at line ~385 and the range SELECTs at lines ~406 and ~463.

**Edit 2 — INSERT statement at lines ~367 and ~453 extends to write all five fields**:

```python
conn.execute(
    "INSERT OR IGNORE INTO daily_prices "
    "(symbol, date, close_price, open, high, low, volume) "
    "VALUES (?, ?, ?, ?, ?, ?, ?)",
    (symbol, d, close, o, h, lo, v)
)
```

The Yahoo parse inside `_proxy_history` (currently extracts `close` only from `result[0]["indicators"]["quote"][0]["close"]`) is updated to pluck all five fields from `result[0]["indicators"]["quote"][0]`, matching the `backfill_prices.py` parse exactly. To avoid duplication, we factor the parse into a shared helper:

**New shared helper in `server.py`** (after existing imports, before the request handler class):

```python
def _parse_yahoo_ohlcv(result_obj):
    """Extract (date_str, open, high, low, close, volume) tuples from a
    Yahoo v8 /chart response. Skips dates with null close. Defensive against
    missing sub-arrays. Used by both /api/history paths so the parse is
    identical to backfill_prices.py's extended version."""
    timestamps = result_obj[0].get("timestamp") or []
    quote      = result_obj[0].get("indicators", {}).get("quote", [{}])[0]
    opens  = quote.get("open",   [])
    highs  = quote.get("high",   [])
    lows   = quote.get("low",    [])
    closes = quote.get("close",  [])
    vols   = quote.get("volume", [])
    out = []
    for i, ts in enumerate(timestamps):
        close = closes[i] if i < len(closes) else None
        if close is None:
            continue
        o  = opens[i]  if i < len(opens)  else None
        h  = highs[i]  if i < len(highs)  else None
        lo = lows[i]   if i < len(lows)   else None
        v  = vols[i]   if i < len(vols)   else None
        d  = datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d')
        out.append((d, o, h, lo, close, v))
    return out
```

`backfill_prices.py` can then `from server import _parse_yahoo_ohlcv` if we want — but more likely (to keep the backfill module standalone for the CLI use case) we'll just duplicate the 15-line helper. Duplication here is cheaper than import gymnastics for the CLI invocation path.

**Response shape edits** (single-day and range):

```python
# Single-day response (_proxy_history when ?date= mode):
self.send_json({
    "symbol":      symbol,
    "date":        date_str,
    "close_price": row['close_price'],
    "open":        row['open'],   # NEW
    "high":        row['high'],   # NEW
    "low":         row['low'],    # NEW
    "volume":      row['volume'], # NEW
    "cached":      cached_flag,
})

# Range response (_proxy_history when ?from=&to= mode):
return [{
    "date":        r['date'],
    "close_price": r['close_price'],
    "open":        r['open'],   # NEW
    "high":        r['high'],   # NEW
    "low":         r['low'],    # NEW
    "volume":      r['volume'], # NEW
} for r in rows]
```

Old clients that destructure `{ date, close_price }` from each element keep working — the extra keys are ignored.

**`_EXECUTE_ALLOW` regex extension**:

```python
# Before:
r'|INSERT\s+OR\s+IGNORE\s+INTO\s+daily_prices\b'

# After (same match; the column list is inside the SQL body, not the prefix
# we allowlist, so the regex remains valid and the new 7-column INSERT is
# automatically permitted):
# — no change needed here. The regex only inspects the statement prefix. —
```

However, the new `UPDATE daily_prices SET open=?, high=?, low=?, volume=? WHERE ...` used by the OHLC_Rebuild_Script is **not** currently in the allowlist. Add:

```python
r'|UPDATE\s+daily_prices\b'   # Phase 7 — OHLC_Rebuild_Script + future OHLC edits
```

Note: the OHLC_Rebuild_Script executes directly via `sqlite3.connect(DB_PATH)`, not via `/api/db`, so technically this allowlist extension isn't strictly required for Phase 7 itself. We add it anyway so future frontend-driven OHLC updates (e.g. manual correction of a bad price) have the regex already in place.

### 5. Frontend Fetch Helper — `dashboard.html`

Module-level helper, placed near the existing `historicalPriceCache` / `fetchHistoricalPrices` region for discoverability.

```javascript
// ───────────────────────────────────────────────────────────────────────
// OHLCV fetch + memoization (Phase 7 / design 5.)
// Memo keyed by `${symbol}|${date}` so repeated renders (filter change,
// panel reopen) never re-fetch. Returned shape:
//   { open, high, low, close, volume, priorClose } or null
// ───────────────────────────────────────────────────────────────────────
const _ohlcMemo = new Map();

function fetchSymbolOHLC(symbol, date) {
  if (!symbol || !date || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return Promise.resolve(null);
  const key = symbol + '|' + date;
  if (_ohlcMemo.has(key)) return _ohlcMemo.get(key);

  // Fetch a 10-day lookback so the prior trading day is always in range
  // (covers weekends + up to a 3-day holiday weekend comfortably).
  const from = _shiftIsoDate(date, -10);
  const url = '/api/history/' + encodeURIComponent(symbol) +
              '?from=' + from + '&to=' + date;

  const promise = fetch(url)
    .then(r => r.ok ? r.json() : null)
    .then(body => {
      if (!body || !Array.isArray(body.prices) || body.prices.length === 0) return null;
      const sorted = [...body.prices].sort((a, b) => a.date.localeCompare(b.date));
      const idx = sorted.findIndex(p => p.date === date);
      if (idx < 0) return null;
      const row = sorted[idx];
      if (row.close_price == null) return null;

      // Walk backward for the most recent strictly-prior non-null close.
      let priorClose = null;
      for (let i = idx - 1; i >= 0; i--) {
        if (sorted[i].close_price != null) {
          priorClose = sorted[i].close_price;
          break;
        }
      }
      return {
        open:       row.open,
        high:       row.high,
        low:        row.low,
        close:      row.close_price,
        volume:     row.volume,
        priorClose: priorClose,
      };
    })
    .catch(() => null);

  _ohlcMemo.set(key, promise);
  return promise;
}

// Shift a YYYY-MM-DD string by `days` (can be negative). Uses UTC math to
// avoid DST / timezone artifacts.
function _shiftIsoDate(iso, days) {
  const d = new Date(iso + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
```

The memo intentionally stores the Promise (not the resolved value) so two Symbol_Cards rendering concurrently for the same `(symbol, date)` — which happens in narrow-viewport layouts where a symbol appears both in Day Exploration and in the Explore panel — share the same in-flight fetch.

### 6. OHLCV Header Row Rendering — `dashboard.html`

Three pieces:

**Piece 1 — `buildOHLCVHeaderRow(ohlc)` HTML helper**. Pure function, no DOM writes, no fetch. Receives the resolved shape from `fetchSymbolOHLC` (or `null`) and returns an HTML string.

```javascript
// Build the OHLCV_Header_Row HTML. Returns an empty string when the card
// should render without the row (no data, or close is null). Pure function.
// Design 6.
function buildOHLCVHeaderRow(ohlc) {
  if (!ohlc || ohlc.close == null) return '';

  const fmt = v => (v == null ? '—' : Number(v).toFixed(2));
  const O = fmt(ohlc.open), H = fmt(ohlc.high), L = fmt(ohlc.low), C = fmt(ohlc.close);

  // Change display: absolute + percent vs priorClose.
  let changeHtml = '<span class="ohlc-change neu">—</span>';
  if (ohlc.priorClose != null && ohlc.priorClose !== 0) {
    const abs = ohlc.close - ohlc.priorClose;
    const pct = (abs / ohlc.priorClose) * 100;
    const cls = Math.abs(abs) < 0.005 ? 'neu' : (abs > 0 ? 'pos' : 'neg');
    const sign = abs > 0 ? '+' : (abs < 0 ? '\u2212' : '+');
    const absAbs = Math.abs(abs).toFixed(2);
    const absPct = Math.abs(pct).toFixed(2);
    changeHtml =
      '<span class="ohlc-change ' + cls + '">' +
        sign + absAbs + ' (' + sign + absPct + '%)' +
      '</span>';
  }

  return (
    '<div class="ohlcv-header">' +
      '<span class="ohlc-pair"><span class="ohlc-lbl">O</span>' + O + '</span>' +
      '<span class="ohlc-pair"><span class="ohlc-lbl">H</span>' + H + '</span>' +
      '<span class="ohlc-pair"><span class="ohlc-lbl">L</span>' + L + '</span>' +
      '<span class="ohlc-pair"><span class="ohlc-lbl">C</span>' + C + '</span>' +
      changeHtml +
    '</div>'
  );
}
```

The Unicode minus `\u2212` (`−`) is used intentionally instead of ASCII `-` so the sign aligns visually with `+` at the same x-height (matches TradingView).

**Piece 2 — CSS additions** (near the existing `.dd-sym-header` block):

```css
/* Phase 7 / OHLCV_Header_Row — TradingView-style market-data row. Hex
   literals only; no var() in SVG attrs per cross-device rule. */
.ohlcv-header{
  display:flex; align-items:center; gap:14px;
  padding:4px 0 6px 0;
  font-size:12px; font-variant-numeric:tabular-nums;
  color:#1f2937;                                      /* primary text */
  border-bottom:1px solid var(--border);              /* var() is safe in CSS rule — not an SVG attr */
  margin-bottom:6px;
}
.ohlc-pair{display:inline-flex; align-items:baseline; gap:4px;}
.ohlc-lbl{color:#9ca3af; font-size:10px; font-weight:600; letter-spacing:.05em;}
.ohlc-change{font-weight:600; margin-left:auto;}       /* rightmost — the ONE margin-left:auto in this row */
.ohlc-change.pos{color:#15803d;}
.ohlc-change.neg{color:#b91c1c;}
.ohlc-change.neu{color:#6b7280;}

/* Placeholder state while fetch is in flight. */
.ohlcv-header.loading{color:#9ca3af; font-style:italic;}
.ohlcv-header.loading .ohlc-pair,
.ohlcv-header.loading .ohlc-change{display:none;}
.ohlcv-header.loading::before{content:'Loading…';}
```

One `margin-left:auto` in the row (on `.ohlc-change`), consistent with the cross-device-compatibility steering rule that forbids stacking multiple `margin-left:auto` children in a single flex container.

**Piece 3 — Wire into both Symbol_Card renderers**.

```javascript
// renderActionSymbolSection — existing signature unchanged:
function renderActionSymbolSection(symData) {
  const { symbol, action, trades, delta, dateStr } = symData;
  // ...existing prelude unchanged...

  let html = '<div class="dd-sym-section">';
  // NEW — placeholder OHLCV header; populated asynchronously below.
  html += '<div class="ohlcv-header loading" data-ohlc-sym="' + symbol +
          '" data-ohlc-date="' + dateStr + '"></div>';
  html += '<div class="dd-sym-header">';
  // ...rest unchanged...
  return html;
}

// renderHoldSymbolSection — same placeholder insertion, same data-attrs.
```

The `dateStr` is the Day_Exploration panel's active date — already in scope as `currentDayDetailDate` at the render call sites, plumbed through `symData.dateStr` so renderers stay pure.

**Piece 4 — Post-render async populator** (called from the same place existing async content like sparklines is triggered):

```javascript
// After inserting the Day_Exploration_Panel HTML into the DOM, kick the
// OHLCV fetch + swap for every placeholder. Pattern mirrors the existing
// sparkline post-render population.
async function populateOHLCVHeaders(root) {
  const placeholders = root.querySelectorAll('.ohlcv-header.loading');
  await Promise.allSettled([...placeholders].map(async (el) => {
    const sym  = el.dataset.ohlcSym;
    const date = el.dataset.ohlcDate;
    const ohlc = await fetchSymbolOHLC(sym, date);
    // Guard against the panel closing mid-fetch.
    if (!el.isConnected) return;
    const html = buildOHLCVHeaderRow(ohlc);
    if (html) {
      el.outerHTML = html;                             // replace in place
    } else {
      el.remove();                                     // no data → collapse
    }
  }));
}
```

Called from `openDayDetail` right after the DOM is painted:

```javascript
// ...existing openDayDetail body builds symbolsEl.innerHTML...
populateOHLCVHeaders(document.getElementById('day-detail-symbols'));
```

## Data Structures

### `_ohlcMemo`

Module-level `Map<string, Promise<OHLC | null>>` where key is `${symbol}|${date}`. Never purged during a page lifetime — the key space is bounded by (number of distinct symbols traded) × (number of distinct dates viewed), which even for heavy users is ≤ a few thousand entries over a session.

### OHLC resolved shape

```javascript
{
  open:       number | null,   // e.g. 142.80
  high:       number | null,   // e.g. 143.33
  low:        number | null,   // e.g. 138.93
  close:      number,          // never null when the shape is returned
  volume:     number | null,   // e.g. 92388100
  priorClose: number | null,   // most recent strictly-prior non-null close
}
```

Or `null` when the fetch failed, returned no data, or returned a row with NULL close.

### `daily_prices` schema (after Phase 7)

```sql
CREATE TABLE daily_prices (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol      TEXT NOT NULL,
  date        TEXT NOT NULL,
  close_price REAL,
  open        REAL,      -- NEW
  high        REAL,      -- NEW
  low         REAL,      -- NEW
  volume      INTEGER,   -- NEW
  fetched_at  TEXT,
  UNIQUE(symbol, date)
);
CREATE INDEX idx_dp_symbol_date ON daily_prices(symbol, date);
```

## Edge Cases Catalog

Enumerated from every `IF / WHERE / WHEN` in Requirements 1-9.

| # | Condition | Behavior |
|---|---|---|
| 1 | Schema migration runs on a fresh install | `CREATE TABLE` already made the four new columns (via the updated `SCHEMA` string); `existing` set already contains them; all four `ADD COLUMN`s short-circuit |
| 2 | Schema migration runs on an existing Phase-6-era database | The four new columns are missing; all four `ADD COLUMN`s fire; existing rows gain NULL values for the new columns |
| 3 | Schema migration runs twice in the same session | Second run's `existing` set contains all new columns; zero `ADD COLUMN`s fire |
| 4 | Yahoo returns partial response (e.g. `low` array shorter than `timestamp` array) | `len()` guards skip the missing entries as NULL; the row is still inserted with the available fields populated |
| 5 | Yahoo returns `null` for a single field (e.g. volume unknown on a holiday half-day) | That field lands as NULL in the database; other fields populate normally |
| 6 | Yahoo returns `null` for `close` on a date | Row is skipped entirely (Requirement 2.3, unchanged from today) |
| 7 | Backfill script encounters a row with close but NULL OHLV (pre-Phase-7 row) during an incremental run | `INSERT OR IGNORE` skips it (Requirement 2.5); the eager rebuild script is the path to repopulate |
| 8 | OHLC_Rebuild_Script run against a fully-populated database | `incomplete_rows()` returns an empty dict; script prints "No rows need OHLCV rebuild." and exits |
| 9 | OHLC_Rebuild_Script interrupted mid-run (Ctrl-C) | Each symbol's UPDATE runs inside the outer loop which commits after each symbol; partial progress is preserved |
| 10 | `/api/history` single-date mode on a row with NULL OHLV | Response includes `open: null, high: null, low: null, volume: null` alongside the non-null `close_price` |
| 11 | `/api/history` range mode on a mix of populated and NULL rows | Each element in `prices` independently reflects its row's state |
| 12 | Frontend `fetchSymbolOHLC` called for a symbol the user has never cached | `/api/history` triggers a Yahoo fetch, writes the full OHLCV tuple, returns the populated range; memo caches the resolved shape |
| 13 | Frontend `fetchSymbolOHLC` called twice for the same `(symbol, date)` | Second call returns the existing Promise from the memo without a new fetch |
| 14 | Frontend `fetchSymbolOHLC` called with invalid date string | Returns `Promise.resolve(null)` without hitting the network |
| 15 | Day Exploration panel closes while a fetch is in flight | `populateOHLCVHeaders` check on `el.isConnected` short-circuits the DOM swap; the memo keeps the resolved shape for a later reopen |
| 16 | User views a date in the future (hypothetical calendar navigation) | Yahoo returns no data for future dates; `fetchSymbolOHLC` resolves to `null`; OHLCV_Header_Row is omitted |
| 17 | User views today's date during market hours | Yahoo returns today's row with current close ("real-time" close is the last trade price); header row renders normally, will refresh on the next panel reopen via memo (which is stale but acceptable — the phase scope does not include live refresh) |
| 18 | User views a symbol whose `priorClose` falls outside the 10-day lookback (e.g. after a very long suspension) | `priorClose` resolves to `null`; Change_Display renders as `—`; the rest of the header renders normally |
| 19 | Existing consumers of `/api/history` (period-performance, benchmark-comparison) | Continue to read `close_price` unchanged; the new fields are additive and simply ignored |
| 20 | Very narrow viewport (<720px) showing an OHLCV header | `flex-wrap:wrap` on `.ohlcv-header` (if needed) lets the row break; the `margin-left:auto` on `.ohlc-change` keeps it rightmost on its line |

## Testing Strategy

### Property-based testing applicability

PBT fits cleanly on two narrow pieces:

- **P1 — `_parse_yahoo_ohlcv` handles partial / misaligned arrays.** Generator: random `timestamp[]` length + random-length `open`/`high`/`low`/`close`/`volume` sub-arrays with random nulls. Invariant: no IndexError; output length ≤ min(timestamps, closes) and each output tuple has non-null close.
- **P2 — `fetchSymbolOHLC` memoization is stable.** Generator: random sequence of (symbol, date) pairs. Invariant: for any two calls with the same (symbol, date), the returned Promise is identical by reference.

Everything else is CSS, SQL, or I/O — example-based tests are a better fit.

### Unit tests (example-based)

| Test | Validates |
|---|---|
| `init_db()` on a fresh DB creates all 8 columns in `daily_prices` | Req 1.1, 1.5 |
| `init_db()` on a DB with only the pre-Phase-7 columns adds the four new ones | Req 1.2, 1.3 |
| `init_db()` on an already-migrated DB is a no-op (no errors, no duplicate columns) | Req 1.2, 1.6 |
| Backfill script after Phase 7 writes rows with populated OHLCV from a mocked Yahoo response | Req 2.1, 2.2, 2.4 |
| Backfill script skips a date with `close: null` in the Yahoo response | Req 2.3 |
| Backfill script with `INSERT OR IGNORE` on an existing date does not update OHLV | Req 2.5 |
| OHLC_Rebuild_Script `incomplete_rows` returns only rows with at least one NULL OHLV column | Req 3.2 |
| OHLC_Rebuild_Script `--dry-run` does not execute the UPDATE | Req 3.5 |
| `_parse_yahoo_ohlcv` on a minimal response with all five sub-arrays present yields correct tuples | Req 2.1 |
| `_parse_yahoo_ohlcv` on a response missing the `volume` sub-array sets volume to null | Req 2.2 edge |
| `/api/history/{SYM}?date=` returns the new keys (`open`, `high`, `low`, `volume`) on a populated row | Req 4.1 |
| `/api/history/{SYM}?date=` returns NULL for OHLV on a pre-migration row | Req 4.1 edge |
| `/api/history/{SYM}?from=&to=` returns the new keys in each `prices[]` element | Req 4.2 |
| `fetchSymbolOHLC` returns the same Promise instance on a repeat call | Req 5.2 |
| `fetchSymbolOHLC` resolves to null on an invalid date string | Req 5.6 |
| `fetchSymbolOHLC` walks backward to find priorClose across a weekend | Req 5.3 |
| `buildOHLCVHeaderRow(null)` returns an empty string | Req 6.7 |
| `buildOHLCVHeaderRow({close: 100, priorClose: null, open: null, ...})` renders with `—` placeholders where appropriate | Req 6.5, 6.6 |
| `buildOHLCVHeaderRow` applies `pos` / `neg` / `neu` classes correctly | Req 6.3, 6.4 |

### Browser manual checklist

| Check | Requirement |
|---|---|
| Open Day Exploration on a date — each Symbol_Card shows a "Loading…" placeholder briefly, then the full OHLCV row | 7.1, 7.2 |
| OHLCV row shows the correct O / H / L / C for a known date (cross-reference against TradingView for one symbol) | 6.2 |
| OHLCV row shows `+1.52 (+1.07%)` in green for an up day | 6.3 |
| OHLCV row shows `−2.10 (−1.47%)` in red for a down day using the Unicode minus | 6.3 |
| OHLCV row shows `+0.00 (+0.00%)` in muted color on a perfectly flat day | 6.4 |
| Reopen the same day — the header appears instantly from memo, no network flicker | 5.2 |
| On a pre-Phase-7-era cached date, O/H/L/V all show `—` and only C + change are populated | 6.5 |
| On a brand-new cached date (triggered by opening a day not previously opened), all fields populate | 4.3 |
| Narrow viewport (<720px) — the OHLCV row wraps cleanly, change stays rightmost | 9.5, catalog #20 |
| macOS Chrome and Windows Chrome render the row identically | 9.5 |

## Performance Considerations

- **Schema migration**: runs once per `init_db()`. Each `ALTER TABLE ADD COLUMN` on a table with N rows is O(1) in SQLite (it just records the new column in sqlite_schema, doesn't touch existing rows). For a 10k-row `daily_prices` table, migration completes in single-digit ms.
- **Yahoo parse**: four extra array lookups per date. Unmeasurable.
- **`/api/history` response size**: four extra fields per date. For a 90-day range, that's roughly +3.6 KB of JSON per symbol — well below network cost thresholds.
- **Frontend memo**: Map lookups are O(1). The memo never grows beyond the symbol × date space the user has actually viewed; a session with 20 distinct symbols and 30 distinct dates is 600 entries — trivial.
- **Post-render population**: `populateOHLCVHeaders` fires one fetch per visible Symbol_Card. For a typical Day Exploration open with 5-15 cards, that's 5-15 parallel fetches, all memoized after first hit. Subsequent reopens are free.
- **Eager rebuild**: `tools/backfill_ohlc.py` on a 10k-row `daily_prices` typically covers a few hundred distinct `(symbol, earliest–latest date)` ranges. At ~0.5s rate-limit per chunk, full rebuild takes ~5-15 minutes depending on symbol count. Users run it once and forget.

## Rollout and Compatibility

- **No npm, no new Python packages.** `shutil`, `sqlite3`, `urllib`, `json`, `datetime`, `argparse` are all stdlib.
- **No breaking change for existing `daily_prices` readers.** Every consumer that reads `close_price` continues to read it unchanged. New consumers can opt in to OHLV by reading the new columns.
- **No breaking change for existing API clients.** The extended response shape is additive; old clients destructuring `{ date, close_price }` ignore the new fields.
- **No forced rebuild.** Users who never run `tools/backfill_ohlc.py` still get full OHLCV on every new date organically. Old dates remain close-only until their next refetch (which, with the current incremental backfill, is "never" — but that's exactly why we provide the opt-in eager script).
- **Rollback path**: Phase 7 can be rolled back by reverting the code commits. The schema additions are nullable so they're harmless to an older-code client; SQLite doesn't provide `DROP COLUMN` pre-3.35, so the columns themselves remain, but no reader ever touches them again.

## Deferred / Out of Scope

Explicitly deferred so future phases can pick them up without confusion:

- **Calendar heatmap OHLC tooltip** — hovering a calendar day would show `O/H/L/C` for the user's most-traded symbol of the day. Future polish phase.
- **Sparkline wick bands** — Phase 5 sparklines currently render close-only lines. With OHLC we could add faint wick-low / wick-high bands so tight lines with huge wicks look different. Future visualization phase.
- **Retroactive stop-loss hit analysis** — given `stop_loss` on a position and daily lows throughout the hold period, compute "did the market hit my stop?" Future analytics phase.
- **Entry-vs-day-range execution quality** — for every buy/sell execution, compute `(execution_price − low) / (high − low)` to surface where in the day's range the trade landed. Future analytics phase.
- **Dividends / splits capture** — Yahoo's `v8/chart` response includes `events.dividends` and `events.splits`. Adding them requires a separate schema (events are per-symbol per-date like prices but the relationship is 1-to-many, unlike OHLCV's 1-to-1). Future phase.
- **Intraday bars** — Yahoo supports 1m / 5m / 15m / 1h intervals. Out of scope; daily OHLC is enough for journaling.
- **Live intraday OHLC refresh** — when the user views today during market hours, the cached OHLC is stale by the time the panel opens. Out of scope; phase does not include a live-refresh mechanism. Future phase if needed.
