# Implementation Plan: Day Exploration

## Overview

Pure frontend feature — all changes are in `dashboard.html`. No backend, database, or `data.js` schema modifications. Phase 3 enhances the existing Phase 2 Day Detail panel (`#day-detail-panel`, `openDayDetail()`, `closeDayDetailPanel()`) into a full Day Exploration page with symbol-grouped sections, trade action classification (open/add/trim/close/flip/hold/flat), per-symbol P&L deltas, intraday timeline, day-to-day navigation, action summary statistics, and enriched held position details.

The enhancement reuses Phase 1 functions (`computeDailyDeltas()`, `getPrice()`, `_priorTradingDay()`, `getTradingDaysInRange()`) and shares `historicalPriceCache` / `livePrices` with other views. Property-based tests use the same minimal random-generator harness established in Phase 2 (no npm/build tools).

Convert the feature design into a series of prompts for a code-generation LLM that will implement each step with incremental progress. Make sure that each prompt builds on the previous prompts, and ends with wiring things together. There should be no hanging or orphaned code that isn't integrated into a previous step. Focus ONLY on tasks that involve writing, modifying, or testing code.

## Tasks

- [x] 1. Enhance panel HTML structure and CSS
  - [x] 1.1 Rewrite `#day-detail-panel` inner markup in `dashboard.html`
    - Header: existing back button, new `#day-detail-prev` and `#day-detail-next` nav buttons, date label, summary stats area for Total P&L / Daily Δ / Realized / Unrealized
    - Body: `#day-detail-action-summary` bar, `#day-detail-symbols` container for symbol sections, `#day-detail-timeline` container for the intraday timeline
    - Preserve the outer slide-in container and existing close/Escape behavior
    - _Requirements: 3.1, 6.1, 7.3_

  - [x] 1.2 Add CSS for action badges
    - Classes `.action-badge-open`, `.action-badge-add`, `.action-badge-trim`, `.action-badge-close`, `.action-badge-flip`, `.action-badge-hold`, `.action-badge-flat` with distinct background/text colors per the design table
    - Shared badge sizing/padding/border-radius for consistent appearance
    - _Requirements: 2.2, 2.3_

  - [x] 1.3 Add CSS for symbol sections and hold detail grid
    - `.dd-sym-section` card styling, `.dd-sym-header` layout (name, badge, delta)
    - `.dd-sym-hold` variant with muted accent
    - `.dd-hold-details` grid with `.dd-hold-stat` / `.dd-hold-label` labels for entry/close/qty/unrealized/day-delta/hold-streak
    - `.dd-sym-delta.pos` (green), `.dd-sym-delta.neg` (red), `.dd-sym-delta.neu` (neutral) color classes within ±$0.005 tolerance
    - _Requirements: 2.4, 2.5, 3.5, 8.1, 8.2, 8.4_

  - [x] 1.4 Add CSS for intraday timeline
    - `.dd-timeline` vertical list, `.dd-timeline-item` row layout
    - `.dd-timeline-time`, `.dd-timeline-dot.buy` / `.dd-timeline-dot.sell`, `.dd-timeline-detail`
    - Reuse existing `.exec-badge-buy` / `.exec-badge-sell` color conventions
    - _Requirements: 5.2, 5.3_

  - [x] 1.5 Add CSS for action summary bar and day navigation buttons
    - `#day-detail-action-summary` inline row with `.dd-as-item` and `.dd-as-sep` separators
    - `#day-detail-prev` / `#day-detail-next` button styling with disabled state (muted, non-clickable cursor)
    - _Requirements: 6.1, 6.4, 6.5, 7.1, 7.2, 7.3_

- [x] 2. Implement trade action classification
  - [x] 2.1 Implement `classifyTradeAction(symbol, dateStr, positions)`
    - Collect all positions for the symbol and all trades on `dateStr` across those positions
    - If no trades on `dateStr`: return `'hold'` when any position is open on `dateStr` (open_date ≤ dateStr AND (!close_date OR close_date ≥ dateStr)), otherwise `'flat'`
    - Compute `startQty` as net sum of pre-`dateStr` trades (buys positive, sells negative) across all positions for the symbol
    - Compute `endQty` = `startQty` + today's buys − today's sells
    - Classify using ±0.0001 tolerance: `open` (start≈0, end≠0), `close` (start≠0, end≈0, covers same-day day-trade), `add` (same sign, |end|>|start|), `trim` (same sign, |end|<|start|), `flip` (opposite signs)
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_

  - [ ]* 2.2 Write property test for trade action classification correctness
    - **Property 1: Trade action classification correctness**
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7**

  - [ ]* 2.3 Write property test for start-of-day quantity derivation
    - **Property 2: Start-of-day quantity derivation**
    - **Validates: Requirements 1.8**

- [x] 3. Implement per-symbol P&L delta computation
  - [x] 3.1 Implement `computePerSymbolDelta(symbol, dateStr, positions)`
    - Sum `realized_pnl` from all sell trades for the symbol on `dateStr` into the `realized` component
    - For the position open at end-of-day (not closed on `dateStr`), look up `getPrice(symbol, dateStr, historicalPriceCache, livePrices)` and a reference price: prior-trading-day price for pre-existing positions, or `fifo_avg_buy_open` / `avg_buy_price` for positions opened on `dateStr`
    - Compute `unrealized` = (dayPrice − refPrice) × remainingQty; set `priceUnavailable` true when either price is null
    - Return `{ realized, unrealized, delta: realized + unrealized, priceUnavailable }`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [ ]* 3.2 Write property test for per-symbol delta computation
    - **Property 5: Per-symbol delta computation**
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4**

- [x] 4. Implement hold streak computation
  - [x] 4.1 Implement `computeHoldStreak(symbol, dateStr, positions)`
    - Walk backwards from `dateStr` using `_priorTradingDay()` counting consecutive trading days where the symbol had an open position AND zero trades
    - Stop at the first day with a trade or with no open position
    - Include `dateStr` itself in the streak when it qualifies
    - _Requirements: 8.2_

  - [ ]* 4.2 Write property test for hold streak computation
    - **Property 12: Hold streak computation**
    - **Validates: Requirements 8.2**

- [x] 5. Checkpoint - Pure computation functions validated
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Implement day navigation helpers
  - [x] 6.1 Implement `nextTradingDay(dateStr)`
    - Advance one calendar day; skip Saturday and Sunday to land on the next weekday
    - Return ISO date string (YYYY-MM-DD)
    - _Requirements: 6.3_

  - [x] 6.2 Wire prev/next navigation buttons with boundary logic
    - Click handlers on `#day-detail-prev` / `#day-detail-next` call `openDayDetail()` with `_priorTradingDay(dateStr)` or `nextTradingDay(dateStr)`
    - Disable `#day-detail-prev` when `dateStr` equals the first trading day of the current period (derived from the active period filter via `getTradingDaysInRange()`)
    - Disable `#day-detail-next` when `dateStr` equals today or the last trading day of the current period
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

  - [ ]* 6.3 Write property test for next trading day correctness
    - **Property 9: Next trading day correctness**
    - **Validates: Requirements 6.3**

- [x] 7. Implement intraday timeline
  - [x] 7.1 Implement `hasTimePrecision(dateStr)` and `formatTradeTime(isoDate)`
    - `hasTimePrecision`: return true when the timestamp has a non-midnight time component (matches `T(\d{2}):(\d{2}):(\d{2})` and is not `T00:00:00`)
    - `formatTradeTime`: parse the time portion and return `H:MM AM/PM` (H in 1–12, MM zero-padded, AM for hours 0–11, PM for hours 12–23)
    - _Requirements: 5.1, 5.4, 5.5_

  - [x] 7.2 Implement `renderIntradayTimeline(dayTrades)`
    - Short-circuit: return empty string when no trade in `dayTrades` has time precision
    - Sort trades by timestamp ascending; render `.dd-timeline-item` rows with time, buy/sell dot, side badge, symbol, qty, price, and realized P&L for sells
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [ ]* 7.3 Write property test for timeline visibility predicate
    - **Property 6: Timeline visibility predicate**
    - **Validates: Requirements 5.1, 5.4**

  - [ ]* 7.4 Write property test for timeline chronological ordering
    - **Property 7: Timeline chronological ordering**
    - **Validates: Requirements 5.2**

  - [ ]* 7.5 Write property test for 12-hour time formatting
    - **Property 8: 12-hour time formatting**
    - **Validates: Requirements 5.5**

- [x] 8. Implement symbol section and action summary rendering
  - [x] 8.1 Implement action symbol section rendering
    - Given a `SymbolDayData` with trades, render `.dd-sym-section` containing header (name, action badge, `.dd-sym-delta` with pos/neg/neu class), a `.dd-table` of trades (side badge, qty, price, realized P&L or em-dash for buys), and a `.dd-sym-pnl-row` with realized and unrealized Δ split
    - Show "N/A" for unrealized Δ when `priceUnavailable` is true
    - _Requirements: 2.2, 2.4, 2.5, 3.5, 4.5_

  - [x] 8.2 Implement hold symbol section rendering
    - Render `.dd-sym-section.dd-sym-hold` with hold badge, day-delta in header, and `.dd-hold-details` grid showing entry price (from `fifo_avg_buy_open` or `avg_buy_price`), close price (via `getPrice`), remaining qty, total unrealized P&L ((close − entry) × qty), day delta, and hold streak
    - Show "N/A" for close price and total unrealized when prices are unavailable
    - _Requirements: 2.3, 8.1, 8.2, 8.3, 8.4_

  - [x] 8.3 Implement action summary bar rendering
    - Render counts into `#day-detail-action-summary`: traded symbols count, held symbols count, total trade executions, and per-action-type badges for OPEN / ADD / TRIM / CLOSE / FLIP with their counts
    - _Requirements: 7.1, 7.2, 7.3_

  - [ ]* 8.4 Write property test for symbol grouping completeness
    - **Property 3: Symbol grouping completeness**
    - **Validates: Requirements 2.1**

  - [ ]* 8.5 Write property test for symbol section ordering by impact
    - **Property 4: Symbol section ordering by impact**
    - **Validates: Requirements 2.6, 2.7**

  - [ ]* 8.6 Write property test for action summary counts
    - **Property 10: Action summary counts**
    - **Validates: Requirements 7.1, 7.2**

  - [ ]* 8.7 Write property test for total unrealized P&L for held positions
    - **Property 11: Total unrealized P&L for held positions**
    - **Validates: Requirements 8.1**

- [x] 9. Rewrite `openDayDetail()` orchestrator and wire everything together
  - [x] 9.1 Rewrite `openDayDetail(dateStr)` to drive the enhanced panel
    - Format and display the date header; configure prev/next buttons with boundary checks from task 6.2
    - Collect trades on `dateStr` from `filtered`; identify the set of active symbols (symbols with trades OR an open position on `dateStr`)
    - For each symbol: call `classifyTradeAction()`, `computePerSymbolDelta()`, and (for holds) `computeHoldStreak()` to build a `SymbolDayData` record
    - Use `computeDailyDeltas()` output for the summary header (Total P&L, Daily Δ, realized, unrealized) with the first-trading-day fallback where Daily Δ equals Total P&L
    - Sort symbol sections: action symbols before holds, each group sorted by |delta| desc
    - Render: summary header, action summary bar (task 8.3), symbol sections (tasks 8.1 / 8.2), and intraday timeline (task 7.2)
    - Show the panel (preserve the existing `.open` class behavior)
    - _Requirements: 2.1, 2.6, 2.7, 3.1, 3.2, 3.3, 3.4, 3.5, 6.6_

  - [x] 9.2 Wire the rewritten function into existing entry points
    - Ensure the calendar day-cell click handler still calls `openDayDetail(dateStr)` unchanged
    - Verify `closeDayDetailPanel()` and the Escape-key handler still close the panel correctly
    - _Requirements: 6.6_

- [x] 10. Final checkpoint
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- All changes are in `dashboard.html` — no backend, database, or `data.js` schema modifications
- Each task references specific requirements for traceability
- Property tests use the same minimal random-generator harness established in Phase 2 (no npm/build tools, per project conventions)
- Checkpoints at tasks 5 and 10 ensure incremental validation of pure functions before rendering, and end-to-end integration at the end
