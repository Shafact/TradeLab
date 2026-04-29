# Implementation Plan: Benchmark Comparison

## Overview

Phase 10 adds a Benchmark Comparison layer to the Analytics panel so users can see how their portfolio performed against a market benchmark (SPY by default) over the currently selected period. The feature is deliberately narrow: **zero schema changes, zero new backend endpoints, and only two code files touched** — `backfill_prices.py` (adds SPY to the set of symbols that `backfill_all()` caches on every import) and `dashboard.html` (adds a fourth collapsible section inside `#analytics-wrap`, the metric grid, info popovers, and an equity-curve overlay on a new `#an-equity-canvas`).

Work is grouped into three parts that ship independently so risk is contained:

- **Part A — Backend backfill integration** is self-contained, low-risk, and adds no user-visible change on its own. It just makes SPY available in `daily_prices` for any future Analytics render.
- **Part B — Frontend benchmark computation and metric grid** renders the full metric grid and is user-visible even without the overlay — period returns, Beta/Alpha/Correlation/Tracking Error/Information Ratio, Days Compared, and the unavailable banner with Retry.
- **Part C — Info popovers, equity overlay, and integration** completes the feature: `ⓘ` popovers on every metric, a rebased benchmark line drawn on top of the period-scoped Analytics equity curve, and the wiring into `renderAnalytics()` that keeps Table and Calendar Views at zero benchmark cost.

Part D closes out the docs after the code ships. Property tests use **fast-check** loaded via CDN in a standalone `tests/benchmark_pbt.html` harness, matching the Phase 5 convention. Python integration tests use stdlib `unittest` with an in-memory sqlite DB and a monkey-patched Yahoo fetcher.

Convert the feature design into a series of prompts for a code-generation LLM that will implement each step with incremental progress. Make sure that each prompt builds on the previous prompts, and ends with wiring things together. There should be no hanging or orphaned code that isn't integrated into a previous step. Focus ONLY on tasks that involve writing, modifying, or testing code.

## Tasks

### Part A — Backend backfill integration

- [x] 1. Add `BENCHMARK_SYMBOL` constant with `TJ_BENCHMARK_SYMBOL` env override to `backfill_prices.py`
  - Add a module-level `BENCHMARK_SYMBOL = (os.environ.get('TJ_BENCHMARK_SYMBOL', 'SPY').strip().upper() or 'SPY')` below the existing module constants
  - Ensure an empty or whitespace-only `TJ_BENCHMARK_SYMBOL` falls back to `SPY`
  - Normalize the override to uppercase and trim whitespace so it round-trips cleanly to the `daily_prices` table
  - _Requirements: 1.1, 1.3, 1.5_

- [x] 2. Implement `_ensure_benchmark_in_ranges(conn, ranges)` helper in `backfill_prices.py`
  - Query `SELECT MIN(substr(open_date,1,10)) FROM positions` to find the earliest position open date
  - Return early without modifying `ranges` when the `positions` table is empty
  - Compute the latest date as `today` in `YYYY-MM-DD` format
  - When `BENCHMARK_SYMBOL` already appears in `ranges` because the user trades it, widen the range to `(min(prior_earliest, positions_earliest), max(prior_latest, today))`
  - Otherwise insert `ranges[BENCHMARK_SYMBOL] = (earliest, today)`
  - _Requirements: 2.1, 2.2, 2.6_

- [x] 3. Wire `_ensure_benchmark_in_ranges` into `backfill_all()` with per-symbol error isolation and `[benchmark]` log tag
  - Call `_ensure_benchmark_in_ranges(conn, ranges)` immediately after `ranges = get_symbol_date_ranges(conn)` and before the early-return-when-empty check
  - Wrap the per-symbol `backfill_symbol(...)` call in `try/except Exception` that increments `errors_total`, logs `ERROR backfilling {symbol}: {e}`, and `continue`s to the next symbol so a benchmark failure never aborts the rest of the import
  - When a symbol is `BENCHMARK_SYMBOL` and `fetched > 0`, append ` [benchmark]` to the existing `Backfilled {symbol}: {n} prices` log line so a reviewer scanning `import_log.txt` can confirm the benchmark was refreshed on this run
  - Rely on the existing `backfill_symbol()` behavior that skips already-cached `(symbol, date)` rows — do NOT refetch cached benchmark closes
  - _Requirements: 2.1, 2.4, 2.5, 2.7, 10.5_

- [x]* 4. Write integration test `tests/test_benchmark_backfill.py` with stdlib `unittest` and in-memory sqlite
  - Monkey-patch `fetch_prices_from_yahoo` to return a deterministic weekday close series so the test runs offline
  - Seed `positions` with two rows spanning a known date window; assert `backfill_all()` inserts `SPY` rows covering every weekday in `[earliest_open, today]`
  - Assert a second invocation of `backfill_all()` inserts **zero** additional `SPY` rows (idempotent re-run)
  - Assert that a simulated Yahoo `Exception` on `SPY` logs `ERROR backfilling SPY` and still backfills the other symbols — the full import does not abort
  - Assert `TJ_BENCHMARK_SYMBOL=QQQ` causes `backfill_all()` to cache `QQQ` alongside any existing `SPY` history
  - _Requirements: 2.1, 2.6, 2.7, 10.4, 10.5_

- [x] 5. Checkpoint — backend ready
  - Ensure all tests pass, ask the user if questions arise.

### Part B — Frontend benchmark computation and metric grid

- [x] 6. Add CSS for the benchmark section, banner, metric cards, popover, and overlay toggle in `dashboard.html`
  - Add `.bench-card`, `.bench-card-head`, `.bench-card-label`, `.bench-card-value` (with `[data-cls="pos"]`, `[data-cls="neg"]`, `[data-cls="neu"]` variants) rules using existing CSS variables `--green`, `--red`, `--muted`, `--text`, `--panel`, `--border`, `--accent`
  - Add `#bench-metrics-grid` with `display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:10px;`
  - Add `.bench-info-btn` styled as a borderless button with a focus-visible ring
  - Add `.bench-banner` with a left red accent border and a `.bench-retry-btn` slot
  - Add `.bench-chart-wrap`, `.bench-chart-header`, `.bench-overlay-toggle`, `.bench-sym` rules
  - Add `.bench-popover` positioned `absolute`, hidden by default, with `role="tooltip"` hooks
  - _Requirements: 7.1, 7.4, 8.1, 8.2, 8.3, 8.5, 8.6, 9.3_

- [x] 7. Add HTML skeleton for the fourth collapsible section inside `#analytics-wrap` and the popover root on `<body>`
  - Append a `<section class="analytics-section" data-section="benchmark">` after the existing Rollup Summaries section
  - Inside, render an `.analytics-section-header` with a `.collapse-caret`, an `<h3>Benchmark Comparison <span id="bench-symbol-label" class="bench-sym"></span></h3>`, and an `.analytics-section-body`
  - Inside the body, add `#bench-unavailable-banner.bench-banner[hidden]`, `#bench-metrics-grid`, and a `.bench-chart-wrap` containing a `.bench-chart-header` with the chart title, `<label class="bench-overlay-toggle"><input type="checkbox" id="bench-overlay-toggle" checked> Show benchmark</label>`, and a `<canvas id="an-equity-canvas" height="180"></canvas>`
  - Append `<div id="bench-popover-root" class="bench-popover" role="tooltip" hidden>` with child `.bench-popover-title`, `.bench-popover-desc`, `.bench-popover-formula`, `.bench-popover-range`, `.bench-popover-context` nodes as the final child of `<body>` so it escapes any collapsed ancestor
  - _Requirements: 7.1, 7.2, 7.5, 8.1, 8.2, 8.6_

- [x] 8. Implement `resolveBenchmarkSymbol()` with memoization, trim, uppercase, and fallback with console warn
  - Declare a module-scope `let _resolvedBenchmarkSymbol = null;` and return it on subsequent calls to guarantee a single benchmark per page lifetime
  - Read `window.TJ_BENCHMARK`, coerce to string only when `typeof === 'string'`, then `.trim().toUpperCase()`
  - When the normalized value is non-empty, cache and return it
  - When `window.TJ_BENCHMARK` is defined but resolves to empty, emit `console.warn('TJ_BENCHMARK resolved to empty string; falling back to SPY')` and fall through to the default
  - Cache and return `'SPY'` as the fallback
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

- [x] 9. Implement `fetchBenchmarkSeries(symbol, from, to)`, `benchmarkCache`, and `purgeBenchmarkCacheFor(symbol)` in `dashboard.html`
  - Declare `const benchmarkCache = {};` at module scope; key entries as `symbol + '|' + from + '|' + to`
  - Short-circuit and return the cached array when the key is present so a single `(symbol, from, to)` triple triggers exactly one `/api/history` request per page lifetime
  - Issue `GET /api/history/${encodeURIComponent(symbol)}?from=${from}&to=${to}`; reject on `!resp.ok`
  - Normalize each row to `{ date: r.date.slice(0,10), close: +r.close_price }`, filter out non-finite or non-positive closes and empty dates, sort ascending by date, and cache the result
  - Implement `purgeBenchmarkCacheFor(symbol)` that deletes every `benchmarkCache` key that starts with `symbol + '|'` so the Retry button can force a re-fetch without disturbing unrelated entries
  - Do NOT call this function on any code path reachable from the Table or Calendar View
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 10.2, 11.1, 11.2, 11.3_

- [x] 10. Implement `alignReturns(dailyDeltas, equityCurve, benchmarkSeries, periodBounds)` as a pure function
  - Treat the first `equityCurve` row's `equity` as `Period_Starting_Equity`; when it is zero, negative, or the curve is empty, return `{ pairs: [], startingEquityUnusable: true, startEq }`
  - Build a `Map` from benchmark date to close for O(1) lookup
  - Walk `benchmarkSeries` once from index 1, producing `benchRet = (close[t] - close[t-1]) / close[t-1]` only when the prior close is finite and strictly positive and only when `cur.date` is inside `[periodBounds.start, periodBounds.end]`
  - Walk `dailyDeltas` once; keep only dates inside the period that also appear in the `benchRet` map; compute `portRet = d.delta / startEq`; skip non-finite `portRet`
  - Return `{ pairs, startingEquityUnusable: false, startEq }` with `pairs` sorted ascending by date
  - Skip the first date of the benchmark series (no prior close); skip any day whose benchmark prior close is zero or non-finite; skip any portfolio day missing from the benchmark series
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

- [x] 11. Implement metric primitives as pure functions over the `pairs` array
  - Add a local `mean(pairs, field)` helper that returns `pairs.reduce((s, p) => s + p[field], 0) / pairs.length`
  - `computeBeta(pairs)`: compute population covariance and benchmark variance in one pass; return `null` when `pairs.length < 2` or `var(bench) === 0`
  - `computeAlphaAnnualized(pairs, beta)`: compute regression intercept as `mean(portRet) - beta * mean(benchRet)` and multiply by 252; return `null` when `pairs.length < 2` or `beta == null`
  - `computeCorrelation(pairs)`: compute Pearson correlation in one pass; return `null` when `pairs.length < 2` or when either series' sum-of-squares is 0
  - `computeTrackingError(pairs)`: compute sample standard deviation (`n-1`) of the excess-return series and multiply by `sqrt(252)`; return `null` when `pairs.length < 2`; result is always `>= 0`
  - `computeInformationRatio(alphaAnnualized, trackingError)`: return `null` when either input is `null` or when `trackingError === 0`; otherwise return `alphaAnnualized / trackingError`
  - `computePeriodReturn(equityStart, equityEnd)`: return `null` when `equityStart` is non-finite or zero; otherwise `(equityEnd - equityStart) / equityStart`
  - `computeRelativeReturn(portReturn, benchReturn)`: return `null` when either input is `null`; otherwise `portReturn - benchReturn`
  - Every primitive MUST return a finite `number` or `null` — never `NaN`, `Infinity`, or `-Infinity`
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 6.5, 6.6, 6.7, 6.8_

- [x] 12. Implement `isSufficientSample(n)` with `window.TJ_BENCHMARK_MIN_DAYS` override and the `deriveBenchmarkMetrics()` composer
  - `isSufficientSample(n)` reads `window.TJ_BENCHMARK_MIN_DAYS` only when it is a positive integer (`Number.isInteger && > 0`); otherwise defaults to 20
  - `deriveBenchmarkMetrics(aligned, equityCurve, benchSeries, periodBounds)` composes the primitives into a single `{ beta, alpha, correlation, trackingError, infoRatio, portReturn, benchReturn, relativeReturn, daysCompared }` object matching the unavailability matrix from design section 2.5
  - When `aligned.startingEquityUnusable` is true, force all regression metrics to `null` so the renderer shows `—` with the "equity-based return normalization not possible" note
  - When `aligned.pairs.length < isSufficientSample(...)`, force Beta, Alpha, Correlation, Tracking Error, and Information Ratio to `null` but still compute Portfolio_Period_Return, Benchmark_Period_Return, and Relative_Return from the period endpoints when both are defined
  - Store the final metrics object in a module-scope `currentMetricValues` so `showMetricInfo` can read the live value for the popover context line
  - _Requirements: 6.1, 6.2, 6.3, 6.4_

- [x] 13. Implement `renderBenchmarkSection(symbol, aligned, metrics)` — metric grid, Days Compared display, color-coded Relative Return, collapse hookup
  - Set `#bench-symbol-label` textContent to `'(' + symbol + ')'`
  - Render one `.bench-card` per metric into `#bench-metrics-grid` in this order: Portfolio Return %, Benchmark Return %, Relative Return %, Beta, Alpha (annualized) %, Correlation, Tracking Error %, Information Ratio, Days Compared
  - Each card has a `.bench-card-head` (label + `ⓘ` button with `data-metric="<key>"` and `aria-label="About <label>"`) and a `.bench-card-value[data-metric=<key>]` that renders `—` when the metric value is `null` and the formatted value otherwise (percentages to 2 decimals; Beta / Correlation / Information Ratio to 2 decimals)
  - Apply `valueClass(metric, value)` to the Relative Return card's `data-cls` attribute — `pos` when `> 0`, `neg` when `< 0`, `neu` when `0` or `null`
  - Render the "Days Compared" card as a plain integer
  - Append the "equity-based return normalization is not possible" note to the grid when `aligned.startingEquityUnusable` is true
  - Rely on the existing `#analytics-wrap .analytics-section-header` click handler that toggles `.collapsed`; do NOT add a duplicate handler
  - _Requirements: 4.6, 7.1, 7.2, 7.3, 7.4, 7.5_

- [x] 14. Implement `renderBenchmarkUnavailable(symbol)` and wire the Retry button
  - Set `#bench-unavailable-banner` to visible and render `<span class="bench-banner-msg">Benchmark {symbol} data unavailable</span><button type="button" class="action-btn bench-retry-btn">Retry</button>` (with `symbol` HTML-escaped)
  - Bind the Retry button's `onclick` to: `purgeBenchmarkCacheFor(symbol)` → set the banner `hidden = true` → call `renderAnalytics()` to re-run the full pipeline
  - Ensure the banner never leaves a stale Retry handler after a subsequent successful render (always re-bind or clear on re-render)
  - _Requirements: 10.1, 10.2_

- [x]* 15. Write PBT harness `tests/benchmark_pbt.html` with fast-check via CDN covering Properties 1–11 from design.md
  - **Property 1: Correlation is bounded in `[-1, 1]`**
  - **Validates: Requirements 12.1, 5.4**
  - **Property 2: Identical series yield β=1, ρ=1, α=0, TE=0**
  - **Validates: Requirements 12.2**
  - **Property 3: Opposite series yield β=−1, ρ=−1**
  - **Validates: Requirements 12.3**
  - **Property 4: No NaN or Infinity under any input**
  - **Validates: Requirements 6.8, 12.4**
  - **Property 5: Tracking error is non-negative**
  - **Validates: Requirements 12.5, 5.5**
  - **Property 6: Relative return identity**
  - **Validates: Requirements 12.6, 5.9**
  - **Property 7: Information ratio identity when TE > 0**
  - **Validates: Requirements 12.7, 5.6**
  - **Property 8: Benchmark dates superset of portfolio dates post-backfill**
  - **Validates: Requirements 12.8, 2.1, 2.6**
  - **Property 9: `alignReturns` date partition and formulas**
  - **Validates: Requirements 4.2, 4.3, 4.4**
  - **Property 10: `fetchBenchmarkSeries` issues one network request per distinct triple**
  - **Validates: Requirements 3.2, 3.3, 11.3**
  - **Property 11: Equity overlay rebase formula**
  - **Validates: Requirements 9.2**
  - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8_

- [x] 16. Checkpoint — metric grid complete
  - Ensure all tests pass, ask the user if questions arise.

### Part C — Info popovers, equity overlay, and integration

- [x] 17. Implement the `METRIC_INFO` object with one entry per metric key
  - Entries for `beta`, `alpha`, `correlation`, `tracking_error`, `info_ratio`, `portfolio_return`, `benchmark_return`, `relative_return`
  - Each entry has `{ title, description, formula, goodRange, contextTemplate }`
  - `contextTemplate(value)` returns the live "your value" sentence given the current computed value, falling back to a "not enough data" sentence when `value == null`
  - Format numeric context values consistently with the card display (2 decimals; percentages include the `%` suffix)
  - _Requirements: 8.3_

- [x] 18. Implement `showMetricInfo(metricKey, anchorEl, currentValue)`, `hideMetricInfo()`, and the popover wiring (click toggle, outside click, Escape, single-popover invariant)
  - `showMetricInfo` populates the `#bench-popover-root` children from the matching `METRIC_INFO` entry, positions the root just below `anchorEl.getBoundingClientRect()`, clamps `left` to a minimum of 8 pixels from the viewport edge, and sets `root.hidden = false` plus `root.dataset.anchor = anchorEl.dataset.metric`
  - `hideMetricInfo` sets `root.hidden = true` and deletes `root.dataset.anchor`
  - Attach a `click` listener on `#bench-metrics-grid` that resolves the clicked `.bench-info-btn`, closes the popover when the same anchor is clicked again (toggle), otherwise shows the popover for the clicked anchor — guaranteeing exactly one popover is visible at any moment
  - Attach a `document` `click` listener that hides the popover on outside click while ignoring clicks inside the popover or on any `.bench-info-btn`
  - Attach a `document` `keydown` listener that hides the popover on `Escape`
  - Use native `<button>` elements for the `ⓘ` icon so Tab focus and Enter/Space activation come for free; the popover root carries `role="tooltip"` for screen readers
  - _Requirements: 8.1, 8.2, 8.4, 8.5, 8.6, 8.7_

- [x] 19. Implement `buildBenchmarkOverlayDataset(equityCurve, benchSeries, periodBounds, symbol)` as a pure function
  - Return `null` when `benchSeries` is empty, when `equityCurve` is empty, or when the first in-period benchmark close is `<= 0` — the caller draws a portfolio-only chart in this case
  - Identify `closeStart` as the first benchmark close whose date is `>= periodBounds.start` and use `startEq = equityCurve[0].equity` as the rebase anchor
  - Build a `byDate` `Map` from benchmark date to close; for each `equityCurve` row, set `rebased[i] = startEq * (c / closeStart)` when a matching benchmark close exists and is finite, otherwise `null` (Chart.js renders `null` as a gap)
  - Return a Chart.js dataset `{ label: symbol, data: rebased, borderColor: '#6b7280', borderWidth: 1.25, borderDash: [4, 3], fill: false, pointRadius: 0, tension: .25 }` — visually distinct from the portfolio curve via both color and dash pattern
  - _Requirements: 9.1, 9.2, 9.3, 9.6, 9.7_

- [x] 20. Implement `renderAnalyticsEquityChart(equityCurve, benchSeries, periodBounds, symbol)` and `updateBenchmarkOverlay(show)` against `#an-equity-canvas` using existing Chart.js 4.4.3
  - Destroy any previous `_analyticsEquityChart` instance before constructing a new one to prevent Chart.js leaks across re-renders
  - Labels come from `equityCurve.map(r => r.date)`; always include the Portfolio dataset with `label: 'Portfolio'`, a solid stroke, and `pointRadius: 0`
  - Call `buildBenchmarkOverlayDataset(...)`; when it returns non-null, push the result as a second dataset so the legend entry is labeled with the resolved benchmark symbol
  - Options: `responsive: true`, `maintainAspectRatio: false`, `animation: false`, `plugins.legend.position: 'bottom'`, `plugins.tooltip.mode: 'index'`
  - `updateBenchmarkOverlay(show)` flips `dataset.hidden` for every dataset whose label is not `'Portfolio'` and calls `_analyticsEquityChart.update()` — never triggers a re-fetch
  - When `benchSeries` is null, render the portfolio-only chart and emit a small "Benchmark data unavailable" note adjacent to the chart header
  - _Requirements: 9.1, 9.2, 9.4, 9.5, 9.6, 9.7_

- [x] 21. Wire `#bench-overlay-toggle` with `benchOverlayVisible` module state, default `true`, without triggering a refetch on toggle
  - Declare `let benchOverlayVisible = true;` at module scope
  - Attach a `change` listener on `#bench-overlay-toggle` that updates `benchOverlayVisible = evt.target.checked` and calls `updateBenchmarkOverlay(benchOverlayVisible)`
  - After every successful `renderAnalyticsEquityChart` call, re-apply the current toggle state via `updateBenchmarkOverlay(benchOverlayVisible)` so the persisted setting survives filter changes within the page lifetime
  - Ensure the toggle never triggers a `fetchBenchmarkSeries` call — verified by unit tests and by inspection of the change-handler call graph
  - _Requirements: 9.4, 9.5_

- [x] 22. Integrate into `renderAnalytics()` — fetch benchmark → align → compute metrics → render section and overlay, with try/catch to the unavailable banner
  - At the very end of `renderAnalytics()` (after the existing Key Metrics, Action vs Hold, and Rollup renders), call `const symbol = resolveBenchmarkSymbol();` and set `#bench-symbol-label` textContent
  - In an inner `try/catch`, `await fetchBenchmarkSeries(symbol, start, end)`; on rejection set `series = null`
  - When `!series || series.length === 0`, call `renderBenchmarkUnavailable(symbol)`, render the portfolio-only chart via `renderAnalyticsEquityChart(equityCurve, null, { start, end }, symbol)`, and return
  - Otherwise hide `#bench-unavailable-banner`, call `alignReturns(deltas, equityCurve, series, { start, end })`, then `deriveBenchmarkMetrics(aligned, equityCurve, series, { start, end })`, then `renderBenchmarkSection(symbol, aligned, metrics)`, then `renderAnalyticsEquityChart(...)`, then `updateBenchmarkOverlay(benchOverlayVisible)`
  - Wrap the whole block in an outer `try/catch` that logs `console.error('benchmark render failed', e)` and calls `renderBenchmarkUnavailable(resolveBenchmarkSymbol())` so no thrown exception ever leaves `NaN`, `Infinity`, or a blown-up section in the DOM
  - _Requirements: 3.1, 7.6, 10.1, 11.1, 11.2_

- [x] 23. Verify zero impact on initial load — Table and Calendar views issue zero `/api/history` calls for the benchmark
  - Confirm via manual inspection and devtools Network panel that loading `dashboard.html` and remaining on Table View issues no `/api/history/SPY` request
  - Confirm the Calendar View never reaches any benchmark code path; the benchmark section remains unrendered and `benchmarkCache` stays empty
  - Confirm Day Exploration does not display any benchmark-derived value — there is no overlap with the Phase 5 sparkline code paths
  - Confirm that switching away from Analytics and back re-uses the `benchmarkCache` entry for the current `(symbol, from, to)` triple and issues zero new network calls
  - _Requirements: 3.4, 11.1, 11.2, 11.4_

- [x]* 24. Write browser unit tests for wiring and the edge cases in design.md's unit-tests table
  - `TJ_BENCHMARK = '  qqq '` resolves to `'QQQ'`; `TJ_BENCHMARK = ''` falls back to `SPY` and emits a `console.warn`
  - `Days_Compared` below the minimum (5 with min=20) renders `—` for Beta/Alpha/Corr/TE/IR while the three period returns still render
  - Zero `var(bench)` → Beta and Alpha render `—` and the popover shows "benchmark variance is zero"
  - Zero stddev in portfolio → Correlation renders `—` with its tooltip
  - `Tracking_Error == 0` → Information_Ratio renders `—` with the "division by zero" tooltip
  - Period starting equity = 0 → all regression metrics render `—` and the "equity-based return normalization not possible" note is shown
  - Retry button purges the cache for the current benchmark symbol and issues exactly one new `/api/history` call
  - Partial benchmark coverage — portfolio has 40 days, benchmark has 32 in the period → `Days_Compared === 32` and the metric grid uses the intersection
  - Popover opens on click, closes on outside click, closes on `Escape`, and opening a new metric closes the previously open popover (single-popover invariant)
  - `#bench-info-btn` is reachable via Tab and activates on Enter/Space (native button behavior)
  - Overlay toggle ON (default) shows the dashed benchmark line; OFF hides it without issuing a fetch; legend entry text matches the resolved benchmark symbol
  - Filter change triggers `renderAnalytics()` → benchmark section recomputes with the new period bounds
  - _Requirements: 6.1, 6.4, 6.5, 6.6, 6.7, 8.2, 8.4, 8.7, 9.4, 9.5, 10.1, 10.2_

- [x] 25. Final checkpoint — ensure all tests pass, user-facing smoke test completed
  - Ensure all tests pass, ask the user if questions arise.

### Part D — Documentation

- [x] 26. Update `docs/CHANGELOG.md` with the Phase 10 entry
  - Summarize the feature (Benchmark Comparison section inside Analytics, default SPY, env + `window` override, no schema change)
  - List affected files: `backfill_prices.py`, `dashboard.html`, optional `tests/benchmark_pbt.html`, optional `tests/test_benchmark_backfill.py`
  - Document the `window.TJ_BENCHMARK`, `window.TJ_BENCHMARK_MIN_DAYS`, and `TJ_BENCHMARK_SYMBOL` overrides
  - _Requirements: 1.1, 1.2, 1.5, 2.1, 6.3, 10.4_

- [x] 27. Update `docs/ARCHITECTURE.md` with a "Benchmark Comparison (Phase 10)" section following the Phase 4/5 style
  - Document `BENCHMARK_SYMBOL` in `backfill_prices.py` and its `TJ_BENCHMARK_SYMBOL` env var
  - Document the frontend `benchmarkCache` shape — keyed `(symbol, from, to)`, stores `Array<{date, close}>`
  - Explicitly note that the sidebar `#ch-equity` remains the dataset-wide chart while Analytics renders its own period-scoped chart on `#an-equity-canvas`
  - Reference Requirement 11.1/11.2 to document that Table and Calendar Views issue zero benchmark network calls
  - _Requirements: 1.2, 2.1, 3.2, 9.1, 11.1, 11.2_

- [x] 28. Update `docs/HANDOFF.md` with new setup / override steps for contributors
  - Add a short blurb on overriding the benchmark via `window.TJ_BENCHMARK` at runtime and `TJ_BENCHMARK_SYMBOL` at import time
  - Note that both defaults resolve to `SPY` so new contributors need no action to get the default behavior
  - _Requirements: 1.1, 1.2, 10.4_

- [x] 29. Update `docs/KNOWN_ISSUES.md` only if a caveat surfaced during implementation
  - Skip this task when implementation revealed no user-visible limitation
  - Otherwise document the caveat along with a workaround
  - _Requirements: 6.1, 6.4, 10.1, 10.5_

## Notes

- Tasks marked with `*` (for example `- [ ]* 4.`, `- [ ]* 15.`, `- [ ]* 24.`) are optional PBT or unit-test work and can be skipped for a faster MVP per the project's PBT convention. No implementation task is ever marked optional.
- Parts A, B, and C ship independently:
  - **Part A alone** adds no user-visible change — it only populates `daily_prices` with the benchmark's closes.
  - **Part B** is user-visible without the equity overlay — the metric grid, unavailable banner, and Retry button all work end-to-end.
  - **Part C** completes the feature with info popovers and the rebased equity overlay.
  - **Part D** closes out the docs after the code ships.
- Each leaf task references specific sub-requirements (Requirement.SubRequirement format) for traceability.
- Property tests are placed immediately after the primitives they validate so regressions surface during implementation rather than after integration.
- No npm, no bundlers, no new Python dependencies — fast-check loads via CDN, `tests/test_benchmark_backfill.py` uses stdlib `unittest`, and all other code lives in `backfill_prices.py` and `dashboard.html`.
