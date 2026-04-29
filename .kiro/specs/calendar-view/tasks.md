# Implementation Plan: Calendar View

## Overview

Pure frontend feature — all changes are in `dashboard.html`. No backend or database modifications. The calendar view reuses Phase 1 functions (`computeDailyDeltas()`, `categorizeDays()`, `fetchHistoricalPrices()`, `getPrice()`, `getTradingDaysInRange()`) and adds a view toggle, month grid renderer, day detail panel, month navigation with period sync, and a monthly summary bar. Property-based tests use a minimal random-generator harness runnable in Node.js (no npm dependencies).

## Tasks

- [x] 1. Add view toggle and calendar container HTML/CSS
  - [x] 1.1 Add view toggle control and calendar container markup to `dashboard.html`
    - Insert `#view-toggle` div with `#btn-table-view` and `#btn-calendar-view` buttons above `#tbl-wrap`
    - Insert `#calendar-wrap` container (hidden by default) with `#cal-header` (month navigator, summary bar) and `#cal-grid`
    - Insert `#day-detail-panel` overlay markup with header (back button, date, summary) and body (trades, holds)
    - _Requirements: 1.1, 2.1, 2.2, 3.1, 5.1, 5.2, 5.6_

  - [x] 1.2 Add CSS styles for calendar grid, day cells, view toggle, and day detail panel
    - View toggle: segmented button style matching existing period button pattern, active state accent
    - Month grid: 7-column CSS grid filling available width, equal column widths
    - Day cells: min-height for content, green/red/neutral/weekend background tints, today highlight border
    - Category dots: small colored circles (blue=buy, orange=sell, gray=hold)
    - Day detail panel: full-screen slide-in overlay matching `#explore-panel` pattern
    - Monthly summary bar: inline stats row above the grid
    - Responsive: cells truncate P&L text when narrow, grid scrolls vertically if needed
    - _Requirements: 2.4, 2.5, 2.6, 4.3, 4.4, 7.1, 7.2, 7.4, 9.1, 9.2, 9.3, 9.4_

- [x] 2. Implement view toggle logic and state management
  - [x] 2.1 Add `currentView` and `calendarDate` state variables and toggle event handlers
    - Add `let currentView = 'table'` and `let calendarDate = new Date()` module-level state
    - Wire `#btn-table-view` click: set `currentView = 'table'`, hide `#calendar-wrap`, show `#tbl-wrap`, update active button styling, call `renderTable()`
    - Wire `#btn-calendar-view` click: set `currentView = 'calendar'`, hide `#tbl-wrap`, show `#calendar-wrap`, update active button styling, call `renderCalendar()`
    - Default to table view on page load
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 1.6_

  - [x] 2.2 Extend `applyFilters()` to dispatch to the active view
    - After existing filter/consolidation logic, check `currentView`: if `'calendar'` call `await renderCalendar()`, else call `renderTable()`
    - Ensure all active filters (account, symbol search, status, asset type, period) are preserved across view switches
    - _Requirements: 1.4, 6.4_

- [x] 3. Implement `categorizeDaysMap()` and `countTradesPerDay()` helper functions
  - [x] 3.1 Add `categorizeDaysMap(positions, periodStart, periodEnd)` function
    - Return `Map<dateStr, { hasBuy, hasSell, isHold }>` for each trading day in range
    - Reuse same logic as existing `categorizeDays()`: collect buy/sell dates from trades, check open positions for hold days
    - A day can have both `hasBuy` and `hasSell` true simultaneously
    - `isHold` only true when no buy/sell trades but at least one position open
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 8.2_

  - [x] 3.2 Add `countTradesPerDay(positions, periodStart, periodEnd)` function
    - Return `{ dateStr: count }` object counting all trades (buy + sell) per day from filtered positions
    - _Requirements: 4.2_

  - [x] 3.3 Write property test for day category indicator correctness
    - **Property 4: Day category indicator correctness**
    - **Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5**
    - Generate random position sets with random trade dates/sides; verify buy indicator iff buy trade exists, sell indicator iff sell trade exists, hold iff open position but no trades, no indicator for flat days

  - [x] 3.4 Write property test for trade count per day accuracy
    - **Property 5: Trade count per day accuracy**
    - **Validates: Requirements 4.2**
    - Generate random position sets with varying trade counts; verify count equals total trades matching each date

- [x] 4. Checkpoint
  - Ensure view toggle switches correctly, `categorizeDaysMap()` and `countTradesPerDay()` return correct data. Ask the user if questions arise.

- [x] 5. Implement `renderCalendar()` core grid renderer
  - [x] 5.1 Implement `renderCalendar()` function
    - Determine display month/year from `calendarDate`
    - Compute `monthStart` (YYYY-MM-01) and `monthEnd` (YYYY-MM-lastDay)
    - Call `fetchHistoricalPrices()` for filtered symbols in month range
    - Call `computeDailyDeltas()` with month boundaries → build `dailyDeltaMap` keyed by date
    - Call `categorizeDaysMap()` → `categoryMap`
    - Call `countTradesPerDay()` → `tradeCountMap`
    - Build grid HTML: 7 column headers (Sun–Sat), leading empty cells, day cells, trailing empty cells
    - Each weekday cell: day number, P&L delta (formatted with +/- sign), trade count, category dots
    - Weekend cells: muted background, no data
    - Today's cell: highlight class when displaying current month
    - Color coding: `green` class for positive delta, `red` for negative, `neu` for zero/near-zero
    - Show "N/A" for days with missing price data
    - Inject HTML into `#cal-grid`, update `#cal-month-label`
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 8.1, 8.3, 8.4_

  - [x] 5.2 Write property test for month grid structure correctness
    - **Property 1: Month grid structure correctness**
    - **Validates: Requirements 2.1, 2.3, 2.5**
    - Generate random year (2000–2099) and month (0–11); verify 7 columns, first day in correct column, leading empties equal weekday index of 1st, total cells multiple of 7

  - [x] 5.3 Write property test for P&L delta color coding
    - **Property 3: P&L delta color coding**
    - **Validates: Requirements 4.3, 10.3**
    - Generate random float delta values including edge cases near zero; verify `green` for positive, `red` for negative, `neu` for zero/near-zero (±0.005)

- [x] 6. Implement month navigation and period filter sync
  - [x] 6.1 Add month navigation event handlers and sync functions
    - Wire `#cal-prev` click: decrement `calendarDate` month, call `syncPeriodFromCalendar()`, call `renderCalendar()`
    - Wire `#cal-next` click: increment `calendarDate` month (block if beyond current month), call `syncPeriodFromCalendar()`, call `renderCalendar()`
    - Implement `syncPeriodFromCalendar()`: update period filter to displayed month's range (1st through last day, or today if current month), update period button label
    - Implement `syncCalendarFromPeriod()`: navigate `calendarDate` to last month of selected period range; called when period filter changes while in calendar view
    - When period is "Full Range" and user switches to calendar, default to current month
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 6.1, 6.2, 6.3, 6.5_

  - [x] 6.2 Write property test for month navigation correctness
    - **Property 2: Month navigation correctness**
    - **Validates: Requirements 3.2, 3.3**
    - Generate random starting year/month and prev/next sequences; verify correct month transitions including year wrapping, and that next never exceeds current month

  - [x] 6.3 Write property test for period filter and calendar bidirectional sync
    - **Property 8: Period filter and calendar bidirectional sync**
    - **Validates: Requirements 6.1, 6.2, 6.3**
    - Generate random month navigations and period selections; verify period filter reflects calendar month and calendar navigates to correct month for period selections

- [x] 7. Checkpoint
  - Ensure calendar grid renders correctly with real data, month navigation works, period filter stays in sync. Ask the user if questions arise.

- [x] 8. Implement Day Detail panel
  - [x] 8.1 Implement `openDayDetail(dateStr)` function and panel interactions
    - Filter trades from filtered positions where `trade.date` (YYYY-MM-DD) matches `dateStr`
    - Group trades by symbol, display: symbol, side, qty, price, realized_pnl
    - Find held positions: `open_date <= dateStr AND (close_date IS NULL OR close_date >= dateStr)` with no trades on that date
    - For held positions: show symbol, remaining_qty, unrealized delta for that day
    - Compute daily summary: total realized (sell trades), total unrealized change (holds), combined delta
    - Render into `#day-detail-panel`, add `.open` class to show
    - Wire back button to remove `.open` class
    - Add Escape key handler to close panel (extend existing keydown handler)
    - Wire day cell click events to call `openDayDetail(dateStr)` — weekend cells not clickable
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

  - [x] 8.2 Write property test for day detail data filtering
    - **Property 6: Day detail data filtering**
    - **Validates: Requirements 5.3, 5.4**
    - Generate random position sets with trades spanning multiple days; verify trades listed match exact date, held positions match open/close range with no trades on that date

  - [x] 8.3 Write property test for day detail P&L summary aggregation
    - **Property 7: Day detail P&L summary aggregation**
    - **Validates: Requirements 5.5**
    - Generate random trade P&L values and unrealized deltas; verify realized = sum of sell trade realized_pnl, combined = realized + unrealized

- [x] 9. Implement monthly summary bar
  - [x] 9.1 Render monthly summary stats in `#cal-summary`
    - Compute and display: total monthly P&L (sum of daily deltas), total realized (sell trades in month), total unrealized delta (monthly P&L minus realized), total trade count
    - Display day category counts using `categorizeDays()`: Buy Days, Sell Days, Hold Days
    - Color code: green for positive monthly P&L, red for negative, neutral for zero
    - Called at end of `renderCalendar()`
    - _Requirements: 10.1, 10.2, 10.3, 10.4_

  - [x] 9.2 Write property test for monthly summary equals sum of daily deltas
    - **Property 9: Monthly summary equals sum of daily deltas**
    - **Validates: Requirements 10.1, 10.2**
    - Generate random arrays of daily delta objects; verify monthly total equals sum of all daily delta values

- [x] 10. Final checkpoint
  - Ensure all components work together: view toggle preserves filters, calendar grid renders with correct P&L colors and category indicators, month navigation syncs with period filter, day detail panel opens/closes correctly with accurate trade and position data, monthly summary aggregates correctly. Ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- All changes are in `dashboard.html` — no backend or database modifications
- Each task references specific requirements for traceability
- Property tests use a minimal random-generator harness (no npm/build tools, per project conventions)
- Checkpoints at tasks 4, 7, and 10 ensure incremental validation
