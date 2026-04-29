# TradeLab — Handoff Guide

For anyone (human or AI) picking up this project.

---

## What This Is and Why It Was Built

TradeLab is a local-first personal trade journal. It imports brokerage execution history (Fidelity, Robinhood), applies FIFO matching to compute accurate realized P&L per trade, and shows everything in a browser-based table with live Yahoo Finance prices.

The core motivation: brokerage dashboards show unrealized gains on open positions but make it hard to see what you actually made on trades you've closed. TradeLab shows both clearly, with all the return metrics (realized, unrealized, annualized) in one place.

It runs entirely locally — no cloud, no login, no data leaves the Mac.

---

## Current State (as of 2026-04-24)

### What works reliably
- Import Fidelity CSV exports (single-account and all-accounts) via `python import_daily.py <csv>`
- Import Robinhood CSV exports via `python import_daily.py <csv>` (with occurrence-based hash counting)
- Import the Manual CSV template for trades not captured by a brokerage export; Dashboard → Tools → **Add Manual Trade** opens a single-row form, Dashboard → Tools → **Download Manual CSV Template** for bulk entry
- FIFO-accurate realized P&L per position and per execution
- Live market prices (stocks, ETFs) via Yahoo Finance proxy
- All columns sortable, filterable, drag-to-reorder
- Multi-account consolidation (one row per symbol in "All" view)
- Import status bar showing data freshness per account
- Per-execution sub-table in expanded rows
- Import deduplication (hash-based with occurrence counting for all importers + fuzzy for Fidelity/Robinhood)
- Cross-platform: shell scripts for Mac/Linux, PowerShell scripts for Windows
- SQL guards on `/api/db` endpoint (SELECT-only for queries, allowlisted DML for execute)
- Atomic `data.js` writes (crash-safe)
- Unified import pipeline (all formats go through same post-import path)
- **What-If Strategy Analysis (Phase 9)** — fourth top-level view. Reads only from `daily_prices` via the existing `/api/history/{SYM}` route. No new endpoints. Simulation fidelity depends directly on OHLC coverage — positions without cached OHLC rows for their hold window pass through as Actual baseline values. For best results run `python tools/backfill_ohlc.py` once on a fresh install. Longs-only in V1; shorts and averaged-down positions documented as known limitations.
- **Cash Flows V1 (Phase 11)** — fifth top-level view + per-day section inside Day Exploration. Ingests Fidelity cash flows (deposits, withdrawals, transfers, dividends, interest, reinvestments, fees, tax withholdings, contributions, rollovers, conversions) via the updated importer. Auto-pairs internal transfers + dividend-reinvestment sweeps. 401(k) rows currently skipped; mergers skipped. Analytics numbers still unchanged — Phase 12 is where TWR / IRR / proper equity math will land. See `docs/ARCHITECTURE.md` → Cash Flows V1 (Phase 11) for the full surface area.

### What's incomplete or known-broken
- Options/spreads: imported but P&L calculation is wrong
- Mutual fund live prices: often N/A or T-1 NAV
- Explore panel sections partially placeholder
- Left sidebar mini-charts not implemented
- Period filter shows all-time P&L, not period-specific P&L (Phase 1 spec in progress)

See `KNOWN_ISSUES.md` for full details.

---

## How to Understand the Codebase in 30 Minutes

Read these in order:

1. **`docs/ARCHITECTURE.md`** — understand the data flow, database schema, and FIFO logic. This is the mental model everything else builds on.

2. **`src/db.py`** — the core engine. Read:
   - `rebuild_positions()` / `_fifo()` — how trades become positions (the most important function)
   - `generate_data_js()` — how the DB becomes the frontend data
   - `write_import_status()` — per-account import metadata

3. **`src/importers/`** — one file per brokerage:
   - `fidelity.py` — Fidelity single-account + all-accounts importers
   - `robinhood.py` — Robinhood importer
   - `manual.py` — Manual CSV template importer (for trades not captured by a brokerage export)
   - `common.py` — shared utilities: logging, duplicate resolution, pending edits
   - `detect.py` — CSV format auto-detection (`sniff_format()`)

4. **`import_daily.py`** — the unified entry point. Detects format, calls the right importer, then runs the post-import pipeline (stamp, pending edits, rebuild, generate).

5. **`dashboard.html`** — large (~4500 lines) but well-organized. Key sections:
   - CSS variables at top (`--accent`, `--green`, `--red` etc.)
   - `COLUMNS` array — one object per column; defines label, width, sort, filter, render
   - `computeExtras(p)` — adds all computed fields to each position object
   - `applyFilters()` — the main filter/sort pipeline
   - `consolidateBySymbol()` — multi-account merging
   - `updateLivePriceCells()` — live price DOM updates
   - `buildExecTable()` — expanded sub-table HTML

6. **`server.py`** — HTTP server + Yahoo Finance proxy + generic SQL endpoint with guards.

---

## Most Important Design Decisions

### 1. Single-file frontend (`dashboard.html`)
No build step. No npm. No webpack. The entire frontend is one HTML file with embedded CSS and JS. This is intentional — it makes deployment trivial (just open the file or serve it) and makes changes easy to reason about. The downside is it gets long (~2300 lines). If you're tempted to split it, don't unless it's causing real pain.

### 2. `data.js` as the data bridge
The Python backend writes `data.js` containing `window.TRADE_DATA = {...}`. The HTML loads it with `<script src="data.js">`. This avoids needing a live backend for the data itself — only prices require the server to be running. It also means the data is trivially inspectable (just open `data.js` in a text editor).

### 3. Rebuild positions on every import
`rebuild_positions()` drops and recreates the entire `positions` table from scratch on every import. This is intentional: it's simpler than incrementally updating positions when new trades arrive, and it ensures FIFO is always computed correctly across the full history. With 196 trades it runs in under a second.

### 4. Computed extras in JavaScript, not Python
`computeExtras(p)` in `dashboard.html` adds derived fields (`_open_qty`, `_pos_type`, `_pnl_per_qty`, `_holding_days`, etc.) at display time. This keeps `data.js` lean and puts display logic where it belongs — in the frontend. The downside: some values are recomputed on every filter change. This is fine at 200 positions; at 10,000 it might need caching.

### 5. FIFO avg buy prices stored in positions table
`fifo_avg_buy_closed` and `fifo_avg_buy_open` are computed during the FIFO pass and stored in the DB. This makes the PnL/Qty column accurate even when positions are merged across accounts — the frontend can do a proper weighted average of these stored values rather than re-doing FIFO in JavaScript.

---

## Design Preferences (carried through the codebase)

- **Light theme, clean design** — modeled on TradesViz. Minimal chrome, data-forward. No dark backgrounds, no heavy gradients.
- **Data accuracy is priority** — if a number can be wrong, fix the number before fixing the style.
- **All columns sortable and filterable** — every new column added should have `filterType`, `filterField`/`filterFn`, and `sortFn` defined.
- **Simple daily workflow** — one command to import, one command to start. Don't add steps.
- **FIFO matching must be correct** — when in doubt, add a diagnostic script rather than guessing.
- **No bold on return rate % columns** — dollar amounts can be bold, percentages should be regular weight.
- **Confirm before destructive actions** — especially `rm -f trades.db`. Always show what would happen first.

---

## FIFO is the Heart of the System

If you're debugging P&L numbers, start in `_fifo()` in `src/db.py`. Add a print statement to trace the lot queue. The diagnostic pattern used during development:

```python
python3 -c "
import sqlite3
conn = sqlite3.connect('trades.db')
conn.row_factory = sqlite3.Row
rows = conn.execute(\"SELECT * FROM trades WHERE symbol='SYMBOL' ORDER BY date\").fetchall()
for r in rows: print(dict(r))
"
```

Then compare against the positions table:
```python
conn.execute(\"SELECT * FROM positions WHERE symbol='SYMBOL'\").fetchall()
```

---

## What to Tackle Next (Priority Order)

1. **Period-specific P&L** — Phase 1 spec is in `.kiro/specs/period-performance/`. Hybrid P&L calculation, historical price caching, daily deltas. This is the next major feature.

2. **Price fetch error indicator** — when `fetchPrice()` fails, update the cell to show a ⚠ instead of `…`. (30 minutes)

3. **CSV export button** — serialize `filtered` to CSV and trigger a download. (1 hour)

4. **Options P&L** — this is the big one. Need to handle `spread_id` grouping and contract multipliers. (Several hours, needs real options trade data to test against.)

5. **Calendar view** — Phase 2 of the time-based performance system. Depends on Phase 1 being complete. See `docs/IDEAS.md` for the design thinking.

---

## Common Mistakes to Avoid

**Don't edit `data.js` by hand.** It's generated on every import and your changes will be overwritten.

**Don't run `rm -f trades.db` casually.** The database is the source of truth. Always confirm with the user first. If you need to test a schema change, use a copy: `cp trades.db trades.db.bak`.

**Don't add columns to the dashboard without adding `filterType` and `sortFn`.** All columns should be sortable and filterable.

**Don't confuse `remaining_qty` with open position size.** `remaining_qty` can be negative (short positions). Use `Math.abs(p.remaining_qty)` for size, check `p.direction` for direction. The `_open_qty` computed field in `computeExtras()` is always the absolute open size.

**Don't try to do FIFO in JavaScript.** It's already done in Python and stored in the DB. The JS just reads and displays. If a P&L number looks wrong, the fix is almost certainly in `_fifo()` or `rebuild_positions()`, not in the dashboard.

**Don't use `pnlBadge()` for return rate % columns.** Use plain colored text (`color:var(--green)`) with no background. This is intentional.

**Don't forget the occurrence-based hash** when adding a new importer. If two rows from the same file have identical `(date, symbol, side, price, qty)`, you need `hash_count[base_h]` to avoid silently dropping the second one.

---

## Benchmark Comparison (Phase 10) — configuration

The Analytics view compares portfolio returns to a market benchmark (default SPY). No setup needed for the default — SPY prices are backfilled automatically on every import. To switch benchmarks:

- **Runtime** (browser-side, affects the Analytics view only):
  ```javascript
  window.TJ_BENCHMARK = 'QQQ';   // before dashboard.html's main script runs, or
  // paste in DevTools console then switch to Analytics to re-fetch
  window.TJ_BENCHMARK_MIN_DAYS = 10;  // lower the 20-day regression threshold
  ```
- **Import time** (server-side, affects what `backfill_all()` caches):
  ```bash
  TJ_BENCHMARK_SYMBOL=QQQ python import_daily.py <csv>   # Mac/Linux
  $env:TJ_BENCHMARK_SYMBOL='QQQ'; python import_daily.py <csv>   # Windows PowerShell
  ```

Changing benchmarks leaves older benchmark history in `daily_prices` — harmless, since the frontend only reads whichever ticker is active for the page lifetime.

---

## UI Polish (Phase 6) — Backup DB + persisted chart heights

**Backup DB** is the new action in the Tools ▾ dropdown (top-right of the header). A click copies `trades.db` to `trades.db.backup-YYYYMMDD-HHMMSS` alongside the original file and toasts the resulting filename. Backups accumulate indefinitely — prune them manually from the project root when they start cluttering directory listings. Avoid clicking Backup DB during an active import; nothing in the Tools menu can start one, but a CLI import running in parallel is fair game to corrupt the copy.

**Persisted chart heights**: Every TradingView chart host (Explore panel and Day Detail symbol cards) has a native bottom-edge resize handle. Heights are persisted per-scope in `localStorage`:

- `tj_tv_explore_height` — Explore panel chart (default 540 px)
- `tj_tv_daydetail_height` — Day Detail symbol card charts (default 500 px)

Values are clamped to `[default, 0.9 × window.innerHeight]` at both read and write; a corrupted or out-of-range value silently falls back to the default, and private-browsing mode (disabled localStorage) is caught in try/except so the resize still works — it just doesn't survive a reload.

**Other Phase 6 controls worth knowing:**

- **Today button** (Row 2, next to Period ▾) — jumps to today via `selectPeriod('today')`.
- **Row 3** appears only when column filters are active or Bulk Tag mode is on; otherwise it reserves zero vertical space.
- **Clickable dates** everywhere they appear (Analytics rollups, Position table Open/Close, expanded execution rows, Explore Executions). Click or press Enter/Space to jump to Day Exploration for that date. Future or empty dates silently no-op.

---

## OHLCV Price History (Phase 7)

The `daily_prices` table now stores full OHLCV (Open / High / Low / Close / Volume) instead of close-only. Day Exploration symbol cards render a TradingView-style market-data header at the top of each card — `O 142.96  H 143.33  L 138.93  C 143.09  +1.52 (+1.07%)`.

**Lazy migration (default):**
Pre-Phase-7 cached rows keep `open/high/low/volume = NULL`. The UI renders `—` placeholders for those fields (`C` and the change display still work — they come from the existing `close_price` column). New rows written after Phase 7 ships (via the normal `backfill_prices.py` import path or on-demand `/api/history` fetches) always have the full tuple.

**Eager rebuild (opt-in):**
```
python tools/backfill_ohlc.py              # rebuild every incomplete symbol
python tools/backfill_ohlc.py --symbol AAPL   # single symbol
python tools/backfill_ohlc.py --dry-run    # preview counts without fetching
```
Rate-limited at 0.5s per chunk (matching `backfill_prices.py`). Full rebuild of a typical ~20k-row cache takes 5-15 minutes. `close_price` is never overwritten on this path — only the four new fields are UPDATEd, guarded by `WHERE (open IS NULL OR ...)` so a concurrent writer can't race us.

**How the migration runs:**
- On every import (`python import_daily.py <csv>`), the importer's `init_db(conn)` call runs the migration.
- On server startup (`python server.py`), `__main__` calls `init_db()` so the columns exist before the first `/api/history` request, even when you start the server before any import.
- The migration is idempotent via `PRAGMA table_info` — running it on an already-migrated database is a no-op.

**If you see "no such column: open" errors:**
You're running an older `server.py` against a fresh `trades.db` that hasn't had the migration applied. Either restart the server (Phase 7's `__main__` runs the migration) or run any import to trigger it via the importer path.

---

## Notes System (Phase 8)

Two new journaling surfaces:

**Per-day notes** — journal entries attached to any calendar date. Appears inside Day Exploration (between the action summary bar and the symbol cards). Supports markdown (bold, italic, lists, links, inline code), image attachments via upload or clipboard paste. Auto-saves every 2 seconds while typing. Calendar cells with notes show a small gray dot in the upper-right corner.

**Per-position notes** — the existing notes field in the Explore panel now renders markdown and has an Edit button. Plain-text notes (pre-Phase-8) continue to render correctly because markdown with no formatting characters reads as plain text.

**Attachments directory:**
Image attachments live in `attachments/YYYY/MM/{uuid}.{ext}` at the project root. The directory is created on first upload, gitignored, and never written directly — all writes go through `POST /api/attachment`. Only PNG, JPEG, GIF accepted; 5 MB max per file.

**Backup caveat:**
The existing `Backup DB` action (Tools dropdown) copies `trades.db` only — **it does NOT include the `attachments/` directory**. For a complete backup, also copy `attachments/` manually:

```
# Mac / Linux
rsync -a attachments/ /path/to/backup/attachments/

# Windows PowerShell
Copy-Item -Recurse attachments -Destination \path\to\backup\attachments
```

**Pruning orphaned attachments:**
Deleting a Day_Note via empty-body + no-attachments automatically deletes the `day_notes` row but does NOT cascade-delete attachments. If you want to reclaim disk space for a date whose note you cleared, delete attachments first (via the `✕` on each chip in edit mode) before clearing the body.

**Schema:**
- `day_notes (date PK, body TEXT, created_at, updated_at)`
- `attachments (id PK, owner_type, owner_key, filename, original_name, mime_type, size_bytes, created_at)` with index on `(owner_type, owner_key)`

Both created via `CREATE TABLE IF NOT EXISTS` in `src/db.py` — fresh installs + existing databases get them automatically on the next `init_db()` call.

**Security notes:**
- Path-traversal attempts in `owner_key` (e.g. `../etc/passwd`) or in `/attachments/*` URLs are rejected with HTTP 403/400.
- Markdown renderer HTML-escapes input before applying transforms, so raw `<script>` in a note renders as literal text.
- Attachment `<img>` URLs must start with `/attachments/` — `javascript:`, `data:`, and off-site URLs don't match the renderer's image pattern.


---

## Cash Flows V1 (Phase 11)

A new fifth top-level view that surfaces what `import_daily.py` was previously silently discarding: Fidelity deposits, withdrawals, transfers, dividends, interest, reinvestments, fees, tax withholdings, contributions, rollovers, and Roth conversions.

### How to use

**Ingest:** Re-import any Fidelity CSV and cash flows backfill automatically.

```
python import_daily.py inputs/Accounts-History.csv
```

You'll see a new log line after the normal trade summary:

```
Cash flows: 284 inserted, 0 skipped (dup), 0 unknown
```

Re-importing the same CSV is idempotent — zero new rows on the second pass.

**Browse:** Open the dashboard, click the **Cash Flows** tab (fifth in the view toggle). Defaults:
- Account filter = All accounts
- Period = whatever the global period filter is set to
- Internal-transfer collapse = ON (you see one row per transfer pair with ⇄ and both account names)
- Reinvestment collapse = ON (you see dividends without the money-market sweep mirror rows)

Toggle off "Collapse internal transfers" or "Collapse dividend reinvests" to see both sides of each pair.

Per-type checkboxes in the filter bar restrict the view to whichever types you care about — useful for questions like "show me all deposits this year" or "what were my dividend payments".

**Per-day view:** Day Exploration now shows a Cash Flows section for any date that had activity. Hidden automatically when the day has no cash flows.

### Known V1 limitations

- **Fidelity only.** Robinhood has its own cash-flow path (Phase 13 preview); the pattern registry below is Fidelity-shaped and lives in `src/importers/fidelity_cash_flows.py`.
- **Employer 401(k) excluded.** Accounts whose name matches `401(K) PLAN` (e.g. `EMPLOYER 401(K) PLAN`) have a different column layout. All their rows are skipped during cash-flow import, and the account is auto-flagged `is_external=1` in the new `accounts` table. A future phase will parse them properly.
- **Mergers / corporate actions skipped.** `MERGER MER ` rows are logged to `import_log.txt` and skipped — they're neither trades nor cash flows.
- **Return of Capital stored as DIVIDEND.** ROC technically adjusts cost basis rather than being dividend income; V1 stores it as DIVIDEND with a `RETURN OF CAPITAL` in `raw_action` for later reprocessing.
- **Analytics numbers unchanged.** The portfolio-return, beta, alpha, tracking error, information ratio, and benchmark chart still use the cumulative-P&L denominator — that's the Phase 12 scope, not Phase 11. Phase 11 is the foundation (it puts deposits + transfers into the DB); Phase 12 uses that foundation to compute proper account equity and time-weighted return.

### Flipping `is_external` for an account

If you want to mark another account as external (e.g., a retirement account you don't want included in Phase 12's equity calculations when that ships), use the existing `/api/db` endpoint:

```
POST /api/db
{
  "action": "execute",
  "sql": "UPDATE accounts SET is_external = 1 WHERE account = ? AND brokerage = ?",
  "params": ["IRA002", "Fidelity"]
}
```

`_EXECUTE_ALLOW` was extended to permit this specific UPDATE in Phase 11.

### Where cash flows come from in your CSV

Grep your Fidelity export for any of these `Action` prefixes:

```
DIVIDEND RECEIVED / REINVESTMENT / INTEREST EARNED / RETURN OF CAPITAL
DIRECT DEPOSIT / DIRECT DEBIT / CHECK RECEIVED / WIRE TRANSFER TO BANK
TRANSFERRED FROM VS / TRANSFERRED TO VS
OTHER DEBIT transfer to Fidelity Crypto / OTHER CREDIT transfer from Fidelity Crypto
Transfer in from brokerage a/c / Transfer out to brokerage a/c
ROLLOVER CASH / CONV TO ROTH / ROTH CONVERSION
CASH CONTRIBUTION / CO CONTR / PARTIC CONTR / PART CONTRIB
FOREIGN TAX PAID / TAX WITHHELD / JOURNALED RSU
```

Rows matching any of these pipe into `cash_flows`. Everything else that's not a trade (and not the MERGER / 401(k) skip patterns) is logged as UNKNOWN in `import_log.txt` — grep the log after an import to see if there are action strings we haven't classified yet.

### Test fixture

`testdata/Fidelity_CashFlows_TestData.csv` covers one sample of every supported pattern plus both transfer pair types, a reinvestment pair, the 401(k) skip, and a merger skip. Regression smoke test in `tests/test_cashflows_import_smoke.py` runs it end-to-end and validates Properties 1-8 from the spec.

---

## Account Equity + Return Metrics (Phase 12)

Phase 12 is where the Analytics numbers finally become meaningful. It uses the Phase 11 cash-flow foundation to compute real account equity per day and derives three return metrics:

- **TWR (Time-Weighted Return)** — "how did my whole portfolio do, ignoring when I deposited money?" Industry-standard, deposit-timing neutral, directly comparable to the benchmark.
- **IRR (Money-Weighted Return)** — "what did my actual dollars earn?" Sensitive to timing. Close to TWR when deposits didn't cluster near wins/losses.
- **Active Return** — "how good was my trading when I was actually trading?" Return on the capital you actually had deployed into positions, excluding parked cash in money-market funds (SPAXX, FDRXX, etc.). Answers the cash-drag question: "how much of my return came from idle cash vs active positioning?"

Every Analytics metric that was broken in Phase 10 (Portfolio Return 1,604%, Beta 125, Tracking Error 2,289%) is now correct — Beta / Alpha / TE / IR got proper denominators automatically via the rewritten `alignReturns()`.

### How to set an opening balance

Accounts imported with a full CSV history don't need opening balances — the equity curve accumulates from zero as deposits + trades land. Accounts that predate their earliest imported CSV need an anchor:

```
# List all accounts + current opening balances
python tools/set_opening_balance.py

# Set opening balance (with confirmation prompt)
python tools/set_opening_balance.py 653290079 25000 2024-01-01
```

Multi-brokerage disambiguation is handled interactively if the same account number appears under two brokerages. Default date is today when omitted.

### Account scope dropdown vs header Account filter

Two intentionally-separate dimensions:

- **Header Account filter** (`#f-account` in Row 2) — affects the trades display on every view (Table, Calendar, What-If, Cash Flows) AND the sidebar Account Equity card.
- **Analytics scope dropdown** (`#analytics-account-scope` at top of Analytics) — affects ONLY the equity curve that feeds TWR / IRR / Active Return / Sharpe / Drawdown / Beta / Alpha.

Switching one does not switch the other. If you want to drill down into a single account end-to-end, set both.

### Which return metric answers which question

| Question | Metric |
|---|---|
| "How did my portfolio do this year, ignoring deposits?" | **TWR** |
| "Did my timing help or hurt me?" | **IRR** (vs TWR gap) |
| "Was I actually good at trading, or was I just lucky with capital allocation?" | **Active Return** |
| "Can I compare this to a fund's published return?" | **TWR** (annualized, if period ≥ 252 days) |
| "What's my effective annual rate on the dollars I actually put in?" | **IRR (annualized)** |

The info (ⓘ) button on each tile explains the formula and shows your current value in plain English.

### Sidebar Account Equity card

Always visible on every view. Five rows:

- **Current Equity** — end-of-period value for the accounts in scope.
- **Period Δ** — equity change from period start to period end.
- **Deposits** — external money in (DEPOSIT, ROLLOVER, CONTRIBUTION, ROTH_CONVERSION).
- **Withdrawals** — external money out (WITHDRAWAL).
- **Net Gain (trading)** — Period Δ minus net external flows. This is what your *trading* earned, isolated from capital you added or removed.

Tracks the header Account filter + global period; updates on every `applyFilters()` call.

### Benchmark chart normalization

Both Portfolio and the benchmark overlay now start at 100% — relative performance is visually instant. Tooltip shows both $ value and % return for the hovered date. Toggle the benchmark overlay via the existing `#bench-overlay-toggle` (unchanged from Phase 10).

### Anomaly badges

If Beta exceeds |5|, Alpha exceeds |200%|, or Tracking Error exceeds 200%, a ⚠ marker appears next to the value. Hover for "unusual value — check data". If you're seeing these badges post-Phase-12, the root cause is usually a missing opening balance on one of your accounts.

### What didn't change

- Any existing API endpoint.
- Cash Flows view, Table view, Calendar view, What-If view — all untouched.
- `trades` / `positions` / `cash_flows` schemas — untouched.
- FIFO logic + `rebuild_positions()` — untouched.
- The existing Phase 10 benchmark overlay toggle, Retry button, unavailable-banner flow.

### Phase 13 follow-ons (not in Phase 12)

Still in backlog (see `BACKLOG.md` → Cash Flows follow-ons): Robinhood cash-flow import, 401(k) plan row schema, manual cash-flow entry UI, corporate-action (merger) handling, RSU vesting modeling, per-symbol return attribution, rolling 30/90-day returns, Deployed Capital sparkline.
