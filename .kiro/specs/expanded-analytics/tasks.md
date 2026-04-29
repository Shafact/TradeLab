# Implementation Plan: Expanded Analytics Metrics

## Overview

Phase 9 extends the existing Performance Analytics view with five new Key Metrics (Sortino, Calmar, Expectancy, Avg Win/Loss Ratio, Streaks) and a new collapsible "Advanced Rollups" section (Symbol, Hold Duration, Day of Week). Frontend-only, single-file touch in `dashboard.html`, pure JS computation, zero new dependencies.

Work groups into three shippable parts:

- **Part A — New metric helpers + Key Metrics tiles** adds the five pure compute functions and renders the five new tiles.
- **Part B — Advanced Rollups section** builds the collapsible section with three sub-tables.
- **Part C — Info popovers + documentation** extends the metric info popover copy and closes out docs.

## Tasks

### Part A — New metric helpers + Key Metrics tiles

- [ ] 1. Implement `computeSortinoRatio(deltas, equityCurve)`
  - Follow design §1. Reuse daily-returns derivation from `computeSharpeRatio` (delta ÷ dayStartEquity, skip non-positive dayStart)
  - Return `{ value, reason, sampleSize }` matching the Phase 4 contract
  - Reasons: `insufficient_data` (<20), `no_downside` (<2 negatives), `zero_downside_variance` (downside stddev == 0)
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

- [ ] 2. Implement `computeCalmarRatio(equityCurve, drawdown, periodStart, periodEnd)`
  - Follow design §2. Return null with reason `insufficient_period` when <30 days, `no_drawdown` when drawdown is zero/null, `undefined` when start equity non-positive or result non-finite
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [ ] 3. Implement `computeExpectancy(winStats)` and `computeAvgWinLossRatio(winStats)`
  - Follow design §3. Both reuse the `winStats` output of the existing `computeWinRate`
  - Expectancy: `winRate × avgWin − (1 − winRate) × |avgLoss|`; null when totalClosed == 0 or any input null
  - Avg_Win_Loss_Ratio: `avgWin / |avgLoss|`; null when either is <0.005 or null; reject non-finite results
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

- [ ] 4. Implement `computeStreaks(closedPositionsInPeriod)`
  - Follow design §4. Sort by close_date asc; walk; track longest contiguous win-run, loss-run, and signed current run
  - Flat pnl (|pnl| ≤ 0.005) breaks both streaks and sets `current = 0`
  - Empty input returns `{longest_win: 0, longest_loss: 0, current: 0}`
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

- [ ] 5. Extend `renderKeyMetrics` to render five new tiles
  - After the existing Total P&L tile, emit Sortino tile, Calmar tile, Expectancy tile, Avg Win/Loss tile, Streaks tile
  - Reuse the existing `.km-tile` CSS pattern; each has an inline `<span class="km-info-btn" data-metric="KEY">ⓘ</span>` icon
  - Sortino + Calmar: 2-decimal display; `—` when value null
  - Expectancy: `_fmtDollarPnl(value)` formatting; `—` when null
  - Avg_Win_Loss: `N.NN:1` format; `—` when null
  - Streaks: compact 3-line inline — `Longest Win: N` (green), `Longest Loss: N` (red), `Current: ±N` (pos/neg/neu by sign)
  - Every tile keyboard-reachable (existing tile focus handling applies)
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8_

- [ ] 6. Wire the new helpers into `renderAnalytics()` orchestrator
  - After the existing `sharpe`, `drawdown`, `winStats` computations, call the five new helpers
  - Pass their results to the extended `renderKeyMetrics` call
  - `computeCalmarRatio` takes the existing `drawdown` object plus `periodStart` / `periodEnd`
  - `computeStreaks` takes the closed-positions-in-period subset (already derived as `closedInPeriod` inside the orchestrator)
  - _Requirements: 1.1, 11.5_

- [ ] 7. Part A checkpoint — diagnostics + smoke test
  - `getDiagnostics` clean on `dashboard.html`
  - Switch to Analytics; verify all 11 tiles render; verify `—` shows for metrics where insufficient data applies
  - Change period to a short range (<20 days); verify Sortino shows `—`
  - Change period to a wide range; verify all metrics populate
  - _Requirements: 1, 2, 3, 4, 5_

### Part B — Advanced Rollups section

- [ ] 8. Implement `computeSymbolRollup(closedPositionsInPeriod)`
  - Follow design §5. Group by `symbol`, aggregate trades/wins/total/best/worst
  - Return array of `{symbol, trades, winRate, total, avg, best, worst}` sorted by total P&L desc
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.10_

- [ ] 9. Implement `computeHoldDurationRollup(closedPositionsInPeriod)`
  - Follow design §6. Bucket by `daysBetween(open_date, close_date)`: Intraday (≤1), Short (2-7), Medium (8-30), Long (>30)
  - Return 4-element array preserving bucket order (Intraday → Long)
  - Rows with zero trades return winRate null, avgHold null
  - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

- [ ] 10. Implement `computeDayOfWeekRollup(closedPositionsInPeriod, periodStart, periodEnd)`
  - Follow design §7. Count trades + wins + total per weekday (Mon-Fri only; weekends skipped)
  - Count calendar weekdays in the period for `avgPerDay` denominator
  - Return 5-element array in weekday order (Mon → Fri)
  - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_

- [ ] 11. Add HTML scaffold for the Advanced Rollups collapsible section
  - Insert `<section class="analytics-section collapsed" data-section="advanced-rollups">` between the existing Rollup Summaries and Benchmark Comparison sections per design §10
  - Three sub-tables: `#adv-symbol-rollup`, `#adv-duration-rollup`, `#adv-dow-rollup`, each in a `.adv-rollup-wrap` with a `.rollup-title` heading
  - Section starts `collapsed` by default per Req 9.2
  - Section header: "Advanced Rollups" with tagline "Per-symbol, per-hold-duration, per-day-of-week breakdowns"
  - _Requirements: 9.1, 9.2, 9.3, 9.4_

- [ ] 12. Implement `renderSymbolRollupTable(rows)` with click-to-sort
  - Follow design §11. Module-level `_symRollupSort = { col: 'total', dir: -1 }`
  - Render thead with 7 columns (Symbol / Trades / Win % / Total / Avg / Best / Worst); each header has click handler that toggles `_symRollupSort` and re-renders
  - Visual sort indicator (arrow glyph) on the currently-sorted column
  - tbody rows: formatted via `_fmtDollarPnl` for P&L cells; `N%` for win rate; integer for trades
  - Empty-state row when rows.length === 0
  - _Requirements: 6.9, 6.10_

- [ ] 13. Implement `renderHoldDurationRollupTable(rows)`
  - 5 columns (Bucket / Trades / Win % / Total P&L / Avg Hold)
  - Four buckets in fixed order
  - Winrate `—` when bucket has zero trades; AvgHold same
  - Include Total row summing trades and P&L per Req 7.6
  - _Requirements: 7.4, 7.5, 7.6_

- [ ] 14. Implement `renderDayOfWeekRollupTable(rows)`
  - 5 columns (DOW / Trades / Win % / Total P&L / Avg P&L/Day)
  - Five rows in Mon-Fri order
  - `Avg P&L/Day` uses calendar-day denominator per Req 8.6
  - _Requirements: 8.4, 8.5, 8.6, 8.7_

- [ ] 15. Wire the three rollup renderers into `renderAnalytics()`
  - After the existing rollup renders, compute the three new rollups
  - Call the three render functions
  - When `closedInPeriod.length === 0`, show the empty-state message and hide the tables per Req 9.5
  - _Requirements: 9.5, 11.1, 11.2, 11.3, 11.4_

- [ ] 16. Part B checkpoint — smoke test Advanced Rollups
  - Switch to Analytics; expand Advanced Rollups; verify all three tables populate
  - Click Symbol Rollup column headers; verify sort toggles
  - Change period; verify rollups update
  - Narrow viewport; verify tables scroll horizontally
  - _Requirements: 6, 7, 8, 9_

### Part C — Info popovers + documentation

- [ ] 17. Extend `METRIC_INFO` / add `ADVANCED_METRIC_INFO` with copy for five new metrics
  - Add entries for `sortino`, `calmar`, `expectancy`, `avg_win_loss`, `streaks` per design §9
  - Each entry: `name`, `formula`, `desc`, `ranges`, `context(value, reason)` function
  - Reuse the existing `showMetricInfo` / `hideMetricInfo` handlers; extend the lookup to check both objects
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

- [ ] 18. Update `docs/ARCHITECTURE.md` with "Expanded Analytics (Phase 9)" section
  - Document each new helper, tile, and rollup
  - Reference Phase 4 as the foundation
  - _Requirements: 11.5_

- [ ] 19. Update `docs/CHANGELOG.md` with Phase 9 entry

- [ ] 20. Final checkpoint — full diagnostics + manual smoke
  - `getDiagnostics` clean on `dashboard.html`
  - Cross-device grep: `grep 'fill="var(' dashboard.html` returns zero
  - Manual: verify every existing Analytics feature still renders identically
  - Click every new `ⓘ` icon; verify popovers render with correct copy including context sentence
  - _Requirements: 11_

## Notes

- No optional starred tasks. Phase 9 is small enough that everything's required.
- Parts A-B ship independently: Part A alone = new Key Metrics tiles with no rollups; Part B alone requires A helpers. Part C closes docs.
- Zero new dependencies, zero build step, single-file change in `dashboard.html`.
- Every new helper is pure and reusable — future phases can compose these into more elaborate rollups (tag-based, size-based) without rewriting.
