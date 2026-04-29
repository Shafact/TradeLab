# Requirements Document

## Introduction

TradeLab's Phase 2 (calendar-view) delivered a month-grid calendar with day cells showing daily P&L delta, trade counts, and buy/sell/hold category dots. Clicking a day cell opens a basic Day Detail slide-in panel (`openDayDetail()`) that lists trades and held positions with a simple P&L summary. Phase 3 enhances this Day Detail panel into a full Day Exploration page — a rich, comprehensive view of everything that happened on a given trading day.

The enhanced Day Exploration page adds trade action categorization per symbol per day (open, add, trim, close, flip, hold, flat), an intraday timeline when trade timestamps are available, a per-symbol P&L breakdown with both total P&L and daily delta, and improved visual organization with grouped symbol sections. This transforms the basic list into an analytical tool that answers "what did I do today, and what was the cost or benefit of each decision?"

This feature reuses the Phase 1 infrastructure (`computeDailyDeltas()`, `categorizeDays()`, `categorizeDaysMap()`, `fetchHistoricalPrices()`, `getPrice()`, `getTradingDaysInRange()`, `_priorTradingDay()`) and the Phase 2 Day Detail panel structure (`#day-detail-panel`, `openDayDetail()`, `closeDayDetailPanel()`). No new backend endpoints or database changes are required.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, and summary statistics
- **Day_Exploration_Panel**: The enhanced slide-in panel (replacing the basic Phase 2 Day Detail panel) that shows a comprehensive view of all trading activity, held positions, and P&L breakdown for a selected calendar day
- **Trade_Action**: The categorization of what action was taken for a specific symbol on a specific day: one of Open, Add, Trim, Close, Flip, Hold, or Flat
- **Open_Action**: A Trade_Action indicating a new position was opened (first buy for a symbol with no prior open position)
- **Add_Action**: A Trade_Action indicating shares were added to an existing long position (buy when a long position is already open)
- **Trim_Action**: A Trade_Action indicating a partial close of an existing position (sell that does not fully close the position)
- **Close_Action**: A Trade_Action indicating a full close of an existing position (sell that brings remaining quantity to zero)
- **Flip_Action**: A Trade_Action indicating a position was closed and reversed in the opposite direction on the same day
- **Hold_Action**: A Trade_Action indicating a position was open on this day but no trades were executed for this symbol
- **Flat_Action**: A Trade_Action indicating no open position and no trades for this symbol on this day
- **Symbol_Section**: A grouped block within the Day_Exploration_Panel showing all activity for one symbol on the selected day, including its Trade_Action badge, trades, and per-symbol P&L
- **Intraday_Timeline**: A chronological visualization of trade executions within a single day, rendered when trade timestamps include time-of-day information beyond the date
- **Daily_PnL_Delta**: The day-over-day change in total P&L (realized + unrealized mark-to-market), already computed by `computeDailyDeltas()` from Phase 1
- **Per_Symbol_Delta**: The daily P&L change attributable to a single symbol on a given day, computed as the sum of realized P&L from that symbol's trades plus the unrealized price change on held shares
- **Total_PnL**: The cumulative realized plus unrealized P&L as of a given day's closing price
- **Position**: A contiguous open-to-close cycle for a symbol+account, tracked in the `positions` table
- **Historical_Price_Cache**: The `daily_prices` table storing end-of-day closing prices per symbol per date
- **Filtered_Positions**: The set of positions matching all active dashboard filters (account, symbol, status, asset type, period)

## Requirements

### Requirement 1: Trade Action Categorization Per Symbol Per Day

**User Story:** As a trader, I want each symbol's activity on a given day categorized as open, add, trim, close, flip, hold, or flat so that I can see exactly what decision I made for each position that day.

#### Acceptance Criteria

1. WHEN a buy trade is the first trade for a symbol that had no open position at the start of the day, THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Open_Action
2. WHEN a buy trade increases an existing long position for a symbol that was already open at the start of the day, THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Add_Action
3. WHEN a sell trade partially closes a position for a symbol (remaining quantity is greater than zero after the sell), THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Trim_Action
4. WHEN a sell trade fully closes a position for a symbol (remaining quantity reaches zero after the sell), THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Close_Action
5. WHEN a symbol has both a full close and a new open in the opposite direction on the same day, THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Flip_Action
6. WHEN a position is open for a symbol on the selected day and no trades were executed for that symbol, THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Hold_Action
7. WHEN no position is open and no trades were executed for a symbol on the selected day, THE Day_Exploration_Panel SHALL categorize that symbol's Trade_Action as Flat_Action
8. THE Day_Exploration_Panel SHALL determine Trade_Action by examining the position state at the start of the day (derived from trades prior to the selected day) and the trades executed on the selected day

### Requirement 2: Per-Symbol Grouped Day View

**User Story:** As a trader, I want the day detail view organized by symbol so that I can see all activity and P&L for each position in one place rather than a flat list.

#### Acceptance Criteria

1. THE Day_Exploration_Panel SHALL group all activity for the selected day into Symbol_Sections, one per symbol that had any activity (trades or held position) on that day
2. WHEN a symbol has trades on the selected day, THE Symbol_Section SHALL display the Trade_Action badge (Open, Add, Trim, Close, or Flip) with a distinct color for each action type
3. WHEN a symbol is held with no trades on the selected day, THE Symbol_Section SHALL display a Hold_Action badge in a muted style
4. THE Symbol_Section SHALL display all individual trades for that symbol on the selected day, showing: side (buy/sell), quantity, price, and realized P&L for sell trades
5. THE Symbol_Section SHALL display the Per_Symbol_Delta for that symbol on the selected day
6. THE Day_Exploration_Panel SHALL sort Symbol_Sections by absolute Per_Symbol_Delta in descending order so that the highest-impact symbols appear first
7. THE Day_Exploration_Panel SHALL visually separate action symbols (those with trades) from hold symbols (those with no trades) using distinct section groupings

### Requirement 3: Enhanced Daily P&L Breakdown

**User Story:** As a trader, I want to see both the total P&L and the daily delta for the selected day, broken down by realized and unrealized components, so that I understand the full financial picture.

#### Acceptance Criteria

1. THE Day_Exploration_Panel SHALL display a summary header showing: Total_PnL as of the selected day, Daily_PnL_Delta (change from the previous trading day), total realized P&L from trades on the selected day, and total unrealized P&L change from held positions on the selected day
2. THE Day_Exploration_Panel SHALL compute Total_PnL using the existing `computeDailyDeltas()` function output for the selected day
3. THE Day_Exploration_Panel SHALL compute Daily_PnL_Delta as the difference between the selected day's Total_PnL and the previous trading day's Total_PnL, using the existing `computeDailyDeltas()` output
4. WHEN the selected day is the first trading day in the current period, THE Day_Exploration_Panel SHALL display the Daily_PnL_Delta as the full Total_PnL for that day
5. THE Day_Exploration_Panel SHALL apply color coding to all P&L values: green for positive, red for negative, and neutral gray for zero or near-zero values (within ±$0.005)

### Requirement 4: Per-Symbol P&L Delta Computation

**User Story:** As a trader, I want to see how much each individual symbol contributed to my daily P&L so that I can identify which positions drove the day's performance.

#### Acceptance Criteria

1. WHEN a symbol has sell trades on the selected day, THE Day_Exploration_Panel SHALL compute the realized component of Per_Symbol_Delta as the sum of `realized_pnl` from those sell trades
2. WHEN a symbol has an open position on the selected day, THE Day_Exploration_Panel SHALL compute the unrealized component of Per_Symbol_Delta as (closing price on selected day minus closing price on previous trading day) multiplied by the remaining quantity held
3. WHEN a symbol's position was opened on the selected day (no prior day price available), THE Day_Exploration_Panel SHALL compute the unrealized component as (closing price on selected day minus average buy price) multiplied by the remaining quantity
4. THE Day_Exploration_Panel SHALL compute Per_Symbol_Delta as the sum of the realized and unrealized components for that symbol
5. WHEN historical prices are unavailable for a symbol on the selected day, THE Day_Exploration_Panel SHALL display "N/A" for that symbol's unrealized component and Per_Symbol_Delta

### Requirement 5: Intraday Timeline

**User Story:** As a trader, I want to see a chronological timeline of my trades within a day when timestamps are available so that I can review the sequence and timing of my decisions.

#### Acceptance Criteria

1. WHEN at least one trade on the selected day has a timestamp with time-of-day precision (not just a date), THE Day_Exploration_Panel SHALL display an Intraday_Timeline section
2. THE Intraday_Timeline SHALL render trade executions in chronological order, showing for each: time of execution, symbol, side (buy/sell), quantity, price, and realized P&L for sells
3. THE Intraday_Timeline SHALL visually distinguish buy trades from sell trades using the existing color conventions (green badge for buy, red badge for sell)
4. WHEN no trades on the selected day have time-of-day precision (all timestamps are date-only), THE Day_Exploration_Panel SHALL omit the Intraday_Timeline section
5. THE Intraday_Timeline SHALL format timestamps in 12-hour format with AM/PM (e.g., "9:32 AM", "2:15 PM")

### Requirement 6: Day Navigation Within the Panel

**User Story:** As a trader, I want to navigate to the previous or next trading day without closing the Day Exploration panel so that I can quickly review consecutive days.

#### Acceptance Criteria

1. THE Day_Exploration_Panel SHALL display previous-day and next-day navigation buttons in the panel header
2. WHEN the user clicks the previous-day button, THE Day_Exploration_Panel SHALL load data for the most recent prior trading day (skipping weekends and holidays)
3. WHEN the user clicks the next-day button, THE Day_Exploration_Panel SHALL load data for the next trading day (skipping weekends and holidays)
4. THE Day_Exploration_Panel SHALL disable the next-day button when the selected day is today or the last trading day in the current period
5. THE Day_Exploration_Panel SHALL disable the previous-day button when the selected day is the first trading day in the current period
6. WHEN the user navigates to a different day, THE Day_Exploration_Panel SHALL update all content (trades, held positions, P&L breakdown, Trade_Action badges, Intraday_Timeline) for the new day

### Requirement 7: Action Summary Statistics

**User Story:** As a trader, I want to see a quick count of how many symbols I traded, held, and the breakdown of action types so that I can assess my activity level for the day.

#### Acceptance Criteria

1. THE Day_Exploration_Panel SHALL display an action summary showing: the count of symbols with trades (action symbols), the count of symbols held without trades (hold symbols), and the total number of individual trade executions
2. THE Day_Exploration_Panel SHALL display the breakdown of Trade_Action types for the day: count of Open_Actions, Add_Actions, Trim_Actions, Close_Actions, and Flip_Actions
3. THE action summary SHALL be displayed in the panel header area alongside the P&L summary

### Requirement 8: Held Position Detail Enhancement

**User Story:** As a trader, I want held positions to show more context — including the position's entry price, current price, and total unrealized P&L — so that I can evaluate whether continuing to hold is the right decision.

#### Acceptance Criteria

1. WHEN a symbol has a Hold_Action on the selected day, THE Symbol_Section SHALL display: the average entry price (from `fifo_avg_buy_open` or `avg_buy_price`), the closing price on the selected day, the remaining quantity, and the total unrealized P&L (not just the daily delta)
2. WHEN a symbol has a Hold_Action, THE Symbol_Section SHALL display the number of consecutive hold days leading up to and including the selected day (the hold streak)
3. WHEN historical prices are unavailable for a held symbol, THE Symbol_Section SHALL display "N/A" for the closing price and unrealized P&L fields
4. THE Symbol_Section SHALL display the Per_Symbol_Delta for held positions, representing the day's unrealized change, separately from the total unrealized P&L

