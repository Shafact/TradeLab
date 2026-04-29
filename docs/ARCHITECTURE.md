# TradeLab — Architecture

---

## Database Schema

### `trades` table
The raw fact table. One row per execution, exactly as it came from the brokerage CSV.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | Auto-increment |
| `date` | TEXT | ISO 8601: `2024-12-04T00:00:00+0000` |
| `symbol` | TEXT | Uppercase ticker: `FTQGX`, `AAPL` |
| `side` | TEXT | `'buy'` or `'sell'` |
| `currency` | TEXT | Default `'USD'` |
| `underlying` | TEXT | For options/spreads |
| `asset_type` | TEXT | `'stock'`, `'mutual fund'`, etc. |
| `price` | REAL | Per-share execution price |
| `quantity` | REAL | Always positive (absolute value) |
| `commission` | REAL | Default 0 |
| `fees` | REAL | Default 0 |
| `stop_loss` | REAL | Optional |
| `profit_target` | REAL | Optional |
| `tags` | TEXT | Comma-separated user tags |
| `notes` | TEXT | Free text; Fidelity populates from Description |
| `spread_id` | TEXT | Links legs of a multi-leg options trade |
| `account` | TEXT | e.g. `'default'`, `'653290079'` |
| `brokerage` | TEXT | e.g. `'TradesViz'`, `'Fidelity'` |
| `source_file` | TEXT | Original filename |
| `import_hash` | TEXT UNIQUE | SHA-256 of key fields; prevents re-import |
| `realized_pnl` | REAL | Per-execution FIFO P&L, written back by `_fifo()` |
| `created_at` | TEXT | Import timestamp |

### `positions` table
One row per contiguous position (open → closed cycle per symbol+account).
Rebuilt from scratch on every import via `rebuild_positions()`.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `symbol` | TEXT | |
| `account` | TEXT | |
| `brokerage` | TEXT | |
| `asset_type` | TEXT | |
| `underlying` | TEXT | |
| `spread_id` | TEXT | |
| `open_date` | TEXT | Date of first trade in this position |
| `close_date` | TEXT | Date of last closing trade; NULL if open |
| `status` | TEXT | `'open'` or `'closed'` |
| `direction` | TEXT | `'long'` or `'short'` |
| `total_buy_qty` | REAL | Sum of all buys |
| `total_sell_qty` | REAL | Sum of all sells |
| `remaining_qty` | REAL | `total_buy_qty - total_sell_qty`; negative = short |
| `avg_buy_price` | REAL | `buy_cost_basis / total_buy_qty` |
| `avg_sell_price` | REAL | `sell_cost_basis / total_sell_qty` |
| `buy_cost_basis` | REAL | Sum of `price × qty` for all buys |
| `sell_cost_basis` | REAL | Sum of `price × qty` for all sells |
| `realized_pnl` | REAL | Total realized P&L via FIFO matching |
| `total_commission` | REAL | |
| `total_fees` | REAL | |
| `fifo_avg_buy_closed` | REAL | Weighted avg buy price of FIFO-matched lots |
| `fifo_avg_buy_open` | REAL | Weighted avg buy price of remaining open lots |
| `last_sell_price` | REAL | Price of the last sell execution |
| `stop_loss` | REAL | User-set; persisted across rebuilds via `pending_edits.json` |
| `profit_target` | REAL | User-set |
| `tags` | TEXT | |
| `notes` | TEXT | |
| `updated_at` | TEXT | |

### `position_trades` table
Many-to-many join: which trades belong to which position.

| Column | Type | Notes |
|---|---|---|
| `position_id` | INTEGER FK → positions | Cascade delete |
| `trade_id` | INTEGER FK → trades | Cascade delete |

### `daily_prices` table
Historical OHLCV cache. One row per symbol per date. Populated on-demand by the `/api/history` endpoint when the frontend requests period-boundary prices, and eagerly via `backfill_prices.py` on every import. Phase 7 extended this table from close-only to full OHLCV.

| Column | Type | Notes |
|---|---|---|
| `symbol` | TEXT NOT NULL | Uppercase ticker |
| `date` | TEXT NOT NULL | ISO date `YYYY-MM-DD` |
| `close_price` | REAL NOT NULL | End-of-day closing price (canonical close) |
| `open` | REAL | Phase 7: day's opening price; NULL on pre-Phase-7 rows until refetched |
| `high` | REAL | Phase 7: day's high |
| `low` | REAL | Phase 7: day's low |
| `volume` | INTEGER | Phase 7: shares traded |
| `fetched_at` | TEXT | Timestamp of when the price was fetched |

**Constraints:** `UNIQUE(symbol, date)` — one price per symbol per day. Uses `INSERT OR IGNORE` for writes.

**Migration:** Phase 7 additive migration via `ALTER TABLE daily_prices ADD COLUMN` — idempotent, guarded by `PRAGMA table_info`. Runs on every `init_db()` call. Pre-Phase-7 rows keep `open/high/low/volume = NULL`; run `python tools/backfill_ohlc.py` for eager rebuild.

### `day_notes` table
Phase 8 — per-day journal entries. One row per calendar date.

| Column | Type | Notes |
|---|---|---|
| `date` | TEXT PRIMARY KEY | ISO date `YYYY-MM-DD` |
| `body` | TEXT NOT NULL | Markdown body (stored verbatim, rendered at display) |
| `created_at` | TEXT | |
| `updated_at` | TEXT | Updated on every `PUT /api/day-note/{date}` |

**Cleanup invariant:** rows with empty body AND zero attachments are deleted on save, so the calendar indicator dot stops rendering.

### `attachments` table
Phase 8 — image attachments for day notes and position notes. Stored metadata; files live on disk at `attachments/YYYY/MM/{uuid}.{ext}`.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | Auto-increment |
| `owner_type` | TEXT | `'day'` or `'position'` (CHECK constraint) |
| `owner_key` | TEXT | date string for `'day'`, `positions.id` as string for `'position'` |
| `filename` | TEXT | Path relative to `attachments/`, e.g. `2026/04/{uuid}.png` |
| `original_name` | TEXT | Client-supplied filename |
| `mime_type` | TEXT | `image/png`, `image/jpeg`, or `image/gif` |
| `size_bytes` | INTEGER | |
| `created_at` | TEXT | |

**Index:** `idx_att_owner ON (owner_type, owner_key)` for fast per-note lookups.

### `cash_flows` table
Phase 11 — deposits, withdrawals, internal transfers, dividends, interest, reinvestments, fees, tax withholdings, contributions, rollovers, and Roth conversions. NOT trades. Populated from Fidelity CSVs by `src/importers/fidelity_cash_flows.py` during `python import_daily.py`.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | Auto-increment |
| `date` | TEXT NOT NULL | ISO 8601, same shape as `trades.date` |
| `account` | TEXT NOT NULL | Matches `trades.account` / `positions.account` |
| `brokerage` | TEXT NOT NULL | `'Fidelity'` in V1 |
| `type` | TEXT NOT NULL | `DEPOSIT` / `WITHDRAWAL` / `INTERNAL_TRANSFER` / `DIVIDEND` / `INTEREST` / `REINVESTMENT` / `FEE` / `TAX_WITHHOLDING` / `CONTRIBUTION` / `ROLLOVER` / `ROTH_CONVERSION` / `OTHER` |
| `amount` | REAL NOT NULL | Signed: `+` = money in, `-` = money out |
| `symbol` | TEXT | Populated for DIVIDEND, REINVESTMENT, interest-from-symbol |
| `description` | TEXT | Raw Description + Action text for audit |
| `counterparty_account` | TEXT | For paired INTERNAL_TRANSFER rows, the account on the other side |
| `paired_flow_id` | INTEGER | FK → `cash_flows.id`; symmetric — both rows of a pair point at each other |
| `source_file` | TEXT | Origin CSV filename |
| `import_hash` | TEXT UNIQUE NOT NULL | SHA-256 of `date|account|brokerage|type|amount|symbol|raw_action|source_file`; collision suffix `_2`, `_3` handles genuine duplicates |
| `raw_action` | TEXT | Verbatim Fidelity Action cell |
| `created_at` | TEXT | Import timestamp |

**Indices:** `idx_cf_account ON (account, brokerage)`, `idx_cf_date ON (date)`, `idx_cf_type ON (type)`.

**Pair invariants** (see `.kiro/specs/cash-flows-v1/requirements.md` Properties 1-3):
- Internal-transfer pairs sum to zero at household level (Property 2)
- Dividend-reinvestment pairs sum to zero — the REINVESTMENT is a cash-outflow buying money-market shares equal to the DIVIDEND cash-inflow (Property 3)
- Pairs are symmetric: if `id=A` has `paired_flow_id=B`, then `id=B` has `paired_flow_id=A` (Property 1)

### `accounts` table
Phase 11 — per-account metadata. Currently used to flag accounts as external (excluded from cash-flow ingestion + future Phase 12 equity calculations). Primary use in V1: employer 401(k) plan accounts have a different row schema and are auto-flagged external on their first import.

| Column | Type | Notes |
|---|---|---|
| `account` | TEXT NOT NULL | |
| `brokerage` | TEXT NOT NULL | |
| `is_external` | INTEGER NOT NULL DEFAULT 0 | 1 = exclude from equity/return analysis |
| `display_name` | TEXT | Optional override; falls back to `account_nicknames.json` then raw account |
| `notes` | TEXT | |
| `opening_balance` | REAL NOT NULL DEFAULT 0 | Phase 12 — per-account opening equity anchoring the equity curve when pre-CSV history isn't available |
| `opening_date` | TEXT | Phase 12 — ISO date; NULL means infer from earliest cash-flow / trade date |
| `created_at` | TEXT | |

**Primary key:** `(account, brokerage)`. Upserted by every importer the first time an account is seen. `is_external` is edit-authoritative — once set, later imports don't clobber it. `opening_balance` / `opening_date` are user-editable via `tools/set_opening_balance.py` (CLI) or the `/api/db` endpoint (`_EXECUTE_ALLOW` permits `UPDATE accounts SET opening_balance|opening_date`).

---


## FIFO Matching Logic

FIFO = "First In, First Out" — when you sell shares, the oldest shares you bought are considered sold first. This is the most common tax accounting method.

### Plain English

1. Group all trades by `(symbol, account, brokerage)` and sort by date ascending.
2. Walk through trades in order, maintaining a **lot queue** (list of open lots, oldest first).
3. **On a BUY**: add a new lot `{qty, price, side:'long'}` to the back of the queue.
4. **On a SELL**: consume lots from the front of the queue:
   - Match the sell against the oldest lot first
   - For each matched unit: `realized_pnl += (sell_price - lot_price) × matched_qty`
   - Track `matched_buy_cost` and `matched_buy_qty` (used for `fifo_avg_buy_closed`)
   - If the lot is fully consumed, remove it; if partially consumed, reduce its qty
   - Any sell qty that exceeds existing long lots opens a short lot
5. When `remaining_qty` reaches 0, mark the position `closed` and record `close_date`.
6. The next trade for the same symbol opens a new position.

### Pseudocode

```
for each trade in trades sorted by date:
    if active position is None or closed:
        start new position

    if trade.side == 'buy':
        for each short lot (FIFO):
            matched = min(remaining_buy_qty, short_lot.qty)
            realized_pnl += (short_lot.price - buy_price) × matched
        append remaining qty as long lot

    if trade.side == 'sell':
        for each long lot (FIFO):
            matched = min(remaining_sell_qty, long_lot.qty)
            realized_pnl += (sell_price - long_lot.price) × matched
            matched_buy_cost += long_lot.price × matched
            matched_buy_qty  += matched
        append remaining qty as short lot

    if abs(remaining_qty) < 0.0001:
        close position

fifo_avg_buy_closed = matched_buy_cost / matched_buy_qty
fifo_avg_buy_open   = sum(lot.price × lot.qty for open lots) / sum(open lot qtys)
```

### Why it matters

The `realized_pnl` per trade is written back to the `trades` table immediately after the FIFO pass, enabling the expanded sub-table to show P&L per execution line. The `fifo_avg_buy_closed` and `fifo_avg_buy_open` fields drive the **PnL/Qty** column's accurate per-share calculation.

---

## Data Flow

```
Brokerage CSV export
        │
        ▼
import_daily.py (format auto-detection via src/importers/detect.py)
        │
        ├─ TradesViz    → src/importers/tradeviz.py
        ├─ Fidelity     → src/importers/fidelity.py
        ├─ Fidelity All → src/importers/fidelity.py (import_fidelity_all)
        └─ Robinhood    → src/importers/robinhood.py
        │
        ▼
trades table (INSERT, skip on duplicate import_hash)
        │
        ▼
import_file() — unified post-import pipeline (all formats)
  ├─ _stamp_last_imported()
  ├─ apply_pending_edits()
  ├─ rebuild_positions()
  │   ├─ DELETE all positions + position_trades
  │   ├─ FIFO pass over all trades
  │   ├─ Compute per-execution realized_pnl → UPDATE trades
  │   └─ INSERT positions + position_trades
  └─ generate_data_js()
      ├─ Query positions + trades
      ├─ Write data.js atomically (temp file + os.replace)
      └─ write_import_status()
        │
        ▼
Browser loads dashboard.html
  ├─ <script src="data.js"> loads all position data
  ├─ fetch('/import_status.json') → renders status bar
  └─ fetchAllOpenPrices() → fetch('/api/price/SYMBOL') → server.py proxy → Yahoo Finance
```

---

## Yahoo Finance Price Fetching

**Endpoint:**
```
https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d
```

**Why a proxy is needed (CORS):**
Browsers enforce the Same-Origin Policy — a page served from `localhost:8765` cannot read responses from `query2.finance.yahoo.com` because Yahoo does not send `Access-Control-Allow-Origin` headers. Attempting this from a `file://` page produces a CORS error.

**Solution — `server.py` proxy:**
The browser calls `/api/price/SYMBOL` on the same origin (localhost:8765). `server.py` makes the Yahoo request server-side (no CORS restriction applies), reads the response, and re-serves it with `Access-Control-Allow-Origin: *`.

**Symbol normalization:**
Yahoo Finance uses hyphens where brokerages use dots (e.g. `BRK.B` → `BRK-B`). The frontend does `.replace(/\./g, '-')` before sending to the proxy.

**Price fallback chain** (in order):
1. `meta.regularMarketPrice` — real-time price during market hours
2. `meta.previousClose` — after hours
3. `meta.chartPreviousClose` — fallback for mutual funds / thinly traded

If none are present, the proxy returns `{"error": "no price in response"}` and the cell shows N/A.

**Live price cache:**
`livePrices = { SYMBOL: { price, eod } }` — populated once per page load by `fetchAllOpenPrices()`, then refreshed every 60 seconds. `updateLivePriceCells()` walks every DOM element with `data-live-sym` and updates it from the cache.

---

## How `server.py` Works

`server.py` is a minimal Python HTTP server (`http.server.HTTPServer`) listening on `127.0.0.1:8765`. It handles these requests:

| Route | Response |
|---|---|
| `GET /` or `/dashboard.html` | Serves `dashboard.html` |
| `GET /data.js` | Serves `data.js` |
| `GET /import_status.json` | Serves `import_status.json` |
| `GET /account_nicknames.json` | Serves `account_nicknames.json` |
| `GET /api/price/{SYMBOL}` | Proxies Yahoo Finance, adds CORS headers |
| `GET /api/history/{SYMBOL}?date=...` | Returns historical closing price (cache-through to Yahoo Finance) |
| `GET /api/history/{SYMBOL}?from=...&to=...` | Returns range of historical closing prices |
| `POST /api/db` | Generic SQL query/execute (with guards) |
| `POST /api/rebuild` | Rebuilds positions + regenerates data.js |
| `POST /api/file` | Writes JSON files from allowlist |
| Everything else | 404 |

**SQL guards on `/api/db`:**
- `action: "query"` only allows `SELECT` statements
- `action: "execute"` only allows `UPDATE/INSERT/DELETE` on `trades`, `positions`, and `position_trades`

**Writable files via `/api/file`:**
- `account_nicknames.json`
- `pending_edits.json`

Request logging is suppressed for 200/304 responses to keep the terminal clean; only errors and price fetches are printed.

`start.sh` (Mac/Linux) or `start.ps1` (Windows) starts `server.py` in the background, polls until it's ready, then opens the browser. `stop.sh` / `stop.ps1` kills the server process.

---

## Duplicate Detection

### Hash-based (all importers)

Every trade row gets an `import_hash` = SHA-256 of `(date, symbol, side, price, qty, source_file)`. Before inserting, the importer checks `SELECT 1 FROM trades WHERE import_hash=?`. If found, the row is skipped.

**Occurrence counting fix**: If a brokerage exports two truly identical trades on the same day (same symbol, side, price, qty — e.g. STRD had 3 such buys), the base hash would collide and the 2nd/3rd trade would be skipped incorrectly. The fix: within a single import run, a `hash_count` counter appends `_2`, `_3` etc. to distinguish them. First occurrence keeps the base hash for backward compatibility.

### Fuzzy duplicate check (Fidelity and Robinhood)

After the hash check, Fidelity and Robinhood imports also query for trades with the same `(symbol, side, qty, price, date-day)` in the existing DB — catching cross-broker duplicates (e.g. a TradesViz export and a Fidelity export that overlap). When a match is found, the `_resolve_duplicate()` function in `src/importers/common.py` applies priority rules:
- Real brokerage always wins over TradesViz (auto-replace)
- TradesViz always loses to real brokerages (auto-skip)
- Two different real brokerages: prompt user interactively (or auto-skip in `--auto` mode)

Options when prompted:
- **s** — skip (log decision)
- **r** — replace existing with new (log decision)
- **a** — abort the entire import

All decisions are appended to `import_log.txt`.

---

## Performance Analytics (Phase 4)

The Performance Analytics view is a third view mode (alongside Table and Calendar) that computes and displays quantitative performance metrics for the active period. Pure frontend — no backend or database changes.

**Key components:**
- **Analytics view toggle**: third button in `#view-toggle` controls currentView. `applyFilters()` dispatcher awaits `renderAnalytics()` when `currentView === 'analytics'`.
- **Analytics panel** (`#analytics-wrap`): three collapsible sections — Key Metrics (Sharpe, max drawdown, win rate, time-in-market, avg hold duration, total P&L), Action vs Hold (per-day-type P&L breakdown), Rollup Summaries (weekly/monthly/quarterly tables).
- **Period bounds resolution**: `resolvePeriodBounds()` returns `{start, end}` from `currentFrom`/`currentTo` for specific periods, or walks `filtered` for Full Range.
- **Equity curve**: `resolveEquityCurve(deltas)` uses `DATA.equity_curve` for Full Range, otherwise derives from `computeDailyDeltas()` output. Each row carries `{date, equity, dayStartEquity}` for return calculations.
- **Core metrics**: `computeSharpeRatio` (annualized via √252, Bessel's correction, null for insufficient data or zero variance), `computeMaxDrawdown` (running peak, negative amount/percent, peak→trough dates), `computeWinRate` (winners/losers/avgWin/avgLoss/profit factor for closed positions in period), `computeTimeInMarket` (in-market vs flat day count), `computeAverageHoldDuration` (overall + per-asset-type).
- **Action vs Hold**: `computeActionVsHoldBreakdown(deltas, catMap)` partitions trading days into `{buy, sell, mixed, hold, flat}` buckets plus an aggregate `action` bucket, each with total/avg/count.
- **Rollups**: `computeRollups(deltas, catMap, grouping)` groups deltas by ISO week / month / quarter. `bucketKey()` produces `YYYY-Www`, `YYYY-MM`, or `YYYY-Qn`. Rows sorted reverse chronologically; empty buckets omitted.
- **Calendar heatmap**: `computeHeatmapIntensity(dailyDeltaMap)` returns per-day `{sign, intensity, alpha}` where `alpha = 0.08 + 0.37 * intensity`. `renderCalendar()` applies inline `background-color: rgba(22,163,74,α)` (positive) or `rgba(220,38,38,α)` (negative), overriding the class-based flat tint while preserving text color via existing `.green`/`.red` classes.

**Orchestrator**: `renderAnalytics()` resolves period, fetches prices (cache-through), runs all primitives + metrics + rollups, then paints the panel via `renderPeriodLabel`, `renderKeyMetrics`, `renderActionVsHold`, and three `renderRollupTable` calls.

**Reused Phase 1-3 functions**: `computeDailyDeltas`, `categorizeDays`, `categorizeDaysMap`, `getTradingDaysInRange`, `fetchHistoricalPrices`, `getPrice`, `_priorTradingDay`, `periodToDates`, `_fmtDollarPnl`.

---

## Symbol Charts (Phase 5)

Two price visualizations per symbol. Pure frontend, no backend or schema changes. All code lives in `dashboard.html`.

**Part A — Sparklines** (always-on, zero network when cached):
- Pure SVG built by `buildSparklineSVG(points, trades, opts)` — area polygon + trend polyline + buy/sell marker triangles with `<title>` tooltips.
- Trend color: green when `last >= first`, red otherwise. Markers colored by side.
- Empty / single-point series renders a "No price data" placeholder.
- `renderSparkline(host, symbol, from, to, trades)` — fast path reads `historicalPriceCache` synchronously; slow path calls `fetchHistoricalPrices` once then caches.
- `prefetchSparklineDataForSymbols(specs)` — Day Exploration batches all visible symbols into one `/api/history-batch` POST, deduping `(symbol, date)` pairs.
- Rendered in Day Exploration symbol cards (`.dd-sym-spark`) and Explore panel header (`#explore-spark`).

**Part B — TradingView widget** (lazy-loaded, at most one alive):
- `loadTradingView()` injects `<script src="https://s3.tradingview.com/tv.js">` exactly once, cached via `_tvPromise`. 10s timeout rejects and nulls the cache so retries work.
- `resetTradingViewLoader()` removes the script tag and clears cache state — used by the Retry button on load failure.
- Single-active-widget invariant: module-level `activeWidget = { hostId, container, widget }`. `mountTradingViewWidget()` calls `disposeActiveWidget()` before mounting a new one (which calls `widget.remove()` in try/catch, clears the container, hides it).
- Same-host re-open is a no-op (checks `activeWidget.hostId === host.id`).
- Widget config: `autosize`, daily interval, light theme, default Indicator_Set = MA20/50/200 + RSI + MACD. Overridable via `window.TJ_CHART_CONFIG.studiesOverride`.
- Symbol normalization: `tvSymbol(symbol, pos)` prefixes `EXCHANGE:` when `window.TJ_CHART_CONFIG.exchangeMap[symbol]` is set; otherwise returns the bare ticker unchanged (dots preserved).
- `_isChartable(pos)` returns false for `'mutual fund'` and `'option'` asset types — Open Chart buttons are hidden for those.
- Panel-close disposal: `closeDayDetailPanel`, the `#explore-back` handler, and the Escape key handler all call `disposeActiveWidget()` if the active widget lives inside the closing panel.
- Zero impact on initial load — no `tv.js` request until the user clicks Open Chart.

**Hook points in `dashboard.html`:**
- `#explore-open-chart-btn`, `#explore-chart-host` — Explore panel header
- `.tj-chart-btn[data-sym]` buttons + `#dd-chart-host-{SYMBOL}` slots — Day Exploration symbol cards (wired via event delegation on `#day-detail-symbols`)

---

## Benchmark Comparison (Phase 10)

A comparison layer on top of Analytics that measures portfolio performance against a market benchmark (SPY by default) over the active period. Zero schema change, zero new backend endpoints, two files touched: `backfill_prices.py` and `dashboard.html`.

**Backend — `backfill_prices.py`:**
- `BENCHMARK_SYMBOL` module constant with a `TJ_BENCHMARK_SYMBOL` environment-variable override (default `SPY`). Resolved once at import time with `.strip().upper()` + empty-string fallback.
- `_ensure_benchmark_in_ranges(conn, ranges)` adds the benchmark to the symbol set that `backfill_all()` walks, with an independently-computed date range from the earliest position `open_date` through today. When the user already trades the benchmark ticker, the range is widened to the union.
- `backfill_all()` now wraps the per-symbol fetch in `try/except Exception` so one ticker failing Yahoo does not abort the rest of the import. Benchmark fetches are tagged `[benchmark]` in the `Backfilled {symbol}: {n} prices` log line for traceability.
- No change to `backfill_symbol()` or the `daily_prices` schema — benchmark closes share the same `(symbol, date)` UNIQUE constraint as every other cached symbol.

**Frontend — `dashboard.html`:**
- `resolveBenchmarkSymbol()` reads `window.TJ_BENCHMARK` (runtime override, memoized for page lifetime). The browser-side resolution is independent of the server-side `BENCHMARK_SYMBOL`; both default to `SPY` so they stay consistent without sharing state.
- `benchmarkCache` — in-memory `Record<string, Array<{date, close}>>` keyed by `(symbol|from|to)`. One `/api/history/{SYMBOL}?from=&to=` fetch per distinct triple per page lifetime. `purgeBenchmarkCacheFor(symbol)` drops all entries for a symbol; invoked by the Retry button.
- Independent from the existing `historicalPriceCache` (which is keyed `SYMBOL|YYYY-MM-DD` and stores scalar closes). Purging benchmark data never evicts per-day sparkline data.
- **Metric pipeline**: `alignReturns` → `deriveBenchmarkMetrics` → `renderBenchmarkSection`. Pure functions, null-safe, never emit `NaN` or `Infinity`.
- **Alignment**: Portfolio daily return = `dailyPnlDelta / periodStartingEquity`. Benchmark daily return = `(close[t] − close[t−1]) / close[t−1]`. Pairs are the date intersection of both series within the active period.
- **Metrics**: Beta (population cov/var), Alpha (annualized, `intercept × 252`), Pearson Correlation, Tracking Error (sample stddev, annualized via √252), Information Ratio (`alpha / te`), Portfolio Period Return, Benchmark Period Return, Relative Return. All return `null` when inputs are degenerate (n<2, zero variance, TE=0, non-finite period-starting equity).
- **Sufficient-sample matrix** (`isSufficientSample(n)`, default threshold 20 trading days, overridable via `window.TJ_BENCHMARK_MIN_DAYS`): regression metrics render `—` on short periods; period returns still compute from equity-curve endpoints and first/last in-period benchmark closes.
- **Info popovers**: a single body-level `#bench-popover-root` (`role="tooltip"`) reused for every metric. Content sourced from `METRIC_INFO` (8 entries). Listeners wired once with `window._benchPopoverWired` guard: click-toggle on `.bench-info-btn` inside `#bench-metrics-grid`, outside-click dismiss, Escape keydown. Position clamps to 8px of each viewport edge.
- **Equity curve overlay**: `renderAnalyticsEquityChart` paints `#an-equity-canvas` (a new canvas in the benchmark section — the sidebar `#ch-equity` stays dataset-wide and unchanged). Overlay dataset rebased via `startEq × (close[t] / closeStart)` with null gaps for missing dates; dashed grey line `#6b7280` to visually distinguish from the solid Portfolio line `#6366f1`. Toggle `#bench-overlay-toggle` defaults ON, persisted in module-scope `benchOverlayVisible`, never triggers a re-fetch.
- **Error handling**: `renderBenchmarkUnavailable(symbol)` shows a red-bordered banner with Retry. Retry purges the cache for the current symbol and re-invokes `renderAnalytics()`.
- **Zero impact on initial load** — per Requirement 11.1/11.2, no benchmark fetch or compute runs while the Table View or Calendar View is active. Every benchmark function is only reachable from `renderAnalytics()`, which is only called from the Analytics view toggle, `applyFilters()` when Analytics is active, and the Retry button.

**Configuration overrides (no code change required):**

| Override | Scope | Purpose |
|---|---|---|
| `window.TJ_BENCHMARK` | Browser runtime | Switch the active benchmark ticker (e.g. `'QQQ'`, `'IWM'`). Paste into the page or a bookmarklet |
| `window.TJ_BENCHMARK_MIN_DAYS` | Browser runtime | Positive integer; lowers or raises the threshold for regression-metric availability (default 20) |
| `TJ_BENCHMARK_SYMBOL` | Shell env | Pre-import override for which ticker `backfill_all()` caches server-side |

The server-side and frontend-side defaults are both `SPY`, so a fresh checkout works with no configuration.

**Hook points in `dashboard.html`:**
- `<section class="analytics-section" data-section="benchmark">` — fourth Analytics section
- `#bench-symbol-label`, `#bench-unavailable-banner`, `#bench-metrics-grid`, `#bench-overlay-toggle`, `#an-equity-canvas`
- `#bench-popover-root` — body-level popover root (escapes collapsed-section `overflow:hidden`)

---

## UI Polish (Phase 6)

A polish pass that bundles five small improvements into one phase because each touches `dashboard.html` and none warrants a dedicated phase. Two files touched: `dashboard.html` and `server.py` (one new endpoint). Zero schema change, zero new dependencies.

**Three-row header:**
- Row_1 (`#header.hdr-row`): logo, `.hdr-spacer` (the single `flex:1 1 auto` spacer), `#generated-at`, `#price-mode-badge`, `#tools-wrap`, help icon
- Row_2 (`#filter-bar.hdr-row`): `#period-wrap`, `#today-btn`, account/type selects, symbol filter, tag filter, `#btn-reset.hdr-right` (the single `margin-left:auto`)
- Row_3 (`#header-row-3[hidden]`): contextual — renders only when at least one child is active. Houses `#col-filters-bar` (filter count + Clear button) and the moved `#bulk-bar`. The `hidden` attribute drives display; `updateRow3Visibility()` is the single write-site.
- The "one spacer, one margin-left:auto" discipline is required by `.kiro/steering/cross-device-compatibility.md` (Chromium and WebKit divide leftover flex space differently).

**Tools dropdown (`#tools-popover`):**
- Mirrors the existing `#period-popover` pattern (open/close helpers, outside-click, Escape keydown) so there is no new popover contract.
- Five menu items dispatched via delegated click + keydown on `.tools-opt[data-action]`: `bulk-tag` → `toggleBulkMode()`, `export-edits` → `exportEdits()`, `accounts` → `openAcctPanel()`, `import-log` → `toggleImportLog()`, `backup-db` → `doBackupDb()`.
- `closeAllPopovers()` helper is called as the first line of every `open*` function in the Open_Popover_Set (Tools, Period, ImportLog, ColFilter, SymFilter, TagFilter, BulkTag). This enforces the "at most one popover open at a time" invariant (P3) at every write-site.

**Clickable dates (`.tj-date-link`):**
- `buildClickableDate(dateStr, opts)` returns an inline span; empty / `clickable:false` renders plain text. The span carries `role="button" tabindex="0" data-jump-date="YYYY-MM-DD" aria-label="Open day detail for YYYY-MM-DD"`.
- One document-level delegated `click` listener plus one `keydown` listener (Enter + Space, with `preventDefault()` on Space to stop scroll) routes every span through `handleClickableDateActivation(dateStr)` → `openDayDetail(dateStr)`. Strictly-future dates and empty strings no-op.
- `resolveFirstDay(bucketKey, grouping, tradingDates)` maps a rollup bucket back to a real trading day: week → ISO-Monday (jan4 math); month / quarter → first date in `tradingDates` whose `bucketKey(d, grouping)` matches. Returns `null` when no trading date falls in the bucket.
- Call sites: `renderRollupTable` (Period column), `COLUMNS[].open_date` / `close_date` (Position table), `buildExecTable` (Date column covers both expanded sub-rows and the Explore Executions section). The existing calendar-day click handler is unchanged — it already routes to `openDayDetail`.

**Resizable chart hosts:**
- `.tv-chart-host` and `.dd-sym-chart-host` get `resize:vertical; overflow:auto; max-height:90vh`. The browser renders a native bottom-edge resize handle.
- Each host carries `data-scope` (`explore` or `daydetail`) and `data-default-height` (`540` or `500`) so `applyPersistedChartHostHeight(host)` can pick the right defaults at mount time.
- `wireChartHostResizeObserver()` installs a singleton `ResizeObserver` during `boot()`. Its callback debounces per-host writes through a `WeakMap<HTMLElement, timerId>` (200 ms) so a drag collapses to one `localStorage.setItem`. Old browsers without `ResizeObserver` degrade gracefully (no persistence, but resizing still works).
- `persistChartHostHeight(host)` clamps to `[default, 0.9 × innerHeight]` before writing. Reads at mount time clamp the same way, so a corrupted or out-of-range value falls back to the scope default without throwing.
- New localStorage keys: `tj_tv_explore_height`, `tj_tv_daydetail_height`. They do not conflict with existing `tj_col_filters`, `tj_col_order`, `tj_local_edits`, or `tj_price_cache`.

**Calendar heatmap brightness:**
- Alpha formula in `computeHeatmapIntensity`: `0.15 + 0.60 × intensity` (was `0.08 + 0.37 × intensity`). The flat-day branch (`maxAbs === 0 || |delta| < 0.005`) still returns `alpha: 0` so flat cells stay untinted.
- `.cal-day.green .cal-day-pnl` → `#15803d`; `.cal-day.red .cal-day-pnl` → `#b91c1c`. Hex literals only (no `var()` inside any presentation context, per `.kiro/steering/cross-device-compatibility.md`).
- Brightest composited cell backgrounds are approximately `rgb(80, 186, 119)` green and `rgb(229, 92, 92)` red; the new text colors clear the 4.5:1 WCAG AA threshold against both. The `.cal-day.today` indigo outline (`#4f46e5`) remains perceptually distinct from both.

**Server endpoint — `POST /api/backup-db`:**
- `_api_backup_db()` in `server.py` resolves `BASE_DIR/trades.db`, 500s with `{"error":"trades.db not found"}` when missing, otherwise `shutil.copy2`s to `trades.db.backup-YYYYMMDD-HHMMSS`. Returns `{"backup": name, "size": bytes}`.
- On `(shutil.Error, OSError, PermissionError)` the partial file is unlinked before the error is reported so no corrupt backup is left on disk.
- Concurrency: `ThreadingHTTPServer` plus timestamped filenames mean simultaneous clicks produce distinct backup files (harmless).
- No auth, no new headers — matches the existing endpoint style. Server listens on localhost / Tailscale only.

**Requirement compliance:**
- Zero new dependencies (Req 10.7): `shutil` is stdlib; no npm, no CDN, no build step.
- Zero schema change (Req 10.8): the backup endpoint copies a file; no SQL touches the schema.
- Single-file frontend (project-conventions): every UI addition lives in `dashboard.html`.

---

## OHLCV Price History (Phase 7)

A data-layer upgrade that extends the `daily_prices` cache from close-only to full OHLCV (Open / High / Low / Close / Volume). Three files changed on the backend (`src/db.py`, `server.py`, `backfill_prices.py`), one new CLI tool (`tools/backfill_ohlc.py`), and one file changed on the frontend (`dashboard.html`). Zero new dependencies, zero breaking changes.

**Schema migration — `src/db.py`:**
- Idempotent `ALTER TABLE daily_prices ADD COLUMN` block in `init_db()` guarded by `PRAGMA table_info` — runs on every app boot, no-ops once columns are present. No version tracking table.
- Four new columns: `open REAL`, `high REAL`, `low REAL`, `volume INTEGER`, all nullable. `close_price` stays canonical; existing rows untouched.
- Fresh installs get the columns directly from the `CREATE TABLE` block; upgraded databases get them via the migration loop. Same result either path.

**Yahoo parse — shared between server and backfill:**
- `server.py` exports `_parse_yahoo_ohlcv(result_obj)` — extracts five-tuples `(date_str, open, high, low, close, volume)` from `result[0].indicators.quote[0]`. Defensive against missing sub-arrays and length mismatches (Yahoo occasionally returns a short volume array for thinly-traded tickers).
- `backfill_prices.py::fetch_prices_from_yahoo` uses the same parse logic inline (same semantics, duplicated for CLI-standalone use). Keeps the two paths single-sourced conceptually.
- `INSERT OR IGNORE INTO daily_prices (symbol, date, close_price, open, high, low, volume, fetched_at)` everywhere new rows land.

**History endpoint — additive response shape:**
- `GET /api/history/{SYM}?date=YYYY-MM-DD` response now carries `open`, `high`, `low`, `volume` alongside existing `symbol`, `date`, `close_price`, `cached` keys.
- `GET /api/history/{SYM}?from=&to=` response: each element in `prices[]` includes the same four new keys.
- Every SELECT in `_proxy_history` pulls all five OHLCV columns. The nearest-prior-price fallback (5-day look-back) also returns the full tuple.
- Old consumers reading `close_price` continue to work unchanged. Old clients destructuring `{date, close_price}` silently ignore the new keys.
- `_EXECUTE_ALLOW` regex in `server.py` gained `UPDATE daily_prices` so future OHLC corrections via `/api/db` are allowed. The new 7-column `INSERT OR IGNORE` is already matched by the existing prefix regex.

**Server startup migration:**
- `server.py` `__main__` now calls `init_db()` on startup so the OHLCV columns exist before the first `/api/history` request, even when the server is started before any import has run. Wrapped in try/except so a missing DB doesn't prevent server startup.

**Optional eager rebuild — `tools/backfill_ohlc.py`:**
- New stdlib-only CLI tool that UPDATEs every `daily_prices` row with any NULL OHLCV field. Uses `fetch_prices_from_yahoo` from `backfill_prices.py` to single-source the parse.
- `WHERE (open IS NULL OR high IS NULL OR low IS NULL OR volume IS NULL)` — protects against race with a concurrent writer that populated the row between SELECT and UPDATE.
- `close_price` is preserved (never overwritten on this path).
- Flags: `--symbol SYM` for single-symbol rebuild, `--dry-run` to preview counts without fetching.
- Lazy default: users never need to run this — new rows populate all five fields automatically. Run only if you want instant historical completeness instead of waiting for organic refetches.
- Chunks dates into ≤180-day spans matching the backfill_prices chunking; 0.5s rate-limit between chunks.
- Calls `init_db()` on open so it's self-sufficient (runs the migration before querying the new columns).

**Frontend — `fetchSymbolOHLC` memoized helper:**
- `Map<"SYM|YYYY-MM-DD", Promise<OHLC|null>>` memo keyed by `(symbol, date)` — one fetch per unique pair per page lifetime. Repeat renders (filter changes, panel reopens) never re-fetch.
- Returns `{open, high, low, close, volume, priorClose}` or `null`. `priorClose` is resolved by walking backward through the fetched range for the most recent strictly-prior non-null close (10-day lookback window survives 3-day holiday weekends).
- Tolerant of invalid inputs (empty string, malformed date) — returns `Promise.resolve(null)` without hitting the network.
- Symbol normalization: dots → hyphens (`BRK.B` → `BRK-B`) for Yahoo compatibility, matching the existing live-price fetch convention.

**Frontend — `buildOHLCVHeaderRow` pure renderer:**
- Pure function — HTML string in, HTML string out, no DOM mutation, no fetch, no side effects.
- Returns empty string when `ohlc` is null or `ohlc.close` is null (card renders without the row).
- Format: `O N.NN  H N.NN  L N.NN  C N.NN  ±N.NN (±N.NN%)`. Unicode minus (`\u2212`) for visual alignment with `+`.
- Per-field `—` placeholder for any individual NULL OHLCV value (pre-Phase-7 rows until refetched).
- `priorClose === null` → Change_Display renders `—`.
- `|abs change| < 0.005` → `neu` class + literal `+0.00 (+0.00%)`.
- Hex color literals only (`#15803d`, `#b91c1c`, `#6b7280`, `#9ca3af`, `#1f2937`, `#e5e7eb`) — no `var()` in any SVG presentation attribute per cross-device-compatibility steering rule.

**Frontend — async populate pattern:**
- `renderActionSymbolSection` and `renderHoldSymbolSection` emit a `<div class="ohlcv-header loading" data-ohlc-sym="..." data-ohlc-date="...">` placeholder at the top of each card. The placeholder shows "Loading…" and reserves zero vertical space via `display:flex` with the child spans hidden by `.loading`.
- `populateOHLCVHeaders(root)` walks every `.ohlcv-header.loading` descendant of `root`, fires `fetchSymbolOHLC` in parallel via `Promise.allSettled`, and swaps each placeholder with `buildOHLCVHeaderRow(ohlc)` in place (or removes it when the fetch returns null).
- Guarded against panel close mid-fetch via `el.isConnected` check.
- Called from `openDayDetail()` immediately after `symbolsEl.innerHTML` is written. Does not block the panel's initial paint — the Symbol_Cards appear instantly with a Loading placeholder, then populate when the fetch resolves.
- New module-level state: `_ohlcMemo` (Map) and `_shiftIsoDate` (date helper).

**Lazy vs eager migration:**
- Default behavior: pre-Phase-7 rows keep `open/high/low/volume = NULL`. The UI renders `—` placeholders for those fields. New rows (written after Phase 7 ships via `backfill_prices.py` or `/api/history` on-demand fetches) always have the full OHLCV tuple.
- Opt-in: `python tools/backfill_ohlc.py` walks every incomplete row and backfills the four new fields via Yahoo. Rate-limited at 0.5s per chunk; takes ~5-15 minutes for a typical cache.

**Hook points in `dashboard.html`:**
- `.ohlcv-header`, `.ohlc-pair`, `.ohlc-lbl`, `.ohlc-change` CSS rules (near `.dd-sym-section`).
- `fetchSymbolOHLC`, `buildOHLCVHeaderRow`, `populateOHLCVHeaders`, `_shiftIsoDate` helpers (near `fetchHistoricalPrices`).
- `_ohlcMemo` module-level Map (near `historicalPriceCache`).
- `symData.dateStr` carried through from the Day Exploration render loop into both section renderers.

**Requirement compliance:**
- Zero new dependencies (Req 9.6): `shutil`, `sqlite3`, `urllib`, `json`, `datetime`, `argparse` are all stdlib.
- Data-loss-safe (Req 9.1): every existing row keeps its `close_price`, `symbol`, `date`, `fetched_at` values unchanged.
- Feature-safe (Req 9.2): every reader of `close_price` continues to work — period performance, calendar heatmap, sparklines, benchmark comparison, live prices, etc.
- API-safe (Req 9.3): additive response keys; old consumers keep working.
- Cross-device (Req 9.5): hex literals only, single `margin-left:auto` per row, `flex-wrap:wrap` for narrow viewports.

---

## Notes System (Phase 8)

A two-surface journaling system: **per-day journal notes** attached to calendar dates (Day Exploration panel) and an upgraded **per-position notes** with markdown rendering (Explore panel). Image attachments supported on day notes via upload or clipboard paste.

**Schema additions:**
- `day_notes` table — one row per date, body stored as markdown text. Empty-body + zero-attachments rows are deleted on save (cleanup invariant).
- `attachments` table — metadata only; files stored on disk at `attachments/YYYY/MM/{uuid}.{ext}`. `owner_type` is `'day'` or `'position'`; `owner_key` is the date string or `positions.id`.
- Both tables created via `CREATE TABLE IF NOT EXISTS` in `src/db.py::SCHEMA`. Fresh installs + existing databases both get them automatically.

**New endpoints — `server.py`:**
- `GET /api/day-note/{date}` — returns `{date, body, attachments: []}`. Empty body is a valid state (returns 200 with `body: ''` for any date without a row).
- `PUT /api/day-note/{date}` — JSON `{body}` upserts into `day_notes`. Enforces 100 KB body limit. Returns the refreshed envelope.
- `GET /api/day-notes?from=&to=` — returns `{dates: []}` — dates in range with non-empty body OR at least one attachment. Calendar indicator uses this.
- `POST /api/attachment` — multipart/form-data upload. Enforces 5 MB limit + PNG/JPEG/GIF MIME whitelist + path-traversal guard on `owner_key`. Atomic write via tmp file + `os.replace`. Returns `{id, url, filename, ...}` with HTTP 201.
- `DELETE /api/attachment/{id}` — unlinks file best-effort, deletes DB row. HTTP 204.
- `GET /attachments/*` — static file server with `Content-Type` inference, `Cache-Control: private, max-age=3600`, and canonical-path guard (rejects `..`, absolute paths, anything outside `attachments/`).

**New Python helpers in `server.py`:**
- `_parse_multipart(headers_dict, body_bytes)` — stdlib `email.parser.BytesParser` wrapper. Returns a dict mapping field name to str (text field) or `{filename, content_type, data}` (file field). Avoids deprecated `cgi.FieldStorage`.
- `ATTACHMENTS_DIR`, `_DATE_RE`, `_ATTACH_ALLOWED`, `_MAX_ATTACH_BYTES`, `_MAX_NOTE_BYTES` — module-level constants.
- `_db()` — short-lived `sqlite3` connection helper for Phase 8 endpoint handlers.
- Handler class gains `do_PUT` and `do_DELETE` methods (previously only `do_GET` / `do_POST`).

**Markdown renderer — `dashboard.html`:**
- `renderNoteMarkdown(text)` — pure function, ~60 lines. Supports `**bold**`, `*italic*`, `` `code` ``, unordered lists (`- ` / `* `), ordered lists (`N. `), autolinks (`http(s)://`), image attachments (`![alt](/attachments/...)`). Block pass splits paragraphs on double-newline.
- **XSS safety:** HTML-escapes input first, then applies transforms. Images are restricted to the `/attachments/` URL prefix (prevents `javascript:` / `data:` URIs).
- Not supported: headings, block quotes, tables, code blocks (triple backticks), nested lists, HTML passthrough. A personal journal doesn't need more than this.

**Day_Note_Panel — Day Exploration:**
- Renders between action summary bar and symbol cards.
- Three modes: read (markdown-rendered body + inline attachment extras + Edit button), empty ("+ Add note for this day" button), edit (textarea + Upload button + auto-save indicator).
- 2-second debounced auto-save while typing. Save keeps the panel in edit mode; explicit Save/Cancel buttons return to read mode.
- **Paste handler:** clipboard paste of an image triggers upload via `/api/attachment` and inserts `![name](url)` at the cursor position.
- **Attachment chips** in edit mode — click the `✕` to delete the attachment (file unlinked, DB row removed, markdown reference in body becomes a broken `<img>` with `[image unavailable]` placeholder on next render).

**Calendar indicator:**
- `renderCalendar()` fires `GET /api/day-notes?from=&to=` once per visible month (memoized in `_dnMonthNoteDates`).
- For every date in the returned set, a small gray dot (`#6b7280`, 6x6px) appears in the upper-right corner of the cell. Visually distinct from the action/hold category dots.
- Memo cache invalidated by `_invalidateDayNoteMonthCache()` whenever a day-note save or attachment mutation could change the set.

**Position_Note_Panel — Explore panel:**
- Existing `positions.notes` column unchanged at storage.
- Notes section now renders via `renderNoteMarkdown` so markdown in the existing column displays with formatting.
- Edit button → textarea → Save via `/api/db` executing `UPDATE positions SET notes = ? WHERE id = ?` (already allowlisted in `_EXECUTE_ALLOW`).
- Attachments on position notes are supported at the API/DB layer but not wired into the Explore panel UI in this phase — users who want to attach images to position notes can use the Day Exploration paste path instead.

**Lightbox:**
- Body-level `<div id="note-lightbox" hidden>`. Delegated click on any `.note-img` opens the lightbox with the clicked image's `src`. Click the overlay or press Escape to close.
- Reused across both note surfaces.

**Frontend state:**
- `currentDayNote = { date, body, attachments }` — single source of truth while a Day Exploration panel is open.
- `_dnSaveTimer` — setTimeout handle for debounced auto-save; cleared on Cancel, on panel close, or on explicit Save.
- `_dnSaving` — mutex preventing concurrent saves.
- `_dnMonthNoteDates` — `{ key, set }` calendar-indicator memo.

**Gitignore:** `attachments/` is gitignored so user-uploaded files never enter version control.

**Backup implications:** The existing `POST /api/backup-db` endpoint copies `trades.db` only. Attachment files in `attachments/` are **not** included in the backup. Users who want comprehensive backup should rsync or copy the `attachments/` directory separately.

**Requirement compliance:**
- Zero new Python packages (stdlib `uuid`, `email.parser`, `mimetypes`, `shutil`, `os`).
- Zero new frontend dependencies (pure JS + CSS).
- XSS-safe by construction (HTML-escape before markdown transforms).
- Path-traversal guarded on attachment upload + file server (`..` rejected, canonical-path check).
- Single-file frontend preserved (everything in `dashboard.html`).

---

## What-If Strategy Analysis (Phase 9)

A retrospective strategy simulator — "what would my P&L look like if I'd applied rule X to my actual trades?" Pure frontend. Zero schema change, zero new endpoints. Reuses Phase 7 OHLCV bars via the existing `/api/history/{SYM}` route.

**Fourth top-level view** alongside Table / Calendar / Analytics (`#whatif-wrap`), wired through the same view-switcher pattern and included in the `applyFilters()` dispatch so global filter changes propagate.

### Strategy Registry Pattern
```javascript
const STRATEGIES = {
  actual_baseline:     { label, paramSchema: [], simulate: simulateActualBaseline },
  trailing_stop_loss:  { label, paramSchema: [{mode: '%'|'$'}, {value}], simulate: simulateTrailingStopLoss },
};
```
Adding HODL / Take-Profit / Bracket / Time-Exit later = drop a new entry. The engine core (`simulateColumn`), results renderer (`renderResultsTable`), and chart renderer (`renderWhatIfEquityChart`) are strategy-agnostic.

### Simulation Engine Contract
```
simulateColumn(strategy_id, params, positions, ohlcCache) → {
  columnId, strategy_id, params, label,
  positions: [{id, symbol, openDate, exitDate, exitPrice, pnl, triggered, passThrough}],
  metrics:   {totalPnl, winRate, maxDrawdown, triggeredCount, avgHoldDays},
  equitySeries: [{date, equity}],  // cumulative P&L by exit-date bucket
}
```
Per-position simulation, per-column aggregation. Deterministic order (open_date asc, id asc) for reproducibility.

### Trailing Stop-Loss Algorithm
For each long position, walk OHLC rows from `open_date + 1` through `close_date` (or today for open positions):

1. Check trigger using yesterday's peak: `offset = mode === '%' ? peak * (value/100) : value`, `trigger = peak − offset`.
2. If `daily_low ≤ trigger`: fill at `min(daily_open, trigger)`, record as triggered, stop.
3. Else if `daily_close` present and `> peak`: update peak.

NULL-tolerant: missing `low_price` skips trigger on that day; missing `close_price` skips peak update. Shorts, zero-qty, and positions without OHLC coverage pass through as Actual baseline values.

### Key correctness properties
- **Actual invariance**: adding/removing simulated columns never changes the Actual column's metrics.
- **TSL monotonicity**: tighter offset triggers on or before looser offset.
- **Fill conservatism**: `fill_price ≤ trigger_price` always (min of open, trigger).
- **No-trigger pass-through**: if no trigger in window, simulated P&L equals Actual P&L for that position.
- **Column additivity**: each column is computed independently from the same inputs.
- **Equity consistency**: `equitySeries[last].equity === metrics.totalPnl` (to float tolerance).

### UI Surface
- `.whatif-controls` row: Full-Range toggle + period label + spacer + add-strategy form (dropdown + dynamic param slot + inline error + Add button)
- `#whatif-results-table`: metric rows × column headers (with ✎/✕ buttons on simulated columns, delta indicators below each value)
- `.whatif-chart-wrap`: bounded-height Chart.js canvas (280px / 220px on narrow) with one line per column
- Small-sample banner when simulated columns run against fewer than 5 positions
- Per-symbol shortcuts: 🎯 button in Explore Panel header + 🎯 compact button on every Day Exploration symbol card (auto-adds `TSL 8%` default if no simulated columns yet)

### Key functions (all in `dashboard.html`)
- Engine: `simulateColumn`, `simulateActualBaseline`, `simulateTrailingStopLoss`, `getOhlcForSymbols`, `computeColumnMetrics`, `buildColumnEquitySeries`, `_whatIfMaxDrawdown`
- View: `renderWhatIfView`, `recomputeAndRender`, `resolveWhatIfBounds`, `renderResultsTable`, `renderWhatIfEquityChart`, `updateSmallSampleBanner`
- Orchestration: `addColumn`, `removeColumn`, `editColumn`, `onWhatIfSymbolShortcut`
- Form: `_whatIfInitControls`, `_whatIfRenderParamSlot`, `_whatIfCollectParams`

### State
- `ohlcSeriesCache: Map<symbol, Array<OhlcRow>>` — per-symbol OHLC cache (page lifetime)
- `whatIfColumns: Array<SimulationEnvelope>` — ordered, index 0 is always `actual_baseline`
- `whatIfFullRange: boolean` — overrides global period filter when true
- `_whatIfChart: Chart.js instance` — destroyed + rebuilt on each column change

### What does NOT change
- No schema changes
- No new server endpoints (reuses `GET /api/history/{SYM}?from=&to=`)
- No new dependencies (Chart.js already loaded from CDN)
- No persistence — What-If state resets on page reload

### V1 limitations (documented in BACKLOG + KNOWN_ISSUES)
- Averaging-down positions simulated atomically using weighted-average cost basis (not per-lot)
- Short positions pass through as Actual
- Intraday fills not modeled — daily bars only
- Transaction costs ignored

---

## Cash Flows V1 (Phase 11)

Phase 11 is the foundation for a three-phase push (11 → 12 → 13) to correctly model capital deployment. It ingests and displays cash flows from Fidelity CSVs. **It explicitly does NOT change any Analytics numbers** — that rewrite lands in Phase 12 (Account Equity + TWR/IRR).

**Scope:**
- 14 Fidelity `Action` column patterns route into the new `cash_flows` table via a declarative pattern registry.
- Internal transfers + dividend-reinvestment sweeps are detected at import time and linked via `paired_flow_id`.
- Fifth top-level view `Cash Flows` shows the ingested data; Day Exploration gains a per-day cash-flow section.
- `GET /api/cash-flows` endpoint with filters (period, account, brokerage, types).
- Zero change to trades / positions / Analytics / Benchmark / What-If.

### Pattern registry (`src/importers/fidelity_cash_flows.py`)

```
CASH_FLOW_PATTERNS = [
    (compiled_regex, cf_type, sign_hint, notes),
    ...
]
```

`sign_hint` is `'in'`, `'out'`, or `'same_as_amount'`. The first two force the resulting `amount` sign so a deposit always stores as `+` and a withdrawal always stores as `-`, regardless of how Fidelity happens to report it. Order matters — internal transfers and specific deposit flavors match before generic catch-alls. Adding a new pattern = one new tuple.

**Supported patterns (V1):**

| Category | Pattern (prefix) | `cf_type` |
|---|---|---|
| Internal transfer | `TRANSFERRED FROM VS ` / `TRANSFERRED TO VS ` | INTERNAL_TRANSFER |
| Internal transfer | `TRANSFERRED FROM TO BROKERAGE` | INTERNAL_TRANSFER |
| Crypto transfer | `OTHER DEBIT transfer to Fidelity Crypto` / `OTHER CREDIT transfer from Fidelity Crypto` | INTERNAL_TRANSFER |
| Crypto transfer | `Transfer in from brokerage a/c` / `Transfer out to brokerage a/c` | INTERNAL_TRANSFER |
| Income | `DIVIDEND RECEIVED ` | DIVIDEND |
| Income | `INTEREST EARNED ` | INTEREST |
| Income | `RETURN OF CAPITAL ` | DIVIDEND (V1 simplification; ROC cost-basis adjustment is backlog) |
| Sweep | `REINVESTMENT ` | REINVESTMENT |
| Deposit | `DIRECT DEPOSIT ...PAYROLL` / `...P2P` / `SoFi` / `NFCU` / `Redemption` / `Bilt Tech` / generic | DEPOSIT |
| Deposit | `CHECK RECEIVED` | DEPOSIT |
| Withdrawal | `DIRECT DEBIT ` | WITHDRAWAL |
| Withdrawal | `WIRE TRANSFER TO BANK` | WITHDRAWAL |
| Retirement | `ROLLOVER CASH ` | ROLLOVER |
| Retirement | `CONV TO ROTH ` / `ROTH CONVERSION ` | ROTH_CONVERSION |
| Retirement | `CASH CONTRIBUTION ` / `CO CONTR ` / `PARTIC CONTR ` / `PART CONTRIB ` | CONTRIBUTION |
| Fees | `FOREIGN TAX PAID` / `TAX WITHHELD ` | FEE |
| Taxes | `JOURNALED RSU ` | TAX_WITHHOLDING |

**Skipped:**
- Accounts matching `401(K) PLAN` — different row schema, auto-flagged `is_external=1`.
- `MERGER MER ` rows — not trades, not cash flows; backlog item for corporate-action handling.
- Rows matching trade patterns (`YOU BOUGHT`, `YOU SOLD`) — those go to the existing trade importer (Property 6).

### Pair detection

Two-phase, O(n) over classified rows.

**Internal transfers** (`_detect_all_pairs`): bucket rows by `(date[:10], abs(amount))`. Within each bucket, match one positive with one negative via `_transfers_reference_each_other()`:
- VS-pattern: extract `X##-######-#` from each row's `Action`, normalize, check that each side's reference is a prefix of the other's `account` (handles Fidelity's `-1`/`-2` sub-account suffixes which don't appear in the Account Number column).
- Fidelity Crypto: text-cue match — one row contains `Fidelity Crypto`, the other contains `brokerage a/c`.

**Dividend-reinvestment**: bucket by `(date[:10], account, symbol, abs(amount))`. Within each bucket, pair DIVIDEND (`+amount`) with REINVESTMENT (`-amount`). Zero-sum by construction.

Pairs are stored as two rows with `paired_flow_id` cross-linking them (Property 1: symmetric). Cross-batch retroactive pairing is deferred to Phase 13 as a backlog item.

### Importer integration

`import_daily.py` routes Fidelity CSVs through two passes:
1. Existing `import_fidelity()` / `import_fidelity_all()` handles trade rows (YOU BOUGHT / YOU SOLD).
2. New `import_fidelity_cash_flows()` handles everything else via the pattern registry.

Post-import pipeline (`rebuild_positions()` + `generate_data_js()`) runs ONLY when the trade pass inserted new rows, so cash-flow-only re-imports are cheap.

Per-type stats are written to `import_status.json` under a top-level `cash_flows` key via `stamp_cash_flow_stats()`.

### API — `GET /api/cash-flows?from=&to=&account=&brokerage=&types=`

Parameterized SQL, dates validated with `_DATE_RE`. Hydrates paired-flow summaries in one extra query so the frontend collapse-renderer doesn't need a second round-trip. `types=` is comma-separated and case-normalized.

**Response shape:**
```json
{
  "rows": [
    {
      "id": 15, "date": "2026-03-11T00:00:00+0000",
      "account": "X94593847", "brokerage": "Fidelity",
      "type": "INTERNAL_TRANSFER", "amount": 4900.0,
      "symbol": null, "description": "...",
      "counterparty_account": "X93763419",
      "paired_flow_id": 16,
      "source_file": "Accounts-History.csv",
      "raw_action": "TRANSFERRED FROM VS X93-763419-1 (Cash)",
      "paired_flow": {
        "id": 16, "date": "...", "account": "X93763419",
        "brokerage": "Fidelity", "amount": -4900.0, "type": "INTERNAL_TRANSFER"
      }
    },
    ...
  ],
  "total": 29
}
```

### Frontend — Cash Flows view (`#cashflow-wrap`)

Fifth top-level view alongside Table / Calendar / Analytics / What-If. View switch handled by the existing `_hideAllViews()` + per-view click handler pattern; `applyFilters()` includes a `cashflow` branch so global period / account filter changes re-render the view.

**Key module state:**
```javascript
let _cashFlowRows = [];                 // last fetched batch
let _cashFlowCollapseTransfers = true;  // default: hide the mirror half of each transfer pair
let _cashFlowCollapseReinvests = true;  // default: hide REINVESTMENT when paired with DIVIDEND
let _cashFlowTypeFilter = null;         // null = show all; Set<string> = include list
```

**Collapse behavior** (`_cfApplyCollapsing`):
- INTERNAL_TRANSFER paired: keep one canonical row (negative / outgoing side by default, matches active account filter if set), tag `_collapsed_pair=true` for `⇄` badge rendering, hide the partner.
- REINVESTMENT paired with DIVIDEND: hide the REINVESTMENT row; the DIVIDEND row shows normally.

**Summary bar** excludes collapsed internal-transfer pairs from net math (they're zero by Property 2 anyway) and excludes collapsed reinvestments (they zero out their dividend by Property 3).

**Type badges** use hex literals only (cross-device rule) — no `var()` inside any presentation context.

### Frontend — Day Exploration per-day section (`#day-detail-cashflows`)

New section between `#day-detail-symbols` and `#day-detail-timeline`. Populated by `populateDayCashFlows(dateStr)` called from `openDayDetail()`. Hidden by default; unhidden only when the date has at least one cash-flow row. Applies the same default collapses as the main Cash Flows view (hide reinvestment half, keep canonical transfer side).

### What does NOT change
- `trades` / `positions` / `position_trades` / `daily_prices` / `day_notes` / `attachments` tables
- FIFO logic, position rebuild, `data.js` generation
- Analytics / Benchmark / What-If / Calendar / Table views
- `/api/price`, `/api/history`, `/api/day-note`, `/api/attachment`, `/api/rebuild`, `/api/file`, `/api/backup-db`, `/api/db`, `/api/history-batch` endpoints
- Existing tests

### V1 limitations (see `BACKLOG.md` + `KNOWN_ISSUES.md`)
- Robinhood + TradesViz cash flows not supported (trade-only importers). Phase 11's pattern registry is Fidelity-shaped.
- Employer 401(k) plan rows have different column schema — skipped, account flagged external.
- Mergers / corporate actions skipped with log line.
- Return of Capital stored as DIVIDEND (tax-accurate ROC cost-basis adjustment deferred).
- Cross-batch retroactive pair linking deferred — same-batch catches ~95% of real cases.
- Manual cash-flow entry UI deferred to Phase 13.
- **Analytics numbers still use the cumulative-P&L denominator.** Phase 12 fixes that.

---

## Account Equity + TWR / IRR / Active Return (Phase 12)

Phase 12 uses the Phase 11 cash-flow foundation to compute real account equity per day, then derives three return metrics — **TWR** (Time-Weighted Return), **IRR** (Money-Weighted Return / Internal Rate of Return), and **Active Return** (return on deployed capital). Fixes the 1,604% Portfolio Return / Beta 125 / Tracking Error 2,289% that Phase 10 produced on mixed-use accounts. Zero new tables (two new columns on `accounts`), zero new endpoints, zero new top-level views.

### Equity curve contract

`buildAccountEquityCurve(scope, periodStart, periodEnd)` is the single source of truth. Walks trading days and accumulates per-day:

- `equity` — cumulative equity at end of day
- `dayStartEquity` — equity at start of day (prior day's `equity`)
- `cashFlowIn` / `cashFlowOut` / `netExternalCashFlow` — external flows that hit on this day
- `realizedPnlDelta` — realized P&L recognized on this day (from sell trades in scope)
- `unrealizedPnlDelta` — change in mark-to-market (close_price × remaining_qty) vs prior day

Opening equity for the period = sum of `accounts.opening_balance` across scope + all cash flows + realized P&L + prior-day mark-to-market *before* `periodStart`. Anchors the curve correctly when the period starts mid-history.

### Scope resolution

`scope` is either `'all'` (all non-external accounts) or `{brokerage, account}` for single-account view. `_collapseInternalPairsAtScope()` cancels paired INTERNAL_TRANSFER rows when BOTH sides are in scope (household-level zero-sum); when only one side is in scope, the flow counts as real external money relative to the scope.

### Metric formulas

- **TWR** — daily chain-linking: `r_i = (equity_i − equity_{i-1} − netFlow_i) / equity_{i-1}`, then `TWR = ∏(1 + r_i) − 1`. Days with prior equity ≤ 0 skipped. Annualized via `(1 + TWR)^(252/N) − 1` when `N ≥ 252` trading days. Days with `|r| > 5.0` flagged in `anomalousDays` but still included in the product.
- **IRR** — Newton-Raphson solver with ACT/365 day counting. 100-iteration cap, 1e-8 convergence, `r > −0.999` clamp. Opening equity = negative flow at t=0; closing equity = positive flow at t=T; deposits (amount > 0) = negative flows. Falls back to simple period return `(closing − opening) / opening` when `|Σ external_cashflows| < 0.005` (avoids unnecessary iteration).
- **Active Return** — `Total Δ / Average Deployed Capital`. Deployed Capital per day = `Σ |avg_buy_price × remaining_qty|` across open positions in scope, excluding MMF parked cash (SPAXX, FDRXX, FCASH, QPIFQ, FZFXX, VMFXX, VUSXX by default; override via `window.TJ_MMF_SYMBOLS`). `avgDeployed = totalDeployed / deployedDays`. Annualized via `ret × (252/N)` when `N ≥ 252`.

### Phase 4 / Phase 10 downstream

- `computeSharpeRatio(deltas, equityCurve)` and `computeMaxDrawdown(equityCurve)` are unchanged — only their caller (`renderAnalytics`) now passes the Phase 12 equity curve, which gives them meaningful inputs.
- `alignReturns(deltas, equityCurve, series, bounds)` auto-detects Phase 12 fields (`dayStartEquity`, `netExternalCashFlow`) on the curve and uses `portRet = (equity − dayStartEquity − netFlow) / dayStartEquity`. Falls back to the Phase 10 `delta/startEq` path when those fields are missing (defensive — no current caller hits that branch).
- Beta, Alpha, Correlation, Tracking Error, Information Ratio — pure primitives, unchanged. They just receive correct inputs now.

### Benchmark chart normalization

`renderAnalyticsEquityChart(equityCurve, benchSeries, periodBounds, symbol, { normalize: true })` — default behavior normalizes both Portfolio and the benchmark overlay to start at 100%. Y-axis formatted as percentages. Tooltip shows both $ and %. `(normalized to 100%)` note appears next to the chart header.

### Anomaly badges

`⚠` marker next to Beta / Alpha / Tracking Error values when magnitude exceeds sane thresholds (|β| > 5, |α| > 2.0, TE > 2.0). The prior blown-up regime trips these loudly; normal markets never will. Tooltip: "unusual value — check data".

### Account scope dropdown

`#analytics-account-scope` at the top of `#analytics-wrap`. Populated from `DATA.accounts_meta` filtered to non-external accounts, labeled via `getNickname()`. Module-scoped state `_analyticsAccountScope` (default `'all'`). Change handler calls `renderAnalytics()` — independent from the global `#f-account` header filter (per-Requirement 7.6, these are intentionally separate dimensions).

### Sidebar Account Equity card

`#sidebar-equity-card` always visible across every view. Five rows: Current Equity, Period Δ, Deposits, Withdrawals, Net Gain (trading). Shares the **global header Account filter**, not the Analytics scope dropdown. `refreshSidebarEquityCard()` called from `applyFilters()` on every filter change plus once at bootstrap.

### Schema migration

```
accounts
├─ opening_balance REAL NOT NULL DEFAULT 0   -- Phase 12
├─ opening_date TEXT                          -- Phase 12 (nullable)
```

Idempotent `ALTER TABLE ADD COLUMN` loop in `init_db()` guarded by `PRAGMA table_info`. Existing rows default to 0; run `python tools/set_opening_balance.py <account> <balance> [YYYY-MM-DD]` to anchor the curve for pre-CSV history.

### `data.js` additions

```
data.accounts_meta = [
  { account, brokerage, is_external, display_name, opening_balance, opening_date },
  ...
]
```

Existing `data.accounts` field (derived from `trades`) kept for backward compatibility.

### What does NOT change

- `trades` / `positions` / `position_trades` / `daily_prices` / `day_notes` / `attachments` / `cash_flows` tables
- FIFO logic, position rebuild, `data.js` generation
- Any existing API endpoint
- Table / Calendar / What-If / Cash Flows views
- Phase 4 compute primitives (Sharpe, Drawdown, Win Rate, TIM, Hold Duration, Action vs Hold, Rollups)
- Phase 10 primitives (Beta, Alpha, Correlation, TE, IR, Period Return, Relative Return)
- Phase 11 pattern registry, importer, schema, API endpoint

### V1 limitations (see `KNOWN_ISSUES.md`)

- Mark-to-market uses close prices only (no intraday swings in the equity curve).
- RSU vesting not modeled — only the tax-withholding leg flows through via `cash_flows`; the share-vesting event itself is invisible.
- Options Active Return uses premium (`avg_buy_price × quantity`) as deployed capital, not notional exposure. Correct for the cash actually parked; undercounts the equivalent stock exposure.
- Opening-balance UX is CLI-only; no dashboard editor in V1.
- Per-symbol return attribution deferred.

---

## Day Exploration (Phase 3)

The Day Exploration panel enhances the Phase 2 Day Detail panel into a comprehensive view of all activity on a single trading day. Pure frontend — no backend or database changes.

**Key components:**
- **Trade action classification**: `classifyTradeAction(symbol, dateStr, positions)` determines the per-symbol action for a day by comparing start-of-day quantity (derived from pre-day trades) to end-of-day quantity. Returns `open` / `add` / `trim` / `close` / `flip` / `hold` / `flat`.
- **Per-symbol P&L delta**: `computePerSymbolDelta()` computes each symbol's contribution to the day's P&L as realized (from sell trades) + unrealized (price change on remaining shares using prior-day or avg-buy reference).
- **Symbol-grouped view**: `#day-detail-symbols` renders each active symbol as a card with action badge, trades table, and per-symbol P&L breakdown. Sorted by |delta| desc with action symbols before holds.
- **Action summary bar**: `#day-detail-action-summary` shows counts of traded/held symbols, per-action-type breakdown (OPEN/ADD/TRIM/CLOSE/FLIP), and total executions.
- **Intraday timeline**: `#day-detail-timeline` renders trade executions chronologically when timestamps have time-of-day precision (non-midnight `T00:00:00`).
- **Day navigation**: `#day-detail-prev` / `#day-detail-next` buttons navigate to adjacent trading days, clamped to the active period filter's boundaries and never past today.
- **Hold details**: Hold-day sections show entry price, day close, qty, total unrealized P&L, day Δ, and hold streak (consecutive days held without trading).

**New functions**: `classifyTradeAction`, `computePerSymbolDelta`, `computeHoldStreak`, `nextTradingDay`, `hasTimePrecision`, `formatTradeTime`, `renderIntradayTimeline`, `renderActionSymbolSection`, `renderHoldSymbolSection`, `renderActionSummaryBar`, and a rewritten `openDayDetail()`.

**Reused functions**: `getPrice`, `_priorTradingDay`, `computeDailyDeltas`, `getTradingDaysInRange`, `periodToDates`.

---

## Calendar View (Phase 2)

The calendar view is a pure frontend feature in `dashboard.html` — no backend or database changes. It renders the same filtered position data as the table view in a month-grid layout.

**Key components:**
- **View toggle**: Segmented button above the main content area switches between Table View and Calendar View. State tracked in `currentView` ('table' | 'calendar').
- **Month grid**: 7-column CSS grid (Sun–Sat). Each weekday cell shows daily P&L delta (color-coded green/red/neutral), trade count, and category indicator dots (blue=buy, orange=sell, gray=hold). Weekend cells are muted. Today's cell is highlighted.
- **Month navigation**: Prev/next buttons navigate months. Next is blocked beyond the current month. Navigation syncs bidirectionally with the period filter via `syncPeriodFromCalendar()` and `syncCalendarFromPeriod()`.
- **Day Detail panel**: Slide-in overlay (same pattern as `#explore-panel`) showing trades, held positions, and P&L summary for a clicked day. Closed via back button or Escape key.
- **Monthly summary bar**: Inline stats above the grid — total P&L, realized, unrealized delta, trade count, and day category counts.

**New functions:** `renderCalendar()`, `categorizeDaysMap()`, `countTradesPerDay()`, `openDayDetail()`, `closeDayDetailPanel()`, `syncPeriodFromCalendar()`, `syncCalendarFromPeriod()`.

**Reused Phase 1 functions:** `fetchHistoricalPrices()`, `getPrice()`, `computeDailyDeltas()`, `categorizeDays()`, `getTradingDaysInRange()`.

---

## Multi-Account Consolidation

The DB stores positions grouped by `(symbol, account, brokerage)`. A single symbol traded across two accounts (or in the same account across sequential open/close cycles) produces multiple position rows.

**In the dashboard**, `consolidateBySymbol()` merges all positions for the same symbol into one display row after account/period filtering:

- **Summed directly**: `total_buy_qty`, `total_sell_qty`, `buy/sell_cost_basis`, `realized_pnl`, `commission`, `fees`, `volume`, all trades
- **Recomputed**: `remaining_qty` = sum_buys − sum_sells; `status`, `direction`, `avg_buy/sell_price`
- **Weighted averages**: `fifo_avg_buy_closed` weighted by matched qty; `fifo_avg_buy_open` weighted by remaining qty
- **Dates**: `open_date` = earliest; `close_date` = latest (null if any sub-position is still open)

When a **specific account** is selected in the Account filter, positions are pre-filtered to that account before consolidation — so only that account's trades are merged.
