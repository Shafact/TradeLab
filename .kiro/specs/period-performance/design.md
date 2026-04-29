# Design Document: Period Performance

## Overview

This design implements Phase 1 of the calendar/time-based performance system for TradeLab. The core problem: the current period filter only checks `open_date` against the selected window and shows all-time P&L for any matching position. This makes period-scoped performance evaluation meaningless.

The solution introduces a **hybrid P&L engine** that computes period-specific realized and unrealized P&L, a **daily_prices** SQLite table for historical price caching, new **server endpoints** for historical price retrieval, and **frontend enhancements** to display period-scoped columns, summary stats, daily deltas, and action/hold/flat day counts.

### Key Design Decisions

1. **Computation location**: The hybrid P&L engine runs in the frontend (JavaScript). Rationale: all position/trade data is already loaded via `data.js`, live prices are fetched client-side, and this avoids adding complex SQL or Python computation layers. Historical prices are fetched on-demand from the server and cached in `daily_prices`.

2. **Price at period boundaries**: Use closing price at period end date (mark-to-market), not today's price, for historical periods. For rolling windows ending today, use the existing live price. This is standard fund-reporting methodology.

3. **Period filter inclusion**: A position is included if it was open at any point during the period — `open_date <= period_end AND (close_date IS NULL OR close_date >= period_start)`. This replaces the current `open_date`-only filter.

4. **No new Python computation modules**: The hybrid P&L logic lives entirely in `dashboard.html` JavaScript. The only Python changes are the new `daily_prices` table schema (in `src/db.py`) and the historical price endpoint (in `server.py`).

## Architecture

### System Flow with Period Performance

```mermaid
sequenceDiagram
    participant User
    participant Dashboard as dashboard.html
    participant Server as server.py
    participant Yahoo as Yahoo Finance
    participant DB as trades.db

    User->>Dashboard: Select period filter
    Dashboard->>Dashboard: Filter positions by overlap (open_date/close_date vs period)
    Dashboard->>Dashboard: Identify symbols needing historical prices
    
    loop For each symbol+date needed
        Dashboard->>Server: GET /api/history/{SYMBOL}?date=YYYY-MM-DD
        Server->>DB: Check daily_prices cache
        alt Cache hit
            DB-->>Server: Return cached price
        else Cache miss
            Server->>Yahoo: GET /v8/finance/chart/{SYMBOL}?period1=...&period2=...
            Yahoo-->>Server: Historical OHLCV data
            Server->>DB: INSERT INTO daily_prices
            DB-->>Server: OK
        end
        Server-->>Dashboard: { price, date, cached }
    end
    
    Dashboard->>Dashboard: Compute hybrid P&L per position
    Dashboard->>Dashboard: Compute period summary stats
    Dashboard->>Dashboard: Compute daily deltas & day categorization
    Dashboard->>Dashboard: Render period-scoped table + sidebar
```

### Modified Components

| Component | Changes |
|---|---|
| `src/db.py` | Add `daily_prices` table to SCHEMA; add index |
| `server.py` | Add `GET /api/history/{SYMBOL}` endpoint with cache-through logic; update `_EXECUTE_ALLOW` regex for `daily_prices` |
| `dashboard.html` | New hybrid P&L engine; revised `applyFilters()` inclusion logic; period-scoped columns; period summary card; daily delta computation; day categorization counts |

### What Does NOT Change

- `data.js` generation — no new fields needed in the static export
- FIFO rebuild logic — `realized_pnl` per position remains the source of truth
- Import pipeline — no changes to importers
- Existing all-time summary — preserved when period is "Full Range"

## Components and Interfaces

### 1. Historical Price Cache (Python — `src/db.py`)

**Table**: `daily_prices`

```sql
CREATE TABLE IF NOT EXISTS daily_prices (
    symbol      TEXT NOT NULL,
    date        TEXT NOT NULL,   -- YYYY-MM-DD
    close_price REAL NOT NULL,
    fetched_at  TEXT DEFAULT (datetime('now')),
    UNIQUE(symbol, date)
);
CREATE INDEX IF NOT EXISTS idx_dp_symbol_date ON daily_prices(symbol, date);
```

Added to the existing `SCHEMA` string in `src/db.py`. The `UNIQUE(symbol, date)` constraint prevents duplicates. `INSERT OR IGNORE` is used for writes to handle race conditions gracefully.

### 2. Historical Price Endpoint (Python — `server.py`)

**Single date**: `GET /api/history/{SYMBOL}?date=YYYY-MM-DD`

Response: `{ "symbol": "AAPL", "date": "2024-03-15", "close_price": 172.62, "cached": true }`

**Date range**: `GET /api/history/{SYMBOL}?from=YYYY-MM-DD&to=YYYY-MM-DD`

Response: `{ "symbol": "AAPL", "prices": [{"date": "2024-03-15", "close_price": 172.62}, ...] }`

**Implementation**:

```python
def _proxy_history(self, symbol):
    """GET /api/history/{SYMBOL}?date=...  or  ?from=...&to=..."""
    params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
    db_path = os.path.join(BASE_DIR, "trades.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    if 'date' in params:
        date_str = params['date'][0]
        price = self._get_or_fetch_price(conn, symbol, date_str)
        conn.close()
        if price is None:
            self.err(f"price unavailable for {symbol} on {date_str}", 502)
        else:
            self.send_json({"symbol": symbol, "date": date_str,
                            "close_price": price, "cached": True})

    elif 'from' in params and 'to' in params:
        from_date = params['from'][0]
        to_date = params['to'][0]
        prices = self._get_range_prices(conn, symbol, from_date, to_date)
        conn.close()
        self.send_json({"symbol": symbol, "prices": prices})

    else:
        conn.close()
        self.err("date or from+to params required")
```

**Yahoo Finance historical query**: Uses the same v8 chart endpoint the proxy already uses, but with `period1` and `period2` (Unix timestamps) instead of `range=1d`:

```
https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&period1={unix_start}&period2={unix_end}
```

The response contains `chart.result[0].timestamp[]` and `chart.result[0].indicators.quote[0].close[]` arrays. The server extracts close prices, maps timestamps to dates, and bulk-inserts into `daily_prices`.

**Fallback logic**: If Yahoo Finance fails for a specific date, the server queries `daily_prices` for the nearest prior price within 5 calendar days:

```sql
SELECT close_price FROM daily_prices
WHERE symbol = ? AND date <= ? AND date >= date(?, '-5 days')
ORDER BY date DESC LIMIT 1
```

### 3. Hybrid P&L Engine (JavaScript — `dashboard.html`)

A new module of functions added to the `<script>` block in `dashboard.html`.

#### Core Function: `computePeriodPnl(position, periodStart, periodEnd, historicalPrices, livePrices)`

**Input**:
- `position` — a position object from `data.js` (with `.trades[]`, `.realized_pnl`, `.remaining_qty`, `.fifo_avg_buy_open`, `.open_date`, `.close_date`, `.status`)
- `periodStart` — ISO date string `YYYY-MM-DD`
- `periodEnd` — ISO date string `YYYY-MM-DD`
- `historicalPrices` — `{ "SYMBOL|YYYY-MM-DD": close_price }` lookup
- `livePrices` — existing `{ SYMBOL: { price, eod } }` cache

**Output**: `{ periodRealized, periodUnrealizedDelta, periodTotalPnl, priceUnavailable }`

**Logic by position category**:

| Category | Realized Component | Unrealized Component |
|---|---|---|
| Closed during period (close_date in [start, end]) | Sum of `realized_pnl` from sell trades within period | 0 (position is closed) |
| Partially closed during period | `realized_pnl` from sells within period | (endPrice − avgBuyOpen) × remainingQty |
| Open at both boundaries, no trades in period | 0 | (endPrice − startPrice) × remainingQty |
| Opened during period, still open at end | 0 | (endPrice − avgBuyPrice) × remainingQty |
| Closed before period start | Excluded by filter | Excluded by filter |

**Price resolution for `endPrice`**:
1. If `periodEnd` is today → use `livePrices[symbol].price`
2. Else → use `historicalPrices[symbol + '|' + periodEnd]`
3. If weekend/holiday → walk back up to 5 days to find nearest trading day price

**Price resolution for `startPrice`** (positions open at period start):
1. Use `historicalPrices[symbol + '|' + periodStart]`
2. If weekend/holiday → walk back up to 5 days

#### Realized P&L Within Period

For positions that have trades both before and during the period, we need per-trade realized P&L. The `trades[]` array on each position already has `realized_pnl` per execution (written by the FIFO pass). We sum `realized_pnl` for sell trades where `trade.date` falls within `[periodStart, periodEnd]`.

#### Historical Price Fetching

```javascript
async function fetchHistoricalPrices(symbols, dates) {
    // symbols: string[], dates: string[] (YYYY-MM-DD)
    // Returns: { "SYMBOL|DATE": close_price }
    const cache = {};
    const needed = []; // [{symbol, date}] pairs not in cache

    for (const sym of symbols) {
        for (const d of dates) {
            const key = sym + '|' + d;
            // Check in-memory cache first
            if (historicalPriceCache[key] !== undefined) {
                cache[key] = historicalPriceCache[key];
            } else {
                needed.push({ symbol: sym, date: d });
            }
        }
    }

    // Batch by symbol — use range endpoint when multiple dates per symbol
    const bySymbol = groupBy(needed, 'symbol');
    await Promise.allSettled(Object.entries(bySymbol).map(async ([sym, entries]) => {
        const dates = entries.map(e => e.date).sort();
        const url = `/api/history/${sym.replace(/\./g, '-')}?from=${dates[0]}&to=${dates[dates.length - 1]}`;
        const res = await fetch(url).then(r => r.json());
        if (res.prices) {
            for (const p of res.prices) {
                const key = sym + '|' + p.date;
                cache[key] = p.close_price;
                historicalPriceCache[key] = p.close_price;
            }
        }
    }));

    return cache;
}
```

`historicalPriceCache` is an in-memory JS object that persists for the page session, avoiding redundant server calls when the user switches between periods.

### 4. Period Filter Inclusion Logic (JavaScript — `dashboard.html`)

Replace the current `open_date`-only filter in `applyFilters()`:

**Current** (broken for period evaluation):
```javascript
if (from && d && d < from) return false;  // d = open_date
if (to   && d && d > to)   return false;
```

**New** (overlap-based):
```javascript
const openDate  = (p.open_date  || '').slice(0, 10);
const closeDate = (p.close_date || '').slice(0, 10);
if (from && closeDate && closeDate < from) return false;  // closed before period
if (to   && openDate  && openDate  > to)   return false;  // opened after period
```

This implements the standard interval overlap test: a position overlaps `[from, to]` if `open_date <= to AND (close_date IS NULL OR close_date >= from)`.

### 5. Period Summary Card (JavaScript — `dashboard.html`)

When a period is active (not "Full Range"), the sidebar summary card shows:

| Stat | Source |
|---|---|
| Period Total P&L | Sum of `periodTotalPnl` across all filtered positions |
| Period Realized | Sum of `periodRealized` |
| Period Unrealized Δ | Sum of `periodUnrealizedDelta` |
| Positions (realized) | Count of positions with non-zero `periodRealized` |
| Positions (unrealized) | Count of positions with non-zero `periodUnrealizedDelta` |
| Action Days | Count of unique dates with trades in period |
| Hold Days | Count of trading days with open positions but no trades |
| Flat Days | Count of trading days with no positions and no trades |

When period is "Full Range", the existing all-time summary renders unchanged.

### 6. Period-Scoped Table Columns (JavaScript — `dashboard.html`)

Two new columns added to the `COLUMNS` array, visible only when a period is active:

| Column ID | Header | Value |
|---|---|---|
| `period_pnl` | Period P&L | `periodTotalPnl` (realized + unrealized delta) |
| `period_unreal_delta` | Period Unrealized Δ | `periodUnrealizedDelta` |

These columns are hidden when `currentPeriod === 'all'`. They use the same badge styling (`badge-pos`, `badge-neg`, `badge-neu`) as the existing P&L column.

### 7. Daily P&L Delta Computation (JavaScript — `dashboard.html`)

```javascript
function computeDailyDeltas(positions, periodStart, periodEnd, historicalPrices, livePrices) {
    // Returns: [{ date, totalPnl, delta }]
    const tradingDays = getTradingDaysInRange(periodStart, periodEnd);
    const results = [];
    let prevTotalPnl = null;

    for (const day of tradingDays) {
        let dayTotal = 0;
        for (const pos of positions) {
            // Skip if position not active on this day
            if (pos.open_date.slice(0,10) > day) continue;
            if (pos.close_date && pos.close_date.slice(0,10) < day) continue;

            // Realized: sum of sell trade realized_pnl up to this day
            const realizedToDay = (pos.trades || [])
                .filter(t => t.side === 'sell' && t.date.slice(0,10) <= day
                          && t.date.slice(0,10) >= periodStart)
                .reduce((s, t) => s + (t.realized_pnl || 0), 0);

            // Unrealized: mark-to-market of remaining shares at this day's close
            const dayPrice = getPrice(pos.symbol, day, historicalPrices, livePrices);
            const refPrice = getReferencePrice(pos, periodStart, historicalPrices);
            const unrealized = dayPrice != null && refPrice != null
                ? (dayPrice - refPrice) * Math.abs(pos.remaining_qty || 0)
                : 0;

            dayTotal += realizedToDay + unrealized;
        }

        const delta = prevTotalPnl != null ? dayTotal - prevTotalPnl : dayTotal;
        results.push({ date: day, totalPnl: dayTotal, delta });
        prevTotalPnl = dayTotal;
    }
    return results;
}
```

`getTradingDaysInRange()` generates weekdays (Mon–Fri) in the range. Market holidays are not tracked (acceptable simplification for Phase 1 — a holiday with no price data simply reuses the prior day's price).

### 8. Trade Action Day Categorization (JavaScript — `dashboard.html`)

```javascript
function categorizeDays(positions, periodStart, periodEnd) {
    // Returns: { actionDays: number, holdDays: number, flatDays: number }
    const tradingDays = getTradingDaysInRange(periodStart, periodEnd);
    let actionDays = 0, holdDays = 0, flatDays = 0;

    // Collect all trade dates in period
    const tradeDates = new Set();
    for (const pos of positions) {
        for (const t of (pos.trades || [])) {
            const td = t.date.slice(0, 10);
            if (td >= periodStart && td <= periodEnd) tradeDates.add(td);
        }
    }

    for (const day of tradingDays) {
        if (tradeDates.has(day)) {
            actionDays++;
        } else {
            // Check if any position was open on this day
            const anyOpen = positions.some(pos => {
                const od = (pos.open_date || '').slice(0, 10);
                const cd = (pos.close_date || '').slice(0, 10);
                return od <= day && (!cd || cd >= day);
            });
            if (anyOpen) holdDays++;
            else flatDays++;
        }
    }

    return { actionDays, holdDays, flatDays };
}
```

Note: This categorizes at the portfolio level (across all symbols). The per-symbol categorization described in Requirement 7 is available by filtering positions to a single symbol before calling this function, but the summary display shows portfolio-level counts.

## Data Models

### New Table: `daily_prices`

| Column | Type | Description |
|---|---|---|
| `symbol` | TEXT NOT NULL | Uppercase ticker (e.g., `AAPL`) |
| `date` | TEXT NOT NULL | ISO date `YYYY-MM-DD` |
| `close_price` | REAL NOT NULL | End-of-day closing price |
| `fetched_at` | TEXT | Timestamp of when the price was fetched |

**Constraints**: `UNIQUE(symbol, date)` — one price per symbol per day.

**Index**: `idx_dp_symbol_date ON daily_prices(symbol, date)` — fast lookups by symbol+date.

### Frontend In-Memory State (new)

```javascript
let historicalPriceCache = {};  // { "AAPL|2024-03-15": 172.62 }
let periodPnlData = {};         // { positionId: { periodRealized, periodUnrealizedDelta, periodTotalPnl } }
let dailyDeltas = [];           // [{ date, totalPnl, delta }]
let dayCounts = {};             // { actionDays, holdDays, flatDays }
```

### Server Endpoint Additions

| Route | Method | Description |
|---|---|---|
| `/api/history/{SYMBOL}?date=YYYY-MM-DD` | GET | Single historical price (cache-through) |
| `/api/history/{SYMBOL}?from=YYYY-MM-DD&to=YYYY-MM-DD` | GET | Range of historical prices (cache-through) |

### SQL Allowlist Update

The `_EXECUTE_ALLOW` regex in `server.py` must be extended to permit `INSERT OR IGNORE INTO daily_prices` so the history endpoint can write to the cache. This is only used server-side (the frontend never writes to `daily_prices` directly via `/api/db`).


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Daily prices unique constraint

*For any* symbol and date pair, inserting the same (symbol, date, close_price) into the `daily_prices` table twice should result in exactly one row for that (symbol, date) combination.

**Validates: Requirements 1.2**

### Property 2: Price fallback selects nearest within 5 days

*For any* symbol and requested date where the exact date is missing from the cache, the fallback logic should return the closing price from the most recent prior date within 5 calendar days. If no price exists within that window, it should return null.

**Validates: Requirements 1.4, 1.5**

### Property 3: Period realized P&L equals sum of in-period sell trade P&L

*For any* position and any period, the `periodRealized` value should equal the sum of `realized_pnl` from sell trades whose date falls within `[periodStart, periodEnd]`. Trades before the period start should not contribute to the period realized P&L.

**Validates: Requirements 2.1, 2.2, 2.3**

### Property 4: Unrealized delta uses correct reference price

*For any* position held during a period with a known end price and reference price, the `periodUnrealizedDelta` should equal `(endPrice - referencePrice) × remainingQty`, where `referencePrice` is the closing price at period start for positions open before the period, or the average buy execution price for positions opened during the period.

**Validates: Requirements 3.1, 3.2, 2.3**

### Property 5: Weekend dates resolve to prior weekday

*For any* date that falls on a Saturday or Sunday, the price resolution function should return the price for the most recent prior Friday (or Thursday if Friday is also missing). The resolved date should always be a weekday.

**Validates: Requirements 3.5**

### Property 6: Period overlap inclusion

*For any* position with an `open_date` and optional `close_date`, and any period `[from, to]`, the position should be included in filtered results if and only if `open_date <= to AND (close_date IS NULL OR close_date >= from)`.

**Validates: Requirements 5.4, 9.1, 9.2, 9.3**

### Property 7: Period summary equals sum of position contributions

*For any* set of positions with computed period P&L data, the period summary `totalPeriodPnl` should equal the sum of all individual `periodTotalPnl` values, `totalPeriodRealized` should equal the sum of all `periodRealized` values, and `totalPeriodUnrealizedDelta` should equal the sum of all `periodUnrealizedDelta` values.

**Validates: Requirements 4.1**

### Property 8: Daily delta is difference of consecutive totals

*For any* sequence of daily P&L values, the `delta` for day N should equal `totalPnl[N] - totalPnl[N-1]` for N > 0. For the first day (N = 0), the delta should equal `totalPnl[0]` (difference from zero baseline).

**Validates: Requirements 6.1, 6.2**

### Property 9: Trading days exclude weekends

*For any* date range, the `getTradingDaysInRange` function should return only weekday dates (Monday through Friday). No Saturday or Sunday should ever appear in the result.

**Validates: Requirements 6.3**

### Property 10: Day categorization is exhaustive and mutually exclusive

*For any* set of positions and any period, every trading day in the period should be categorized as exactly one of Action_Day, Hold_Day, or Flat_Day. The sum `actionDays + holdDays + flatDays` should equal the total number of trading days in the period. A day with trades is always Action; a day with open positions but no trades is always Hold; a day with neither is always Flat.

**Validates: Requirements 7.1, 7.2, 7.3**

## Error Handling

### Historical Price Fetch Failures

| Scenario | Behavior |
|---|---|
| Yahoo Finance returns HTTP error (4xx/5xx) | Server returns 502 with error message; frontend marks symbol's unrealized delta as "N/A" |
| Yahoo Finance returns no close price data | Server attempts fallback to nearest cached price within 5 days |
| No cached price within 5-day window | Server returns 502; frontend displays "N/A" for that symbol's period unrealized delta |
| Network timeout on Yahoo Finance | Server returns 502 after 8-second timeout (matching existing proxy behavior) |

### Frontend Graceful Degradation

| Scenario | Behavior |
|---|---|
| Historical price unavailable for a symbol | Period P&L column shows "N/A" badge; summary excludes that position from unrealized totals; count of "unavailable" positions shown |
| All historical prices unavailable | Period summary shows realized-only totals with "(partial)" note |
| Period is "Full Range" | No historical prices needed; existing all-time behavior unchanged |
| `data.js` has no positions | Period summary shows "—" for all stats (existing behavior) |

### Server Endpoint Validation

| Input | Validation |
|---|---|
| Missing `date` and `from`/`to` params | 400: "date or from+to params required" |
| Invalid date format | 400: "invalid date format, expected YYYY-MM-DD" |
| `from` > `to` in range query | 400: "from date must be before to date" |
| Symbol with special characters | URL-decoded and passed to Yahoo Finance (existing behavior) |

## Testing Strategy

### Property-Based Tests

Property-based testing is appropriate for this feature because the hybrid P&L engine, period filter, daily delta computation, and day categorization are all pure functions with clear input/output behavior and large input spaces (arbitrary dates, prices, quantities, trade sequences).

**Library**: [Hypothesis](https://hypothesis.readthedocs.io/) — however, since the project has a zero-external-dependency constraint for production code, Hypothesis is used only as a dev/test dependency (not shipped with the application).

**Alternative**: If avoiding any external test dependencies, a minimal property test harness can be implemented using Python's `random` module with fixed seeds for reproducibility. Each test runs 100+ iterations with randomly generated inputs.

**Configuration**: Minimum 100 iterations per property test.

**Tag format**: `Feature: period-performance, Property {N}: {title}`

Each of the 10 correctness properties above maps to one property-based test:

| Property | Test Target | Generator Strategy |
|---|---|---|
| 1: Unique constraint | `daily_prices` INSERT logic | Random (symbol, date) pairs |
| 2: Price fallback | `_get_or_fetch_price` fallback SQL | Random dates with sparse cache entries |
| 3: Period realized P&L | `computePeriodPnl` realized component | Random positions with trades spanning period boundaries |
| 4: Unrealized delta formula | `computePeriodPnl` unrealized component | Random positions with known prices at boundaries |
| 5: Weekend resolution | Price date resolution helper | Random dates including weekends |
| 6: Overlap inclusion | Period filter predicate | Random (open_date, close_date, from, to) tuples |
| 7: Summary aggregation | Period summary computation | Random sets of position P&L results |
| 8: Daily delta | `computeDailyDeltas` | Random daily P&L sequences |
| 9: Trading days | `getTradingDaysInRange` | Random date ranges |
| 10: Day categorization | `categorizeDays` | Random position sets with trade dates |

### Unit Tests (Example-Based)

| Test | Validates |
|---|---|
| Period end = today uses live price | Req 3.3 |
| Period end = past date uses historical price | Req 3.4 |
| "Full Range" bypasses hybrid engine | Req 4.2 |
| Period columns visible when period active | Req 5.1, 5.2 |
| Period columns hidden on "Full Range" | Req 5.3 |
| Day counts displayed in summary | Req 7.4 |
| `/api/history` returns 502 on Yahoo failure | Req 8.5 |

### Integration Tests

| Test | Validates |
|---|---|
| `/api/history/{SYM}?date=...` returns cached price | Req 8.1, 8.2 |
| `/api/history/{SYM}?date=...` fetches on cache miss | Req 8.3 |
| `/api/history/{SYM}?from=...&to=...` returns range | Req 8.4 |
| Cache-through stores price in `daily_prices` | Req 1.3 |
