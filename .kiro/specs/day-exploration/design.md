# Design Document: Day Exploration

## Overview

This design implements Phase 3 of the calendar/time-based performance system for TradeLab. Phase 1 (period-performance) delivered the hybrid P&L engine, daily delta computation, day categorization, and historical price caching. Phase 2 (calendar-view) delivered the month-grid calendar with day cells and a basic Day Detail slide-in panel (`openDayDetail()`, `#day-detail-panel`).

Phase 3 enhances the existing Day Detail panel into a full Day Exploration page — a rich, analytical view of everything that happened on a given trading day. The enhancement transforms the basic flat trade list into a symbol-grouped view with trade action categorization (open/add/trim/close/flip/hold/flat), per-symbol P&L deltas, an intraday timeline when timestamps have time precision, day-to-day navigation, action summary statistics, and enriched held position details.

### Key Design Decisions

1. **Enhance in place, don't replace**: The existing `#day-detail-panel` HTML container and `openDayDetail()`/`closeDayDetailPanel()` functions are enhanced rather than replaced. The panel structure stays the same (slide-in overlay), but the inner content is completely rebuilt with richer sections.

2. **Pure frontend, no backend changes**: All computation uses existing Phase 1 functions (`computeDailyDeltas()`, `getPrice()`, `_priorTradingDay()`, `getTradingDaysInRange()`) and the `historicalPriceCache`/`livePrices` already in memory. No new server endpoints or database changes.

3. **Trade action categorization is per-symbol-per-day**: For each symbol active on a given day, we determine the action by examining the position state at start-of-day (derived from prior trades) and the trades executed that day. This is a pure function of the trade history.

4. **Per-symbol P&L delta is computed inline**: Each symbol's daily contribution is the sum of realized P&L from that day's sells plus the unrealized price change on remaining shares. This reuses `getPrice()` for price lookups.

5. **Intraday timeline is conditional**: Only rendered when at least one trade has time-of-day precision (i.e., the ISO timestamp contains a non-midnight time component). Many brokerage imports only have date-level precision.

6. **Day navigation reuses `_priorTradingDay()` and `getTradingDaysInRange()`**: Previous/next trading day buttons skip weekends using existing logic. Navigation boundaries are the current period's first and last trading days.

7. **Single-file implementation**: Everything lives in `dashboard.html` — consistent with the project's zero-dependency, no-build-tools architecture.

## Architecture

### System Flow for Day Exploration

```mermaid
sequenceDiagram
    participant User
    participant Calendar as Calendar Grid
    participant Panel as Day Exploration Panel
    participant Phase1 as Phase 1 Functions
    participant Cache as historicalPriceCache

    User->>Calendar: Click day cell
    Calendar->>Panel: openDayDetail(dateStr)
    
    Panel->>Panel: Collect trades on dateStr from filtered positions
    Panel->>Panel: Determine position state at start-of-day per symbol
    Panel->>Panel: Classify trade action per symbol (open/add/trim/close/flip/hold)
    
    Panel->>Phase1: getPrice(symbol, dateStr) for each active symbol
    Phase1->>Cache: Lookup historical price
    Panel->>Phase1: getPrice(symbol, priorDay) for unrealized delta
    
    Panel->>Panel: Compute per-symbol P&L delta (realized + unrealized)
    Panel->>Panel: Build symbol sections sorted by |delta|
    Panel->>Panel: Render intraday timeline (if timestamps have time precision)
    Panel->>Panel: Render action summary stats
    Panel->>Panel: Render enhanced held position details
    
    User->>Panel: Click prev/next day button
    Panel->>Panel: openDayDetail(newDateStr) with adjacent trading day
```

### Modified Components

| Component | Changes |
|---|---|
| `dashboard.html` — CSS | New styles for action badges, symbol sections, intraday timeline, day navigation buttons, action summary bar, hold streak indicator |
| `dashboard.html` — HTML | Enhanced `#day-detail-panel` inner structure with new sections for navigation, action summary, symbol groups, and timeline |
| `dashboard.html` — JS | Rewritten `openDayDetail()`, new `classifyTradeAction()`, `computePerSymbolDelta()`, `computeHoldStreak()`, `renderIntradayTimeline()`, `nextTradingDay()` functions |

### What Does NOT Change

- `server.py` — no new endpoints
- `src/db.py` — no schema changes
- `data.js` generation — no new fields
- Phase 1 computation functions — reused as-is
- Phase 2 calendar grid — unchanged, still calls `openDayDetail(dateStr)`
- `closeDayDetailPanel()` — unchanged
- `#day-detail-panel` outer container and slide-in behavior — unchanged

## Components and Interfaces

### 1. Trade Action Classification — `classifyTradeAction(symbol, dateStr, positions)` (JS)

The core algorithm that determines what action was taken for a given symbol on a given day.

**Inputs**:
- `symbol`: the ticker symbol
- `dateStr`: the selected day (YYYY-MM-DD)
- `positions`: the filtered positions array

**Output**: One of `'open'`, `'add'`, `'trim'`, `'close'`, `'flip'`, `'hold'`, `'flat'`

**Algorithm**:

```
function classifyTradeAction(symbol, dateStr, positions):
  1. Find all positions for this symbol
  2. Collect all trades for this symbol on dateStr
  3. If no trades on dateStr:
     a. Check if any position is open on dateStr (open_date <= dateStr AND (!close_date OR close_date >= dateStr))
     b. If open → return 'hold'
     c. If not open → return 'flat'
  4. Has trades — determine start-of-day state:
     a. Compute net position at start of day by examining all trades BEFORE dateStr:
        - Walk all trades for this symbol's positions chronologically
        - Sum buys, subtract sells, for trades with date < dateStr
        - startOfDayQty = net quantity at start of day
     b. Compute end-of-day state:
        - Apply today's trades to startOfDayQty
        - endOfDayQty = startOfDayQty + today's buys - today's sells
  5. Classify:
     a. If startOfDayQty == 0 and endOfDayQty != 0 → 'open'
     b. If startOfDayQty != 0 and endOfDayQty == 0 → 'close'
     c. If startOfDayQty > 0 and endOfDayQty > startOfDayQty → 'add'
     d. If startOfDayQty > 0 and endOfDayQty > 0 and endOfDayQty < startOfDayQty → 'trim'
     e. If sign(startOfDayQty) != sign(endOfDayQty) and both != 0 → 'flip'
     f. If startOfDayQty == 0 and endOfDayQty == 0 (opened and closed same day) → 'close'
     g. Default fallback for edge cases (e.g., short positions): use same logic with absolute values
```

**Start-of-day position state**: Rather than replaying the full FIFO engine, we derive the start-of-day quantity from the position's `remaining_qty` and the trades on/after `dateStr`. This is simpler and sufficient:

```javascript
function getStartOfDayQty(pos, dateStr) {
  // Start with current remaining_qty, then reverse-apply trades from dateStr onward
  let qty = pos.remaining_qty || 0;
  for (const t of (pos.trades || [])) {
    const td = (t.date || '').slice(0, 10);
    if (td >= dateStr) {
      if (t.side === 'buy') qty -= (t.qty || t.quantity || 0);
      else if (t.side === 'sell') qty += (t.qty || t.quantity || 0);
    }
  }
  return qty;
}
```

Wait — this only works for the final state. For a position that was closed and a new one opened, we need to consider multiple position objects. The approach is:

For each symbol, collect ALL positions (there may be multiple sequential positions). For each position, determine if it was active on `dateStr` or had trades on `dateStr`. Then compute the start-of-day qty from that position's trade history.

**Refined approach**:

```javascript
function classifyTradeAction(symbol, dateStr, positions) {
  // Collect all positions for this symbol
  const symPositions = positions.filter(p => p.symbol === symbol);
  
  // Collect all trades on dateStr across all positions for this symbol
  const dayTrades = [];
  for (const pos of symPositions) {
    for (const t of (pos.trades || [])) {
      if ((t.date || '').slice(0, 10) === dateStr) {
        dayTrades.push(t);
      }
    }
  }
  
  if (dayTrades.length === 0) {
    // Check if any position is open on this day
    const isHeld = symPositions.some(pos => {
      const od = (pos.open_date || '').slice(0, 10);
      const cd = (pos.close_date || '').slice(0, 10);
      return od <= dateStr && (!cd || cd >= dateStr);
    });
    return isHeld ? 'hold' : 'flat';
  }
  
  // Compute start-of-day qty: sum of buys minus sells BEFORE dateStr
  let startQty = 0;
  for (const pos of symPositions) {
    for (const t of (pos.trades || [])) {
      const td = (t.date || '').slice(0, 10);
      if (td < dateStr) {
        const q = t.qty || t.quantity || 0;
        startQty += (t.side === 'buy' ? q : -q);
      }
    }
  }
  
  // Compute end-of-day qty
  let endQty = startQty;
  for (const t of dayTrades) {
    const q = t.qty || t.quantity || 0;
    endQty += (t.side === 'buy' ? q : -q);
  }
  
  // Round to avoid floating point issues
  startQty = Math.round(startQty * 10000) / 10000;
  endQty = Math.round(endQty * 10000) / 10000;
  
  // Classify
  if (Math.abs(startQty) < 0.0001 && Math.abs(endQty) < 0.0001) return 'close'; // day trade: opened and closed same day
  if (Math.abs(startQty) < 0.0001 && Math.abs(endQty) > 0.0001) return 'open';
  if (Math.abs(startQty) > 0.0001 && Math.abs(endQty) < 0.0001) return 'close';
  if (startQty > 0 && endQty > 0 && endQty > startQty) return 'add';
  if (startQty > 0 && endQty > 0 && endQty < startQty) return 'trim';
  if (Math.sign(startQty) !== Math.sign(endQty)) return 'flip';
  // Short position equivalents
  if (startQty < 0 && endQty < 0 && Math.abs(endQty) > Math.abs(startQty)) return 'add';
  if (startQty < 0 && endQty < 0 && Math.abs(endQty) < Math.abs(startQty)) return 'trim';
  
  return 'open'; // fallback
}
```

### 2. Action Badge Styling

Each trade action gets a distinct badge color:

| Action | Badge Color | CSS Class |
|---|---|---|
| Open | Green | `.action-badge-open` — `background:#dcfce7; color:#166534` |
| Add | Blue | `.action-badge-add` — `background:#dbeafe; color:#1d4ed8` |
| Trim | Orange | `.action-badge-trim` — `background:#fef3c7; color:#92400e` |
| Close | Red | `.action-badge-close` — `background:#fee2e2; color:#991b1b` |
| Flip | Purple | `.action-badge-flip` — `background:#ede9fe; color:#6d28d9` |
| Hold | Gray | `.action-badge-hold` — `background:#f3f4f6; color:#6b7280` |
| Flat | Light gray | `.action-badge-flat` — `background:#f9fafb; color:#9ca3af` |

### 3. Per-Symbol P&L Delta — `computePerSymbolDelta(symbol, dateStr, positions)` (JS)

Computes how much a single symbol contributed to the day's P&L.

```javascript
function computePerSymbolDelta(symbol, dateStr, positions) {
  // Returns: { realized, unrealized, delta, priceUnavailable }
  const priorDay = _priorTradingDay(dateStr);
  const symPositions = positions.filter(p => p.symbol === symbol);
  
  // 1. Realized: sum of realized_pnl from sell trades on dateStr
  let realized = 0;
  for (const pos of symPositions) {
    for (const t of (pos.trades || [])) {
      const td = (t.date || '').slice(0, 10);
      if (td === dateStr && t.side === 'sell' && t.realized_pnl != null) {
        realized += t.realized_pnl;
      }
    }
  }
  
  // 2. Unrealized: price change on remaining shares
  let unrealized = 0;
  let priceUnavailable = false;
  
  // Find the position that is open at end of dateStr
  for (const pos of symPositions) {
    const od = (pos.open_date || '').slice(0, 10);
    const cd = (pos.close_date || '').slice(0, 10);
    const isOpenAtEndOfDay = od <= dateStr && (!cd || cd >= dateStr);
    const isClosedOnDay = cd === dateStr;
    
    if (isOpenAtEndOfDay && !isClosedOnDay) {
      const remainingQty = Math.abs(pos.remaining_qty || 0);
      const dayPrice = getPrice(symbol, dateStr, historicalPriceCache, livePrices);
      
      if (dayPrice == null) {
        priceUnavailable = true;
      } else {
        // Was position opened today or before?
        const openedToday = od === dateStr;
        let refPrice;
        if (openedToday) {
          // Use average buy price as reference
          refPrice = pos.fifo_avg_buy_open || pos.avg_buy_price || 0;
        } else {
          refPrice = getPrice(symbol, priorDay, historicalPriceCache, livePrices);
        }
        
        if (refPrice == null) {
          priceUnavailable = true;
        } else {
          unrealized = (dayPrice - refPrice) * remainingQty;
        }
      }
    }
  }
  
  return {
    realized,
    unrealized,
    delta: realized + unrealized,
    priceUnavailable
  };
}
```

### 4. Hold Streak Computation — `computeHoldStreak(symbol, dateStr, positions)` (JS)

Counts consecutive trading days the symbol was held (no trades) leading up to and including `dateStr`.

```javascript
function computeHoldStreak(symbol, dateStr, positions) {
  // Walk backwards from dateStr, counting consecutive hold days
  let streak = 0;
  let checkDate = dateStr;
  
  while (true) {
    // Check if symbol was held (open, no trades) on checkDate
    const symPositions = positions.filter(p => p.symbol === symbol);
    const hasTrades = symPositions.some(pos =>
      (pos.trades || []).some(t => (t.date || '').slice(0, 10) === checkDate)
    );
    const isOpen = symPositions.some(pos => {
      const od = (pos.open_date || '').slice(0, 10);
      const cd = (pos.close_date || '').slice(0, 10);
      return od <= checkDate && (!cd || cd >= checkDate);
    });
    
    if (!isOpen || hasTrades) break;
    streak++;
    checkDate = _priorTradingDay(checkDate);
  }
  
  return streak;
}
```

### 5. Day Navigation — `nextTradingDay(dateStr)` (JS)

Complement to the existing `_priorTradingDay()`:

```javascript
function nextTradingDay(dateStr) {
  const d = new Date(dateStr + 'T00:00:00');
  d.setDate(d.getDate() + 1);
  while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);
  return d.toISOString().slice(0, 10);
}
```

Navigation buttons in the panel header:

```html
<button id="day-detail-prev" title="Previous trading day">← Prev</button>
<button id="day-detail-next" title="Next trading day">Next →</button>
```

**Boundary logic**:
- Previous button disabled when `dateStr` is the first trading day in the current period (derived from the period filter's start date)
- Next button disabled when `dateStr` is today or the last trading day in the current period
- Clicking a navigation button calls `openDayDetail(newDateStr)` which re-renders the entire panel

### 6. Intraday Timeline — `renderIntradayTimeline(dayTrades)` (JS)

Conditionally rendered when at least one trade has time-of-day precision.

**Time precision detection**: A trade has time precision if its `date` field contains a non-midnight time. The `date` field from `data.js` is ISO 8601 format like `2024-12-04T00:00:00+0000`. If the time portion is `T00:00:00`, it's date-only. Anything else (e.g., `T09:32:15`) has time precision.

```javascript
function hasTimePrecision(dateStr) {
  // Returns true if the timestamp has non-midnight time
  const timeMatch = dateStr.match(/T(\d{2}):(\d{2}):(\d{2})/);
  if (!timeMatch) return false;
  return !(timeMatch[1] === '00' && timeMatch[2] === '00' && timeMatch[3] === '00');
}
```

**Timeline rendering**: A vertical list of trade events sorted by timestamp:

```html
<div class="dd-timeline">
  <div class="dd-timeline-item">
    <div class="dd-timeline-time">9:32 AM</div>
    <div class="dd-timeline-dot buy"></div>
    <div class="dd-timeline-detail">
      <span class="exec-badge-buy">BUY</span>
      <span class="dd-tl-sym">AAPL</span>
      <span class="dd-tl-info">50 shares @ $185.20</span>
    </div>
  </div>
  <div class="dd-timeline-item">
    <div class="dd-timeline-time">2:15 PM</div>
    <div class="dd-timeline-dot sell"></div>
    <div class="dd-timeline-detail">
      <span class="exec-badge-sell">SELL</span>
      <span class="dd-tl-sym">TSLA</span>
      <span class="dd-tl-info">25 shares @ $242.50 → +$312.50</span>
    </div>
  </div>
</div>
```

**Time formatting**: 12-hour format with AM/PM:

```javascript
function formatTradeTime(isoDate) {
  const m = isoDate.match(/T(\d{2}):(\d{2})/);
  if (!m) return '';
  let h = parseInt(m[1], 10);
  const min = m[2];
  const ampm = h >= 12 ? 'PM' : 'AM';
  if (h === 0) h = 12;
  else if (h > 12) h -= 12;
  return h + ':' + min + ' ' + ampm;
}
```

### 7. Enhanced `openDayDetail(dateStr)` — Rewritten (JS)

The existing function is rewritten to produce the new layout. High-level flow:

```
function openDayDetail(dateStr):
  1. Format and display the date header
  2. Set up day navigation buttons (prev/next) with boundary checks
  3. Collect all trades on dateStr from filtered positions
  4. Identify all symbols active on dateStr (traded + held)
  5. For each symbol:
     a. classifyTradeAction(symbol, dateStr, filtered)
     b. computePerSymbolDelta(symbol, dateStr, filtered)
     c. If hold: computeHoldStreak(symbol, dateStr, filtered)
  6. Compute daily P&L summary (reuse computeDailyDeltas output or compute inline)
  7. Compute action summary stats (counts per action type)
  8. Sort symbol sections: action symbols by |delta| desc, then hold symbols by |delta| desc
  9. Render:
     a. P&L summary header (total P&L, daily delta, realized, unrealized)
     b. Action summary bar (symbol counts, action type breakdown)
     c. Action symbol sections (with trades, action badge, per-symbol delta)
     d. Hold symbol sections (with entry price, current price, hold streak, unrealized)
     e. Intraday timeline (if any trades have time precision)
  10. Show panel
```

### 8. Enhanced Panel HTML Structure

```html
<div id="day-detail-panel">
  <div id="day-detail-header">
    <button id="day-detail-back">← Back</button>
    <button id="day-detail-prev">← Prev</button>
    <div id="day-detail-date"></div>
    <button id="day-detail-next">Next →</button>
    <div id="day-detail-summary">
      <!-- Total P&L, Daily Delta, Realized, Unrealized -->
    </div>
  </div>
  <div id="day-detail-body">
    <div id="day-detail-action-summary">
      <!-- Action counts: 3 traded, 5 held | 1 open, 1 add, 1 close | 4 trades -->
    </div>
    <div id="day-detail-symbols">
      <!-- Symbol sections: action symbols first, then hold symbols -->
    </div>
    <div id="day-detail-timeline">
      <!-- Intraday timeline (conditional) -->
    </div>
  </div>
</div>
```

### 9. Symbol Section Rendering

Each symbol gets a card-like section:

**Action symbol (has trades)**:
```html
<div class="dd-sym-section">
  <div class="dd-sym-header">
    <span class="dd-sym-name">AAPL</span>
    <span class="action-badge-add">ADD</span>
    <span class="dd-sym-delta pos">+$142.50</span>
  </div>
  <table class="dd-table">
    <thead><tr><th>Side</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Realized P&L</th></tr></thead>
    <tbody>
      <tr><td><span class="exec-badge-buy">BUY</span></td><td class="num">50</td><td class="num">$185.20</td><td class="num">—</td></tr>
    </tbody>
  </table>
  <div class="dd-sym-pnl-row">
    <span>Realized: +$0.00</span>
    <span>Unrealized Δ: +$142.50</span>
  </div>
</div>
```

**Hold symbol (no trades)**:
```html
<div class="dd-sym-section dd-sym-hold">
  <div class="dd-sym-header">
    <span class="dd-sym-name">MSFT</span>
    <span class="action-badge-hold">HOLD</span>
    <span class="dd-sym-delta pos">+$85.00</span>
  </div>
  <div class="dd-hold-details">
    <div class="dd-hold-stat"><span class="dd-hold-label">Entry</span><span>$380.25</span></div>
    <div class="dd-hold-stat"><span class="dd-hold-label">Close</span><span>$385.50</span></div>
    <div class="dd-hold-stat"><span class="dd-hold-label">Qty</span><span>100</span></div>
    <div class="dd-hold-stat"><span class="dd-hold-label">Unrealized</span><span class="pos">+$525.00</span></div>
    <div class="dd-hold-stat"><span class="dd-hold-label">Day Δ</span><span class="pos">+$85.00</span></div>
    <div class="dd-hold-stat"><span class="dd-hold-label">Hold Streak</span><span>5 days</span></div>
  </div>
</div>
```

### 10. Action Summary Bar

Displayed below the header, above symbol sections:

```html
<div id="day-detail-action-summary">
  <span class="dd-as-item"><strong>3</strong> traded</span>
  <span class="dd-as-item"><strong>5</strong> held</span>
  <span class="dd-as-sep">|</span>
  <span class="dd-as-item"><span class="action-badge-open">OPEN</span> 1</span>
  <span class="dd-as-item"><span class="action-badge-add">ADD</span> 1</span>
  <span class="dd-as-item"><span class="action-badge-close">CLOSE</span> 1</span>
  <span class="dd-as-sep">|</span>
  <span class="dd-as-item"><strong>4</strong> executions</span>
</div>
```

## Data Models

### No New Database Tables or Server Endpoints

This feature is entirely frontend. All data comes from:
- `data.js` (positions + trades loaded on page load)
- `historicalPriceCache` (populated by `fetchHistoricalPrices()` via `/api/history`)
- `livePrices` (populated by `fetchAllOpenPrices()` via `/api/price`)

### Trade Object Structure (from data.js)

Each trade in a position's `trades` array has:
```javascript
{
  date: "2024-12-04T00:00:00+0000",  // ISO 8601, may have time precision
  symbol: "AAPL",
  side: "buy" | "sell",
  price: 185.20,
  quantity: 50,                        // always positive
  qty: 50,                             // alias used in some contexts
  realized_pnl: null | 312.50,        // set for sell trades after FIFO
  commission: 0,
  fees: 0,
  notes: "...",
  // ... other fields from trades table
}
```

### Position Object Structure (from data.js)

```javascript
{
  symbol: "AAPL",
  account: "default",
  open_date: "2024-11-15T00:00:00+0000",
  close_date: "2024-12-20T00:00:00+0000" | null,
  status: "open" | "closed",
  direction: "long" | "short",
  remaining_qty: 50,
  avg_buy_price: 180.50,
  fifo_avg_buy_open: 181.25,
  realized_pnl: 0,
  trades: [ /* trade objects */ ],
  // ... other fields from positions table
}
```

### New Frontend Computed Structures (ephemeral, per-render)

**SymbolDayData** — computed per symbol per day during `openDayDetail()`:
```javascript
{
  symbol: "AAPL",
  action: "add",                    // classifyTradeAction result
  trades: [/* trades on this day */],
  delta: { realized, unrealized, delta, priceUnavailable },  // computePerSymbolDelta result
  holdStreak: null | 5,            // only for hold actions
  entryPrice: null | 180.50,      // for holds: fifo_avg_buy_open or avg_buy_price
  dayClosePrice: null | 185.20,   // getPrice(symbol, dateStr)
  totalUnrealized: null | 525.00, // total unrealized P&L (not just daily delta)
  remainingQty: 50                // for holds
}
```

### Data Flow for Day Exploration Rendering

```
filtered[]  (positions matching all active filters)
    │
    ├─ Collect trades on dateStr → dayTrades[]
    │
    ├─ Identify active symbols (traded + held)
    │
    ├─ For each symbol:
    │   ├─ classifyTradeAction(symbol, dateStr, filtered) → action
    │   ├─ computePerSymbolDelta(symbol, dateStr, filtered) → { realized, unrealized, delta }
    │   └─ computeHoldStreak(symbol, dateStr, filtered) → streak (holds only)
    │
    ├─ Sort symbols: action symbols by |delta| desc, then holds by |delta| desc
    │
    ├─ Compute action summary: count per action type, total executions
    │
    ├─ Compute daily P&L summary from computeDailyDeltas() output
    │
    └─ Render panel sections
```

### Reused Phase 1/2 Interfaces

| Function | Used For |
|---|---|
| `getPrice(symbol, date, historicalPrices, livePricesMap)` | Price lookups for per-symbol delta and held position details |
| `_priorTradingDay(dateStr)` | Finding previous trading day for delta computation and day navigation |
| `computeDailyDeltas(positions, start, end, prices, live)` | Getting total P&L and daily delta for the summary header |
| `getTradingDaysInRange(start, end)` | Determining navigation boundaries within the current period |
| `historicalPriceCache` | In-memory price cache, shared across views |
| `livePrices` | Live price cache for today's prices |
| `filtered` | The current set of positions matching all active dashboard filters |


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Trade action classification correctness

*For any* start-of-day quantity (startQty) and set of day trades (buys and sells with positive quantities), the `classifyTradeAction` function SHALL return:
- `'open'` when startQty is zero and endQty is non-zero (position opened)
- `'close'` when startQty is non-zero and endQty is zero (position fully closed, including same-day open+close)
- `'add'` when startQty and endQty are both non-zero with the same sign and |endQty| > |startQty|
- `'trim'` when startQty and endQty are both non-zero with the same sign and |endQty| < |startQty|
- `'flip'` when startQty and endQty are both non-zero with opposite signs
- `'hold'` when there are no day trades and a position is open
- `'flat'` when there are no day trades and no position is open

where endQty = startQty + sum(buy quantities) - sum(sell quantities).

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7**

### Property 2: Start-of-day quantity derivation

*For any* set of positions for a symbol and any selected date, the computed start-of-day quantity SHALL equal the net sum of all trade quantities (buys positive, sells negative) from those positions where the trade date is strictly before the selected date.

**Validates: Requirements 1.8**

### Property 3: Symbol grouping completeness

*For any* set of filtered positions and any selected date, the set of symbols shown in the Day Exploration panel SHALL equal exactly the set of symbols that either (a) have at least one trade on the selected date, or (b) have an open position on the selected date (open_date ≤ date AND (close_date is null OR close_date ≥ date)).

**Validates: Requirements 2.1**

### Property 4: Symbol section ordering by impact

*For any* set of symbol sections with computed Per_Symbol_Delta values, the action symbols (those with trades) SHALL appear before hold symbols, and within each group, symbols SHALL be sorted by absolute Per_Symbol_Delta in descending order.

**Validates: Requirements 2.6, 2.7**

### Property 5: Per-symbol delta computation

*For any* symbol on a selected date with known historical prices, the Per_Symbol_Delta SHALL equal:
- realized component: sum of `realized_pnl` from all sell trades for that symbol on the selected date
- unrealized component: (closing price on selected date − reference price) × remaining quantity, where reference price is the prior trading day's closing price for pre-existing positions, or the average buy price for positions opened on the selected date
- delta = realized + unrealized

**Validates: Requirements 4.1, 4.2, 4.3, 4.4**

### Property 6: Timeline visibility predicate

*For any* set of trades on a selected day, the Intraday Timeline section SHALL be displayed if and only if at least one trade has a timestamp with a non-midnight time component (i.e., the time portion is not `T00:00:00`).

**Validates: Requirements 5.1, 5.4**

### Property 7: Timeline chronological ordering

*For any* set of trades with time-of-day precision on a selected day, the Intraday Timeline SHALL render them sorted by timestamp in ascending chronological order.

**Validates: Requirements 5.2**

### Property 8: 12-hour time formatting

*For any* valid hour (0–23) and minute (0–59), the `formatTradeTime` function SHALL produce a string in the format `H:MM AM/PM` where H is in the range 1–12, MM is zero-padded, AM is used for hours 0–11, and PM is used for hours 12–23.

**Validates: Requirements 5.5**

### Property 9: Next trading day correctness

*For any* valid date string (YYYY-MM-DD), the `nextTradingDay` function SHALL return a date that is (a) strictly after the input date, (b) a weekday (Monday–Friday), and (c) the earliest such weekday after the input date.

**Validates: Requirements 6.3**

### Property 10: Action summary counts

*For any* set of symbol-action pairs for a selected day, the action summary SHALL report:
- action symbol count = number of symbols with action in {open, add, trim, close, flip}
- hold symbol count = number of symbols with action = hold
- total executions = total number of individual trades across all symbols on the selected day
- per-action-type counts that sum to the action symbol count

**Validates: Requirements 7.1, 7.2**

### Property 11: Total unrealized P&L for held positions

*For any* held position with known entry price (fifo_avg_buy_open or avg_buy_price), known closing price on the selected day, and known remaining quantity, the total unrealized P&L SHALL equal (closing price − entry price) × remaining quantity.

**Validates: Requirements 8.1**

### Property 12: Hold streak computation

*For any* symbol held on a selected date, the hold streak SHALL equal the number of consecutive trading days (walking backwards from the selected date, inclusive) on which the symbol had an open position and zero trades. The streak SHALL stop at the first day that either has a trade or has no open position.

**Validates: Requirements 8.2**

## Error Handling

### Missing Historical Prices

| Scenario | Behavior |
|---|---|
| `getPrice()` returns null for a symbol on the selected day | Per-symbol delta shows "N/A" for unrealized component; held position details show "N/A" for closing price and unrealized P&L |
| All prices unavailable for the selected day | Summary header shows realized-only totals; unrealized shows "N/A"; symbol sections show "N/A" for unrealized deltas |
| Price available for selected day but not prior day | For pre-existing positions, unrealized shows "N/A" (can't compute delta without reference price); for newly opened positions, uses avg buy price as reference (no prior day needed) |

### Day Navigation Edge Cases

| Scenario | Behavior |
|---|---|
| Selected day is today | Next button disabled; prev button enabled |
| Selected day is the first trading day in the period | Prev button disabled; next button enabled |
| Selected day is both the first and last trading day | Both buttons disabled |
| User navigates to a day with no trading data | Panel renders with empty symbol sections; summary shows all zeros; "No activity on this day" message |

### Trade Action Classification Edge Cases

| Scenario | Behavior |
|---|---|
| Same-day open and close (day trade) | Classified as `close` (startQty=0, endQty=0 after trades) |
| Multiple buys and sells on the same day for the same symbol | Net effect determines action (e.g., buy 100, sell 50 → if started at 0, this is `open` with 50 remaining) |
| Fractional share quantities | Floating-point comparison uses ±0.0001 tolerance for zero checks |
| Position with no trades array | Treated as held if open_date/close_date span the selected day |

### Intraday Timeline Edge Cases

| Scenario | Behavior |
|---|---|
| Mix of trades with and without time precision | Timeline shown (at least one has time); date-only trades sorted to the beginning with no time displayed |
| All trades at midnight (T00:00:00) | Timeline not shown (midnight is treated as date-only) |
| Trades spanning pre-market and after-hours | Rendered in chronological order regardless of market hours |

### Panel State Edge Cases

| Scenario | Behavior |
|---|---|
| User opens panel while historical prices are still loading | Panel renders immediately with available data; unrealized fields show loading indicator; re-renders when prices arrive |
| Filtered positions change while panel is open (e.g., user changes account filter) | Panel does not auto-update; user must close and reopen, or navigate to trigger re-render |
| No filtered positions at all | Panel shows "No positions match current filters" |

## Testing Strategy

### Property-Based Tests

Property-based testing is appropriate for this feature because the trade action classification, per-symbol delta computation, hold streak calculation, time formatting, and sorting logic are all pure functions with clear input/output behavior and large input spaces (arbitrary trade histories, quantities, prices, dates).

**Library**: Since the project is vanilla JS with no build tools or npm, property tests will use a minimal test harness with `Math.random()`-based generators and fixed seeds for reproducibility. Each test runs a minimum of 100 iterations. Tests can be run in Node.js or a browser console.

**Configuration**: Minimum 100 iterations per property test.

**Tag format**: `Feature: day-exploration, Property {N}: {title}`

| Property | Test Target | Generator Strategy |
|---|---|---|
| 1: Trade action classification | `classifyTradeAction()` | Random startOfDayQty (0 or positive or negative), random buy/sell trade lists with positive quantities. Compute expected action from state transition rules, verify function output matches. |
| 2: Start-of-day quantity | Start-of-day qty derivation logic | Random trade histories with dates before and on the selected day. Verify computed startQty equals net of pre-day trades. |
| 3: Symbol grouping completeness | Symbol collection logic in `openDayDetail()` | Random position sets with trades on various days. Verify symbol set matches expected. |
| 4: Symbol section ordering | Sorting logic | Random arrays of {symbol, action, delta} objects. Verify action symbols before holds, sorted by |delta| desc within each group. |
| 5: Per-symbol delta | `computePerSymbolDelta()` | Random prices (dayPrice, priorDayPrice, avgBuyPrice), random quantities, random realized_pnl values. Verify formula. |
| 6: Timeline visibility | `hasTimePrecision()` predicate | Random sets of ISO timestamps, some with non-midnight times, some date-only. Verify visibility matches predicate. |
| 7: Timeline ordering | Chronological sort | Random arrays of trades with timestamps. Verify output is sorted ascending. |
| 8: 12-hour time formatting | `formatTradeTime()` | Random hours (0–23) and minutes (0–59). Verify output format and correctness. |
| 9: Next trading day | `nextTradingDay()` | Random date strings. Verify result is a weekday, after input, and the earliest such weekday. |
| 10: Action summary counts | Count aggregation logic | Random arrays of action types. Verify counts match expected groupings. |
| 11: Total unrealized for holds | Formula: (close − entry) × qty | Random entry prices, close prices, quantities. Verify formula. |
| 12: Hold streak | `computeHoldStreak()` | Random position histories with known consecutive hold days. Verify streak count. |

### Unit Tests (Example-Based)

| Test | Validates |
|---|---|
| Day trade (open + close same day) classified as 'close' | Req 1.4 edge case |
| Flip from long to short classified correctly | Req 1.5 |
| Action badge CSS classes map correctly for all 7 action types | Req 2.2, 2.3 |
| Symbol section shows all trade fields (side, qty, price, realized P&L) | Req 2.4 |
| Summary header displays all four P&L components | Req 3.1 |
| First trading day delta equals total P&L | Req 3.4 |
| P&L color coding: positive → green, negative → red, near-zero → neutral | Req 3.5 |
| Missing prices show "N/A" for unrealized and delta | Req 4.5 |
| Buy/sell badges use correct color conventions in timeline | Req 5.3 |
| Navigation buttons exist in panel header | Req 6.1 |
| Next button disabled on today | Req 6.4 |
| Prev button disabled on first period day | Req 6.5 |
| Navigation triggers full content re-render | Req 6.6 |
| Action summary displayed in header area | Req 7.3 |
| Held position shows entry price, close price, qty, total unrealized | Req 8.1 |
| Missing prices for held symbol show "N/A" | Req 8.3 |
| Per-symbol delta and total unrealized shown as separate values for holds | Req 8.4 |

### Integration Tests

| Test | Validates |
|---|---|
| Clicking a calendar day cell opens the Day Exploration panel | Req 2.1 (end-to-end) |
| Day navigation prev/next loads correct adjacent trading day | Req 6.2, 6.3 |
| Panel uses computeDailyDeltas() output for summary header | Req 3.2, 3.3 |
| Panel uses getPrice() with historicalPriceCache for price lookups | Req 4.2 |
| Panel uses _priorTradingDay() for reference price date | Req 4.2 |
| Escape key closes the Day Exploration panel | Phase 2 behavior preserved |
