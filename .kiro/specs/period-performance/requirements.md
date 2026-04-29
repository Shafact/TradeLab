# Requirements Document

## Introduction

The TradeLab dashboard currently filters positions by date but shows all-time P&L for any position that overlaps the selected period. This makes it impossible to answer "how did I do last week?" because a position opened months ago still shows its full lifetime P&L when it appears in a period filter.

Phase 1 of the calendar/time-based performance system replaces this with a hybrid P&L calculation that computes period-specific realized and unrealized P&L, introduces daily P&L deltas to make the cost of holding visible, categorizes each day as action/hold/flat, and caches historical closing prices to support period-end mark-to-market pricing.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, and summary statistics
- **Period_Filter**: The existing date-range selector in the filter bar (Today, Last 7 Days, This Month, Custom Range, etc.)
- **Hybrid_PnL_Engine**: The new backend or frontend module that computes period-specific P&L using the hybrid method combining realized and unrealized components
- **Period_Start_Date**: The first calendar date (inclusive) of the selected time window
- **Period_End_Date**: The last calendar date (inclusive) of the selected time window
- **Realized_PnL**: Profit or loss from positions fully or partially closed via sell executions, computed by FIFO matching
- **Unrealized_PnL_Delta**: The change in mark-to-market value of open positions over the selected period, measured as (price at Period_End_Date) minus (reference price)
- **Reference_Price**: The price used as the starting valuation for unrealized delta — either the closing price at Period_Start_Date (for positions already open) or the buy execution price (for positions opened during the period)
- **Daily_PnL_Delta**: The change in total P&L (realized + unrealized) from one trading day to the next
- **Action_Day**: A calendar day on which at least one buy or sell trade was executed for a given symbol
- **Hold_Day**: A calendar day on which a position is open for a given symbol but no trades were executed
- **Flat_Day**: A calendar day on which no position is open and no trades were executed for a given symbol
- **Historical_Price_Cache**: A persistent store (`daily_prices` table in SQLite) of end-of-day closing prices per symbol per date
- **Live_Price**: The current market price fetched from Yahoo Finance via the `server.py` proxy, used when the Period_End_Date is today
- **Price_Proxy**: The `/api/price/{SYMBOL}` endpoint in `server.py` that fetches prices from Yahoo Finance
- **Position**: A contiguous open-to-close cycle for a symbol+account, tracked in the `positions` table
- **FIFO**: First In, First Out lot matching method used to compute realized P&L per trade execution

## Requirements

### Requirement 1: Historical Price Storage

**User Story:** As a trader, I want the system to store historical closing prices so that period P&L calculations can use accurate end-of-day prices for any past date.

#### Acceptance Criteria

1. THE Historical_Price_Cache SHALL store one closing price per symbol per calendar date in a `daily_prices` table with columns `symbol` (TEXT), `date` (TEXT, ISO format YYYY-MM-DD), `close_price` (REAL), and `fetched_at` (TEXT)
2. THE Historical_Price_Cache SHALL enforce a unique constraint on the combination of `symbol` and `date` to prevent duplicate entries
3. WHEN the Hybrid_PnL_Engine requires a historical closing price that is not present in the Historical_Price_Cache, THE Price_Proxy SHALL fetch the price from Yahoo Finance using a historical range query and store the result in the Historical_Price_Cache
4. WHEN a historical price fetch from Yahoo Finance fails, THE Hybrid_PnL_Engine SHALL fall back to the nearest available price in the Historical_Price_Cache for that symbol within 5 calendar days prior to the requested date
5. IF no price is available in the Historical_Price_Cache and the Yahoo Finance fetch fails, THEN THE Hybrid_PnL_Engine SHALL mark the unrealized delta for that symbol as unavailable and display "N/A" in the Dashboard

### Requirement 2: Hybrid P&L Calculation for Positions Closed During the Period

**User Story:** As a trader, I want positions closed within my selected time window to show their actual realized P&L so that I see the real outcome of trades I completed during that period.

#### Acceptance Criteria

1. WHEN a Position has a `close_date` within the selected period (inclusive of Period_Start_Date and Period_End_Date), THE Hybrid_PnL_Engine SHALL use the FIFO-computed `realized_pnl` from the `positions` table as that Position's period P&L contribution
2. WHEN a Position has trades both before and during the selected period and closes during the period, THE Hybrid_PnL_Engine SHALL use only the realized P&L from sell executions that occurred within the period boundaries
3. WHEN a Position is partially closed during the period (some shares sold but position remains open), THE Hybrid_PnL_Engine SHALL split the contribution into realized P&L for the sold portion and unrealized delta for the remaining shares

### Requirement 3: Hybrid P&L Calculation for Positions Open at Period Boundaries

**User Story:** As a trader, I want to see how much my held positions gained or lost during a specific time window so that the cost or benefit of holding is visible.

#### Acceptance Criteria

1. WHEN a Position is open at both Period_Start_Date and Period_End_Date with no trades during the period, THE Hybrid_PnL_Engine SHALL compute the Unrealized_PnL_Delta as (price at Period_End_Date minus price at Period_Start_Date) multiplied by the remaining quantity
2. WHEN a Position is opened during the period and remains open at Period_End_Date, THE Hybrid_PnL_Engine SHALL compute the Unrealized_PnL_Delta as (price at Period_End_Date minus the average buy execution price) multiplied by the remaining quantity
3. WHEN the Period_End_Date is today, THE Hybrid_PnL_Engine SHALL use the Live_Price from Yahoo Finance as the price at Period_End_Date
4. WHEN the Period_End_Date is a past date, THE Hybrid_PnL_Engine SHALL use the closing price from the Historical_Price_Cache for the Period_End_Date
5. WHEN the Period_End_Date falls on a weekend or market holiday, THE Hybrid_PnL_Engine SHALL use the most recent prior trading day's closing price from the Historical_Price_Cache

### Requirement 4: Period P&L Summary Statistics

**User Story:** As a trader, I want to see aggregate P&L statistics scoped to my selected period so that I can evaluate my overall performance for that time window.

#### Acceptance Criteria

1. WHEN a period is selected, THE Dashboard SHALL display a period summary showing: total period P&L (realized + unrealized delta), period realized P&L, period unrealized delta, and the number of positions contributing to each component
2. WHEN the Period_Filter is set to "Full Range" with no date boundaries, THE Dashboard SHALL display the existing all-time summary statistics without invoking the Hybrid_PnL_Engine
3. THE Dashboard SHALL display the period summary in the existing sidebar area, replacing or augmenting the current summary statistics when a period is active

### Requirement 5: Period-Scoped Position Table

**User Story:** As a trader, I want the position table to show period-specific P&L columns when a period is selected so that each row reflects that position's contribution to the period's performance.

#### Acceptance Criteria

1. WHEN a period is selected, THE Dashboard SHALL display a "Period P&L" column showing the hybrid P&L (realized + unrealized delta) for each position within the selected period
2. WHEN a period is selected, THE Dashboard SHALL display a "Period Unrealized Δ" column showing the unrealized price change component for positions held during the period
3. WHEN the Period_Filter is set to "Full Range", THE Dashboard SHALL hide the period-specific columns and display the existing all-time P&L columns
4. THE Dashboard SHALL include positions in the filtered table if the position was open at any point during the selected period, regardless of when the position was originally opened

### Requirement 6: Daily P&L Delta Computation

**User Story:** As a trader, I want to see the day-over-day change in my P&L so that I can identify the cost of holding positions and evaluate whether each day's decision to hold or act was beneficial.

#### Acceptance Criteria

1. WHEN a period is selected, THE Hybrid_PnL_Engine SHALL compute for each calendar day in the period: the total P&L as of that day (sum of realized P&L from closes up to that day plus mark-to-market unrealized value using that day's closing price) and the Daily_PnL_Delta as the difference from the previous trading day's total P&L
2. WHEN the first trading day of the period has no previous trading day within the period, THE Hybrid_PnL_Engine SHALL compute the Daily_PnL_Delta as the difference between that day's total P&L and the portfolio value at Period_Start_Date
3. THE Hybrid_PnL_Engine SHALL skip weekends and market holidays when computing Daily_PnL_Delta so that Friday-to-Monday changes appear as a single delta on Monday

### Requirement 7: Trade Action Day Categorization

**User Story:** As a trader, I want each day categorized as an action day, hold day, or flat day for each symbol so that I can analyze my trading behavior patterns.

#### Acceptance Criteria

1. WHEN at least one buy or sell trade was executed for a symbol on a given calendar day, THE Hybrid_PnL_Engine SHALL categorize that day as an Action_Day for that symbol
2. WHEN a Position is open for a symbol on a given calendar day and no trades were executed for that symbol, THE Hybrid_PnL_Engine SHALL categorize that day as a Hold_Day for that symbol
3. WHEN no Position is open and no trades were executed for a symbol on a given calendar day, THE Hybrid_PnL_Engine SHALL categorize that day as a Flat_Day for that symbol
4. WHEN a period is selected, THE Dashboard SHALL display the count of Action_Days, Hold_Days, and Flat_Days in the period summary area

### Requirement 8: Historical Price API Endpoint

**User Story:** As a developer, I want a server endpoint that returns historical closing prices so that the frontend can request period-boundary prices without direct Yahoo Finance calls.

#### Acceptance Criteria

1. THE Price_Proxy SHALL expose a `GET /api/history/{SYMBOL}?date=YYYY-MM-DD` endpoint that returns the closing price for the specified symbol and date
2. WHEN the requested date and symbol exist in the Historical_Price_Cache, THE Price_Proxy SHALL return the cached price without making an external Yahoo Finance request
3. WHEN the requested date and symbol are not in the Historical_Price_Cache, THE Price_Proxy SHALL fetch the historical price from Yahoo Finance, store it in the Historical_Price_Cache, and return the price
4. THE Price_Proxy SHALL support a `GET /api/history/{SYMBOL}?from=YYYY-MM-DD&to=YYYY-MM-DD` endpoint that returns all cached closing prices for the symbol within the date range, fetching any missing dates from Yahoo Finance
5. IF the Yahoo Finance historical price request fails, THEN THE Price_Proxy SHALL return an error response with HTTP status 502 and a descriptive error message

### Requirement 9: Period Filter Inclusion Logic

**User Story:** As a trader, I want the period filter to show all positions that were active during the selected window, not just positions opened within it, so that I see the complete picture of my exposure during that period.

#### Acceptance Criteria

1. WHEN a period is selected, THE Dashboard SHALL include a Position in the filtered results if the Position's `open_date` is on or before the Period_End_Date AND the Position's `close_date` is null or on or after the Period_Start_Date
2. WHEN a period is selected, THE Dashboard SHALL exclude positions that closed before the Period_Start_Date
3. WHEN a period is selected, THE Dashboard SHALL exclude positions that opened after the Period_End_Date
