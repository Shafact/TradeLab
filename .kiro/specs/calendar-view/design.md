# Design Document: Calendar View

## Overview

This design implements Phase 2 of the calendar/time-based performance system for TradeLab. Phase 1 (period-performance) delivered the hybrid P&L engine, daily delta computation, day categorization, historical price caching, and the `/api/history` endpoint. Phase 2 adds a **calendar grid view** as a second view mode in the main content area of `dashboard.html`.

The calendar renders the same underlying data — positions, trades, daily P&L deltas, and day categorizations — in a month-grid layout. Each weekday cell shows the daily P&L delta, trade count, and buy/sell/hold category indicators. Clicking a day opens a Day Detail slide-in panel with full trade and position details. The calendar synchronizes bidirectionally with the existing period filter.

### Key Design Decisions

1. **Pure frontend feature**: No backend changes. All computation reuses Phase 1 functions (`computeDailyDeltas()`, `categorizeDays()`, `fetchHistoricalPrices()`, `getPrice()`, `getTradingDaysInRange()`). The `daily_prices` table and `/api/history` endpoint are already in place.

2. **Single-file implementation**: Everything lives in `dashboard.html` — HTML structure, CSS styles, and JavaScript logic — consistent with the existing architecture.

3. **View toggle, not a new page**: The calendar replaces the table in the `#main` area via a toggle control. Both views share the same filtered position set and sidebar stats. Switching views preserves all filter state.

4. **Month as the natural unit**: The calendar displays one month at a time. Month navigation updates the period filter, and period filter changes navigate the calendar. This bidirectional sync keeps both controls consistent.

5. **Day Detail as a slide-in panel**: Follows the existing `#explore-panel` pattern — a full-screen overlay with a back button. This is consistent with the app's existing UX for drill-down views.

6. **Extended `categorizeDays()`**: The existing function returns aggregate counts (`buyDays`, `sellDays`, `holdDays`). The calendar needs per-day category data. A new companion function `categorizeDaysMap()` returns a `Map<date, {hasBuy, hasSell, isHold}>` for cell-level rendering, reusing the same logic.

## Architecture

### System Flow with Calendar View

```mermaid
sequenceDiagram
    participant User
    participant Dashboard as dashboard.html
    participant Phase1 as Phase 1 Functions
    participant Server as server.py
    participant Cache as historicalPriceCache

    User->>Dashboard: Click "Calendar View" toggle
    Dashboard->>Dashboard: Hide #tbl-wrap, show #calendar-wrap
    Dashboard->>Dashboard: Determine display month (from period filter or current month)
    
    Dashboard->>Phase1: fetchHistoricalPrices(symbols, monthRange)
    Phase1->>Cache: Check in-memory cache
    alt Cache miss
        Phase1->>Server: GET /api/history/{SYM}?from=...&to=...
        Server-->>Phase1: Historical prices
        Phase1->>Cache: Store prices
    end
    
    Dashboard->>Phase1: computeDailyDeltas(positions, monthStart, monthEnd, prices, livePrices)
    Phase1-->>Dashboard: [{date, totalPnl, delta}]
    
    Dashboard->>Dashboard: categorizeDaysMap(positions, monthStart, monthEnd)
    Dashboard->>Dashboard: Render month grid with P&L colors, trade counts, category indicators
    
    User->>Dashboard: Click a Day_Cell
    Dashboard->>Dashboard: Open Day Detail panel with trades + held positions for that day
```

### Modified Components

| Component | Changes |
|---|---|
| `dashboard.html` — CSS | New styles for calendar grid, day cells, month navigator, view toggle, day detail panel |
| `dashboard.html` — HTML | New `#calendar-wrap` container, `#day-detail-panel` overlay, view toggle buttons in `#main` header |
| `dashboard.html` — JS | `renderCalendar()`, `categorizeDaysMap()`, `openDayDetail()`, view toggle logic, month navigation, period filter sync |

### What Does NOT Change

- `server.py` — no new endpoints, no modifications
- `src/db.py` — no schema changes
- `data.js` generation — no new fields
- Phase 1 computation functions — reused as-is
- Sidebar stats — continue to reflect the active period regardless of view mode
- Existing table view — fully preserved, just hidden when calendar is active

## Components and Interfaces

### 1. View Toggle Control (HTML + CSS + JS)

A segmented button control added to the top of the `#main` area, above both the table and calendar containers.

```html
<div id="view-toggle" style="display:flex;gap:0;...">
  <button id="btn-table-view" class="view-btn active">Table View</button>
  <button id="btn-calendar-view" class="view-btn">Calendar View</button>
</div>
```

**Behavior**:
- Clicking "Calendar View" hides `#tbl-wrap`, shows `#calendar-wrap`, calls `renderCalendar()`
- Clicking "Table View" hides `#calendar-wrap`, shows `#tbl-wrap`, calls `renderTable()`
- Active button gets accent styling (matching the existing period button pattern)
- State stored in a `currentView` variable (`'table'` | `'calendar'`)
- `applyFilters()` checks `currentView` and calls the appropriate render function

### 2. Calendar Container (HTML)

```html
<div id="calendar-wrap" style="display:none;padding:16px;">
  <!-- Month navigator -->
  <div id="cal-header">
    <button id="cal-prev">←</button>
    <span id="cal-month-label">June 2025</span>
    <button id="cal-next">→</button>
    <!-- Monthly summary bar -->
    <div id="cal-summary">...</div>
  </div>
  <!-- Month grid -->
  <div id="cal-grid">
    <!-- 7 column headers (Sun–Sat) -->
    <!-- Day cells rendered by JS -->
  </div>
</div>
```

### 3. Month Grid Renderer — `renderCalendar()` (JS)

The core rendering function. Called when:
- User switches to calendar view
- User navigates months
- `applyFilters()` runs while in calendar view

**Algorithm**:

```
function renderCalendar():
  1. Determine displayMonth and displayYear from calendarDate state
  2. Compute monthStart = YYYY-MM-01, monthEnd = YYYY-MM-{lastDay}
  3. Fetch historical prices for filtered symbols in [monthStart, monthEnd]
  4. Call computeDailyDeltas(filtered, monthStart, monthEnd, prices, livePrices)
     → dailyDeltaMap: { date → { totalPnl, delta } }
  5. Call categorizeDaysMap(filtered, monthStart, monthEnd)
     → categoryMap: { date → { hasBuy, hasSell, isHold } }
  6. Count trades per day from filtered positions
     → tradeCountMap: { date → count }
  7. Build grid HTML:
     - 7 column headers
     - Leading empty cells for days before the 1st
     - For each day 1..lastDay:
       - Weekend? → muted cell, no data
       - Weekday? → render Day_Cell with delta, trade count, category dot
       - Today? → add highlight class
     - Trailing empty cells
  8. Render monthly summary bar
  9. Inject HTML into #cal-grid
```

**State**:
```javascript
let currentView = 'table';       // 'table' | 'calendar'
let calendarDate = new Date();   // tracks the displayed month/year
```

### 4. Day Cell Rendering

Each weekday cell is a `<div class="cal-day">` containing:

```html
<div class="cal-day green" data-date="2025-06-15">
  <div class="cal-day-num">15</div>
  <div class="cal-day-pnl">+$142.50</div>
  <div class="cal-day-meta">
    <span class="cal-trades">3 trades</span>
    <span class="cal-cat-dot cat-buy"></span>
    <span class="cal-cat-dot cat-sell"></span>
  </div>
</div>
```

**Color coding** (applied as CSS class on `.cal-day`):
- `green` — positive daily delta (background tint `rgba(22,163,74,0.08)`)
- `red` — negative daily delta (background tint `rgba(220,38,38,0.08)`)
- `neu` — zero/near-zero delta or no data
- `weekend` — muted background for Sat/Sun

**Category indicators** (small colored dots):
- `.cat-buy` — blue dot (matches `--blue: #2563eb`)
- `.cat-sell` — orange dot (matches `--yellow: #d97706`)
- `.cat-hold` — gray dot (matches `--muted: #6b7280`)
- Flat days — no dot

A day can have both buy and sell dots if both occurred.

### 5. Per-Day Category Map — `categorizeDaysMap()` (JS)

New companion to the existing `categorizeDays()`. Returns per-day data instead of aggregate counts.

```javascript
function categorizeDaysMap(positions, periodStart, periodEnd) {
  // Returns: Map<dateStr, { hasBuy: bool, hasSell: bool, isHold: bool }>
  const tradingDays = getTradingDaysInRange(periodStart, periodEnd);
  const buyDates = new Set();
  const sellDates = new Set();

  for (const pos of positions) {
    for (const t of (pos.trades || [])) {
      const td = (t.date || '').slice(0, 10);
      if (td >= periodStart && td <= periodEnd) {
        if (t.side === 'buy') buyDates.add(td);
        if (t.side === 'sell') sellDates.add(td);
      }
    }
  }

  const result = new Map();
  for (const day of tradingDays) {
    const hasBuy = buyDates.has(day);
    const hasSell = sellDates.has(day);
    let isHold = false;
    if (!hasBuy && !hasSell) {
      isHold = positions.some(pos => {
        const od = (pos.open_date || '').slice(0, 10);
        const cd = (pos.close_date || '').slice(0, 10);
        return od <= day && (!cd || cd >= day);
      });
    }
    result.set(day, { hasBuy, hasSell, isHold });
  }
  return result;
}
```

### 6. Trade Count Per Day

Computed inline during `renderCalendar()`:

```javascript
function countTradesPerDay(positions, periodStart, periodEnd) {
  const counts = {};
  for (const pos of positions) {
    for (const t of (pos.trades || [])) {
      const td = (t.date || '').slice(0, 10);
      if (td >= periodStart && td <= periodEnd) {
        counts[td] = (counts[td] || 0) + 1;
      }
    }
  }
  return counts;
}
```

### 7. Month Navigation (JS)

```javascript
document.getElementById('cal-prev').addEventListener('click', () => {
  calendarDate.setMonth(calendarDate.getMonth() - 1);
  syncPeriodFromCalendar();
  renderCalendar();
});

document.getElementById('cal-next').addEventListener('click', () => {
  const now = new Date();
  const next = new Date(calendarDate);
  next.setMonth(next.getMonth() + 1);
  // Don't allow navigation beyond current month
  if (next.getFullYear() > now.getFullYear() ||
      (next.getFullYear() === now.getFullYear() && next.getMonth() > now.getMonth())) {
    return;
  }
  calendarDate.setMonth(calendarDate.getMonth() + 1);
  syncPeriodFromCalendar();
  renderCalendar();
});
```

**`syncPeriodFromCalendar()`**: Updates the period filter to match the displayed month. Sets `currentPeriod` to `'custom'` with `from` = first day of month, `to` = last day of month (or today if current month). Updates the period button label.

**`syncCalendarFromPeriod()`**: Called when the period filter changes while in calendar view. Navigates `calendarDate` to the last month of the selected range.

### 8. Period Filter ↔ Calendar Bidirectional Sync

| Event | Action |
|---|---|
| User navigates month in calendar | `syncPeriodFromCalendar()` → updates period filter to that month's range |
| User selects period in filter bar | `syncCalendarFromPeriod()` → navigates calendar to the relevant month |
| Period is "Full Range" + switch to calendar | Calendar defaults to current month |
| Period spans multiple months | Calendar shows the last month of the range |

Integration point: the existing `applyFilters()` function is extended with a check:
```javascript
if (currentView === 'calendar') {
  await renderCalendar();
} else {
  renderTable();
}
```

### 9. Day Detail Panel (HTML + CSS + JS)

A slide-in overlay following the `#explore-panel` pattern:

```html
<div id="day-detail-panel">
  <div id="day-detail-header">
    <button id="day-detail-back">← Back</button>
    <div id="day-detail-date"></div>
    <div id="day-detail-summary"></div>
  </div>
  <div id="day-detail-body">
    <div id="day-detail-trades"></div>
    <div id="day-detail-holds"></div>
  </div>
</div>
```

**`openDayDetail(dateStr)`**:

```
1. Filter all trades from filtered positions where trade.date matches dateStr
2. Group trades by symbol, show: symbol, side, qty, price, realized_pnl
3. Find all positions held on dateStr but with no trades that day
4. For each held position: show symbol, remaining_qty, unrealized delta for that day
5. Compute daily summary: total realized (from trades), total unrealized change (from holds), combined delta
6. Render into #day-detail-panel, add .open class
```

**Close behavior**:
- Back button click removes `.open` class
- Escape key closes the panel (added to existing keydown handler)

### 10. Monthly Summary Bar

Displayed above the grid in `#cal-header`:

| Stat | Computation |
|---|---|
| Monthly P&L | Sum of all daily deltas in the month |
| Realized | Sum of `realized_pnl` from sell trades in the month |
| Unrealized Δ | Monthly P&L minus Realized |
| Trades | Total trade count in the month |
| Buy Days / Sell Days / Hold Days | From `categorizeDays()` counts |

Color-coded: green for positive monthly P&L, red for negative.

## Data Models

### No New Database Tables or Server Endpoints

This feature is entirely frontend. All data comes from:
- `data.js` (positions + trades loaded on page load)
- `historicalPriceCache` (populated by `fetchHistoricalPrices()` via `/api/history`)
- `livePrices` (populated by `fetchAllOpenPrices()` via `/api/price`)

### Frontend In-Memory State (new)

```javascript
let currentView = 'table';       // 'table' | 'calendar'
let calendarDate = new Date();   // displayed month/year (mutated on navigation)
```

### Data Flow for Calendar Rendering

```
filtered[]  (positions matching all active filters)
    │
    ├─ computeDailyDeltas(filtered, monthStart, monthEnd, prices, livePrices)
    │   → [{date, totalPnl, delta}]  →  dailyDeltaMap[date]
    │
    ├─ categorizeDaysMap(filtered, monthStart, monthEnd)
    │   → Map<date, {hasBuy, hasSell, isHold}>
    │
    ├─ countTradesPerDay(filtered, monthStart, monthEnd)
    │   → {date: count}
    │
    └─ renderCalendar() builds grid HTML from these three data sources
```

### Reused Phase 1 Interfaces

| Function | Used For |
|---|---|
| `fetchHistoricalPrices(symbols, dates)` | Fetching month's prices on navigation |
| `getPrice(symbol, date, historicalPrices, livePricesMap)` | Price lookups with weekend fallback |
| `computeDailyDeltas(positions, start, end, prices, live)` | Daily P&L delta per trading day |
| `categorizeDays(positions, start, end)` | Aggregate day counts for monthly summary |
| `getTradingDaysInRange(start, end)` | Weekday enumeration for grid rendering |
| `computePeriodPnl(position, start, end, prices, live)` | Per-position P&L for day detail panel |
| `historicalPriceCache` | In-memory price cache, shared across views |



## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Month grid structure correctness

*For any* valid year and month, the rendered month grid SHALL have exactly 7 columns, the first day of the month SHALL appear in the column matching its actual day of the week (0=Sun through 6=Sat), the number of leading empty cells SHALL equal the weekday index of the 1st, and the total number of cells (empty + day cells) SHALL be a multiple of 7.

**Validates: Requirements 2.1, 2.3, 2.5**

### Property 2: Month navigation correctness

*For any* valid year and month, clicking the previous-month button SHALL change the displayed month to the prior calendar month (wrapping from January to December of the prior year), and clicking the next-month button SHALL change the displayed month to the next calendar month (wrapping from December to January of the next year), provided the target month does not exceed the current month.

**Validates: Requirements 3.2, 3.3**

### Property 3: P&L delta color coding

*For any* numeric daily P&L delta value, the day cell SHALL receive the CSS class `green` if the delta is positive, `red` if the delta is negative, and `neu` if the delta is zero or near-zero (within ±0.005). The same mapping SHALL apply to the monthly summary total.

**Validates: Requirements 4.3, 10.3**

### Property 4: Day category indicator correctness

*For any* set of positions and any trading day within a period, the day cell SHALL display a buy indicator if and only if at least one buy trade occurred on that day, a sell indicator if and only if at least one sell trade occurred on that day (both indicators when both occurred), a hold indicator if and only if at least one position was open but no trades occurred, and no indicator if the day is flat (no positions, no trades).

**Validates: Requirements 4.4, 7.1, 7.2, 7.3, 7.4, 7.5**

### Property 5: Trade count per day accuracy

*For any* set of positions and any date within a period, the trade count displayed in the day cell SHALL equal the total number of trades (buy + sell) across all filtered positions whose trade date matches that day.

**Validates: Requirements 4.2**

### Property 6: Day detail data filtering

*For any* set of positions and any selected date, the Day Detail panel SHALL list exactly those trades whose `trade.date` (truncated to YYYY-MM-DD) equals the selected date, and SHALL list as "held positions" exactly those positions where `open_date <= selectedDate AND (close_date IS NULL OR close_date >= selectedDate)` that have zero trades on the selected date.

**Validates: Requirements 5.3, 5.4**

### Property 7: Day detail P&L summary aggregation

*For any* selected date with trades and held positions, the daily P&L summary SHALL show a realized total equal to the sum of `realized_pnl` from all sell trades on that date, an unrealized total equal to the sum of unrealized delta changes for all held positions on that date, and a combined delta equal to realized + unrealized.

**Validates: Requirements 5.5**

### Property 8: Period filter and calendar bidirectional sync

*For any* month navigation in the calendar, the period filter SHALL be updated to reflect that month's date range (first day through last day, or today if current month). Conversely, *for any* period selection that falls within a single month, the calendar SHALL navigate to that month; and for any period spanning multiple months, the calendar SHALL navigate to the last month of the range.

**Validates: Requirements 6.1, 6.2, 6.3**

### Property 9: Monthly summary equals sum of daily deltas

*For any* set of daily P&L deltas within a displayed month, the monthly summary total P&L SHALL equal the sum of all individual daily delta values for trading days in that month.

**Validates: Requirements 10.1, 10.2**

## Error Handling

### Missing Historical Prices

| Scenario | Behavior |
|---|---|
| `fetchHistoricalPrices()` fails for a symbol in the month | Day cells for affected days show "N/A" in muted text; monthly summary excludes unavailable days from unrealized component |
| All prices unavailable for the month | All weekday cells show "N/A"; monthly summary shows realized-only totals with "(partial)" note |
| Price available for some days but not others | Available days render normally; unavailable days show "N/A" |

### Calendar Navigation Edge Cases

| Scenario | Behavior |
|---|---|
| User tries to navigate beyond current month | Next button is disabled or no-op; `calendarDate` does not change |
| User navigates to a month with no trading data | Grid renders with all neutral/empty weekday cells; monthly summary shows "—" for all stats |
| User navigates to a month before any position exists | Same as above — empty grid with no P&L data |

### View Toggle Edge Cases

| Scenario | Behavior |
|---|---|
| User switches to calendar while data is loading | Calendar shows a loading spinner until `fetchHistoricalPrices()` completes, then renders |
| User switches views rapidly | Only the last requested render executes; intermediate renders are skipped via a render guard |
| No positions match current filters | Calendar renders the month grid structure with all neutral cells; "No matching positions" note shown |

### Day Detail Panel Edge Cases

| Scenario | Behavior |
|---|---|
| User clicks a weekend cell | No action — weekend cells are not clickable |
| User clicks a flat day (no trades, no positions) | Panel opens showing "No trades or positions on this day" |
| User clicks a day with missing price data | Panel opens, trades are listed, held positions show "N/A" for unrealized delta |

## Testing Strategy

### Property-Based Tests

Property-based testing is appropriate for this feature because the calendar grid construction, day categorization mapping, trade count computation, P&L formatting, and bidirectional sync logic are all pure functions with clear input/output behavior and large input spaces (arbitrary months, position sets, trade sequences, price data).

**Library**: Since the project is vanilla JS with no build tools or npm, property tests will use a minimal test harness with `Math.random()`-based generators and fixed seeds for reproducibility. Each test runs a minimum of 100 iterations. Tests can be run in Node.js or a browser console.

**Configuration**: Minimum 100 iterations per property test.

**Tag format**: `Feature: calendar-view, Property {N}: {title}`

| Property | Test Target | Generator Strategy |
|---|---|---|
| 1: Grid structure | Grid dimension computation | Random year (2000–2099) and month (0–11) |
| 2: Month navigation | `calendarDate` mutation logic | Random starting year/month, random prev/next sequences |
| 3: P&L color coding | Color class selection function | Random float deltas including edge cases near zero |
| 4: Category indicators | `categorizeDaysMap()` output → indicator rendering | Random position sets with random trade dates and sides |
| 5: Trade count | `countTradesPerDay()` | Random position sets with varying trade counts per day |
| 6: Day detail filtering | Trade/position filtering by date | Random position sets with trades spanning multiple days |
| 7: Day detail P&L summary | Summary aggregation from trades + held positions | Random trade P&L values and unrealized deltas |
| 8: Bidirectional sync | `syncPeriodFromCalendar()` / `syncCalendarFromPeriod()` | Random month navigations and period selections |
| 9: Monthly summary | Sum of daily deltas | Random arrays of daily delta objects |

### Unit Tests (Example-Based)

| Test | Validates |
|---|---|
| View toggle defaults to table on load | Req 1.5 |
| View toggle switches visibility correctly | Req 1.2, 1.3 |
| Active toggle button has correct styling | Req 1.6 |
| Weekend cells have muted styling | Req 2.4 |
| Today's cell is highlighted in current month | Req 2.6 |
| Month navigator displays correct label | Req 3.1 |
| Next button disabled on current month | Req 3.5 |
| Day cell shows "N/A" when prices unavailable | Req 4.6 |
| Flat day cell has neutral appearance | Req 4.5 |
| Day detail panel opens on cell click | Req 5.1 |
| Day detail shows selected date as header | Req 5.2 |
| Day detail close button works | Req 5.6 |
| Escape key closes day detail panel | Req 5.7 |
| Full Range + calendar defaults to current month | Req 6.5 |
| Calendar uses same filtered set as table | Req 6.4 |
| Grid fills available width | Req 9.1 |
| Day cells have minimum height | Req 9.2 |
| P&L values truncate in narrow layout | Req 9.3 |
| Calendar is vertically scrollable | Req 9.4 |
| Monthly summary shows day category counts | Req 10.4 |

### Integration Tests

| Test | Validates |
|---|---|
| Month navigation triggers `fetchHistoricalPrices()` with correct date range | Req 3.4 |
| Cache reuse: navigating to a previously viewed month does not re-fetch prices | Req 8.5 |
| `computeDailyDeltas()` is called with month boundaries on render | Req 8.1 |
| `categorizeDaysMap()` uses same logic as `categorizeDays()` | Req 8.2, 7.6 |
| `fetchHistoricalPrices()` is called on calendar render | Req 8.3 |
| `getPrice()` is used for price lookups | Req 8.4 |
