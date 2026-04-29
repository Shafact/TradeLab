# Requirements Document

## Introduction

Phase 9 extends the existing Performance Analytics view (Phase 4) with a set of additional risk-adjusted and distribution metrics plus a new "Advanced Rollups" section for symbol-level and hold-duration-level breakdowns. Today's Analytics view covers Sharpe ratio, max drawdown, win rate, time-in-market, avg hold duration, total P&L, an Action vs Hold breakdown, weekly/monthly/quarterly rollup tables, and benchmark comparison — solid, but missing answers to questions like "do my longer-held positions perform better than my day trades?", "which symbols carry my best and worst edge?", "what's my expectancy per trade?", and "how bad do losing streaks get?"

Phase 9 is strictly additive frontend work. No schema change, no new backend endpoints, no new dependencies — every metric in scope derives from data already in `data.js` via existing helpers (`computeDailyDeltas`, `computeSharpeRatio`, `computeWinRate`, etc.) or from the `filtered` positions array the dashboard already maintains. The phase adds five new Key Metrics tiles (Sortino ratio, Calmar ratio, Expectancy, Avg Win/Loss Ratio, Streaks), a new collapsible "Advanced Rollups" section containing three breakdowns (by symbol, by hold-duration bucket, by day-of-week), and three corresponding pure-computation helpers that derive them. Every metric falls back to `—` gracefully on insufficient data, identical to the existing Phase 4 behavior.

All behavior honors the project's conventions: vanilla HTML/CSS/JS in `dashboard.html`, no Python changes, no CDN additions beyond Chart.js which is already loaded. The cross-device-compatibility steering rule applies — hex literals only, keyboard-reachable collapsibles, renders at 1440px+ and <720px identically on Windows and macOS Chrome.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`).
- **Analytics_View**: The existing third view mode (alongside Table and Calendar) that renders key metrics, action-vs-hold breakdown, rollup tables, and benchmark comparison for the active period.
- **Key_Metrics_Grid**: The existing grid of tiles at the top of Analytics View displaying Sharpe, max drawdown, win rate, time-in-market, avg hold duration, and total P&L. Phase 9 adds five new tiles to this grid.
- **Advanced_Rollups_Section**: A new collapsible Analytics section placed after the existing Rollup Summaries section and before the Benchmark Comparison section. Contains three sub-tables: Symbol_Rollup, Hold_Duration_Rollup, and Day_Of_Week_Rollup.
- **Sortino_Ratio**: The Sharpe-like ratio that only penalizes downside volatility. Formula: `mean(daily_returns) / std(negative_daily_returns) × √252`. Returns null when there are fewer than 20 daily returns OR fewer than 2 negative returns OR when the negative-return stddev is zero.
- **Calmar_Ratio**: Annualized return divided by the absolute value of max drawdown. Formula: `annualized_return / |max_drawdown|`. Returns null when max drawdown is zero, when the period is shorter than 30 trading days, or when either input is non-finite.
- **Expectancy**: Expected P&L per closed trade. Formula: `(win_rate × avg_win) − ((1 − win_rate) × avg_loss_abs)`. Units: dollars. Returns null when total_closed == 0 or when the underlying win/loss stats are null.
- **Avg_Win_Loss_Ratio**: The ratio of the average winning trade to the average losing trade (both as absolute dollar values). Formula: `avg_win / |avg_loss|`. Returns null when there are zero losses (infinity-dividing), zero winners (numerator zero — ratio undefined), or either underlying average is null.
- **Streaks**: Three related integers — `longest_win_streak`, `longest_loss_streak`, and `current_streak` (positive = winning, negative = losing, zero = no open streak). Derived from the chronologically-sorted closed positions' `realized_pnl` values over the active period.
- **Symbol_Rollup**: A sortable table with one row per traded symbol in the active period, columns: Symbol, Trades, Win %, Total P&L, Avg P&L/Trade, Best, Worst. Sortable by every column; default sort by Total P&L desc.
- **Hold_Duration_Rollup**: A summary table with one row per duration bucket, columns: Bucket, Trades, Win %, Total P&L, Avg Hold. Buckets: Intraday (0-1 days), Short (2-7 days), Medium (8-30 days), Long (31+ days). A closed position's bucket is derived from `(close_date − open_date)` in calendar days.
- **Day_Of_Week_Rollup**: A table with one row per weekday (Mon-Fri), columns: DOW, Trades, Win %, Total P&L, Avg P&L/Day. Derived from `pnl_by_dow` and per-position close_dates. Weekends are skipped.
- **Advanced_Metric_Info**: The same `ⓘ` popover pattern used by the Phase 10 benchmark section — click opens a small popover with description, formula, good-range guidance, and the user's current value in context. Every new Key_Metrics tile gets one.
- **System**: The TradeLab frontend (`dashboard.html`). Phase 9 is frontend-only.

## Requirements

### Requirement 1: New Key Metrics Tiles

**User Story:** As a trader evaluating my performance, I want Sortino, Calmar, Expectancy, Avg Win/Loss Ratio, and streak stats displayed alongside the existing metrics so that I see a richer picture of risk-adjusted return and trade distribution.

#### Acceptance Criteria

1. THE Key_Metrics_Grid SHALL render five new tiles after the existing Total P&L tile: Sortino_Ratio, Calmar_Ratio, Expectancy, Avg_Win_Loss_Ratio, and Streaks.
2. THE Sortino tile SHALL display the computed ratio to 2 decimal places; render `—` when the underlying helper returns null.
3. THE Calmar tile SHALL display the computed ratio to 2 decimal places; render `—` when null.
4. THE Expectancy tile SHALL display the result as a dollar value with 2 decimals and a sign (`+$12.34` / `−$5.67`); render `—` when null.
5. THE Avg_Win_Loss_Ratio tile SHALL display the ratio to 2 decimal places followed by `:1` (e.g. `2.15:1`); render `—` when null.
6. THE Streaks tile SHALL display three sub-values as compact inline text: `Longest Win: N` (green), `Longest Loss: N` (red), and `Current: ±N` (colored by sign); render `0` for each when no closed positions exist in the period.
7. Every new tile SHALL have an `ⓘ` info icon using the same visual + behavioral pattern as Phase 10 benchmark metrics — click opens a body-level popover with description, formula, good-range guidance, and the user's contextual value; outside-click and Escape dismiss.
8. Every new tile SHALL be keyboard-reachable via Tab and its info icon activates on Enter or Space.

### Requirement 2: Sortino Ratio Computation

**User Story:** As a trader, I want a Sharpe-equivalent metric that only penalizes downside volatility so that I'm not punished for upside volatility in my score.

#### Acceptance Criteria

1. THE System SHALL provide a `computeSortinoRatio(deltas, equityCurve)` function that returns `{ value, reason, sampleSize }` matching the existing `computeSharpeRatio` shape.
2. WHEN the sample size is fewer than 20 daily returns, THE function SHALL return `{ value: null, reason: 'insufficient_data', sampleSize: N }`.
3. WHEN fewer than 2 returns are negative, THE function SHALL return `{ value: null, reason: 'no_downside', sampleSize: N }`.
4. WHEN the downside stddev (sample stddev of negative returns only, Bessel's correction) is zero, THE function SHALL return `{ value: null, reason: 'zero_downside_variance', sampleSize: N }`.
5. THE returned `value` SHALL be `mean(daily_returns) / downside_stddev × √252` when all guards pass, rounded to 4 decimals for storage (displayed to 2).
6. THE function SHALL reuse the daily-returns derivation from `computeSharpeRatio` (daily delta ÷ day-start equity, skipping days with non-positive day-start equity).

### Requirement 3: Calmar Ratio Computation

**User Story:** As a trader, I want a single risk-adjusted number that combines annualized return and max drawdown so that I can compare strategies across different risk profiles.

#### Acceptance Criteria

1. THE System SHALL provide a `computeCalmarRatio(equityCurve, drawdown, periodStart, periodEnd)` function.
2. WHEN the active period spans fewer than 30 trading days, THE function SHALL return `{ value: null, reason: 'insufficient_period' }`.
3. WHEN max drawdown is zero (no drawdown in period), THE function SHALL return `{ value: null, reason: 'no_drawdown' }`.
4. WHEN either the period-starting equity is non-finite or the annualized return cannot be computed, THE function SHALL return `{ value: null, reason: 'undefined' }`.
5. THE `value` SHALL be `annualized_return / abs(drawdown.percent)` where `annualized_return` is `(end_equity/start_equity)^(252/N) − 1` and N is the number of trading days in the period.
6. THE returned `value` SHALL match the Sharpe/Sortino shape: `{ value, reason, sampleSize: N }`.

### Requirement 4: Expectancy and Avg Win/Loss Ratio Computation

**User Story:** As a trader, I want to know my expected dollar P&L per trade and how my winners size up against my losers so that I can evaluate edge and risk-reward together.

#### Acceptance Criteria

1. THE System SHALL provide a `computeExpectancy(winStats)` function that reuses the `winStats` output already produced by `computeWinRate`.
2. WHEN `winStats.totalClosed === 0` OR `winStats.winRate === null` OR `winStats.avgWin === null` OR `winStats.avgLoss === null`, THE function SHALL return null.
3. THE returned value SHALL be `winStats.winRate × winStats.avgWin − (1 − winStats.winRate) × Math.abs(winStats.avgLoss)`, rounded to 2 decimal places.
4. THE System SHALL provide a `computeAvgWinLossRatio(winStats)` function.
5. WHEN `winStats.avgLoss` is zero, null, or has `|avgLoss| < 0.005`, OR `winStats.avgWin` is zero, null, or has `avgWin < 0.005`, THE function SHALL return null.
6. THE returned value SHALL be `winStats.avgWin / Math.abs(winStats.avgLoss)`, rounded to 2 decimal places.

### Requirement 5: Streaks Computation

**User Story:** As a trader, I want to know my longest winning and losing streaks and my current streak so that I can spot drift and manage psychology.

#### Acceptance Criteria

1. THE System SHALL provide a `computeStreaks(closedPositionsInPeriod)` function that returns `{ longest_win, longest_loss, current }`.
2. THE function SHALL sort closed positions chronologically by `close_date` ascending.
3. THE function SHALL walk the sorted list and track the longest contiguous run where every `realized_pnl > 0.005` (winning streak) and the longest where every `realized_pnl < -0.005` (losing streak). Flat trades (|pnl| ≤ 0.005) break both streaks.
4. THE `current` field SHALL be the signed length of the final run in the sorted list: positive if the last run was winning, negative if losing, zero if the last trade was flat or there are no closed positions.
5. WHEN `closedPositionsInPeriod.length === 0`, THE function SHALL return `{ longest_win: 0, longest_loss: 0, current: 0 }`.

### Requirement 6: Symbol Rollup

**User Story:** As a trader, I want a table showing per-symbol win rate, total P&L, best trade, and worst trade over the active period so that I can identify my edge symbols and my problem symbols.

#### Acceptance Criteria

1. THE Advanced_Rollups_Section SHALL render a Symbol_Rollup table with columns: Symbol, Trades, Win %, Total P&L, Avg P&L/Trade, Best, Worst.
2. THE Symbol_Rollup SHALL include one row per distinct symbol among closed positions with `close_date` in the active period.
3. THE `Trades` column SHALL be the count of closed positions for the symbol in the period.
4. THE `Win %` column SHALL be the percentage of those positions with `realized_pnl > 0.005`, formatted as `N%` with no decimals; render `—` when trade count is zero (can't happen by definition since the symbol wouldn't appear).
5. THE `Total P&L` column SHALL be the sum of `realized_pnl` over the symbol's closed positions in the period, formatted with `_fmtDollarPnl`.
6. THE `Avg P&L/Trade` column SHALL be `Total P&L / Trades`, formatted the same way.
7. THE `Best` and `Worst` columns SHALL be the max and min `realized_pnl` observed for the symbol's positions in the period.
8. THE Symbol_Rollup SHALL be default-sorted by Total P&L descending.
9. THE Symbol_Rollup header SHALL support click-to-sort on any column (asc/desc toggle), matching the main Position Table sort UX.
10. WHEN there are zero closed positions in the period, THE Symbol_Rollup SHALL render a single "No closed positions in this period" row spanning all columns.

### Requirement 7: Hold Duration Rollup

**User Story:** As a trader, I want to see my win rate and total P&L broken down by how long I held each position so that I can tell whether my day trades or my longer holds carry my edge.

#### Acceptance Criteria

1. THE Advanced_Rollups_Section SHALL render a Hold_Duration_Rollup table with one row per bucket: Intraday, Short, Medium, Long.
2. THE bucket assignment SHALL be: Intraday for `hold_days ≤ 1`, Short for `2 ≤ hold_days ≤ 7`, Medium for `8 ≤ hold_days ≤ 30`, Long for `hold_days > 30`.
3. THE `hold_days` value SHALL be `daysBetween(open_date, close_date)` for closed positions in the period.
4. THE columns SHALL be: Bucket, Trades, Win %, Total P&L, Avg Hold (days).
5. WHERE a bucket has zero trades, THE row SHALL render with `0` trade count, `—` for win rate and average, and zero for Total P&L.
6. THE Hold_Duration_Rollup SHALL include a Total row summing Trades and P&L across buckets.

### Requirement 8: Day Of Week Rollup

**User Story:** As a trader, I want to know whether my Mondays trade differently than my Fridays so that I can spot weekday-specific patterns in my performance.

#### Acceptance Criteria

1. THE Advanced_Rollups_Section SHALL render a Day_Of_Week_Rollup table with one row per weekday (Mon, Tue, Wed, Thu, Fri).
2. THE columns SHALL be: DOW, Trades, Win %, Total P&L, Avg P&L/Day.
3. THE `Trades` column SHALL be the count of closed positions whose `close_date` weekday matches that row.
4. THE `Win %` column SHALL be the percentage of those positions with `realized_pnl > 0.005`.
5. THE `Total P&L` column SHALL be the sum of `realized_pnl` for positions closing on that weekday.
6. THE `Avg P&L/Day` column SHALL be `Total P&L / (number of distinct trading dates that fall on that weekday within the period)`, not `Total P&L / Trades`. This gives the per-calendar-day expectation, which is what traders usually want when comparing weekdays.
7. WHERE a weekday has zero trades, THE row SHALL render with `0`, `—`, zero, `—`.

### Requirement 9: Advanced Rollups Section Container

**User Story:** As a trader, I want the advanced metrics to be optional and out of the way so that the default Analytics view stays focused.

#### Acceptance Criteria

1. THE Advanced_Rollups_Section SHALL be rendered as a collapsible `.analytics-section` matching the existing Phase 4 collapsible pattern.
2. THE section SHALL default to collapsed (not expanded) on first load per user session, matching the Benchmark Comparison section's convention.
3. THE section header SHALL read "Advanced Rollups" with a chevron indicator and a short explanatory tagline ("Per-symbol, per-hold-duration, per-day-of-week breakdowns").
4. THE section SHALL be placed between the existing Rollup Summaries section and the Benchmark Comparison section in DOM order.
5. WHEN the active period has zero closed positions, THE section body SHALL render "No closed positions in this period — advanced rollups unavailable." and hide the three tables.

### Requirement 10: Info Popovers

**User Story:** As a user hovering over a metric I don't recognize, I want a short explanation with the formula and a guide to good/bad values so that I can learn on the fly.

#### Acceptance Criteria

1. THE Advanced_Metric_Info popovers SHALL reuse the existing `#bench-popover-root` single-element pattern from Phase 10 (same body-level tooltip, one open at a time, Escape + outside-click dismiss).
2. THE popover content for each metric SHALL include: one-sentence description, the formula, a "good range" guide, and a contextual sentence referencing the user's current value.
3. THE popover content SHALL be sourced from a new `ADVANCED_METRIC_INFO` object alongside the existing `METRIC_INFO`, with entries for `sortino`, `calmar`, `expectancy`, `avg_win_loss`, and `streaks`.
4. Example copy for `sortino`: "Sortino ratio — downside-adjusted return. Formula: `mean(daily returns) / std(negative returns) × √252`. Good: > 2.0. Acceptable: 1.0–2.0. Concerning: < 1.0. Your value: 1.85."
5. WHERE a metric's value is null (e.g. insufficient data), THE popover SHALL still render with an extra sentence explaining why the value is `—` (e.g. "Your period has only 12 trading days; needs 20+ for Sortino.").

### Requirement 11: Compatibility and Non-Regression

**User Story:** As a user who already relies on the existing Analytics view, I want Phase 9 to leave every existing metric and rollup unchanged so that the upgrade is invisible to my existing workflow.

#### Acceptance Criteria

1. THE existing Key_Metrics tiles (Sharpe, max drawdown, win rate, time-in-market, avg hold duration, total P&L) SHALL render identically to their pre-Phase-9 appearance and behavior.
2. THE existing Action vs Hold section SHALL render identically.
3. THE existing Rollup Summaries section (weekly/monthly/quarterly) SHALL render identically.
4. THE existing Benchmark Comparison section SHALL render identically.
5. THE existing `computeSharpeRatio`, `computeMaxDrawdown`, `computeWinRate`, `computeTimeInMarket`, `computeAverageHoldDuration`, and `bucketKey` helpers SHALL be reused without modification.
6. THE Phase 9 additions SHALL introduce zero new Python packages, zero new CDN loads, zero new build steps. Everything is pure JS in `dashboard.html`.
7. THE Phase 9 additions SHALL honor the cross-device-compatibility steering rule: hex literals only, single `margin-left:auto` per flex row, keyboard reachable, identical rendering on Windows/macOS Chrome.

### Requirement 12: Correctness Properties

**User Story:** As the maintainer of the Phase 9 analytics behavior, I want invariants that guard the correctness of each new metric so that regressions are catchable.

#### Acceptance Criteria

1. THE Sortino_Ratio computation SHALL satisfy: `value >= Sharpe_Ratio` for identical input windows where both are defined (property P1). This holds because the denominator of Sortino ≤ denominator of Sharpe (downside stddev ≤ full stddev).
2. THE Calmar_Ratio computation SHALL be non-negative when the numerator (annualized return) is non-negative AND the denominator (|drawdown|) is positive (property P2).
3. THE Expectancy computation SHALL satisfy: `expectancy > 0` iff `winRate × avgWin > (1 − winRate) × |avgLoss|` (property P3). Trivially true by definition; test asserts the predicate matches the sign.
4. THE Avg_Win_Loss_Ratio computation SHALL be strictly positive when defined (property P4).
5. THE Streaks computation SHALL satisfy: `longest_win >= |current| iff last_run_is_winning`, and `longest_loss >= |current| iff last_run_is_losing` (property P5). Trivially true by definition of longest-run.
6. EVERY Symbol_Rollup row SHALL satisfy: `Total P&L = Trades × Avg P&L/Trade` within 1¢ tolerance (property P6).
7. EVERY Day_Of_Week_Rollup row SHALL satisfy: sum of Weekly Total P&L across all weekdays = sum of realized P&L for all closed positions in the period (property P7).
