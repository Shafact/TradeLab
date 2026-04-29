# Requirements Document

## Introduction

Phase 7 is a data-layer upgrade that extends TradeLab's price cache from close-only to full OHLCV (Open / High / Low / Close / Volume). The immediate motivation is the Day Exploration panel's per-symbol card header, where users currently see no reference to the day's market action — there is no way to tell whether a trade was executed near the day's high, low, or middle. The target experience is a TradingView-style market-data header rendered above each symbol card's existing content: `O 142.96  H 143.33  L 138.93  C 143.09  +1.52 (+1.07%)`, colored by sign. The same OHLCV foundation unlocks several follow-on features captured in the backlog (calendar heatmap tooltips, sparkline wick bands, retroactive stop-loss hit analysis, entry-vs-day-range execution quality) without having to revisit the price layer again.

Phase 7 is strictly additive. Yahoo's existing `v8/finance/chart` endpoint already returns all five fields in the same response the server fetches today — the backend simply discards four of them before inserting. The `daily_prices` table gains four nullable columns via `ALTER TABLE ADD COLUMN`, backward-compatible with every existing row and every existing consumer. The `close_price` column stays the canonical close so no rename is required. Migration strategy is lazy by default: existing rows keep `open / high / low / volume = NULL` until their next refetch, and the UI falls back to a `—` placeholder when a field is missing. An optional `tools/backfill_ohlc.py` one-shot script provides the eager rebuild path for users who want complete historical OHLCV without waiting for organic refetches.

The phase is deliberately narrow. Two backend files change (`src/db.py` for the schema migration, `server.py` + `backfill_prices.py` for the Yahoo parse extension) and one frontend file changes (`dashboard.html` for the new header row). No new dependencies (Python stdlib only, vanilla HTML/CSS/JS), no new Python packages, no npm, no build steps. Every existing API response stays backward compatible — new fields are added, none are removed or renamed. Every existing cache consumer keeps working. The phase depends only on infrastructure already in place: the existing `daily_prices` table, the existing `/api/history/{SYMBOL}` endpoint, the existing `backfill_prices.py` module, and the existing `renderActionSymbolSection` / `renderHoldSymbolSection` functions.

Deferred to future phases so this one stays shippable:

- Calendar heatmap tooltip with OHLC range — future polish phase
- Sparkline wick bands — future visualization phase
- Retroactive stop-loss hit analysis — future analytics phase
- Entry-vs-day-range execution quality metric — future analytics phase
- Dividends / splits capture — same Yahoo endpoint, but separate data shape and separate phase

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, summary statistics, and the Day_Exploration_Panel.
- **Day_Exploration_Panel**: The existing slide-in panel opened by `openDayDetail(dateStr)` that renders one Symbol_Card per symbol for the given date.
- **Symbol_Card**: The existing per-symbol content rendered inside the Day_Exploration_Panel. Two variants: Action_Symbol_Card (symbols with trades on the day, rendered by `renderActionSymbolSection`) and Hold_Symbol_Card (symbols with an open position but no trades on the day, rendered by `renderHoldSymbolSection`).
- **OHLCV**: The canonical set of five market-data fields for one symbol on one date — Open price, High price, Low price, Close price, and Volume (shares traded).
- **OHLCV_Header_Row**: A new row rendered at the top of every Symbol_Card containing the OHLCV market-data display. Format mirrors TradingView's compact header — `O N.NN  H N.NN  L N.NN  C N.NN  ±N.NN (±N.NN%)` — with each of O / H / L / C prefix letters muted and the numbers in the normal text color. The ± absolute change and ±% change are colored green (positive), red (negative), or muted (flat), and computed as `close − prior_close` and `(close − prior_close) / prior_close × 100`.
- **Prior_Close**: The close price of the same symbol on the most recent trading day strictly before the Symbol_Card's date. Used as the reference point for the ± absolute and ±% change components of the OHLCV_Header_Row. Resolved via the existing `daily_prices` cache, walking back up to 5 trading days to tolerate weekends and holidays, and returning `null` when no such price exists in the cache.
- **Price_Cache**: The existing `daily_prices` table in `trades.db`. Before Phase 7 it stores `(symbol, date, close_price, fetched_at)`; after Phase 7 it also stores `open`, `high`, `low`, and `volume` as four new nullable columns.
- **Schema_Migration**: An additive `ALTER TABLE daily_prices ADD COLUMN` sequence executed inside the existing schema-init block in `src/db.py` that runs on every connect. Each `ADD COLUMN` is guarded by an `is_column_present(table, col)` check so the migration is idempotent — no version tracking required.
- **Yahoo_Chart_Endpoint**: The existing `https://query2.finance.yahoo.com/v8/finance/chart/{SYMBOL}` endpoint already used by `server.py` and `backfill_prices.py`. Its response body contains the full OHLCV tuple in `chart.result[0].indicators.quote[0]` with fields `open`, `high`, `low`, `close`, and `volume`. Phase 7 changes only which of those fields the parser plucks.
- **Backfill_Script**: The existing `backfill_prices.py` CLI tool that runs as part of every import to populate missing dates in the Price_Cache. Phase 7 extends its parse loop to capture all five OHLCV fields and its INSERT statement to write all five.
- **OHLC_Rebuild_Script**: A new optional CLI tool at `tools/backfill_ohlc.py` that walks every existing `(symbol, date)` row in the Price_Cache with any of `open / high / low / volume` NULL and re-fetches the full OHLCV from the Yahoo_Chart_Endpoint. Independent from the regular import; user runs it when they want complete historical OHLCV now instead of incrementally.
- **History_Endpoint**: The existing `GET /api/history/{SYMBOL}` endpoint exposed by `server.py`. Supports `?date=YYYY-MM-DD` (single-day) and `?from=YYYY-MM-DD&to=YYYY-MM-DD` (range) query modes. Phase 7 extends both response shapes to include the four new OHLCV fields alongside the existing `close_price`.
- **History_Endpoint_Single_Response**: The single-day response body — currently `{"symbol": "...", "date": "...", "close_price": N, "cached": bool}`. After Phase 7: adds `"open": N | null`, `"high": N | null`, `"low": N | null`, `"volume": N | null` as four additional top-level keys. No existing key is removed or renamed.
- **History_Endpoint_Range_Response**: The date-range response body — currently `{"symbol": "...", "prices": [{"date": "...", "close_price": N}, ...]}`. After Phase 7: each element in `prices` also has `"open"`, `"high"`, `"low"`, `"volume"` keys, each either a number or `null`.
- **Fetch_Symbol_OHLC_Helper**: A new module-level JavaScript function in `dashboard.html` — `fetchSymbolOHLC(symbol, date)` — that returns a Promise resolving to `{ open, high, low, close, volume, priorClose }` or `null` when data is unavailable. Internally hits the History_Endpoint with a small range that includes both the requested date and enough prior trading days to compute Prior_Close. Results are memoized per `(symbol, date)` for the page lifetime so repeated renders (filter changes, panel reopens) never re-fetch.
- **Lazy_Migration**: The default migration strategy. Existing Price_Cache rows keep `open / high / low / volume = NULL` until their next organic refetch via the Backfill_Script or History_Endpoint. New rows written after Phase 7 ships always populate all five fields from the Yahoo_Chart_Endpoint response. No forced rebuild is performed by the schema migration.
- **Eager_Migration**: The opt-in migration strategy invoked by running the OHLC_Rebuild_Script. One-time walk of the Price_Cache that refetches every row with any NULL OHLCV field.
- **Missing_OHLCV_Placeholder**: The string `"—"` (em-dash) rendered in the OHLCV_Header_Row when the Price_Cache returns NULL for any of open / high / low / close. An entire row with `close_price = NULL` is never rendered — the header row is only shown when at least `close` is available.
- **Change_Display**: The `±N.NN (±N.NN%)` portion of the OHLCV_Header_Row. Absolute change is rendered with two decimals; percent change with two decimals. Both use the standard text-color mapping — `pos` class for positive, `neg` for negative, `neu` for `|change| < 0.005`. When Prior_Close is null, Change_Display renders as the Missing_OHLCV_Placeholder.
- **System**: The combined TradeLab frontend (`dashboard.html`) and Python backend (`server.py` + `src/db.py` + `backfill_prices.py` + the new OHLC_Rebuild_Script) that together serve the Dashboard.

## Requirements

### Requirement 1: Schema Migration for OHLCV Columns

**User Story:** As a developer maintaining TradeLab, I want the `daily_prices` table to gain four new nullable columns for Open, High, Low, and Volume via an additive migration, so that existing rows remain valid and existing consumers continue to read `close_price` unchanged.

#### Acceptance Criteria

1. THE Schema_Migration SHALL add four new columns to `daily_prices` via `ALTER TABLE daily_prices ADD COLUMN` statements, one per field: `open REAL`, `high REAL`, `low REAL`, `volume INTEGER`.
2. THE Schema_Migration SHALL be idempotent — each `ADD COLUMN` is guarded by a check against SQLite's `PRAGMA table_info(daily_prices)`, so a second run of the migration on an already-migrated database is a no-op and does not raise.
3. THE Schema_Migration SHALL run automatically on every `init_db()` call, immediately after the existing `CREATE TABLE IF NOT EXISTS daily_prices` and index creation blocks in the schema-init sequence.
4. THE Schema_Migration SHALL NOT modify, rename, or drop any existing column — `symbol`, `date`, `close_price`, and `fetched_at` remain exactly as they are today.
5. THE Schema_Migration SHALL leave every existing row's `open`, `high`, `low`, and `volume` values as NULL.
6. WHEN the migration runs on a database that already has some or all of the four new columns present (e.g. from a previous run that added `open` but was interrupted before adding `high`), THE Schema_Migration SHALL add only the missing columns and succeed without error.
7. THE Schema_Migration SHALL require no schema-version table, no separate migration runner, and no manual step from the user; it runs on every `init_db()` invocation as part of normal application boot.

### Requirement 2: Backfill Script Extension for OHLCV Capture

**User Story:** As a trader who runs imports regularly, I want `backfill_prices.py` to capture the full OHLCV tuple from Yahoo on every fetch, so that newly cached dates come with complete market data and I never have to re-fetch them just to get O/H/L/V later.

#### Acceptance Criteria

1. THE Backfill_Script SHALL extract `open`, `high`, `low`, `close`, and `volume` arrays from `result[0].indicators.quote[0]` of the Yahoo_Chart_Endpoint response, not just `close`.
2. THE Backfill_Script SHALL yield five-tuples `(date_str, open, high, low, close, volume)` from its `fetch_prices_from_yahoo()` helper, replacing the current two-tuple `(date_str, close_price)` shape. When Yahoo returns `None` for any of open / high / low / volume on a given date, the script SHALL pass `None` through to the insert step unchanged.
3. THE Backfill_Script SHALL skip a date entirely when `close` is `None` for that date, preserving the current "no close → no row" invariant.
4. THE Backfill_Script SHALL write all five OHLCV fields via an extended `INSERT OR IGNORE INTO daily_prices (symbol, date, close_price, open, high, low, volume, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)` statement, preserving the existing `close_price` column as the canonical close.
5. WHEN the Backfill_Script encounters a `(symbol, date)` row that already exists in the Price_Cache with a non-NULL `close_price` but one or more NULL OHLCV fields, THE Backfill_Script SHALL NOT update the existing row during a normal incremental backfill — rewriting an already-cached close is out of scope for the regular import path, and the OHLC_Rebuild_Script (Requirement 3) is the explicit tool for that job.
6. THE Backfill_Script SHALL leave every other aspect of its behavior unchanged — the same `get_symbol_ranges()`, `get_cached_dates()`, rate-limiting, `backfill_all()` orchestration, `--dry-run` and `--quiet` flags, logging output, and single-symbol vs all-symbols modes. Only the parse and INSERT statements change.

### Requirement 3: Optional OHLC Rebuild Script

**User Story:** As a trader who wants complete historical OHLCV for every already-cached date without waiting for organic refetches, I want an opt-in one-shot CLI tool that re-fetches every row with any NULL OHLCV field, so that I can migrate my existing cache in a single run when it's convenient.

#### Acceptance Criteria

1. THE System SHALL provide a new CLI tool at `tools/backfill_ohlc.py` that performs the Eager_Migration.
2. THE OHLC_Rebuild_Script SHALL identify target rows via `SELECT symbol, date FROM daily_prices WHERE open IS NULL OR high IS NULL OR low IS NULL OR volume IS NULL`, grouped by symbol so each symbol's dates are fetched in a single Yahoo_Chart_Endpoint call (or chunked when the range exceeds 180 days, matching the Backfill_Script's existing chunking).
3. THE OHLC_Rebuild_Script SHALL issue an `UPDATE daily_prices SET open=?, high=?, low=?, volume=? WHERE symbol=? AND date=?` (note: leaves `close_price` unchanged to avoid accidentally overwriting a hand-validated close) for every date whose Yahoo response contains a non-NULL value for the field being updated.
4. THE OHLC_Rebuild_Script SHALL print a summary on completion — `Rebuilt OHLCV for N symbols, M dates` — matching the tone of the existing Backfill_Script output.
5. THE OHLC_Rebuild_Script SHALL honor a `--dry-run` flag that skips the UPDATE step and only prints what would be rewritten, mirroring the Backfill_Script's dry-run behavior.
6. THE OHLC_Rebuild_Script SHALL honor a `--symbol SYM` flag to limit rebuild to a single symbol; when omitted, every symbol with at least one incomplete row is processed.
7. THE OHLC_Rebuild_Script SHALL be optional — the rest of Phase 7 must function correctly for users who never run it, with the Missing_OHLCV_Placeholder rendered for pre-migration rows until they are organically refetched.

### Requirement 4: History Endpoint Returns Full OHLCV

**User Story:** As the frontend consuming the History_Endpoint, I want every response to include the full OHLCV tuple alongside the existing `close_price`, so that I can render the OHLCV_Header_Row without adding any new endpoint.

#### Acceptance Criteria

1. WHEN the History_Endpoint is called with `?date=YYYY-MM-DD`, THE History_Endpoint SHALL return a JSON object containing the existing keys (`symbol`, `date`, `close_price`, `cached`) plus four new keys — `open`, `high`, `low`, `volume` — each set to the corresponding column value from the Price_Cache, or `null` when that column is NULL for the row.
2. WHEN the History_Endpoint is called with `?from=YYYY-MM-DD&to=YYYY-MM-DD`, THE History_Endpoint SHALL return a JSON object where the `prices` array contains one element per cached date with the existing `date` and `close_price` keys plus four new keys — `open`, `high`, `low`, `volume` — each set to the corresponding column value or `null`.
3. WHEN the History_Endpoint is called against a date not present in the Price_Cache, THE History_Endpoint SHALL fetch from the Yahoo_Chart_Endpoint and write the full OHLCV tuple to the Price_Cache using the same extended INSERT statement as the Backfill_Script (Requirement 2.4). The fetch-and-store path SHALL populate all five fields in a single round trip.
4. THE History_Endpoint SHALL NOT change the order, naming, type, or semantics of any existing response key. The additions are strictly additive so any existing consumer that reads `close_price` continues to work with zero change.
5. THE History_Endpoint's nearest-prior-price fallback SQL (currently `SELECT close_price FROM daily_prices WHERE symbol=? AND date<=? AND date>=date(?,'-5 days') ORDER BY date DESC LIMIT 1`) SHALL be extended to also return the four new columns — `SELECT close_price, open, high, low, volume FROM daily_prices ...` — so single-day responses retain full OHLCV even when the requested date falls on a market holiday.
6. THE `_EXECUTE_ALLOW` regex in `server.py` SHALL be extended so `INSERT OR IGNORE INTO daily_prices` with the new six-column shape remains allowed, and the new `UPDATE daily_prices SET open=?, high=?, low=?, volume=? WHERE symbol=? AND date=?` statement used by the OHLC_Rebuild_Script is permitted when executed via `/api/db`.

### Requirement 5: Frontend Fetch Helper for Symbol OHLC

**User Story:** As a Symbol_Card renderer, I want a single memoized helper that resolves both the current-day OHLCV and the Prior_Close in one call, so that rendering logic stays simple and repeated renders for the same `(symbol, date)` never re-fetch.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a module-level `fetchSymbolOHLC(symbol, date)` function that returns a Promise resolving to either an object with shape `{ open, high, low, close, volume, priorClose }` (all numeric fields, some may be `null`) or `null` when no data is available for the symbol/date.
2. THE Fetch_Symbol_OHLC_Helper SHALL memoize results in a module-level `Map` keyed by `` `${symbol}|${date}` ``, so every call with the same arguments after the first returns the same Promise instance without a new fetch.
3. THE Fetch_Symbol_OHLC_Helper SHALL fetch a small date range — from `date - 10 calendar days` through `date` — to guarantee the Prior_Close is included even across three-day weekends and market holidays. The exact prior-trading-day selection SHALL walk the returned `prices` array backward from the requested date and pick the most recent strictly-prior entry whose `close_price` is non-null, returning `null` for `priorClose` when no such entry exists within the fetched window.
4. WHEN the History_Endpoint returns an empty `prices` array or an error response, THE Fetch_Symbol_OHLC_Helper SHALL resolve to `null` without throwing.
5. THE Fetch_Symbol_OHLC_Helper SHALL NOT mutate any global state other than its own memo Map. It SHALL NOT write to `localStorage`, emit toast messages, or modify the DOM.
6. THE Fetch_Symbol_OHLC_Helper SHALL tolerate non-finite inputs by returning `null` when either `symbol` or `date` is empty, null, undefined, or not a valid YYYY-MM-DD date string.

### Requirement 6: OHLCV Header Row Rendering

**User Story:** As a trader looking at a day in the Day_Exploration_Panel, I want every Symbol_Card to show a TradingView-style OHLCV header row at the top of the card, so that I can see the day's market action context alongside my own activity without leaving the panel.

#### Acceptance Criteria

1. WHEN a Symbol_Card is rendered (Action_Symbol_Card or Hold_Symbol_Card) and the Fetch_Symbol_OHLC_Helper resolves with non-null data, THE Symbol_Card SHALL render an OHLCV_Header_Row at the top of the card, immediately before the existing symbol-name + action-badge header that exists today.
2. THE OHLCV_Header_Row SHALL render the four letters `O`, `H`, `L`, `C` as muted-color prefixes and the corresponding numeric values in the primary text color, all separated by a tab-like horizontal spacing consistent with the screenshot the user provided (roughly 12px gaps). Each numeric value uses two decimals and standard US number formatting.
3. THE OHLCV_Header_Row SHALL render the Change_Display immediately after the `C` value, formatted as `±N.NN (±N.NN%)`. The absolute change uses two decimals with an explicit `+` or `−` sign (never `-`; prefer Unicode `−` / `+`), and the percent change uses two decimals with the same sign convention, wrapped in parentheses.
4. WHEN the absolute change is within `[-0.005, 0.005)` (i.e. rounds to `$0.00`), THE Change_Display SHALL render with the `neu` (neutral) text color class and the literal characters `+0.00 (+0.00%)`.
5. WHEN the Fetch_Symbol_OHLC_Helper resolves with `close` present but `open`, `high`, or `low` NULL, THE OHLCV_Header_Row SHALL render the Missing_OHLCV_Placeholder for each NULL field individually. E.g. a pre-migration row might render `O —  H —  L —  C 142.96  +1.50 (+1.06%)`.
6. WHEN the Fetch_Symbol_OHLC_Helper resolves with `priorClose` NULL, THE Change_Display SHALL render as the Missing_OHLCV_Placeholder — `—` — instead of a zero-valued change.
7. WHEN the Fetch_Symbol_OHLC_Helper resolves with `null` or with `close` NULL, THE Symbol_Card SHALL omit the OHLCV_Header_Row entirely and render the rest of the card exactly as it does today. No "data unavailable" banner is required for this case.
8. THE OHLCV_Header_Row SHALL use hex or rgba color literals exclusively — no `var()` inside any SVG presentation attribute and no `var()` usage that is known to trip the cross-device-compatibility rule.
9. THE OHLCV_Header_Row SHALL be keyboard-transparent — it contains no interactive elements, so there are no new Tab stops or focus rings to validate.

### Requirement 7: Asynchronous Rendering Without Blocking Card Layout

**User Story:** As a trader opening the Day_Exploration_Panel, I want the Symbol_Card layout to render immediately with a placeholder OHLCV row that populates when the fetch completes, so that opening a day does not feel slow when Yahoo is slow.

#### Acceptance Criteria

1. WHEN a Symbol_Card is first rendered, THE Dashboard SHALL emit a placeholder OHLCV_Header_Row DOM node with stable dimensions and the text content `Loading…` in the muted color.
2. WHEN the Fetch_Symbol_OHLC_Helper's Promise resolves with non-null data, THE Dashboard SHALL replace the placeholder with the real OHLCV_Header_Row in place, without re-rendering or reflowing the rest of the card.
3. WHEN the Fetch_Symbol_OHLC_Helper's Promise resolves with `null` or `close` NULL, THE Dashboard SHALL remove the placeholder from the DOM so the card collapses back to its pre-Phase-7 visual layout.
4. THE Dashboard SHALL NOT await the Fetch_Symbol_OHLC_Helper's Promise inside the synchronous render path of the Day_Exploration_Panel. The panel's paint SHALL complete without ever blocking on a price fetch.
5. WHEN a user closes the Day_Exploration_Panel while a fetch is in flight, THE Dashboard SHALL let the fetch resolve into the memo (so a later re-open is instant) but not attempt to write to the detached DOM nodes.

### Requirement 8: Documentation and Migration Path

**User Story:** As a future contributor reading the docs, I want every OHLCV-related change documented in the same place existing schema and endpoint details live, so that I understand what columns exist, where they are populated, and how to rebuild my cache.

#### Acceptance Criteria

1. THE `docs/ARCHITECTURE.md` "Database Schema" section SHALL be updated so the `daily_prices` table description lists all eight columns with their types and semantics.
2. THE `docs/ARCHITECTURE.md` SHALL gain a short "OHLCV Price History (Phase 7)" section that documents the Lazy_Migration default, the Eager_Migration via OHLC_Rebuild_Script, the extended History_Endpoint response shape, and the `fetchSymbolOHLC` memo pattern.
3. THE `docs/CHANGELOG.md` SHALL gain a dated Phase 7 entry summarizing the schema additions, the Backfill_Script extension, the OHLC_Rebuild_Script, the History_Endpoint additive response, the new `fetchSymbolOHLC` helper, and the OHLCV_Header_Row.
4. THE `docs/HANDOFF.md` SHALL gain a brief note explaining that existing rows remain `open/high/low/volume = NULL` until refetched, and that running `python tools/backfill_ohlc.py` performs the one-time eager rebuild.
5. THE `docs/BACKLOG.md` entry for "Full OHLCV price history" SHALL be removed (it moves into the completed-in-Phase-7 set) OR marked with a completion date, whichever matches the conventions of prior phases.

### Requirement 9: Compatibility and Non-Regression

**User Story:** As a user who already has trades imported and a full price cache, I want the Phase 7 migration to run invisibly on my next app boot, with zero data loss, zero broken features, and no action required on my part until I choose to run the optional rebuild script, so that the upgrade is completely safe.

#### Acceptance Criteria

1. THE Phase 7 migration SHALL be data-loss-safe — no existing row in `daily_prices` loses its `close_price`, `symbol`, `date`, or `fetched_at` value.
2. THE Phase 7 changes SHALL be feature-safe — every existing behavior that reads `close_price` (Hybrid P&L engine, period-performance, calendar heatmap, sparklines, benchmark comparison) SHALL continue to function identically without any change to those modules.
3. THE Phase 7 response additions SHALL be API-safe — no existing consumer of the History_Endpoint or the `/api/db` interface is broken by the additional response keys. Old clients that ignore new fields keep working; new clients that read them get OHLCV.
4. THE Phase 7 frontend additions SHALL be layout-safe — no pre-existing Symbol_Card element is moved, resized, or restyled beyond the insertion of the OHLCV_Header_Row above the existing header. The existing `.dd-sym-header`, `.dd-sym-name`, action-badge classes, sparkline slots, trades table, and hold-stat grid are untouched.
5. THE Phase 7 frontend additions SHALL obey the cross-device-compatibility steering rule — no `var()` in SVG presentation attributes, no stacked `margin-left:auto` in a single flex row, prefer `gap` over per-child margin, verified on Windows Chrome and macOS Chrome at both 1440px+ and <720px viewports.
6. THE Phase 7 changes SHALL NOT introduce any new frontend dependency, Python package, CDN-loaded script, or build step. All existing project-conventions (stdlib-only Python, vanilla HTML/CSS/JS, single-file frontend, SQLite-only storage) remain satisfied.
