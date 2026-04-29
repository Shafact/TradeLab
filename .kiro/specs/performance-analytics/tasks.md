# Implementation Plan: Performance Analytics

## Overview

Phase 4 adds a Performance Analytics view to `dashboard.html` — a third view mode alongside Table and Calendar. Implementation is pure frontend (no server, no schema, no new endpoints). All work lives in `dashboard.html` and reuses existing Phase 1–3 functions (`computeDailyDeltas`, `categorizeDays`, `categorizeDaysMap`, `getTradingDaysInRange`, `fetchHistoricalPrices`, etc.).

Tasks are organized bottom-up so that pure computation helpers are built and testable before rendering wires them into the DOM. Property-based tests are optional sub-tasks (marked with `*`) placed immediately after each metric function to catch regressions early. Checkpoints gate major integration points.

Convert the feature design into a series of prompts for a code-generation LLM that will implement each step with incremental progress. Make sure that each prompt builds on the previous prompts, and ends with wiring things together. There should be no hanging or orphaned code that isn't integrated into a previous step. Focus ONLY on tasks that involve writing, modifying, or testing code.

## Tasks

- [x] 1. Scaffold analytics view shell in dashboard.html
  - [x] 1.1 Add "Analytics" button to `#view-toggle` and wire it into view switching
    - Add third `<button id="btn-analytics-view" class="view-btn">Analytics</button>` to the existing `#view-toggle` segmented control
    - Extend the view toggle click handlers and `applyFilters()` dispatcher to support `currentView === 'analytics'` branch that hides `#tbl-wrap` and `#calendar-wrap` and shows `#analytics-wrap`
    - Ensure the `.active` class follows the selected button
    - _Requirements: 10.1, 10.2_

  - [x] 1.2 Add `#analytics-wrap` container with collapsible sections and period label
    - Create `#analytics-wrap` block (initially `display:none`) containing `#analytics-period-label` and three `<section class="analytics-section">` elements for Key Metrics, Action vs Hold, and Rollup Summaries
    - Each section has a clickable header with a caret and `h3`, and a body holding its render targets (`#an-key-metrics-grid`, `#an-action-hold-grid`, `#an-rollup-weekly`, `#an-rollup-monthly`, `#an-rollup-quarterly`)
    - Add a section-header click handler that toggles a `.collapsed` class on the parent `<section>`
    - _Requirements: 10.3, 10.5_

  - [x] 1.3 Add CSS for analytics panel, metric cards, rollup tables, and collapse behavior
    - Style `.analytics-section`, `.analytics-section-header`, `.collapse-caret` (rotate when collapsed), and `.analytics-section-body` (hide when `.collapsed`)
    - Style metric card grid (`.stat-cell` reuse where possible), action-vs-hold grid, and `.rollup-table` with `.num` right-alignment and `.total-row` footer
    - Add heatmap cell styling hooks for positive/negative RGB tint application
    - _Requirements: 10.3_

- [x] 2. Period bounds and equity curve helpers
  - [x] 2.1 Implement `resolvePeriodBounds()`
    - Return `{start, end}` from `currentFrom`/`currentTo` when a specific period is active
    - When `currentPeriod === 'all'`, walk `filtered` to find `min(open_date)` and `max(close_date || today)` and return that span
    - _Requirements: 10.6, 11.3_

  - [x] 2.2 Implement `buildPeriodEquityCurve(deltas)` and `resolveEquityCurve(deltas)`
    - `buildPeriodEquityCurve`: map `computeDailyDeltas` output to `[{date, equity, dayStartEquity}]`, where `equity = totalPnl` and `dayStartEquity` is the prior row's `equity` (0 for the first row)
    - `resolveEquityCurve`: when `currentPeriod === 'all'` and `DATA.equity_curve` is non-empty, derive the same `{date, equity, dayStartEquity}` shape from `DATA.equity_curve`; otherwise delegate to `buildPeriodEquityCurve`
    - _Requirements: 11.3, 11.4_

- [x] 3. Action-vs-Hold bucketing
  - [x] 3.1 Implement `computeActionVsHoldBreakdown(deltas, catMap)`
    - Partition each day in `deltas` into exactly one of `{buy, sell, mixed, hold, flat}` using `catMap.get(date)`; also aggregate into a combined `action` bucket (= buy + sell + mixed)
    - Return `{action, buy, sell, mixed, hold, flat}` where each value is `{total, avg, count}`; `avg` is `null` for empty buckets
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8_

  - [ ]* 3.2 Write property test for action-vs-hold bucketing
    - **Property 1: Action-vs-Hold bucketing partition and aggregation**
    - **Validates: Requirements 1.3, 1.4, 1.5, 1.6**

- [x] 4. Heatmap intensity
  - [x] 4.1 Implement `computeHeatmapIntensity(dailyDeltaMap)`
    - Compute `maxAbs = max(|delta|)` across the map
    - For each date return `{sign, intensity, alpha}` where `intensity = |delta| / maxAbs` (or 0 when `maxAbs === 0` or `|delta| < 0.005`), `alpha = 0.08 + (0.45 - 0.08) * intensity` when `intensity > 0` else 0, and `sign` is `'pos'`/`'neg'`/`'neu'`
    - _Requirements: 2.2, 2.3, 2.4_

  - [ ]* 4.2 Write property test for heatmap intensity formula
    - **Property 2: Heatmap intensity formula and alpha mapping**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.4**

  - [x] 4.3 Integrate heatmap coloring into `renderCalendar()`
    - Build a per-displayed-month `dailyDeltaMap` from `computeDailyDeltas` output, call `computeHeatmapIntensity`, and apply `cell.style.backgroundColor = rgba(22,163,74,alpha)` / `rgba(220,38,38,alpha)` per day; clear the background for neutral cells
    - Preserve existing cell content (day number, P&L value, trade count, category indicators) unchanged
    - _Requirements: 2.1, 2.5_

- [x] 5. Checkpoint - Ensure all tests pass
  - Verify the Analytics button toggles views correctly, the calendar heatmap renders without regressing existing calendar cell content, and helper functions pass their property tests
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Core metric computations
  - [x] 6.1 Implement `computeSharpeRatio(deltas, equityCurve)`
    - Build `returns[i] = delta[i] / dayStartEquity[i]` skipping days where `dayStartEquity <= 0` or missing
    - Return `{value: null, reason: 'insufficient data'}` when fewer than 2 valid returns
    - Compute sample stddev with Bessel's correction (n−1); return `{value: null, reason: 'zero variance'}` when stddev is 0
    - Otherwise return `{value: (mean/std) * Math.sqrt(252), reason: null, sampleSize: returns.length}`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [ ]* 6.2 Write property test for Sharpe ratio formula
    - **Property 4: Sharpe ratio formula**
    - **Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5**

  - [x] 6.3 Implement `computeMaxDrawdown(equityCurve)`
    - Return `{value: null, reason: 'insufficient data'}` when fewer than 2 points
    - Walk the curve tracking the running peak; on each row compute `dd = peak - equity` and record the worst `{amount, percent, peakDate, troughDate}`
    - Return `amount` and `percent` as negative values; `amount = 0` when the curve is monotonically non-decreasing
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

  - [ ]* 6.4 Write property test for max drawdown algorithm
    - **Property 5: Max drawdown algorithm correctness**
    - **Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6**

  - [x] 6.5 Implement `computeWinRate(positions, start, end)`
    - Filter to closed positions with `close_date` in `[start, end]`
    - Return `{winRate, totalClosed, winners, losers, avgWin, avgLoss, profitFactor, grossProfit, grossLoss}`; win rate `null` when no closed positions; profit factor `null` when `grossLoss === 0` and `grossProfit === 0`, `Infinity` when `grossLoss === 0` and `grossProfit > 0`
    - _Requirements: 8.1, 8.3, 8.4_

  - [ ]* 6.6 Write property test for win rate and trade statistics
    - **Property 6: Win rate and trade statistics**
    - **Validates: Requirements 8.1, 8.3, 8.4**

  - [x] 6.7 Implement `computeWinRateByDow(deltas)`
    - Group deltas by weekday (Mon–Fri); return `{Mon, Tue, Wed, Thu, Fri}` where each value is `wins / total` or `null` when no deltas exist for that weekday
    - _Requirements: 8.2_

  - [ ]* 6.8 Write property test for win rate by day of week
    - **Property 7: Win rate by day of week**
    - **Validates: Requirements 8.2**

  - [x] 6.9 Implement `computeTimeInMarket(catMap)`
    - Iterate `catMap` values; count `inMarket = hasBuy || hasSell || isHold` and `flat` otherwise; `total = inMarket + flat`
    - Return `{pct: (inMarket/total)*100 or null, inMarket, flat, total}`
    - _Requirements: 9.1, 9.5, 9.6_

  - [ ]* 6.10 Write property test for time-in-market identity
    - **Property 8: Time-in-market ratio and category identity**
    - **Validates: Requirements 9.1, 9.6**

  - [x] 6.11 Implement `computeAverageHoldDuration(positions, start, end)`
    - Filter to closed positions with `close_date` in `[start, end]`; compute calendar-day durations between `open_date` and `close_date`
    - Return `{overall, byAssetType, totalClosed}`; `overall = null` when zero closed positions; `byAssetType[t]` is the mean duration for each asset type present
    - _Requirements: 9.2, 9.3, 9.4_

  - [ ]* 6.12 Write property test for average hold duration
    - **Property 9: Average hold duration**
    - **Validates: Requirements 9.2, 9.3, 9.4**

- [x] 7. Rollup computation
  - [x] 7.1 Implement `bucketKey(dateStr, grouping)` and `formatBucketLabel(key, grouping)`
    - `bucketKey`: `'week'` returns ISO week as `YYYY-Www`, `'month'` returns `YYYY-MM`, `'quarter'` returns `YYYY-Qn`
    - `formatBucketLabel`: human-friendly labels — `"Mar 3–7"` (Mon–Fri range) or `"Week 10, 2025"` fallback for week; `"March 2025"` for month; `"Q1 2025"` for quarter
    - _Requirements: 3.1, 4.1, 5.1_

  - [x] 7.2 Implement `computeRollups(deltas, catMap, grouping)`
    - Group deltas by `bucketKey`; for each bucket aggregate `totalPnl`, `trades` (count across `filtered` positions with activity in range), `actionDays`, `holdDays`, `tradingDays`, `winRate`
    - Return rows sorted in descending order by bucket key (most recent first)
    - Omit buckets with zero trading days
    - _Requirements: 3.1, 3.2, 3.4, 3.5, 4.1, 4.2, 4.4, 4.5, 5.1, 5.2, 5.4, 5.5_

  - [ ]* 7.3 Write property test for generalized rollup bucketing
    - **Property 3: Generalized rollup bucketing and aggregation**
    - **Validates: Requirements 3.1, 3.2, 3.4, 3.5, 4.1, 4.2, 4.4, 4.5, 5.1, 5.2, 5.4, 5.5**

- [x] 8. Checkpoint - Ensure all tests pass
  - Verify every metric function produces expected output for simple example inputs and passes its property test
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. Rendering functions
  - [x] 9.1 Implement `renderPeriodLabel(start, end)`
    - Render the current analysis date range into `#analytics-period-label` (e.g., "Analyzing Mar 1, 2025 – Mar 31, 2025")
    - _Requirements: 10.5_

  - [x] 9.2 Implement `renderKeyMetrics({sharpe, drawdown, winStats, tim, holdDur, totalPnl})`
    - Render a 2×3 grid of metric cards into `#an-key-metrics-grid` for Sharpe, Max Drawdown, Win Rate, Time In Market, Avg Hold Duration, Total P&L
    - Display "N/A" when metric value is `null`; round Sharpe to 2 decimals; format drawdown as `"-$1,250.00 (-8.5%)"` with peak→trough date sub-line; show Time In Market as `"73.2% (41/56)"` with flat-days sub-line
    - Apply win-rate color coding: green > 50%, red < 50%, gray === 50%
    - When multiple asset types exist, render Avg Hold Duration sub-line with per-asset-type breakdown
    - _Requirements: 6.6, 7.3, 7.4, 7.5, 7.6, 8.5, 9.3, 9.5, 9.6_

  - [x] 9.3 Implement `renderActionVsHold(data)`
    - Render Action Days aggregate card plus Buy / Sell / Mixed sub-cards and Hold Days card into `#an-action-hold-grid`
    - Each card shows total and average with count; apply green/red/neutral color coding to totals and averages
    - Display "—" for totals and averages when count is 0
    - _Requirements: 1.1, 1.2, 1.6, 1.7, 1.8_

  - [x] 9.4 Implement `renderRollupTable(selector, title, rows)` and wire it for weekly / monthly / quarterly
    - Render a `<table class="rollup-table">` with columns: Period, P&L, Trades, Action Days, Hold Days, Win %
    - Wrap P&L cells in `.badge-pos`/`.badge-neg`/`.badge-neu` by sign
    - Render `<tfoot>` with aggregate totals (sum of P&L, trades, action days, hold days; win rate = `totalWins / totalTradingDays`)
    - Display "—" for win-rate cells where denominator is 0; render a "No data" row when `rows` is empty
    - _Requirements: 3.2, 3.3, 3.5, 4.2, 4.3, 4.5, 5.2, 5.3, 5.5_

- [x] 10. Orchestrator and integration
  - [x] 10.1 Implement `renderAnalytics()` top-level orchestrator
    - Resolve period bounds and unique symbols from `filtered`
    - Call `fetchHistoricalPrices(symbols, [start, end])` (reuses cache)
    - Call `computeDailyDeltas`, `categorizeDays`, `categorizeDaysMap`, `getTradingDaysInRange`
    - Build equity curve via `resolveEquityCurve(deltas)`; compute all metrics, action-vs-hold, and the three rollup sets
    - Invoke all render sub-functions to paint the panel
    - _Requirements: 10.4, 11.1, 11.2, 11.3, 11.4, 11.6_

  - [x] 10.2 Wire `renderAnalytics()` into `applyFilters()` dispatcher and view toggle handler
    - Extend `applyFilters()` so that `currentView === 'analytics'` awaits `renderAnalytics()`; the calendar and analytics branches must both await `fetchHistoricalPrices` via their own entry points
    - Ensure filter changes (account, symbol, status, asset type, period) trigger a re-render
    - _Requirements: 10.4, 11.6_

  - [x] 10.3 Wire Full-Range DOW win-rate source to `DATA.pnl_by_dow`
    - When `currentPeriod === 'all'` and `DATA.pnl_by_dow` is present, use it for the DOW win-rate display; otherwise fall back to `computeWinRateByDow(deltas)`
    - _Requirements: 11.5_

- [x] 11. Final checkpoint - Ensure all tests pass
  - Verify all property tests pass, Analytics view renders correctly for Full Range and specific periods, filter changes re-run the pipeline, and no duplicate price fetches occur across view switches
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP.
- Each task references specific requirements sub-clauses (not just user stories) for traceability.
- Checkpoints at tasks 5, 8, and 11 gate integration at natural boundaries: after scaffolding + heatmap, after metric helpers, and after full wiring.
- Property tests are placed immediately after the helper each validates so regressions surface during implementation rather than after integration.
- All work lives in `dashboard.html`; no server, schema, or `data.js` generator changes are required.
