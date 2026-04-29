# Implementation Plan: Period Performance

## Overview

Convert the feature design into incremental coding tasks that build the period-scoped P&L system. Backend changes (Python) come first to establish the data layer, then frontend changes (JavaScript in `dashboard.html`) layer on the hybrid P&L engine, revised filters, period columns, summary card, daily deltas, and day categorization. Property-based tests use Hypothesis (dev-only dependency) and validate the 10 correctness properties from the design.

## Tasks

- [x] 1. Add `daily_prices` table to database schema
  - [x] 1.1 Add `daily_prices` CREATE TABLE and index to the `SCHEMA` string in `src/db.py`
    - Add after the existing `CREATE INDEX` statements
    - Table: `daily_prices` with columns `symbol TEXT NOT NULL`, `date TEXT NOT NULL`, `close_price REAL NOT NULL`, `fetched_at TEXT DEFAULT (datetime('now'))`, `UNIQUE(symbol, date)`
    - Index: `idx_dp_symbol_date ON daily_prices(symbol, date)`
    - _Requirements: 1.1, 1.2_

  - [ ]* 1.2 Write property test for daily_prices unique constraint
    - **Property 1: Daily prices unique constraint**
    - **Validates: Requirements 1.2**
    - Use Hypothesis to generate random (symbol, date) pairs; insert twice with `INSERT OR IGNORE`; assert exactly one row per (symbol, date)

- [x] 2. Implement `/api/history/{SYMBOL}` endpoint in `server.py`
  - [x] 2.1 Add `_proxy_history` method to the `Handler` class in `server.py`
    - Route `GET /api/history/{SYMBOL}` with `?date=YYYY-MM-DD` (single) and `?from=YYYY-MM-DD&to=YYYY-MM-DD` (range) query params
    - Implement `_get_or_fetch_price(conn, symbol, date_str)`: check `daily_prices` cache first, on miss fetch from Yahoo Finance v8 chart endpoint using `period1`/`period2` Unix timestamps, store result with `INSERT OR IGNORE INTO daily_prices`, return price
    - Implement `_get_range_prices(conn, symbol, from_date, to_date)`: query cached prices, identify missing dates, batch-fetch from Yahoo, store, return all prices in range
    - Implement 5-day fallback: `SELECT close_price FROM daily_prices WHERE symbol=? AND date<=? AND date>=date(?,' -5 days') ORDER BY date DESC LIMIT 1`
    - Return 502 with descriptive error on Yahoo failure
    - Validate date format, return 400 on invalid input, return 400 if `from > to`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 1.3, 1.4, 1.5_

  - [x] 2.2 Register the history route in `do_GET` and update `_EXECUTE_ALLOW` regex
    - Add `if path.startswith("/api/history/"):` branch in `do_GET` before the STATIC check
    - Extend `_EXECUTE_ALLOW` regex to include `INSERT\s+OR\s+IGNORE\s+INTO\s+daily_prices`
    - _Requirements: 8.1_

  - [ ]* 2.3 Write property test for price fallback within 5 days
    - **Property 2: Price fallback selects nearest within 5 days**
    - **Validates: Requirements 1.4, 1.5**
    - Use Hypothesis to generate sparse cache entries with random dates; verify fallback returns nearest prior price within 5 days or null

- [x] 3. Checkpoint
  - Ensure the `daily_prices` table is created on DB init and the `/api/history` endpoint works. Run any existing tests. Ask the user if questions arise.

- [x] 4. Fix period filter inclusion logic in `dashboard.html`
  - [x] 4.1 Replace `open_date`-only filter with overlap-based inclusion in `applyFilters()`
    - Change the date filter from checking `open_date` against `[from, to]` to the overlap test: `open_date <= to AND (close_date IS NULL OR close_date >= from)`
    - Specifically replace the two lines `if (from && d && d < from) return false;` / `if (to && d && d > to) return false;` with the new overlap logic using both `open_date` and `close_date`
    - _Requirements: 9.1, 9.2, 9.3, 5.4_

  - [ ]* 4.2 Write property test for period overlap inclusion
    - **Property 6: Period overlap inclusion**
    - **Validates: Requirements 5.4, 9.1, 9.2, 9.3**
    - Use Hypothesis to generate random (open_date, close_date, from, to) tuples; verify inclusion iff `open_date <= to AND (close_date IS NULL OR close_date >= from)`

- [x] 5. Implement hybrid P&L engine in `dashboard.html`
  - [x] 5.1 Add `historicalPriceCache` state and `fetchHistoricalPrices()` function
    - Add `let historicalPriceCache = {}` module-level variable
    - Implement `fetchHistoricalPrices(symbols, dates)` that checks in-memory cache, batches missing prices by symbol using `/api/history/{SYM}?from=...&to=...`, populates cache, returns `{ "SYMBOL|DATE": close_price }` map
    - Implement `getPrice(symbol, date, historicalPrices, livePrices)` helper that resolves weekend dates by walking back up to 5 days to find a weekday price
    - _Requirements: 1.3, 3.3, 3.4, 3.5_

  - [x] 5.2 Implement `computePeriodPnl(position, periodStart, periodEnd, historicalPrices, livePrices)`
    - Handle all position categories from the design: closed during period, partially closed, open at both boundaries, opened during period
    - Realized component: sum `realized_pnl` from sell trades within `[periodStart, periodEnd]`
    - Unrealized component: `(endPrice - referencePrice) × remainingQty` where referencePrice is closing price at period start (pre-existing positions) or avg buy price (positions opened during period)
    - Return `{ periodRealized, periodUnrealizedDelta, periodTotalPnl, priceUnavailable }`
    - _Requirements: 2.1, 2.2, 2.3, 3.1, 3.2, 3.3, 3.4, 3.5_

  - [ ]* 5.3 Write property test for period realized P&L
    - **Property 3: Period realized P&L equals sum of in-period sell trade P&L**
    - **Validates: Requirements 2.1, 2.2, 2.3**
    - Use Hypothesis to generate positions with trades spanning period boundaries; verify `periodRealized` equals sum of sell trade `realized_pnl` within period

  - [ ]* 5.4 Write property test for unrealized delta reference price
    - **Property 4: Unrealized delta uses correct reference price**
    - **Validates: Requirements 3.1, 3.2, 2.3**
    - Use Hypothesis to generate positions with known prices; verify `periodUnrealizedDelta == (endPrice - referencePrice) × remainingQty`

  - [ ]* 5.5 Write property test for weekend date resolution
    - **Property 5: Weekend dates resolve to prior weekday**
    - **Validates: Requirements 3.5**
    - Use Hypothesis to generate dates including weekends; verify price resolution always returns a weekday date

- [x] 6. Checkpoint
  - Ensure the hybrid P&L engine computes correct values and the filter inclusion logic works. Ask the user if questions arise.

- [x] 7. Add period-scoped table columns in `dashboard.html`
  - [x] 7.1 Add `period_pnl` and `period_unreal_delta` columns to the `COLUMNS` array
    - Insert two new column definitions after the existing P&L columns
    - `period_pnl`: header "Period P&L", renders `periodTotalPnl` using `pnlBadge()`, hidden when `currentPeriod === 'all'`
    - `period_unreal_delta`: header "Period Unrealized Δ", renders `periodUnrealizedDelta` using `pnlBadge()`, hidden when `currentPeriod === 'all'`
    - Show "N/A" badge when `priceUnavailable` is true
    - _Requirements: 5.1, 5.2, 5.3_

  - [x] 7.2 Wire `applyFilters()` to call the hybrid P&L engine when a period is active
    - After filtering and consolidation, if period is not `'all'`: collect symbols and boundary dates, call `fetchHistoricalPrices()`, then call `computePeriodPnl()` for each position, store results in `periodPnlData` map keyed by position
    - Attach `_periodPnl`, `_periodUnrealDelta`, `_periodTotalPnl`, `_priceUnavailable` to each position object for column rendering
    - Skip hybrid engine when period is `'all'` (Full Range)
    - _Requirements: 4.2, 5.1, 5.2, 5.3_

- [x] 8. Add period summary card to sidebar in `dashboard.html`
  - [x] 8.1 Extend `renderSidebarStats()` to show period-scoped summary when a period is active
    - When period is not `'all'`: display period total P&L (sum of `periodTotalPnl`), period realized, period unrealized delta, count of positions contributing to each component
    - When period is `'all'`: render existing all-time summary unchanged
    - Add HTML elements for the period stats in the sidebar section (can reuse existing stat card pattern)
    - _Requirements: 4.1, 4.2, 4.3_

  - [ ]* 8.2 Write property test for period summary aggregation
    - **Property 7: Period summary equals sum of position contributions**
    - **Validates: Requirements 4.1**
    - Use Hypothesis to generate sets of position P&L results; verify summary totals equal sums of individual values

- [x] 9. Implement daily P&L delta computation in `dashboard.html`
  - [x] 9.1 Add `getTradingDaysInRange(start, end)` utility function
    - Generate all weekday dates (Mon–Fri) between start and end inclusive
    - Return array of `YYYY-MM-DD` strings
    - _Requirements: 6.3_

  - [x] 9.2 Implement `computeDailyDeltas(positions, periodStart, periodEnd, historicalPrices, livePrices)`
    - For each trading day: compute total P&L as sum of realized (from sells up to that day within period) plus mark-to-market unrealized using that day's closing price
    - Delta = current day total minus previous day total; first day delta = day total minus zero baseline
    - Return `[{ date, totalPnl, delta }]`
    - _Requirements: 6.1, 6.2, 6.3_

  - [ ]* 9.3 Write property test for trading days exclude weekends
    - **Property 9: Trading days exclude weekends**
    - **Validates: Requirements 6.3**
    - Use Hypothesis to generate random date ranges; verify all returned dates are weekdays

  - [ ]* 9.4 Write property test for daily delta consistency
    - **Property 8: Daily delta is difference of consecutive totals**
    - **Validates: Requirements 6.1, 6.2**
    - Use Hypothesis to generate daily P&L sequences; verify `delta[N] == totalPnl[N] - totalPnl[N-1]` for N > 0 and `delta[0] == totalPnl[0]`

- [x] 10. Implement day categorization in `dashboard.html`
  - [x] 10.1 Implement `categorizeDays(positions, periodStart, periodEnd)` function
    - For each trading day in the period: Action if any trade executed, Hold if any position open but no trades, Flat otherwise
    - Return `{ actionDays, holdDays, flatDays }`
    - _Requirements: 7.1, 7.2, 7.3_

  - [x] 10.2 Display day counts in the period summary card
    - Show Action Days, Hold Days, Flat Days counts in the sidebar period summary area
    - Only visible when a period is active
    - _Requirements: 7.4_

  - [ ]* 10.3 Write property test for day categorization exhaustiveness
    - **Property 10: Day categorization is exhaustive and mutually exclusive**
    - **Validates: Requirements 7.1, 7.2, 7.3**
    - Use Hypothesis to generate random position sets with trade dates; verify `actionDays + holdDays + flatDays == totalTradingDays` and categories are mutually exclusive

- [x] 11. Final checkpoint
  - Ensure all components are wired together: period filter includes overlapping positions, hybrid P&L engine computes period-scoped values, period columns appear/hide correctly, summary card shows period stats with day counts, daily deltas compute correctly. Run all tests. Ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Backend tasks (1–2) use Python; frontend tasks (4–10) use JavaScript in `dashboard.html`
- Each task references specific requirements for traceability
- Property tests use Hypothesis (dev-only dependency, not shipped with the app)
- Checkpoints at tasks 3, 6, and 11 ensure incremental validation
