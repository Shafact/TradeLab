# Requirements Document

## Introduction

TradeLab's first three phases delivered a hybrid P&L engine with daily deltas (Phase 1), a calendar grid view with month navigation (Phase 2), and a Day Exploration panel with trade action categorization per symbol (Phase 3). Phase 4 builds on all three to deliver a Performance Analytics layer — quantitative metrics and visual summaries that transform raw P&L data into actionable trading insights.

Phase 4 adds five capabilities: (1) action-day vs hold-day P&L comparison leveraging Phase 3's trade action categorization, (2) a calendar heatmap that colors the existing calendar grid cells by P&L intensity rather than simple positive/negative, (3) weekly, monthly, and quarterly rollup summary views, (4) key performance metrics including Sharpe ratio, max drawdown, and win rate, and (5) time-in-market metrics measuring exposure percentage and average hold duration.

All computation is frontend-only, reusing the existing Phase 1 functions (`computeDailyDeltas()`, `categorizeDays()`, `categorizeDaysMap()`, `fetchHistoricalPrices()`, `getPrice()`, `getTradingDaysInRange()`) and the `equity_curve`, `pnl_by_date`, and `pnl_by_dow` data already generated in `data.js`. No new backend endpoints or database changes are required.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, and summary statistics
- **Analytics_Panel**: A new section or view within the Dashboard that displays performance metrics, rollup summaries, and comparative analytics
- **Calendar_Heatmap**: An enhanced coloring mode for the existing calendar grid where Day_Cell background intensity scales proportionally to the magnitude of the Daily_PnL_Delta, not just its sign
- **Heatmap_Intensity**: A normalized value between 0 and 1 representing how a day's absolute P&L delta compares to the maximum absolute delta in the displayed month, used to scale background color opacity
- **Rollup_View**: A summary table showing aggregated P&L, trade counts, and key metrics grouped by a time period (week, month, or quarter)
- **Weekly_Rollup**: A Rollup_View where each row represents one ISO calendar week (Monday through Sunday)
- **Monthly_Rollup**: A Rollup_View where each row represents one calendar month
- **Quarterly_Rollup**: A Rollup_View where each row represents one calendar quarter (Q1=Jan–Mar, Q2=Apr–Jun, Q3=Jul–Sep, Q4=Oct–Dec)
- **Sharpe_Ratio**: A risk-adjusted return metric computed as mean(daily returns) divided by std(daily returns) multiplied by the square root of 252 (annualization factor for trading days)
- **Max_Drawdown**: The largest peak-to-trough decline in the equity curve, expressed as a dollar amount and as a percentage of the peak value
- **Equity_Curve**: The cumulative realized P&L over time, already computed in `data.js` as an array of `{date, equity}` objects
- **Win_Rate**: The percentage of closed positions with positive realized P&L out of all closed positions
- **Action_Day**: A calendar day on which at least one buy or sell trade was executed, as categorized by Phase 1
- **Buy_Day**: A calendar day on which at least one buy trade was executed (subset of Action_Day), as identified by `categorizeDaysMap()` from Phase 2
- **Sell_Day**: A calendar day on which at least one sell trade was executed (subset of Action_Day), as identified by `categorizeDaysMap()` from Phase 2
- **Mixed_Day**: A calendar day on which both buy and sell trades were executed (a day that is both a Buy_Day and a Sell_Day)
- **Hold_Day**: A calendar day on which at least one position was open but no trades were executed, as categorized by Phase 1
- **Flat_Day**: A calendar day on which no positions were open and no trades were executed
- **Trade_Action**: The per-symbol-per-day categorization from Phase 3 (open, add, trim, close, flip, hold, flat)
- **Time_In_Market**: The percentage of trading days within a period where the portfolio had at least one open position (Action_Days plus Hold_Days divided by total trading days)
- **Average_Hold_Duration**: The mean number of calendar days between `open_date` and `close_date` across closed positions within the selected period
- **Daily_Return**: The Daily_PnL_Delta expressed as a fraction of the portfolio's equity value at the start of that day, used for Sharpe_Ratio computation
- **Action_Day_PnL**: The aggregate Daily_PnL_Delta summed across all Action_Days in a period
- **Hold_Day_PnL**: The aggregate Daily_PnL_Delta summed across all Hold_Days in a period
- **Buy_Day_PnL**: The aggregate Daily_PnL_Delta summed across all Buy_Days (days with at least one buy, excluding days that also have sells) in a period
- **Sell_Day_PnL**: The aggregate Daily_PnL_Delta summed across all Sell_Days (days with at least one sell, excluding days that also have buys) in a period
- **Mixed_Day_PnL**: The aggregate Daily_PnL_Delta summed across all Mixed_Days (days with both buys and sells) in a period
- **Filtered_Positions**: The set of positions matching all active dashboard filters (account, symbol, status, asset type, period)
- **Period_Filter**: The existing date-range selector in the filter bar

## Requirements

### Requirement 1: Action-Day vs Hold-Day P&L Comparison

**User Story:** As a trader, I want to compare my P&L on days I traded versus days I only held positions, broken down by buy days, sell days, and mixed days, so that I can identify which types of trading activity add value versus simply holding.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL display a day-type comparison section showing: total Action_Day_PnL, total Hold_Day_PnL, average P&L per Action_Day, average P&L per Hold_Day, count of Action_Days, and count of Hold_Days within the selected period
2. THE Analytics_Panel SHALL further break down Action_Day_PnL into three sub-categories: Buy_Day_PnL (days with only buy trades), Sell_Day_PnL (days with only sell trades), and Mixed_Day_PnL (days with both buy and sell trades), showing total and average P&L for each sub-category
3. THE Analytics_Panel SHALL compute Action_Day_PnL as the sum of Daily_PnL_Delta values for all days categorized as Action_Day by the existing `categorizeDays()` function within the selected period
4. THE Analytics_Panel SHALL compute Hold_Day_PnL as the sum of Daily_PnL_Delta values for all days categorized as Hold_Day by the existing `categorizeDays()` function within the selected period
5. THE Analytics_Panel SHALL classify each Action_Day as a Buy_Day, Sell_Day, or Mixed_Day using the existing `categorizeDaysMap()` function: a Buy_Day has `hasBuy=true` and `hasSell=false`, a Sell_Day has `hasSell=true` and `hasBuy=false`, and a Mixed_Day has both `hasBuy=true` and `hasSell=true`
6. THE Analytics_Panel SHALL display the count and average P&L for each sub-category (Buy_Day, Sell_Day, Mixed_Day) alongside the aggregate Action_Day totals
7. THE Analytics_Panel SHALL apply color coding to all comparison values: green for positive totals and averages, red for negative, neutral gray for zero
8. WHEN the selected period contains zero days for any category or sub-category, THE Analytics_Panel SHALL display a dash ("—") for that category's average and total

### Requirement 2: Calendar Heatmap Intensity Coloring

**User Story:** As a trader, I want the calendar grid to show P&L intensity through color saturation so that I can visually distinguish big winning days from small ones and big losing days from small ones at a glance.

#### Acceptance Criteria

1. WHEN the Calendar_View is displayed, THE Dashboard SHALL color each Day_Cell background with an intensity proportional to the magnitude of that day's Daily_PnL_Delta relative to the maximum absolute Daily_PnL_Delta in the displayed month
2. THE Dashboard SHALL compute Heatmap_Intensity for each day as the absolute value of that day's Daily_PnL_Delta divided by the maximum absolute Daily_PnL_Delta across all trading days in the displayed month
3. THE Dashboard SHALL apply the Heatmap_Intensity as the opacity of the green (positive) or red (negative) background tint, scaling from a minimum opacity of 0.08 (for near-zero deltas) to a maximum opacity of 0.45 (for the highest-magnitude delta)
4. WHEN all Daily_PnL_Delta values in the displayed month are zero, THE Dashboard SHALL render all Day_Cells with the neutral background (no intensity scaling)
5. THE Dashboard SHALL preserve the existing Day_Cell content (day number, P&L value, trade count, category indicators) unchanged when applying heatmap intensity coloring

### Requirement 3: Weekly Rollup Summary

**User Story:** As a trader, I want to see my performance summarized by week so that I can identify weekly patterns and track consistency across weeks.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL display a Weekly_Rollup table where each row represents one ISO calendar week within the selected period
2. THE Weekly_Rollup SHALL display for each week: the week label (e.g., "Mar 3–7" or "Week 10"), total P&L (sum of Daily_PnL_Delta values for trading days in that week), number of trades executed, number of Action_Days, number of Hold_Days, and win rate (percentage of trading days with positive Daily_PnL_Delta)
3. THE Weekly_Rollup SHALL apply color coding to the total P&L column: green for positive weeks, red for negative weeks, neutral gray for zero
4. THE Weekly_Rollup SHALL sort rows in reverse chronological order so that the most recent week appears first
5. THE Weekly_Rollup SHALL display a footer row showing the aggregate totals across all weeks in the selected period

### Requirement 4: Monthly Rollup Summary

**User Story:** As a trader, I want to see my performance summarized by month so that I can evaluate longer-term trends and seasonal patterns.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL display a Monthly_Rollup table where each row represents one calendar month within the selected period
2. THE Monthly_Rollup SHALL display for each month: the month label (e.g., "March 2025"), total P&L, number of trades executed, number of trading days, number of Action_Days, number of Hold_Days, and win rate (percentage of trading days with positive Daily_PnL_Delta)
3. THE Monthly_Rollup SHALL apply color coding to the total P&L column: green for positive months, red for negative months, neutral gray for zero
4. THE Monthly_Rollup SHALL sort rows in reverse chronological order so that the most recent month appears first
5. THE Monthly_Rollup SHALL display a footer row showing the aggregate totals across all months in the selected period

### Requirement 5: Quarterly Rollup Summary

**User Story:** As a trader, I want to see my performance summarized by quarter so that I can assess performance over longer horizons and prepare for quarterly reviews.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL display a Quarterly_Rollup table where each row represents one calendar quarter (Q1=Jan–Mar, Q2=Apr–Jun, Q3=Jul–Sep, Q4=Oct–Dec) within the selected period
2. THE Quarterly_Rollup SHALL display for each quarter: the quarter label (e.g., "Q1 2025"), total P&L, number of trades executed, number of trading days, number of Action_Days, number of Hold_Days, and win rate (percentage of trading days with positive Daily_PnL_Delta)
3. THE Quarterly_Rollup SHALL apply color coding to the total P&L column: green for positive quarters, red for negative quarters, neutral gray for zero
4. THE Quarterly_Rollup SHALL sort rows in reverse chronological order so that the most recent quarter appears first
5. THE Quarterly_Rollup SHALL display a footer row showing the aggregate totals across all quarters in the selected period

### Requirement 6: Sharpe Ratio Computation

**User Story:** As a trader, I want to see my Sharpe ratio so that I can evaluate my risk-adjusted returns and compare my performance against benchmarks.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL compute and display the Sharpe_Ratio for the selected period using the formula: mean(daily returns) divided by the standard deviation of daily returns, multiplied by the square root of 252
2. THE Analytics_Panel SHALL compute Daily_Return for each trading day as the Daily_PnL_Delta divided by the Equity_Curve value at the start of that day (the prior trading day's equity value)
3. WHEN the Equity_Curve value at the start of a trading day is zero or negative, THE Analytics_Panel SHALL exclude that day from the Sharpe_Ratio computation to avoid division by zero or meaningless ratios
4. WHEN the selected period contains fewer than 2 trading days with valid daily returns, THE Analytics_Panel SHALL display "N/A" for the Sharpe_Ratio
5. WHEN the standard deviation of daily returns is zero (all returns identical), THE Analytics_Panel SHALL display "N/A" for the Sharpe_Ratio
6. THE Analytics_Panel SHALL display the Sharpe_Ratio rounded to two decimal places

### Requirement 7: Max Drawdown Computation

**User Story:** As a trader, I want to see my maximum drawdown so that I can understand the worst-case loss I experienced and assess my risk exposure.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL compute and display the Max_Drawdown for the selected period as the largest peak-to-trough decline in the Equity_Curve
2. THE Analytics_Panel SHALL compute Max_Drawdown by tracking the running peak of the Equity_Curve and recording the maximum difference between any peak and a subsequent trough within the selected period
3. THE Analytics_Panel SHALL display Max_Drawdown as both a dollar amount (e.g., "-$1,250.00") and a percentage of the peak value (e.g., "-8.5%")
4. THE Analytics_Panel SHALL display the date range of the max drawdown period (peak date to trough date)
5. WHEN the Equity_Curve is monotonically increasing within the selected period (no drawdown), THE Analytics_Panel SHALL display Max_Drawdown as "$0.00 (0.0%)"
6. WHEN the selected period contains fewer than 2 data points in the Equity_Curve, THE Analytics_Panel SHALL display "N/A" for Max_Drawdown

### Requirement 8: Win Rate and Trade Statistics

**User Story:** As a trader, I want to see my win rate and related trade statistics for the selected period so that I can evaluate my trade selection accuracy.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL compute and display the Win_Rate for the selected period as the number of closed positions with positive realized P&L divided by the total number of closed positions, expressed as a percentage
2. THE Analytics_Panel SHALL display the win rate breakdown by day of week, showing the percentage of trading days with positive Daily_PnL_Delta for each weekday (Monday through Friday)
3. THE Analytics_Panel SHALL display the following trade statistics for the selected period: total number of closed positions, number of winning positions, number of losing positions, average winning P&L, average losing P&L, and profit factor (gross profit divided by gross loss)
4. WHEN the selected period contains zero closed positions, THE Analytics_Panel SHALL display "N/A" for Win_Rate and trade statistics
5. THE Analytics_Panel SHALL apply color coding to the Win_Rate: green when above 50%, red when below 50%, neutral gray when exactly 50%

### Requirement 9: Time-In-Market Metrics

**User Story:** As a trader, I want to see what percentage of trading days I had market exposure and how long I typically hold positions so that I can evaluate my capital efficiency and holding behavior.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL compute and display Time_In_Market as the percentage of trading days within the selected period where at least one position was open, computed as (Action_Days plus Hold_Days) divided by total trading days in the period, multiplied by 100
2. THE Analytics_Panel SHALL compute and display Average_Hold_Duration as the mean number of calendar days between `open_date` and `close_date` across all closed positions within the selected period
3. THE Analytics_Panel SHALL display the Average_Hold_Duration broken down by asset type (stock, mutual fund, etc.) when multiple asset types exist in the filtered positions
4. WHEN the selected period contains zero closed positions, THE Analytics_Panel SHALL display "N/A" for Average_Hold_Duration
5. THE Analytics_Panel SHALL display the total number of trading days in the selected period alongside the Time_In_Market percentage for context
6. THE Analytics_Panel SHALL display the count of Flat_Days (days with zero exposure) alongside Time_In_Market

### Requirement 10: Analytics Panel Layout and Navigation

**User Story:** As a trader, I want the analytics displayed in a dedicated section that integrates with the existing dashboard layout so that I can access performance insights without disrupting my workflow.

#### Acceptance Criteria

1. THE Dashboard SHALL add an "Analytics" option to the existing View_Toggle control alongside "Table View" and "Calendar View"
2. WHEN the user selects "Analytics" from the View_Toggle, THE Dashboard SHALL hide the Table_View and Calendar_View and display the Analytics_Panel in the main content area
3. THE Analytics_Panel SHALL organize its content into collapsible sections: Key Metrics (Sharpe ratio, max drawdown, win rate, time-in-market), Action vs Hold Comparison, and Rollup Summaries (weekly, monthly, quarterly)
4. THE Analytics_Panel SHALL respect all active dashboard filters (account, symbol, status, asset type, period) and recompute all metrics when filters change
5. THE Analytics_Panel SHALL display a period label at the top indicating the date range being analyzed
6. WHEN the Period_Filter is set to "Full Range", THE Analytics_Panel SHALL compute metrics using all available data from the Equity_Curve and position history

### Requirement 11: Analytics Data Computation Reuse

**User Story:** As a developer, I want the analytics computations to reuse existing Phase 1–3 functions so that metrics are consistent with the calendar view and day exploration panel.

#### Acceptance Criteria

1. THE Analytics_Panel SHALL compute daily P&L deltas using the existing `computeDailyDeltas()` function
2. THE Analytics_Panel SHALL compute day categorizations (action, hold, flat) using the existing `categorizeDays()` function
3. THE Analytics_Panel SHALL use the existing `equity_curve` data from `data.js` for Sharpe_Ratio and Max_Drawdown computations when the Period_Filter is set to "Full Range"
4. WHEN a specific period is selected, THE Analytics_Panel SHALL compute a period-scoped equity curve from `computeDailyDeltas()` output for Sharpe_Ratio and Max_Drawdown
5. THE Analytics_Panel SHALL use the existing `pnl_by_dow` data from `data.js` for win-rate-by-day-of-week display when the Period_Filter is set to "Full Range"
6. THE Analytics_Panel SHALL fetch historical prices using the existing `fetchHistoricalPrices()` function and reuse the in-memory `historicalPriceCache` without making duplicate server requests
