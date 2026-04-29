# Implementation Plan: What-If Strategy Analysis

## Overview

Phase 9 adds a fourth top-level view — What-If — for retrospective strategy simulation, starting with Trailing Stop-Loss. Ships in six parts, with a prerequisite benchmark-chart fix committed first on its own.

- **Part A (prerequisite) — Benchmark chart height fix** standalone CSS patch to `#an-equity-canvas` wrapper; committed solo before any Phase 9 code.
- **Part B — Simulation engine + strategy registry** the `STRATEGIES` object, `simulateColumn()`, `simulateActualBaseline()`, `simulateTrailingStopLoss()`, `getOhlcForSymbols()`, `computeColumnMetrics()`, `buildColumnEquitySeries()`. Pure JS, testable in DevTools before any UI.
- **Part C — What-If view shell + results table** the fourth view-toggle button, `#whatif-wrap` container, Full_Range toggle, Add_Strategy control, results-table renderer, small-sample banner.
- **Part D — Equity chart + column add/remove/edit orchestration** `renderWhatIfEquityChart()`, `addColumn()` / `removeColumn()` / `editColumn()` wiring, recompute pipeline.
- **Part E — Per-symbol shortcuts** 🎯 buttons in Explore Panel and Day Exploration symbol cards, `onWhatIfSymbolShortcut()` handler.
- **Part F — Documentation + final checkpoint** CHANGELOG, ARCHITECTURE, HANDOFF, BACKLOG, KNOWN_ISSUES updates.

Zero new dependencies. Zero schema changes. Zero new server endpoints. All work in `dashboard.html`.

## Tasks

### Part A — Benchmark chart height fix (prerequisite, standalone commit)

- [x] 1. Cap `#an-equity-canvas` wrapper height in `dashboard.html` CSS
  - Locate the existing `.bench-chart-wrap` CSS block per design §0
  - Add `height: 280px;` and `max-height: 360px;` to the rule
  - Add a `@media (max-width: 720px) { .bench-chart-wrap { height: 220px; } }` rule
  - Confirm `renderAnalyticsEquityChart()` already passes `maintainAspectRatio: false` (Phase 10 design says it does); if missing, add it
  - _Requirements: 1.1, 1.2, 1.3, 1.5_

- [x] 2. Part A checkpoint — visual validation + commit
  - Load dashboard, switch to Analytics, expand Benchmark section; verify chart renders at ~280px tall at 1440px viewport
  - Resize browser to <720px; verify chart stays within container
  - Confirm metrics grid, overlay toggle, legend still work
  - Run `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` — both return zero
  - Commit as `fix: cap Analytics benchmark chart height for usable sizing`
  - _Requirements: 1.4, 1.5_

### Part B — Simulation engine + strategy registry

- [x] 3. Add `STRATEGIES` registry object to `dashboard.html`
  - Insert near other module-scope constants per design §1
  - Populate with `actual_baseline` (empty paramSchema) and `trailing_stop_loss` entries
  - `paramSchema` for TSL: mode (select: '%', '$', default '%') + value (number, default 8, min 0.1, max 50, step 0.5)
  - _Requirements: 3.1, 3.2, 3.4, 3.5, 9.2, 9.3_

- [x] 4. Implement `simulateColumn(strategy_id, params, positions, ohlcCache)` dispatcher
  - Return envelope shape per design §2 and Req 10.1
  - Throw on unknown strategy_id
  - Compose `computeColumnMetrics()` and `buildColumnEquitySeries()` for the final envelope
  - _Requirements: 10.1, 10.3_

- [x] 5. Implement `simulateActualBaseline(positions, params, ohlcCache)` pass-through
  - For `status === 'closed'`: use `close_date`, `close_price`, `realized_pnl` directly
  - For open positions: mark-to-market using `resolveLatestPrice(symbol)` reusing `livePrices` + `historicalPriceCache`
  - `triggered: false`, `passThrough: false` on all records
  - _Requirements: 10.2_

- [x] 6. Implement `simulateTrailingStopLoss(positions, params, ohlcCache)`
  - Walk OHLC from `openDate + 1` to `closeDate` (or today for open positions), tracking `peak` as max of `daily_close`
  - Check trigger BEFORE updating peak (use yesterday's peak for offset computation)
  - For each day: `offset = mode === '%' ? peak * (value/100) : value`; trigger when `daily_low ≤ peak − offset`
  - On trigger, `fill_price = min(open, trigger_price)`; record as `triggered: true`
  - No trigger → delegate to `simulateActualBaseline([p], {}, null)[0]`
  - `quantity ≤ 0` or empty OHLC → `passThroughRecord(p)` (calls ActualBaseline then sets passThrough true)
  - NULL `low_price` on a given day → skip trigger check; still update peak if `close_price` present
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10_

- [x] 7. Implement `getOhlcForSymbols(symbols, bounds)` per design §5
  - Module-scope `ohlcSeriesCache: Map<symbol, Array<OhlcRow>>`
  - For each symbol not in cache: fetch `/api/history/{sym}?from=&to=` via existing route
  - On fetch failure: cache empty array (avoids repeated retries)
  - Return a Map adapted to simulator's field names (`open_price`, `low_price`, etc.)
  - _Requirements: Architectural — supports 4.x, 10.5_

- [x] 8. Implement `computeColumnMetrics(positionResults)` per design §6
  - Fields: `totalPnl`, `winRate`, `maxDrawdown`, `triggeredCount`, `avgHoldDays`
  - `maxDrawdown`: reuse local `computeMaxDrawdownFromEquity()` helper that mirrors Phase 4's logic
  - `winRate`: `wins / closedLike.length` where `closedLike = filter(r => r.exitDate)`
  - `avgHoldDays`: `totalHoldDays / closedLike.length` using `daysBetween(openDate, exitDate)`
  - _Requirements: 5.3, 10.1_

- [x] 9. Implement `buildColumnEquitySeries(positionResults)` per design §6
  - Group by `exitDate`, sum PnL per day, then cumulative sum sorted by date
  - Return `Array<{date, equity}>`
  - Property 8 invariant: `last.equity === metrics.totalPnl` — verify via tiny in-console check
  - _Requirements: 10.4_

- [x] 10. Implement `formatColumnLabel(strategy_id, params)` and `makeColumnId(strategy_id, params)`
  - `actual_baseline` → 'Actual'
  - `trailing_stop_loss` with `{mode:'%', value:8}` → 'TSL 8%'
  - `trailing_stop_loss` with `{mode:'$', value:2.5}` → 'TSL $2.50'
  - `makeColumnId`: deterministic string, e.g., `'trailing_stop_loss_pct_8' or 'trailing_stop_loss_dol_2_5'`, used for duplicate detection
  - _Requirements: 5.4, 9.6_

- [x] 11. Part B checkpoint — DevTools smoke test of the engine
  - In console: build a small `positions` array with 2 known closed longs; fetch OHLC for their symbols via `getOhlcForSymbols()`; call `simulateColumn('actual_baseline', {}, positions, ohlc)` and verify `totalPnl` matches sum of `realized_pnl`
  - Call `simulateColumn('trailing_stop_loss', {mode:'%', value:8}, positions, ohlc)` and verify the envelope shape; spot-check one triggered position against hand calc
  - Call again with `{mode:'$', value:100}` (loose stop) — should pass-through to ActualBaseline (Property 4)
  - Call with tight `{mode:'%', value:0.5}` and loose `{mode:'%', value:50}`; confirm tight triggers on same-or-earlier day (Property 2)
  - _Requirements: 10.1–10.5; Properties 1, 2, 4, 8, 9_

### Part C — What-If view shell + results table

- [x] 12. Add the "What-If" fourth button to `#view-toggle`
  - Insert `<button id="btn-whatif-view" class="view-btn">What-If</button>` after the Analytics button
  - Wire click handler: set `currentView='whatif'`, hide Table/Calendar/Analytics wraps, show `#whatif-wrap`, call `renderWhatIfView()`
  - Extend `applyFilters()` branch: `else if (currentView === 'whatif') await renderWhatIfView();`
  - _Requirements: 2.1, 2.2, 2.3_

- [x] 13. Add `#whatif-wrap` HTML scaffold per design §7
  - Insert after `#analytics-wrap` in `dashboard.html`
  - Contains: `.whatif-controls` (Full Range button, period label, spacer, add-strategy dropdown + param slot + Add button), small-sample banner, `#whatif-results-wrap` with `<table id="whatif-results-table">`, `.whatif-chart-wrap` with `<canvas id="whatif-equity-canvas">`
  - _Requirements: 2.2_

- [x] 14. Add What-If CSS per design §7
  - `.whatif-wrap`, `.whatif-controls`, `.whatif-results-table` (border-collapse, tabular-nums, right-align), `.whatif-col-header` + `.whatif-col-remove` + `.whatif-col-edit`, `.whatif-delta-indicator` (pos/neg color classes), `.whatif-banner`, `.whatif-chart-wrap` (height 280px, max 360px, 220px at <720px), `@media` breakpoint for table horizontal scroll
  - All colors as hex literals per cross-device rule; no `var()` in SVG
  - _Requirements: 12.1, 12.2, 12.3, 12.4_

- [x] 15. Implement `renderWhatIfView()` orchestrator
  - Ensure `whatIfColumns[0]` is always `actual_baseline` — call `ensureActualBaselineColumn()` helper
  - Call `recomputeAndRender()` to populate the table + chart
  - Update period label text from `resolveWhatIfBounds()`
  - _Requirements: 2.2, 2.3, 8.1, 8.5_

- [x] 16. Implement Full Range toggle per design §11
  - Module-scope `whatIfFullRange = false`
  - `resolveWhatIfBounds()` returns `{start: earliest open_date, end: today}` when true, else delegates to `resolvePeriodBounds()`
  - Click handler on `#whatif-full-range-btn` flips flag, updates `data-active`, calls `recomputeAndRender()`
  - _Requirements: 8.2, 8.3, 8.4_

- [x] 17. Implement Add_Strategy form wiring
  - On page init, populate `#whatif-strategy-select` options from `STRATEGIES` entries (skip `actual_baseline` — it's always present)
  - On select change, call `renderParamSlot(strategy_id)` to build inputs from `paramSchema`
  - `renderParamSlot`: for each `paramSchema` entry, create `<select>` (type='select') or `<input type="number" min max step>` (type='number')
  - Add button handler: read values from the param slot, validate (min/max, positive for numbers), call `addColumn(strategy_id, params)` and clear the param slot
  - Inline error rendering next to invalid input
  - _Requirements: 3.4, 3.5, 9.1, 9.2, 9.3, 9.4_

- [x] 18. Implement `renderResultsTable(columns)` per design §8
  - Five fixed metric rows: Total P&L, Win Rate, Max Drawdown, # Triggered, Avg Hold (days)
  - `# Triggered` displays '—' for `actual_baseline` column
  - `Total P&L` uses `.badge-pos` / `.badge-neg` / `.badge-neu`
  - For simulated columns, compute delta vs baseline and render `.whatif-delta-indicator` below the value when the metric is non-zero and delta-eligible (Total P&L, Win Rate)
  - Column header: label + ✎ edit button + ✕ remove button (only for simulated columns)
  - Delegation: `wireColumnButtons()` attaches one click listener to the table that routes `.whatif-col-remove` and `.whatif-col-edit` clicks
  - _Requirements: 5.1, 5.3, 5.4, 5.5, 5.6, 5.7_

- [x] 19. Implement small-sample banner update per design §13
  - Show banner when `hasSimulated && closedPositionsInView < 5`
  - Hide otherwise
  - Called at the end of `recomputeAndRender()`
  - _Requirements: 8.6_

- [x] 20. Part C checkpoint — view shell smoke test
  - Click the What-If tab — verify view switches; Actual column renders with correct Total P&L matching Analytics Total P&L
  - Add TSL 8% column via the form — verify second column appears with triggered count and metrics
  - Remove the column — verify table returns to single-column state
  - Toggle Full Range — verify period label and metrics change
  - Validate invalid inputs (negative value, non-numeric) — verify inline error
  - Attempt duplicate add — verify rejection toast
  - _Requirements: 2, 3, 5, 8, 9_

### Part D — Equity chart + column orchestration

- [x] 21. Implement `renderWhatIfEquityChart(columns)` per design §9
  - Union all `equitySeries` dates to build labels
  - Build datasets: Actual = first, solid 1.75px; simulated = dashed `borderDash:[4,3]`, 1.25px
  - Cycle through `colors` palette of 6 hex literals
  - Destroy previous `_whatIfChart` before creating new; `maintainAspectRatio: false`
  - For each date in labels, carry-forward the last known equity value per column (step-flat line between exit days)
  - _Requirements: 6.1, 6.2, 6.3, 6.4_

- [x] 22. Implement `addColumn(strategy_id, params)` per design §10
  - Cap check: reject if > 5 simulated columns (keep baseline; so `whatIfColumns.length > 6` means reject)
  - Duplicate check: reject if any column's `columnId === newId`
  - Push spec, call `recomputeAndRender()`
  - _Requirements: 5.2, 5.8, 9.6_

- [x] 23. Implement `removeColumn(columnId)` per design §10
  - Locate by columnId; skip index 0 (baseline)
  - Splice from array, re-render table + chart (no full recompute needed since we cache envelopes)
  - _Requirements: 5.5_

- [x] 24. Implement `editColumn(columnId)` via pencil ✎ button
  - On click, populate the Add_Strategy form with the existing params, remove the old column, user re-submits to add the updated one
  - Simpler alternative: inline edit dialog — design §10 suggests remove-then-add as the simplest path
  - _Requirements: 9.5_

- [x] 25. Implement `recomputeAndRender()` pipeline per design §10
  - Resolve bounds via `resolveWhatIfBounds()`
  - Collect unique symbols from `filtered`
  - Fetch OHLC via `getOhlcForSymbols()`
  - For each spec in `whatIfColumns`, call `simulateColumn()` against current `filtered` + OHLC; rebuild array
  - Call `renderResultsTable(whatIfColumns)`, `renderWhatIfEquityChart(whatIfColumns)`, `updateSmallSampleBanner(whatIfColumns)`
  - _Requirements: 2.3, 8.5_

- [x] 26. Part D checkpoint — chart + orchestration smoke test
  - Add TSL 8%, TSL 10%, TSL $2.50 — verify 4 columns and 4 equity lines with distinct colors/styles
  - Legend toggle: click TSL 8% — verify only that line hides
  - Attempt 6th simulated column — verify "Limit of 5 strategies reached" rejection
  - Edit TSL 8% to TSL 7% — verify column updates in place (via remove+add), chart updates
  - Remove TSL 10% — verify column and line gone, others intact (Property 5)
  - Verify equity chart's last value for any column equals its Total P&L (Property 8)
  - _Requirements: 5, 6, Properties 5, 8_

### Part E — Per-symbol shortcuts

- [x] 27. Add "🎯 What-If this symbol" button to Explore Panel
  - Locate the Explore Panel action row in `dashboard.html` (near the 🔍 Explore / Edit / Save buttons)
  - Insert `<button class="action-btn whatif-symbol-btn" data-sym="...">🎯 What-If this symbol</button>`
  - Click → `onWhatIfSymbolShortcut(symbol)`
  - _Requirements: 7.1, 7.3, 7.4_

- [x] 28. Add "🎯 What-If" button to Day Exploration symbol cards
  - Locate the action/hold symbol card render path
  - Add compact `<button class="symbol-whatif-btn">🎯 What-If</button>` adjacent to the existing "🔍 Explore" button
  - Click → `onWhatIfSymbolShortcut(symbol)`
  - _Requirements: 7.2, 7.3_

- [x] 29. Implement `onWhatIfSymbolShortcut(sym)` handler per design §12
  - Set global symbol filter to `sym` (reuse existing `currentSymbolFilter` / equivalent)
  - Set active view to 'whatif' (trigger the same logic as clicking the What-If tab)
  - If no simulated columns exist yet, push a default `{strategy_id:'trailing_stop_loss', params:{mode:'%', value:8}}` stub spec
  - Call `applyFilters()` which re-runs `filtered` then `renderWhatIfView()`
  - Period filter is left unchanged — user can toggle Full Range inside
  - _Requirements: 7.3, 7.4, 7.5_

- [x] 30. Part E checkpoint — shortcut smoke test
  - Open Explore Panel for an existing position (e.g., AAPL); click 🎯 What-If this symbol — verify What-If view opens with symbol filter set and TSL 8% auto-added
  - Open Day Exploration for a date with symbol cards; click 🎯 What-If on a symbol — same verification
  - Switch back to Table view; verify symbol filter is still set (no leak into What-If-only state)
  - _Requirements: 7_

### Part F — Documentation + final checkpoint

- [x] 31. Update `docs/CHANGELOG.md` with Phase 9 entry
  - Two items under the same version heading:
    - "fix: cap Analytics benchmark chart height" (Part A)
    - "feat: What-If Strategy Analysis view with Trailing Stop-Loss simulation"
  - _Requirements: 11.1_

- [x] 32. Update `docs/ARCHITECTURE.md` with "What-If Strategy Analysis (Phase 9)" section
  - Cover STRATEGIES registry pattern, simulation engine contract, per-column aggregation, OHLC dependency
  - Note zero backend changes
  - _Requirements: 11.2_

- [x] 33. Update `docs/HANDOFF.md` with What-If operational notes
  - Reads only from `daily_prices` (no new endpoints)
  - OHLC coverage directly affects simulation fidelity — missing bars cause pass-through
  - Full OHLC backfill via `tools/backfill_ohlc.py` recommended for best results
  - _Requirements: 11.3_

- [x] 34. Update `docs/BACKLOG.md` with new entries
  - Averaging-down simulation (V1 limitation)
  - HODL strategy
  - Fixed Take-Profit, Bracket (TSL + TP), Time-Based Exit
  - Position-sizing What-If
  - Short-position TSL
  - _Requirements: 11.4_

- [x] 35. Update `docs/KNOWN_ISSUES.md` with What-If heading
  - Note averaging-down atomicity limitation under a "What-If" subsection
  - _Requirements: 11.5_

- [x] 36. Final checkpoint — end-to-end integration + cross-device
  - `getDiagnostics` clean on `dashboard.html`
  - `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` — zero matches
  - Cross-device check: load dashboard at 1440px, switch through all 4 views, validate; resize to <720px, verify What-If results table scrolls horizontally and chart stays bounded
  - Commit Phase 9 as `feat: What-If Strategy Analysis with Trailing Stop-Loss`
  - _Requirements: 12_

## Optional / Deferred (starred — skipped per MVP convention)

- [ ]* 37. Property-based test: Actual_Baseline invariance (Property 1)
  - Given arbitrary `positions` arrays, assert `simulateColumn('actual_baseline', ...)` metrics equal Analytics-pipeline values
  - _Requirements: Property 1_

- [ ]* 38. Property-based test: TSL monotonicity in offset (Property 2)
  - For random position + OHLC fixtures, assert tighter TSL triggers on or before looser TSL given identical peak series
  - _Requirements: Property 2_

- [ ]* 39. Property-based test: Fill_Price conservatism (Property 3)
  - For random triggered scenarios, assert `fill_price <= trigger_price`
  - _Requirements: Property 3_

- [ ]* 40. Property-based test: Column additivity (Property 5)
  - Add N columns, remove one, assert remaining columns' metrics unchanged
  - _Requirements: Property 5_

- [ ]* 41. Property-based test: Equity series consistency (Property 8)
  - For every simulated column, assert `equitySeries[last].equity === metrics.totalPnl` to 1e-6
  - _Requirements: Property 8_

- [ ]* 42. Property-based test: Deterministic ordering (Property 9)
  - Call `simulateColumn` twice with identical inputs, assert byte-identical envelopes
  - _Requirements: Property 9_

## Notes

- Tasks 1–36 are REQUIRED. Starred tasks 37–42 are OPTIONAL and skipped per project convention; test debt documented as acceptable.
- Part A (tasks 1–2) must ship as a standalone commit BEFORE Part B begins.
- Parts B–F can ship as a single Phase 9 commit or as sub-commits; recommended single commit.
- No npm, no bundlers, no new Python deps. Pure browser JS + existing `/api/history` endpoint.
- Registry pattern (§1) is the key extensibility point — adding HODL later = one new `STRATEGIES[...] = {...}` block with a `simulate()` function; zero engine or UI changes.
