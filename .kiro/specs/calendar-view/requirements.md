# Requirements Document

## Introduction

TradeLab's dashboard currently displays positions in a table view with period-scoped P&L columns (delivered in Phase 1: period-performance). Phase 2 adds a calendar grid view as a second view mode in the main content area. The calendar renders the same underlying data — positions, trades, daily P&L deltas, and day categorizations — in a month-grid layout where each cell represents one trading day. Users toggle between Table View and Calendar View without losing filter state. Clicking a calendar day opens a Day Detail panel showing all trades, held positions, and a P&L breakdown for that day.

This feature reuses the Phase 1 infrastructure: `fetchHistoricalPrices()`, `getPrice()`, `computeDailyDeltas()`, `categorizeDays()`, `getTradingDaysInRange()`, the `daily_prices` table, and the `/api/history` endpoint. No new backend endpoints or database changes are required.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, and summary statistics
- **Calendar_View**: A month-grid rendering of daily P&L data, displayed as an alternative to the Table_View in the main content area
- **Table_View**: The existing tabular display of positions with sortable/filterable columns
- **View_Toggle**: A UI control in the main content area that switches between Table_View and Calendar_View
- **Month_Grid**: A 7-column grid (Sun–Sat or Mon–Sun) displaying one calendar month, where each weekday cell shows trading data
- **Day_Cell**: A single cell in the Month_Grid representing one calendar day, showing daily P&L delta, trade count, and color coding
- **Day_Detail_Panel**: A slide-in panel (similar to the existing explore panel) that shows full details for a selected calendar day
- **Daily_PnL_Delta**: The day-over-day change in total P&L (realized + unrealized mark-to-market), already computed by `computeDailyDeltas()` from Phase 1
- **Day_Category**: The classification of a trading day as Buy_Day, Sell_Day, Hold_Day, or Flat_Day based on trade activity and position state
- **Buy_Day**: A calendar day on which at least one buy trade was executed across filtered positions
- **Sell_Day**: A calendar day on which at least one sell trade was executed across filtered positions
- **Hold_Day**: A calendar day on which at least one position was open but no trades were executed
- **Flat_Day**: A calendar day on which no positions were open and no trades were executed
- **Period_Filter**: The existing date-range selector in the filter bar (Today, Last 7 Days, This Month, Custom Range, etc.)
- **Month_Navigator**: The prev/next month navigation controls in the Calendar_View header
- **Position**: A contiguous open-to-close cycle for a symbol+account, tracked in the `positions` table
- **Hybrid_PnL_Engine**: The Phase 1 frontend module that computes period-specific P&L using realized and unrealized components
- **Historical_Price_Cache**: The `daily_prices` table storing end-of-day closing prices per symbol per date

## Requirements

### Requirement 1: View Mode Toggle

**User Story:** As a trader, I want to switch between a table view and a calendar view so that I can see my trading data in the format most useful for my current analysis.

#### Acceptance Criteria

1. THE Dashboard SHALL display a View_Toggle control in the main content area header with two options: "Table View" and "Calendar View"
2. WHEN the user selects "Calendar View" from the View_Toggle, THE Dashboard SHALL hide the Table_View and display the Calendar_View in the same main content area
3. WHEN the user selects "Table View" from the View_Toggle, THE Dashboard SHALL hide the Calendar_View and display the Table_View
4. THE Dashboard SHALL preserve all active filter state (account, symbol search, status, asset type, period) when switching between Table_View and Calendar_View
5. THE Dashboard SHALL default to Table_View on initial page load
6. THE View_Toggle SHALL visually indicate which view mode is currently active

### Requirement 2: Month Grid Layout

**User Story:** As a trader, I want to see a monthly calendar grid showing one cell per day so that I can visually scan my trading activity and P&L across the month.

#### Acceptance Criteria

1. THE Calendar_View SHALL render a Month_Grid with 7 columns representing the days of the week (Sunday through Saturday) and enough rows to display all days of the current month
2. THE Month_Grid SHALL display the abbreviated day-of-week names (Sun, Mon, Tue, Wed, Thu, Fri, Sat) as column headers
3. THE Month_Grid SHALL place each day number in the correct column corresponding to its day of the week
4. THE Month_Grid SHALL visually distinguish weekend cells (Saturday and Sunday) from weekday cells using a muted or grayed-out background
5. THE Month_Grid SHALL display empty placeholder cells for days before the first day and after the last day of the month to maintain the grid alignment
6. WHEN the displayed month is the current month, THE Month_Grid SHALL visually highlight today's cell with a distinct border or background accent

### Requirement 3: Month Navigation

**User Story:** As a trader, I want to navigate between months so that I can review my trading performance for any historical month.

#### Acceptance Criteria

1. THE Calendar_View SHALL display a Month_Navigator with a previous-month button, the current month and year label (e.g., "June 2025"), and a next-month button
2. WHEN the user clicks the previous-month button, THE Calendar_View SHALL render the Month_Grid for the prior calendar month
3. WHEN the user clicks the next-month button, THE Calendar_View SHALL render the Month_Grid for the next calendar month
4. WHEN the user navigates to a different month, THE Calendar_View SHALL fetch historical prices for the new month's date range using the existing `fetchHistoricalPrices()` function and recompute daily deltas
5. THE Month_Navigator SHALL not allow navigation to months beyond the current month

### Requirement 4: Day Cell Content

**User Story:** As a trader, I want each calendar day cell to show my daily P&L delta, trade count, and day category so that I can quickly assess each day's outcome at a glance.

#### Acceptance Criteria

1. WHEN daily P&L data is available for a trading day, THE Day_Cell SHALL display the Daily_PnL_Delta value formatted as a dollar amount with a plus or minus sign
2. WHEN at least one trade was executed on a trading day, THE Day_Cell SHALL display the trade count for that day
3. THE Day_Cell SHALL apply color coding based on the Daily_PnL_Delta: green background tint for positive delta, red background tint for negative delta, and neutral (gray) for zero or near-zero delta
4. THE Day_Cell SHALL display a small visual indicator of the Day_Category: a colored dot or icon distinguishing Buy_Day (blue), Sell_Day (orange), Hold_Day (gray), and Flat_Day (no indicator)
5. WHEN no position data exists for a trading day (weekday with no activity and no open positions), THE Day_Cell SHALL display with a neutral appearance and no P&L value
6. WHEN daily P&L data is unavailable due to missing historical prices, THE Day_Cell SHALL display "N/A" in muted text

### Requirement 5: Day Detail Panel

**User Story:** As a trader, I want to click a calendar day and see all trades, held positions, and a P&L breakdown for that day so that I can understand exactly what happened.

#### Acceptance Criteria

1. WHEN the user clicks a Day_Cell in the Month_Grid, THE Dashboard SHALL open a Day_Detail_Panel as a slide-in overlay (similar to the existing explore panel)
2. THE Day_Detail_Panel SHALL display the selected date as a header
3. THE Day_Detail_Panel SHALL list all trades executed on the selected day, showing for each trade: symbol, side (buy/sell), quantity, price, and realized P&L (if a sell)
4. THE Day_Detail_Panel SHALL list all positions that were held on the selected day but had no trades, showing for each: symbol, remaining quantity, and unrealized P&L change for that day
5. THE Day_Detail_Panel SHALL display a daily P&L summary showing: total realized P&L from trades that day, total unrealized P&L change from held positions, and the combined Daily_PnL_Delta
6. THE Day_Detail_Panel SHALL include a close button or back button that dismisses the panel
7. WHEN the user presses the Escape key while the Day_Detail_Panel is open, THE Dashboard SHALL close the Day_Detail_Panel

### Requirement 6: Period Filter and Calendar Synchronization

**User Story:** As a trader, I want the calendar view to stay synchronized with the period filter so that selecting a month in the calendar updates the period context, and changing the period filter navigates the calendar.

#### Acceptance Criteria

1. WHEN the user navigates to a different month in the Calendar_View, THE Dashboard SHALL update the Period_Filter to reflect the displayed month's date range (first day to last day of that month)
2. WHEN the user selects a period in the Period_Filter that maps to a specific month (e.g., "This Month" or a custom range within a single month), THE Calendar_View SHALL navigate to display that month
3. WHEN the user selects a period in the Period_Filter that spans multiple months, THE Calendar_View SHALL navigate to display the last month of the selected range
4. THE Calendar_View SHALL use the same filtered position set as the Table_View, respecting all active filters (account, symbol search, status, asset type)
5. WHEN the Period_Filter is set to "Full Range" and the user switches to Calendar_View, THE Calendar_View SHALL default to displaying the current month

### Requirement 7: Day Category Visual Indicators in Calendar Cells

**User Story:** As a trader, I want each calendar cell to visually indicate whether it was a buy day, sell day, hold day, or flat day so that I can spot trading patterns across the month.

#### Acceptance Criteria

1. WHEN at least one buy trade was executed on a day across the filtered positions, THE Day_Cell SHALL display a buy indicator (blue dot or "B" label)
2. WHEN at least one sell trade was executed on a day across the filtered positions, THE Day_Cell SHALL display a sell indicator (orange dot or "S" label)
3. WHEN a day has both buy and sell trades, THE Day_Cell SHALL display both buy and sell indicators
4. WHEN a day is a Hold_Day (open positions but no trades), THE Day_Cell SHALL display a hold indicator (gray dot or "H" label)
5. WHEN a day is a Flat_Day (no positions, no trades), THE Day_Cell SHALL display no category indicator
6. THE Day_Category indicators SHALL be computed using the existing `categorizeDays()` function logic from Phase 1, extended to track per-day buy/sell distinction

### Requirement 8: Calendar Data Computation

**User Story:** As a developer, I want the calendar view to reuse the Phase 1 data computation functions so that daily P&L deltas and day categorizations are consistent between views.

#### Acceptance Criteria

1. THE Calendar_View SHALL compute daily P&L deltas using the existing `computeDailyDeltas()` function with the displayed month's first and last day as the period boundaries
2. THE Calendar_View SHALL compute day categorizations using the existing `categorizeDays()` function with the displayed month's date range
3. THE Calendar_View SHALL fetch historical prices using the existing `fetchHistoricalPrices()` function, passing all symbols from filtered positions and the month's date range
4. THE Calendar_View SHALL use the existing `getPrice()` function for price lookups, including its weekend/holiday fallback logic
5. WHEN the user has already fetched historical prices for a date range (e.g., via the Table_View period filter), THE Calendar_View SHALL reuse the in-memory `historicalPriceCache` without making duplicate server requests

### Requirement 9: Calendar View Responsive Layout

**User Story:** As a trader, I want the calendar grid to use the available space effectively so that day cells are readable and the layout adapts to the main content area width.

#### Acceptance Criteria

1. THE Month_Grid SHALL expand to fill the available width of the main content area, with each column taking equal width
2. THE Day_Cell SHALL have a minimum height sufficient to display the day number, P&L delta, trade count, and category indicator without overflow
3. WHEN the main content area is narrow (sidebar open), THE Day_Cell SHALL truncate or abbreviate P&L values to fit within the available cell width
4. THE Calendar_View SHALL be scrollable vertically if the Month_Grid height exceeds the available viewport height

### Requirement 10: Monthly Summary in Calendar View

**User Story:** As a trader, I want to see a monthly P&L summary alongside the calendar grid so that I can see the aggregate performance for the displayed month.

#### Acceptance Criteria

1. THE Calendar_View SHALL display a monthly summary bar above or below the Month_Grid showing: total monthly P&L, total realized P&L, total unrealized delta, and total trade count for the month
2. THE monthly summary SHALL be computed by summing the daily P&L deltas for all trading days in the displayed month
3. THE monthly summary SHALL apply the same color coding as the Day_Cell: green for positive total P&L, red for negative, neutral for zero
4. THE monthly summary SHALL display the day category counts for the month: number of Buy_Days, Sell_Days, Hold_Days, and Flat_Days
