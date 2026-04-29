# Requirements Document

## Introduction

Phase 10 adds a Benchmark Comparison layer to TradeLab's Performance Analytics so the user can see how their portfolio performed against a market benchmark (SPY by default) over the same period. Up to this point, the Analytics panel reports the portfolio in isolation: total P&L, Sharpe, drawdown, win rate, time-in-market. Those numbers are meaningful, but they don't answer the question every self-directed trader eventually asks — "Did I beat the market?" This phase answers that question with a full suite of benchmark-relative metrics: Beta, Alpha (annualized), Pearson Correlation, Tracking Error, Information Ratio, and period-scoped return differential.

Phase 10 builds on the Phase 1 daily-delta engine and the Phase 4 Analytics panel. It also builds on the existing `daily_prices` table and the `/api/history` backfill path that are already used for Sharpe and Max_Drawdown inputs. A new Benchmark_Symbol (SPY by default, configurable to any single ticker via a `window.TJ_BENCHMARK` override) is folded into the existing `backfill_all()` routine so its daily closes are cached alongside every traded symbol. All metric computation happens in the browser from the period's aligned daily returns. No new backend endpoints, no schema changes, no new database tables.

The feature is scoped strictly to the Analytics view. Table View, Calendar View, and Day Exploration remain unchanged. The initial page load does zero benchmark work; everything is computed lazily when the user switches to Analytics.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, and summary statistics.
- **Analytics_Panel**: The existing Phase 4 view toggled via the View_Toggle control, rendered into `#analytics-wrap` inside `dashboard.html`.
- **Benchmark_Comparison_Section**: A new collapsible section inside the Analytics_Panel, rendered as the fourth section after Key Metrics, Action vs Hold, and Rollup Summaries.
- **Benchmark_Symbol**: The ticker used as the market benchmark for comparison. Defaults to `SPY`. Overridable at runtime to any single ticker via the `window.TJ_BENCHMARK` global.
- **Benchmark_Series**: The ordered sequence of `(date, close_price)` rows for the Benchmark_Symbol read from the existing `daily_prices` SQLite table via the existing `/api/history/{SYMBOL}` endpoint.
- **Portfolio_Series**: The ordered sequence of `(date, dailyPnlDelta)` rows for the active period produced by the existing `computeDailyDeltas()` function.
- **Period_Starting_Equity**: The `equity` value at the start of the active period as produced by the existing `resolveEquityCurve()` function (the first row's `equity` for a non-empty period).
- **Portfolio_Daily_Return**: The fractional daily return of the portfolio for a given trading day, computed as `dailyPnlDelta / Period_Starting_Equity`.
- **Benchmark_Daily_Return**: The fractional daily return of the Benchmark_Symbol for a given trading day, computed as `(close[t] − close[t−1]) / close[t−1]` where `close[t]` is the Benchmark_Series closing price on day `t`.
- **Aligned_Return_Pairs**: The set of `(Portfolio_Daily_Return, Benchmark_Daily_Return)` pairs for the dates where both the Portfolio_Series and the Benchmark_Series have a valid return within the active period.
- **Days_Compared**: The count of Aligned_Return_Pairs used to compute the benchmark metrics for the current period.
- **Minimum_Sample_Size**: The threshold below which regression-based metrics return "—" instead of a number. Default is 20 trading days.
- **Beta**: The ordinary-least-squares regression slope of Portfolio_Daily_Return against Benchmark_Daily_Return, computed as `cov(portfolio, benchmark) / var(benchmark)`.
- **Alpha_Annualized**: The regression intercept multiplied by 252, expressed as a percentage. Represents annualized excess return above what Beta would predict from benchmark movements.
- **Correlation**: The Pearson correlation coefficient between the two daily-return series in Aligned_Return_Pairs, always in the range `[-1, 1]`.
- **Tracking_Error**: The annualized standard deviation of the daily excess return series `(Portfolio_Daily_Return − Benchmark_Daily_Return)`, computed as `stddev(excess_returns) * sqrt(252)`.
- **Information_Ratio**: `Alpha_Annualized / Tracking_Error` when Tracking_Error is non-zero.
- **Portfolio_Period_Return**: The cumulative portfolio return over the active period, computed as `(equity[end] − equity[start]) / equity[start]` using the period's equity curve.
- **Benchmark_Period_Return**: The cumulative benchmark return over the same dates, computed as `(close[end] − close[start]) / close[start]` using the Benchmark_Series restricted to the period's date range.
- **Relative_Return**: `Portfolio_Period_Return − Benchmark_Period_Return`, expressed as a percentage.
- **Equity_Curve_Overlay**: A second line plotted on top of the existing Analytics equity curve, representing the Benchmark_Symbol rebased to the Period_Starting_Equity dollar value so both curves start at the same point.
- **Info_Popover**: A small floating panel opened by clicking or hovering a metric's `ⓘ` icon, containing a one-sentence description, the formula, a "what's a good value" range, and context about the user's current value.
- **Unavailable_Marker**: The display value `—` used when a metric cannot be computed (missing data, insufficient sample size, or division by zero).
- **Backfill_Routine**: The existing `backfill_all()` function in `backfill_prices.py` that fetches missing daily closes for all traded symbols from the start of the earliest open position through today.
- **System**: The combined TradeLab frontend (`dashboard.html`) and `server.py` proxy responsible for serving `/api/history` reads from the cached `daily_prices` table.

## Requirements

### Requirement 1: Benchmark Symbol Selection and Configurability

**User Story:** As a self-directed trader, I want the dashboard to default to comparing my portfolio against SPY, so that I get a useful benchmark without any configuration.

#### Acceptance Criteria

1. THE Dashboard SHALL use `SPY` as the default Benchmark_Symbol when no override is provided.
2. WHERE the global `window.TJ_BENCHMARK` is defined and is a non-empty string, THE Dashboard SHALL use that string as the Benchmark_Symbol instead of the default.
3. WHEN resolving the Benchmark_Symbol, THE Dashboard SHALL normalize the symbol to uppercase and strip leading and trailing whitespace.
4. THE Dashboard SHALL support exactly one Benchmark_Symbol at a time for a given page lifetime.
5. IF the resolved Benchmark_Symbol is an empty string after normalization, THEN THE Dashboard SHALL fall back to `SPY` and log a warning to the browser console.

### Requirement 2: Benchmark Daily Price Backfill

**User Story:** As a trader, I want the benchmark's daily closes to be cached locally the same way my traded symbols are, so that Analytics computations run offline-fast without hitting Yahoo Finance on every view.

#### Acceptance Criteria

1. THE Backfill_Routine SHALL include the Benchmark_Symbol in the set of symbols it backfills on every invocation.
2. WHEN the Backfill_Routine runs, THE System SHALL fetch and store Benchmark_Symbol daily closes in the existing `daily_prices` table for every trading day from the earliest position `open_date` in the `positions` table through the current date.
3. THE System SHALL store Benchmark_Symbol prices using the existing `daily_prices` schema and the existing `(symbol, date)` UNIQUE constraint, adding no new columns and no new tables.
4. WHEN an import is run via `import_daily.py` or `import_tradeviz.py`, THE System SHALL invoke the Backfill_Routine after the import completes so that benchmark data is refreshed automatically with every import.
5. IF the Yahoo Finance v8 API returns an error for the Benchmark_Symbol during backfill, THEN THE Backfill_Routine SHALL log the error to the import log and continue backfilling other symbols without aborting the import.
6. WHERE the user has an existing database with no Benchmark_Symbol history prior to this feature, THE System SHALL backfill the full Benchmark_Symbol history on the next run of the Backfill_Routine without requiring a manual migration step.
7. THE Backfill_Routine SHALL only fetch Benchmark_Symbol closes that are missing from `daily_prices`; it SHALL NOT refetch dates that are already cached.

### Requirement 3: Benchmark Series Retrieval in the Frontend

**User Story:** As a user viewing Analytics, I want the benchmark data loaded once per view and reused across all benchmark metrics, so that I don't pay the network cost repeatedly.

#### Acceptance Criteria

1. WHEN the user switches to the Analytics view, THE Dashboard SHALL fetch the Benchmark_Series for the resolved Benchmark_Symbol covering at minimum the active period's date range via the existing `/api/history/{SYMBOL}?from=...&to=...` endpoint.
2. THE Dashboard SHALL cache the fetched Benchmark_Series in memory keyed by `(Benchmark_Symbol, from, to)` for the lifetime of the page.
3. WHEN the active period changes, THE Dashboard SHALL reuse the cached Benchmark_Series for any `(Benchmark_Symbol, from, to)` triple already present in the cache and fetch only the ranges not yet cached.
4. THE Dashboard SHALL NOT issue any `/api/history` request for the Benchmark_Symbol during initial page load while the Table View is the active view.
5. IF the `/api/history` request for the Benchmark_Symbol fails or returns an empty result, THEN THE Dashboard SHALL record the failure and surface it to the Benchmark_Comparison_Section via the error handling defined in Requirement 10.

### Requirement 4: Return Alignment and Period Scoping

**User Story:** As a trader, I want benchmark metrics computed over the same period I'm already viewing, using a return definition consistent with the rest of Analytics, so that the comparison is apples-to-apples with Sharpe and drawdown.

#### Acceptance Criteria

1. THE Benchmark_Comparison_Section SHALL compute all metrics over the date range returned by the existing `resolvePeriodBounds()` function for the currently selected Period_Filter.
2. THE Benchmark_Comparison_Section SHALL compute Portfolio_Daily_Return for each trading day in the period as `dailyPnlDelta / Period_Starting_Equity`, where `dailyPnlDelta` comes from `computeDailyDeltas()` and `Period_Starting_Equity` is the `equity` value of the first row returned by `resolveEquityCurve()` for the active period.
3. THE Benchmark_Comparison_Section SHALL compute Benchmark_Daily_Return for each date `t` as `(close[t] − close[t−1]) / close[t−1]` using consecutive Benchmark_Series closes, requiring that `close[t−1]` is non-zero.
4. THE Benchmark_Comparison_Section SHALL construct Aligned_Return_Pairs by intersecting the date sets of Portfolio_Daily_Return and Benchmark_Daily_Return within the active period, producing one pair per date present in both series.
5. IF Period_Starting_Equity is zero or negative, THEN THE Benchmark_Comparison_Section SHALL mark all regression-based metrics as Unavailable_Marker and display a note explaining that equity-based return normalization is not possible.
6. THE Benchmark_Comparison_Section SHALL display the Days_Compared count alongside the metric grid so the user sees how many observations the numbers are based on.

### Requirement 5: Core Benchmark Metrics Computation

**User Story:** As a trader, I want to see Beta, Alpha, Correlation, Tracking Error, and Information Ratio for my portfolio against the benchmark over the selected period, so that I can quantify how much of my performance is market-driven versus my own.

#### Acceptance Criteria

1. THE Benchmark_Comparison_Section SHALL compute Beta as `cov(Portfolio_Daily_Return, Benchmark_Daily_Return) / var(Benchmark_Daily_Return)` across the Aligned_Return_Pairs.
2. THE Benchmark_Comparison_Section SHALL compute the regression intercept as `mean(Portfolio_Daily_Return) − Beta * mean(Benchmark_Daily_Return)` across the Aligned_Return_Pairs.
3. THE Benchmark_Comparison_Section SHALL compute Alpha_Annualized as `intercept * 252` and display the value as a percentage rounded to two decimal places.
4. THE Benchmark_Comparison_Section SHALL compute Correlation as the Pearson correlation coefficient of the Portfolio_Daily_Return series against the Benchmark_Daily_Return series across the Aligned_Return_Pairs.
5. THE Benchmark_Comparison_Section SHALL compute Tracking_Error as `stddev(Portfolio_Daily_Return − Benchmark_Daily_Return) * sqrt(252)` across the Aligned_Return_Pairs and display the value as a percentage rounded to two decimal places.
6. THE Benchmark_Comparison_Section SHALL compute Information_Ratio as `Alpha_Annualized / Tracking_Error` when Tracking_Error is greater than zero, rounded to two decimal places.
7. THE Benchmark_Comparison_Section SHALL compute Portfolio_Period_Return as `(equity[end] − equity[start]) / equity[start]` from the period equity curve produced by `resolveEquityCurve()`.
8. THE Benchmark_Comparison_Section SHALL compute Benchmark_Period_Return as `(close[end] − close[start]) / close[start]` from the Benchmark_Series restricted to the period's date range.
9. THE Benchmark_Comparison_Section SHALL compute Relative_Return as `Portfolio_Period_Return − Benchmark_Period_Return` and display the value as a percentage rounded to two decimal places.
10. THE Benchmark_Comparison_Section SHALL compute all metrics in under 50 milliseconds for a one-year period (approximately 252 Aligned_Return_Pairs) when measured on a modern desktop browser.

### Requirement 6: Insufficient Data and Division-by-Zero Handling

**User Story:** As a trader viewing a short period, I want the dashboard to show "—" for metrics that can't be computed reliably, so that I don't mistake noise for signal.

#### Acceptance Criteria

1. WHEN Days_Compared is less than Minimum_Sample_Size, THE Benchmark_Comparison_Section SHALL display Unavailable_Marker for Beta, Alpha_Annualized, Correlation, Tracking_Error, and Information_Ratio.
2. THE Benchmark_Comparison_Section SHALL define Minimum_Sample_Size as 20 trading days by default.
3. WHERE the global `window.TJ_BENCHMARK_MIN_DAYS` is defined and is a positive integer, THE Benchmark_Comparison_Section SHALL use that value as Minimum_Sample_Size instead of the default.
4. WHEN Days_Compared is less than Minimum_Sample_Size, THE Benchmark_Comparison_Section SHALL still display Portfolio_Period_Return, Benchmark_Period_Return, and Relative_Return provided both series have a first and last price in the period.
5. IF `var(Benchmark_Daily_Return)` is zero, THEN THE Benchmark_Comparison_Section SHALL display Unavailable_Marker for Beta and Alpha_Annualized and provide a tooltip explaining that benchmark variance is zero.
6. IF `stddev(Portfolio_Daily_Return)` is zero or `stddev(Benchmark_Daily_Return)` is zero, THEN THE Benchmark_Comparison_Section SHALL display Unavailable_Marker for Correlation and provide a tooltip explaining that correlation is undefined when either series has zero variance.
7. IF Tracking_Error is zero, THEN THE Benchmark_Comparison_Section SHALL display Unavailable_Marker for Information_Ratio and provide a tooltip explaining the division by zero.
8. THE Benchmark_Comparison_Section SHALL NOT throw an exception or produce `NaN` or `Infinity` in the rendered DOM under any combination of input data.

### Requirement 7: Benchmark Comparison Section Layout

**User Story:** As a user navigating Analytics, I want benchmark metrics in their own dedicated section that follows the same collapsible pattern as the existing sections, so that I can include or exclude them from my view at will.

#### Acceptance Criteria

1. THE Benchmark_Comparison_Section SHALL render as the fourth collapsible section inside `#analytics-wrap`, positioned after Key Metrics, Action vs Hold Comparison, and Rollup Summaries.
2. THE Benchmark_Comparison_Section SHALL have a header labeled "Benchmark Comparison" followed by the resolved Benchmark_Symbol in parentheses, for example `Benchmark Comparison (SPY)`.
3. THE Benchmark_Comparison_Section SHALL display a metric grid containing: Portfolio Return %, Benchmark Return %, Relative Return %, Beta, Alpha (annualized) %, Correlation, Tracking Error %, Information Ratio, and Days Compared.
4. THE Benchmark_Comparison_Section SHALL apply color coding to Relative_Return: green when positive, red when negative, neutral gray when zero.
5. THE Benchmark_Comparison_Section SHALL use the same collapse and expand mechanism as the other Analytics_Panel sections, persisting the collapsed state across view toggles within a page lifetime in the same way the other sections do.
6. THE Benchmark_Comparison_Section SHALL recompute and re-render all metrics whenever the active Period_Filter or any other dashboard filter changes.

### Requirement 8: Metric Info Popovers

**User Story:** As a user who isn't a stats expert, I want a quick explanation of what each metric means and whether my number is good, so that I can interpret the dashboard without looking anything up.

#### Acceptance Criteria

1. THE Benchmark_Comparison_Section SHALL render a `ⓘ` info icon adjacent to every metric label in the metric grid.
2. WHEN the user clicks or hovers an info icon, THE Dashboard SHALL display an Info_Popover anchored to that icon.
3. THE Info_Popover SHALL contain: a one-sentence description of the metric, the formula used to compute it, a "what's a good value" range, and a contextual sentence referencing the user's current value for the metric.
4. THE Info_Popover SHALL close when the user clicks outside the popover or presses the Escape key.
5. THE Info_Popover SHALL be reachable via keyboard by tab-focusing the info icon and pressing Enter or Space.
6. THE Info_Popover SHALL include `role="tooltip"` or equivalent semantics so screen readers announce the content.
7. THE Dashboard SHALL display at most one Info_Popover at any moment; opening a new one SHALL close any previously open Info_Popover.

### Requirement 9: Equity Curve Overlay

**User Story:** As a trader, I want to see the benchmark's equity line drawn on top of my portfolio's equity line, rebased to the same starting dollar amount, so that I can visually read the gap between me and the market.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL render an Equity_Curve_Overlay on top of the existing portfolio equity curve chart when benchmark data is available for the active period.
2. THE Equity_Curve_Overlay SHALL plot the Benchmark_Series rebased so that its first point in the active period equals Period_Starting_Equity, computed as `Period_Starting_Equity * (close[t] / close[start])` for each date `t` in the period.
3. THE Equity_Curve_Overlay SHALL be rendered in a visually distinct color (muted blue or grey-blue) and a distinct line style (dashed or thinner than the portfolio curve) from the portfolio equity curve.
4. THE Analytics_Panel SHALL render a toggle control, defaulting to ON, that hides or shows the Equity_Curve_Overlay without affecting any other computation.
5. WHEN the toggle is OFF, THE Analytics_Panel SHALL remove the Equity_Curve_Overlay from the chart without triggering a re-fetch of benchmark data.
6. WHEN no Benchmark_Series data is available for the active period, THE Analytics_Panel SHALL hide the Equity_Curve_Overlay and display a small note reading "Benchmark data unavailable" adjacent to the chart.
7. THE Equity_Curve_Overlay SHALL include a legend entry labeled with the resolved Benchmark_Symbol.

### Requirement 10: Error Handling and Partial Data

**User Story:** As a user with imperfect data (bad ticker, temporary Yahoo outage, partially-backfilled history), I want the dashboard to degrade gracefully and give me a way to retry, so that a hiccup doesn't break Analytics.

#### Acceptance Criteria

1. WHEN the Benchmark_Series is entirely empty or the `/api/history` request failed, THE Benchmark_Comparison_Section SHALL display a banner reading `Benchmark {SYMBOL} data unavailable` with a Retry button.
2. WHEN the user clicks the Retry button, THE Dashboard SHALL purge the in-memory Benchmark_Series cache for the current Benchmark_Symbol and re-fetch the Benchmark_Series for the active period.
3. WHEN the Benchmark_Series is partially populated (some portfolio dates have a matching benchmark return and some do not), THE Benchmark_Comparison_Section SHALL compute all metrics over the intersection and display the resulting Days_Compared count.
4. WHEN the resolved Benchmark_Symbol differs from the previous page lifetime's Benchmark_Symbol, THE Backfill_Routine SHALL treat the new Benchmark_Symbol as a symbol needing backfill and populate its history on the next invocation.
5. IF the Backfill_Routine fails to retrieve any data for the Benchmark_Symbol (invalid ticker, network failure, Yahoo rejection), THEN THE System SHALL log the failure to the import log and leave any existing Benchmark_Symbol history in `daily_prices` untouched.
6. THE Benchmark_Comparison_Section SHALL never display a numeric metric value that was computed from fewer than one Aligned_Return_Pair.

### Requirement 11: Performance and Scope Isolation

**User Story:** As a user opening the dashboard to check today's P&L in Table View, I don't want Analytics-only work happening on page load, so that I don't pay the cost of a feature I'm not using.

#### Acceptance Criteria

1. THE Dashboard SHALL NOT compute any benchmark metric while the Table View or Calendar View is the active view.
2. THE Dashboard SHALL NOT issue any `/api/history` request for the Benchmark_Symbol while the Table View or Calendar View is the active view.
3. WHEN the user switches away from the Analytics view to another view, THE Dashboard SHALL retain the in-memory Benchmark_Series cache so that returning to Analytics does not refetch already-cached data.
4. THE Table View, Calendar View, and Day Exploration panel SHALL NOT display any benchmark-derived value, indicator, or UI element.
5. THE Benchmark_Comparison_Section SHALL complete its metric computation pass in under 50 milliseconds for a one-year period of Aligned_Return_Pairs, measured in the browser performance timeline.
6. THE Backfill_Routine SHALL add no additional page-load latency because it runs exclusively during imports and not during Dashboard page load.

### Requirement 12: Correctness Properties

**User Story:** As the maintainer of the benchmark computation, I want the metric formulas to uphold a set of mathematical invariants under arbitrary inputs, so that regressions are catchable by property-based tests.

#### Acceptance Criteria

1. FOR ALL Aligned_Return_Pairs with non-zero variance in both series, THE Correlation SHALL lie within the closed interval `[-1, 1]`.
2. WHEN Portfolio_Daily_Return is equal to Benchmark_Daily_Return for every pair in Aligned_Return_Pairs, THE Benchmark_Comparison_Section SHALL produce Beta equal to 1.0, Correlation equal to 1.0, Alpha_Annualized equal to 0, and Tracking_Error equal to 0 within a numerical tolerance of `1e-9`.
3. WHEN Portfolio_Daily_Return is equal to the negation of Benchmark_Daily_Return for every pair in Aligned_Return_Pairs, THE Benchmark_Comparison_Section SHALL produce Beta equal to -1.0 and Correlation equal to -1.0 within a numerical tolerance of `1e-9`.
4. WHEN Portfolio_Daily_Return is constant zero for every pair in Aligned_Return_Pairs, THE Benchmark_Comparison_Section SHALL produce Beta equal to 0 (or Unavailable_Marker when the chosen formula divides by a zero portfolio variance) and SHALL NOT emit `NaN` or `Infinity`.
5. FOR ALL Aligned_Return_Pairs, THE Tracking_Error SHALL be greater than or equal to 0.
6. THE identity `Portfolio_Period_Return − Benchmark_Period_Return == Relative_Return` SHALL hold for all periods where both returns are defined, within a numerical tolerance of `1e-9`.
7. WHEN Tracking_Error is greater than zero, THE identity `Information_Ratio == Alpha_Annualized / Tracking_Error` SHALL hold within a numerical tolerance of `1e-9`.
8. THE set of dates present in the Benchmark_Series for the active period SHALL be a superset of the set of dates used to compute Portfolio_Daily_Return for the same period whenever the Backfill_Routine has completed successfully for the Benchmark_Symbol.
