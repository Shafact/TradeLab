# Implementation Plan: Symbol Charts

## Overview

This feature adds two distinct visualizations to the dashboard:

1. **Sparklines** — inline SVG price charts with trade markers, rendered from the existing `historicalPriceCache` in Day Exploration symbol cards and the Explore panel header.
2. **TradingView widget** — a full interactive chart lazy-loaded on demand, with at most one active instance.

All work lives in a single file, `dashboard.html` (HTML hook points, CSS in the `<style>` block, JS in the shared `<script>` block). There is no build step, no npm, no bundlers, and no backend change. Sparklines reuse the existing `/api/history-batch` endpoint via `fetchHistoricalPrices`; TradingView loads `tv.js` directly from `s3.tradingview.com` the first time the user clicks Open Chart.

Work is grouped into two parts that can be tackled independently:

- **Part A — Sparklines** (self-contained, can ship first)
- **Part B — TradingView widget** (independent, lazy-loaded)

Property tests use **fast-check** loaded via CDN in a standalone `tests/symbol_charts_pbt.html` harness, consistent with the project's no-bundler constraint.

## Tasks

### Part A — Sparklines

- [x] 1. Add sparkline CSS and HTML hook points in `dashboard.html`
  - Add the `.tj-spark`, `.tj-spark-err`, `.tj-spark-empty`, `.dd-sym-spark`, and `#explore-spark` rules to the `<style>` block, using existing CSS variables `--green`, `--red`, `--muted`, `--border`
  - Add a `<div id="explore-spark" data-w="280" data-h="60">` placeholder below the headline inside `#explore-header`
  - Reserve a `<div class="dd-sym-spark" data-w="160" data-h="40">` slot in the Day Exploration symbol card template rendered by `renderActionSymbolSection`
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 10.1, 10.4_

- [x] 2. Implement the pure sparkline SVG builder
  - [x] 2.1 Implement `buildSparklineSVG(points, trades, opts)` as a pure function
    - Handle the empty / `points.length < 2` branch by returning the "No price data" placeholder SVG
    - Compute `yMin`/`yMax`/`yRange` including trade prices, with a guard against zero range
    - Emit the area `<polygon>`, trend `<polyline>`, and per-trade marker `<polygon>` elements with `<title>` children
    - Color the polyline and area green when `last >= first`, red otherwise, using CSS variables
    - Color markers green for buys, red for sells; escape the title text
    - Include the `nearestIdx(points, date)` helper for trade dates missing from the price series
    - _Requirements: 1.1, 1.3, 1.4, 1.5, 1.6, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 11.1_

  - [ ]* 2.2 Write property test for sparkline trend color
    - **Property 1: Sparkline polyline color reflects trend**
    - **Validates: Requirements 1.5**

  - [ ]* 2.3 Write property test for sparkline empty-state placeholder
    - **Property 2: Sparkline renders placeholder on insufficient data**
    - **Validates: Requirements 1.3, 1.4**

  - [ ]* 2.4 Write property test for trade marker count and titles
    - **Property 3: All trade markers are rendered**
    - **Validates: Requirements 2.1, 2.4, 2.5**

  - [ ]* 2.5 Write property test for trade marker color by side
    - **Property 4: Trade markers are colored by side**
    - **Validates: Requirements 2.2, 2.3**

  - [ ]* 2.6 Write property test for coordinate bounds
    - **Property 5: Sparkline coordinates stay within SVG bounds**
    - **Validates: Requirements 1.3, 2.6**

  - [ ]* 2.7 Write unit tests for edge cases of `buildSparklineSVG`
    - Zero-variance series renders a flat polyline without `NaN`
    - Trade date not in points uses the trade's own price on the y scale
    - Empty trades array renders polyline and area with no markers
    - _Requirements: 2.6, 1.5_

- [x] 3. Implement sparkline orchestration and batch prefetch
  - [x] 3.1 Implement `renderSparkline(host, symbol, from, to, trades)`
    - Read `data-w`/`data-h` from the host element
    - Fast path: all dates already in `historicalPriceCache` → call `buildSparklineSVG` synchronously
    - Slow path: call `fetchHistoricalPrices([symbol], dates)`, then read from the cache, then build the SVG
    - On fetch rejection, render the `Price unavailable` placeholder
    - Reuse the existing `getTradingDaysInRange(from, to)` helper
    - _Requirements: 1.2, 1.7, 1.8, 4.1, 4.3_

  - [x] 3.2 Implement `prefetchSparklineDataForSymbols(specs)`
    - Deduplicate `(symbol, date)` pairs by building a Set of unique dates across all specs
    - Issue a single `fetchHistoricalPrices(symbols, dates)` call with sorted dates
    - _Requirements: 4.2_

  - [ ]* 3.3 Write property test for cache idempotence
    - **Property 6: Sparkline cache idempotence**
    - **Validates: Requirements 1.7, 4.3**

  - [ ]* 3.4 Write property test for batch prefetch deduplication
    - **Property 10: Sparkline batch fetch deduplicates requests**
    - **Validates: Requirements 4.2**

- [x] 4. Wire sparklines into the Day Exploration panel
  - Inside `openDayDetail()`, collect the list of `{symbol, from, to}` specs from the visible symbol sections
  - Call `await prefetchSparklineDataForSymbols(specs)` before walking the `.dd-sym-spark` nodes
  - For each `.dd-sym-spark`, call `renderSparkline(host, symbol, from, to, trades)` with the card's trades
  - Ensure the panel's initial paint is not blocked: start rendering asynchronously after the panel is visible
  - _Requirements: 3.1, 3.3, 3.5, 3.6, 4.1, 4.2, 4.3, 12.3_

- [x] 5. Wire sparkline into the Explore panel header
  - At the end of `openExplore(idx)`, call `renderSparkline(el('explore-spark'), pos.symbol, pos.open_date, pos.close_date || today, pos.trades)`
  - Ensure the aria-label follows the `Price chart for SYMBOL from DATE to DATE` form
  - _Requirements: 3.2, 3.4, 11.1_

- [x] 6. Checkpoint — Sparklines complete
  - Ensure all tests pass, ask the user if questions arise.

### Part B — TradingView widget

- [x] 7. Add TradingView CSS and chart host hook points in `dashboard.html`
  - Add the `.tv-chart-host`, `.dd-sym-chart-host`, `.tv-loading`, `.tv-error`, and `.tj-chart-btn` rules to the `<style>` block
  - Add `<div id="explore-chart-host" class="tv-chart-host" style="display:none">` below `#explore-header`
  - Add the `<button id="explore-open-chart-btn" class="action-btn tj-chart-btn">📈 Open Chart</button>` inside `#explore-header`
  - Add a `.tv-chart-host.dd-sym-chart-host` slot with a stable `id="dd-chart-host-{SYMBOL}"` to each Day Exploration symbol card template, plus a `.tj-chart-btn[data-sym]` button
  - _Requirements: 5.1, 8.1, 8.2, 10.2, 10.3, 11.2, 11.3_

- [x] 8. Implement the TradingView script loader
  - [x] 8.1 Implement `loadTradingView()` with a cached `_tvPromise` and `_tvScript`
    - Inject the `<script src="https://s3.tradingview.com/tv.js">` tag exactly once
    - Resolve when `window.TradingView` is defined; reject on script `onerror`, on a 10s timeout, or when the global is missing after load
    - On rejection, null out `_tvPromise` so the next call can retry
    - _Requirements: 5.2, 5.3, 5.4, 5.5, 5.6, 12.1_

  - [x] 8.2 Implement `resetTradingViewLoader()`
    - Remove the previously injected `<script>` tag from `document.head`
    - Null out `_tvScript` and `_tvPromise`
    - _Requirements: 5.7_

  - [ ]* 8.3 Write property test for single-injection invariant
    - **Property 7: TradingView loader injects script at most once**
    - **Validates: Requirements 5.2, 5.3**

  - [ ]* 8.4 Write unit tests for loader success, timeout, and retry
    - Happy path resolves and caches the Promise
    - Timeout rejection allows retry via `resetTradingViewLoader` + `loadTradingView`
    - `onerror` rejection nulls `_tvPromise`
    - _Requirements: 5.5, 5.6, 5.7_

- [x] 9. Implement the single-active-widget tracker
  - [x] 9.1 Implement module-level `activeWidget` state and `disposeActiveWidget()`
    - Guard against `null`; wrap `widget.remove()` in try/catch
    - Clear `container.innerHTML` and set `container.style.display = 'none'`
    - _Requirements: 6.1, 6.2, 6.4, 6.5_

  - [x] 9.2 Implement `mountTradingViewWidget(host, symbol, pos)`
    - Early return when `activeWidget.hostId === host.id` (same-host re-open is a no-op)
    - Otherwise `disposeActiveWidget()`, show the host, render the `Loading chart…` indicator with `role="status"` / `aria-live="polite"`
    - `await loadTradingView()`; on rejection, render the error indicator with a Retry button that calls `resetTradingViewLoader()` + retry
    - Create a stable inner `<div id="{host.id}-inner">`, build the TradingView config, construct the widget, and assign `activeWidget`
    - Wrap `new TradingView.widget(...)` in try/catch so construction failures show the error indicator and leave `activeWidget` null
    - _Requirements: 5.4, 5.5, 5.6, 5.7, 6.1, 6.2, 6.3, 11.4_

  - [ ]* 9.3 Write property test for the single-active-widget invariant
    - **Property 8: Single active TradingView widget**
    - **Validates: Requirements 6.1, 6.2**

  - [ ]* 9.4 Write property test for the same-host re-open no-op
    - **Property 9: Same-host re-open is a no-op**
    - **Validates: Requirements 6.3**

- [x] 10. Implement widget configuration and symbol normalization
  - [x] 10.1 Implement `tvSymbol(symbol, pos)`
    - Consult `window.TJ_CHART_CONFIG.exchangeMap` first; prefix `EXCHANGE:` when mapped
    - Preserve dots and all other ticker characters unchanged
    - Return the bare ticker when the exchange is unknown
    - _Requirements: 9.1, 9.2_

  - [x] 10.2 Build the widget config object inside `mountTradingViewWidget`
    - Set `autosize: true`, `interval: 'D'`, `theme: 'light'`, `style: '1'`, `locale: 'en'`, `container_id`
    - Apply the default Indicator_Set: three `MASimple@tv-basicstudies` entries (MA20/50/200), `RSI@tv-basicstudies`, `MACD@tv-basicstudies`
    - Merge overrides from `window.TJ_CHART_CONFIG.studiesOverride` via `Object.assign`
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

  - [x] 10.3 Implement `_isChartable(pos)` helper
    - Return false when `pos.asset_type === 'mutual fund'` or `pos.asset_type === 'option'`
    - _Requirements: 9.3_

  - [ ]* 10.4 Write property test for symbol preservation
    - **Property 11: Symbol normalization preserves the ticker**
    - **Validates: Requirements 9.1, 9.2**

- [x] 11. Wire the Open Chart buttons and panel-close disposal
  - [x] 11.1 Wire the Explore panel Open Chart button inside `openExplore(idx)`
    - Bind `onclick` to `mountTradingViewWidget(el('explore-chart-host'), pos.symbol, pos)`
    - Hide the button when `_isChartable(pos)` is false
    - Disable the button when `navigator.onLine === false`
    - Set `aria-label` to `Open TradingView chart for {SYMBOL}`
    - _Requirements: 8.1, 8.3, 8.5, 9.3, 11.3_

  - [x] 11.2 Wire Day Exploration chart buttons via event delegation
    - Attach one `click` listener on `#day-detail-symbols` that matches `.tj-chart-btn[data-sym]`
    - Resolve `host` by `dd-chart-host-{SYMBOL}` and `pos` from the current filtered list
    - Call `mountTradingViewWidget(host, sym, pos)`; hide the button when `_isChartable(pos)` is false
    - _Requirements: 8.2, 8.4, 8.5, 9.3, 11.3_

  - [x] 11.3 Dispose the active widget on panel close
    - Extend the `#explore-back` click handler to call `disposeActiveWidget()` when the active widget is inside `#explore-panel`
    - Wrap `closeDayDetailPanel()` so it calls `disposeActiveWidget()` when the active widget is inside `#day-detail-panel`
    - _Requirements: 6.4, 6.5_

  - [ ]* 11.4 Write unit tests for wiring and disposal
    - Clicking Open Chart in the Explore panel injects `tv.js` exactly once across two open/close cycles
    - Opening a second chart disposes the first widget's container
    - Closing the Explore panel while a widget is mounted calls `widget.remove()`
    - Closing the Day Exploration panel while a widget is mounted calls `widget.remove()`
    - Retry button removes the old `<script>` tag and injects a new one
    - Open Chart button is hidden when `asset_type === 'mutual fund'`
    - Open Chart button is disabled when `navigator.onLine === false`
    - _Requirements: 5.2, 5.3, 5.7, 6.1, 6.2, 6.4, 6.5, 8.5, 9.3_

- [x] 12. Verify zero-impact on initial load
  - Confirm the Table View renders with zero `.tj-spark`, zero `.tv-chart-host` visible widgets, and no `s3.tradingview.com` request on page load
  - Confirm no new `/api/history` request fires during initial load that wouldn't have fired pre-feature
  - _Requirements: 3.5, 3.6, 12.1, 12.2, 12.3_

- [x] 13. Final checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP.
- All work lives in `dashboard.html` — no new files except the optional `tests/symbol_charts_pbt.html` property-test harness (fast-check via CDN).
- No backend changes, no schema changes, no npm, no bundlers.
- Part A (sparklines) and Part B (TradingView widget) are independent and can ship separately. Part A is recommended first because it is self-contained and lower risk.
- Each task references specific sub-requirements for traceability.
- Property tests validate universal correctness properties; unit tests validate specific wiring and edge cases.
