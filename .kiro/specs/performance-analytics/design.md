# Design Document: Performance Analytics

## Overview

This design implements Phase 4 of TradeLab's calendar/time-based performance system. Phase 1 (period-performance) delivered the hybrid P&L engine, daily delta computation, day categorization, and historical price caching. Phase 2 (calendar-view) delivered the month-grid calendar with day cells and monthly summaries. Phase 3 (day-exploration) enhanced the Day Detail panel with per-symbol trade action categorization.

Phase 4 adds a **Performance Analytics layer** — a third view mode that transforms raw P&L data into quantitative metrics and comparative summaries. The Analytics Panel answers questions the table and calendar views can't: *"How does my trading activity compare to simply holding? What's my risk-adjusted return? What was my worst drawdown? How consistent am I week-over-week?"*

### Key Design Decisions

1. **Third view mode, same pattern as Phase 2**: Analytics joins Table and Calendar as a sibling option in the existing `#view-toggle` segmented control. Switching views preserves all filter state. No layout reorganization.

2. **Pure frontend, zero new endpoints**: All computation uses existing Phase 1 functions (`computeDailyDeltas()`, `categorizeDays()`, `categorizeDaysMap()`, `getTradingDaysInRange()`, `fetchHistoricalPrices()`, `getPrice()`) plus the `equity_curve`, `pnl_by_date`, and `pnl_by_dow` data already generated in `data.js`. No server-side changes.

3. **Collapsible sections, not tabs**: The Analytics Panel is a single scrollable page with three collapsible sections (Key Metrics, Action vs Hold, Rollups). Tabs would hide data; a single scrollable view lets the user compare metrics side-by-side.

4. **Period-scoped equity curve derivation**: For non-Full-Range periods, we construct a period-local equity curve from `computeDailyDeltas()` output rather than slicing `DATA.equity_curve`. This keeps the metrics self-consistent with the period filter and avoids issues with `equity_curve` being a realized-only series.

5. **Heatmap enhancement is a coloring layer over existing calendar cells**: The calendar heatmap doesn't change cell structure — it only replaces the binary green/red/neutral class with a continuous opacity based on the day's magnitude relative to the month's maximum. All existing cell content (day number, P&L, trade count, category dots) is preserved.

6. **Single-file implementation**: Everything lives in `dashboard.html`. Consistent with the project's zero-dependency, no-build-tools architecture.

7. **Reuse `pnl_by_dow` only when Full Range**: Since `pnl_by_dow` is computed across all trades in `data.js`, it's only valid when no period filter is active. For any specific period, we recompute day-of-week win rates from `computeDailyDeltas()` output.

## Architecture

### System Flow for Analytics View

```mermaid
sequenceDiagram
    participant User
    participant Toggle as View Toggle
    participant Panel as Analytics Panel
    participant Phase1 as Phase 1 Functions
    participant Cache as historicalPriceCache
    participant Data as data.js

    User->>Toggle: Click "Analytics"
    Toggle->>Panel: currentView = 'analytics'; show #analytics-wrap
    
    Panel->>Phase1: fetchHistoricalPrices(symbols, periodRange)
    Phase1->>Cache: Lookup / populate
    
    Panel->>Phase1: computeDailyDeltas(filtered, start, end, prices, live)
    Phase1-->>Panel: [{date, totalPnl, delta}]
    
    Panel->>Phase1: categorizeDays(filtered, start, end)
    Phase1-->>Panel: {buyDays, sellDays, holdDays}
    
    Panel->>Phase1: categorizeDaysMap(filtered, start, end)
    Phase1-->>Panel: Map<date, {hasBuy, hasSell, isHold}>
    
    Panel->>Panel: computeActionVsHoldBreakdown(deltas, catMap)
    Panel->>Panel: computeSharpeRatio(deltas, equityAtDayStart)
    Panel->>Panel: computeMaxDrawdown(equityCurve)
    Panel->>Panel: computeWinRate(filtered closed positions)
    Panel->>Panel: computeTimeInMarket(buyDays, sellDays, holdDays, tradingDays)
    Panel->>Panel: computeAverageHoldDuration(filtered closed positions)
    Panel->>Panel: computeRollups(deltas, catMap, tradeCounts) — weekly/monthly/quarterly
    
    Panel->>Panel: Render sections: Key Metrics, Action vs Hold, Rollups
    
    User->>Panel: Change filter (account/symbol/period)
    Panel->>Panel: applyFilters() → re-run full pipeline
```

### Modified Components

| Component | Changes |
|---|---|
| `dashboard.html` — HTML | New `#analytics-wrap` container with collapsible sections; third button in `#view-toggle` |
| `dashboard.html` — CSS | New styles for metric cards, comparison grids, rollup tables, collapsible section headers, heatmap cell intensity |
| `dashboard.html` — JS | `renderAnalytics()`, `computeActionVsHoldBreakdown()`, `computeSharpeRatio()`, `computeMaxDrawdown()`, `computeWinRate()`, `computeTimeInMarket()`, `computeAverageHoldDuration()`, `computeRollups()`, `buildPeriodEquityCurve()`, `computeHeatmapIntensity()`; enhancement to `renderCalendar()` day-cell coloring |

### What Does NOT Change

- `server.py` — no new endpoints
- `src/db.py` — no schema changes
- `data.js` generation — no new fields
- Phase 1/2/3 computation functions — reused as-is
- Sidebar stats — unaffected
- Table view — fully preserved
- Calendar grid structure — preserved (only day-cell color class calculation changes)

## Components and Interfaces

### 1. View Toggle Extension (HTML + JS)

Add a third button to the existing `#view-toggle` segmented control:

```html
<div id="view-toggle">
  <button id="btn-table-view" class="view-btn active">Table View</button>
  <button id="btn-calendar-view" class="view-btn">Calendar View</button>
  <button id="btn-analytics-view" class="view-btn">Analytics</button>
</div>
```

**Behavior**:
- Clicking "Analytics" sets `currentView = 'analytics'`, hides `#tbl-wrap` and `#calendar-wrap`, shows `#analytics-wrap`, and calls `renderAnalytics()`
- Active button gets accent styling (existing `.active` class)
- `applyFilters()` extended with a third branch:
  ```javascript
  if (currentView === 'calendar')      await renderCalendar();
  else if (currentView === 'analytics') await renderAnalytics();
  else                                   renderTable();
  ```

### 2. Analytics Container Structure (HTML)

```html
<div id="analytics-wrap" style="display:none;padding:16px;">
  <div id="analytics-period-label"></div>

  <section class="analytics-section" data-section="key-metrics">
    <div class="analytics-section-header">
      <span class="collapse-caret">▼</span>
      <h3>Key Metrics</h3>
    </div>
    <div class="analytics-section-body">
      <div id="an-key-metrics-grid"></div>
    </div>
  </section>

  <section class="analytics-section" data-section="action-hold">
    <div class="analytics-section-header">
      <span class="collapse-caret">▼</span>
      <h3>Action vs Hold Comparison</h3>
    </div>
    <div class="analytics-section-body">
      <div id="an-action-hold-grid"></div>
    </div>
  </section>

  <section class="analytics-section" data-section="rollups">
    <div class="analytics-section-header">
      <span class="collapse-caret">▼</span>
      <h3>Rollup Summaries</h3>
    </div>
    <div class="analytics-section-body">
      <div id="an-rollup-weekly"></div>
      <div id="an-rollup-monthly"></div>
      <div id="an-rollup-quarterly"></div>
    </div>
  </section>
</div>
```

**Collapse behavior**: Clicking a section header toggles a `.collapsed` class on the `<section>`; CSS hides `.collapsed .analytics-section-body` and rotates the caret.

### 3. Main Orchestrator — `renderAnalytics()` (JS)

The entry point called on view switch and filter change:

```javascript
async function renderAnalytics() {
  const { start, end } = resolvePeriodBounds();  // resolves 'all' → data bounds
  const symbols = [...new Set(filtered.map(p => p.symbol))];

  // 1. Fetch prices (reuses cache)
  await fetchHistoricalPrices(symbols, [start, end]);

  // 2. Phase 1 primitives
  const deltas  = computeDailyDeltas(filtered, start, end, historicalPriceCache, livePrices);
  const catMap  = categorizeDaysMap(filtered, start, end);
  const catAgg  = categorizeDays(filtered, start, end);
  const tdays   = getTradingDaysInRange(start, end);

  // 3. Period-scoped equity curve (cumulative total P&L, anchored at 0)
  const periodEquity = buildPeriodEquityCurve(deltas);

  // 4. Metrics
  const sharpe      = computeSharpeRatio(deltas, periodEquity);
  const drawdown    = computeMaxDrawdown(periodEquity);
  const winStats    = computeWinRate(filtered, start, end);
  const tim         = computeTimeInMarket(catAgg, tdays.length);
  const holdDur     = computeAverageHoldDuration(filtered, start, end);
  const actionVsHold= computeActionVsHoldBreakdown(deltas, catMap);

  // 5. Rollups
  const rollupWeek = computeRollups(deltas, catMap, 'week');
  const rollupMon  = computeRollups(deltas, catMap, 'month');
  const rollupQtr  = computeRollups(deltas, catMap, 'quarter');

  // 6. Render
  renderPeriodLabel(start, end);
  renderKeyMetrics({ sharpe, drawdown, winStats, tim, holdDur });
  renderActionVsHold(actionVsHold);
  renderRollupTable('#an-rollup-weekly',    'Weekly',    rollupWeek);
  renderRollupTable('#an-rollup-monthly',   'Monthly',   rollupMon);
  renderRollupTable('#an-rollup-quarterly', 'Quarterly', rollupQtr);
}
```

### 4. Period-Scoped Equity Curve — `buildPeriodEquityCurve(deltas)` (JS)

Constructs a cumulative total-P&L series anchored at 0 on the day before the period starts:

```javascript
function buildPeriodEquityCurve(deltas) {
  // deltas: [{date, totalPnl, delta}]  — totalPnl is ALREADY cumulative from computeDailyDeltas
  // For analytics we also want a "dayStart" equity (prior day's close) for return computation.
  // computeDailyDeltas returns totalPnl as cumulative from period start (baseline 0).
  // Return: [{date, equity, dayStartEquity}]
  const out = [];
  let prev = 0;
  for (const d of deltas) {
    out.push({ date: d.date, equity: d.totalPnl, dayStartEquity: prev });
    prev = d.totalPnl;
  }
  return out;
}
```

For **Full Range** period, an alternate path uses `DATA.equity_curve` directly:

```javascript
function resolveEquityCurve(deltas) {
  if (currentPeriod === 'all' && Array.isArray(DATA.equity_curve) && DATA.equity_curve.length) {
    // Use data.js equity_curve; compute dayStartEquity from prior row
    const out = [];
    let prev = 0;
    for (const row of DATA.equity_curve) {
      out.push({ date: row.date, equity: row.equity, dayStartEquity: prev });
      prev = row.equity;
    }
    return out;
  }
  return buildPeriodEquityCurve(deltas);
}
```

### 5. Sharpe Ratio — `computeSharpeRatio(deltas, equityCurve)` (JS)

```javascript
function computeSharpeRatio(deltas, equityCurve) {
  // Daily_Return[i] = deltas[i].delta / equityCurve[i].dayStartEquity
  // Sharpe = mean(dailyReturns) / std(dailyReturns) * sqrt(252)
  const returns = [];
  for (let i = 0; i < deltas.length; i++) {
    const dayStart = equityCurve[i]?.dayStartEquity;
    // Exclude days where baseline is zero, negative, or missing
    if (dayStart == null || dayStart <= 0) continue;
    returns.push(deltas[i].delta / dayStart);
  }
  if (returns.length < 2) return { value: null, reason: 'insufficient data' };

  const mean = returns.reduce((s,x) => s+x, 0) / returns.length;
  const variance = returns.reduce((s,x) => s + (x-mean)*(x-mean), 0) / (returns.length - 1);
  const stdev = Math.sqrt(variance);
  if (stdev === 0) return { value: null, reason: 'zero variance' };

  return { value: (mean / stdev) * Math.sqrt(252), reason: null, sampleSize: returns.length };
}
```

**Display**: `(mean/std × √252).toFixed(2)` when `value != null`, otherwise `"N/A"`.

**Note on baseline**: The "first day" of a period will have `dayStartEquity = 0` under the period-scoped curve, so it's naturally excluded. This is correct — you cannot compute a percentage return on zero capital.

### 6. Max Drawdown — `computeMaxDrawdown(equityCurve)` (JS)

```javascript
function computeMaxDrawdown(equityCurve) {
  // Returns: { amount, percent, peakDate, troughDate } or { amount: 0, ... } if monotonic
  if (!equityCurve || equityCurve.length < 2) {
    return { value: null, reason: 'insufficient data' };
  }
  let peak = equityCurve[0].equity;
  let peakDate = equityCurve[0].date;
  let maxDD = 0;
  let ddPeak = peakDate;
  let ddPeakValue = peak;
  let ddTrough = peakDate;

  for (const row of equityCurve) {
    if (row.equity > peak) {
      peak = row.equity;
      peakDate = row.date;
    }
    const dd = peak - row.equity;  // dollar drop from most recent peak
    if (dd > maxDD) {
      maxDD = dd;
      ddPeak = peakDate;
      ddPeakValue = peak;
      ddTrough = row.date;
    }
  }

  const pct = ddPeakValue !== 0 ? (maxDD / Math.abs(ddPeakValue)) * 100 : 0;
  return {
    amount: -maxDD,          // reported as negative dollar value
    percent: -pct,           // reported as negative percent
    peakDate: ddPeak,
    troughDate: ddTrough,
    value: -maxDD
  };
}
```

**Display**: `-$1,250.00 (-8.5%)` with dates `"Peak Mar 12 → Trough Mar 28"`.

### 7. Win Rate and Trade Statistics — `computeWinRate(positions, start, end)` (JS)

```javascript
function computeWinRate(positions, start, end) {
  // Closed positions whose close_date falls within [start, end]
  const closedInPeriod = positions.filter(p => {
    const cd = (p.close_date || '').slice(0, 10);
    return p.status === 'closed' && cd >= start && cd <= end;
  });
  const winners = closedInPeriod.filter(p => (p.realized_pnl || 0) > 0);
  const losers  = closedInPeriod.filter(p => (p.realized_pnl || 0) < 0);

  const grossProfit = winners.reduce((s,p) => s + p.realized_pnl, 0);
  const grossLoss   = Math.abs(losers.reduce((s,p) => s + p.realized_pnl, 0));
  const winRate     = closedInPeriod.length ? winners.length / closedInPeriod.length : null;
  const avgWin      = winners.length ? grossProfit / winners.length : null;
  const avgLoss     = losers.length  ? -grossLoss / losers.length  : null;
  const profitFactor= grossLoss > 0 ? grossProfit / grossLoss : (grossProfit > 0 ? Infinity : null);

  return {
    winRate, totalClosed: closedInPeriod.length,
    winners: winners.length, losers: losers.length,
    avgWin, avgLoss, profitFactor, grossProfit, grossLoss
  };
}
```

**Win rate by day of week** — separate helper using `deltas`:

```javascript
function computeWinRateByDow(deltas) {
  // Returns: { Mon: 0.65, Tue: 0.52, ... }  or  null entry for weekdays with no data
  const byDow = { Mon:[], Tue:[], Wed:[], Thu:[], Fri:[] };
  const names = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
  for (const d of deltas) {
    const dow = names[new Date(d.date + 'T00:00:00').getDay()];
    if (byDow[dow]) byDow[dow].push(d.delta > 0);
  }
  const out = {};
  for (const k of Object.keys(byDow)) {
    out[k] = byDow[k].length ? byDow[k].filter(Boolean).length / byDow[k].length : null;
  }
  return out;
}
```

### 8. Time-In-Market — `computeTimeInMarket(catAgg, totalTradingDays)` (JS)

```javascript
function computeTimeInMarket(catAgg, totalTradingDays) {
  if (totalTradingDays === 0) return { pct: null, flatDays: 0, totalTradingDays: 0 };
  // Action days = days with at least one buy OR sell = |buyDates ∪ sellDates|
  // catAgg returns counts of hasBuy (buyDays) and hasSell (sellDays), but these
  // overlap on mixed days. Derive action days from the map:
  const actionOrHold = catAgg.buyDays + catAgg.sellDays - catAgg.mixedDays /* if available */
                       + catAgg.holdDays;
  // Simpler: pass unionCount computed at the call site, or compute from catMap directly.
  // See derived helpers below.
  ...
}
```

To avoid ambiguity, `computeTimeInMarket` takes `catMap` directly:

```javascript
function computeTimeInMarket(catMap) {
  let inMarket = 0, flat = 0, total = 0;
  for (const { hasBuy, hasSell, isHold } of catMap.values()) {
    total++;
    if (hasBuy || hasSell || isHold) inMarket++;
    else flat++;
  }
  const pct = total ? (inMarket / total) * 100 : null;
  return { pct, inMarket, flat, total };
}
```

### 9. Average Hold Duration — `computeAverageHoldDuration(positions, start, end)` (JS)

```javascript
function computeAverageHoldDuration(positions, start, end) {
  // Closed positions whose close_date falls within [start, end]
  const closed = positions.filter(p => {
    const cd = (p.close_date || '').slice(0, 10);
    return p.status === 'closed' && cd >= start && cd <= end;
  });
  if (closed.length === 0) return { overall: null, byAssetType: {} };

  const daysBetween = (a, b) => {
    const ms = new Date(b + 'T00:00:00') - new Date(a + 'T00:00:00');
    return Math.max(0, Math.round(ms / 86400000));
  };

  let sum = 0;
  const byType = {};
  for (const p of closed) {
    const od = (p.open_date || '').slice(0,10);
    const cd = (p.close_date || '').slice(0,10);
    const d = daysBetween(od, cd);
    sum += d;
    const at = p.asset_type || 'unknown';
    (byType[at] = byType[at] || { sum:0, n:0 });
    byType[at].sum += d;
    byType[at].n++;
  }
  const overall = sum / closed.length;
  const byAssetType = {};
  for (const [k,v] of Object.entries(byType)) byAssetType[k] = v.sum / v.n;
  return { overall, byAssetType, totalClosed: closed.length };
}
```

### 10. Action vs Hold Breakdown — `computeActionVsHoldBreakdown(deltas, catMap)` (JS)

```javascript
function computeActionVsHoldBreakdown(deltas, catMap) {
  // Partition each trading day into one of: Buy_Day, Sell_Day, Mixed_Day, Hold_Day, Flat_Day
  // Sum and count per category.
  const buckets = {
    action:  { sum: 0, n: 0 },
    buy:     { sum: 0, n: 0 },   // hasBuy && !hasSell
    sell:    { sum: 0, n: 0 },   // hasSell && !hasBuy
    mixed:   { sum: 0, n: 0 },   // hasBuy && hasSell
    hold:    { sum: 0, n: 0 },   // isHold
    flat:    { sum: 0, n: 0 },   // !hasBuy && !hasSell && !isHold
  };
  for (const d of deltas) {
    const cat = catMap.get(d.date);
    if (!cat) continue;
    const delta = d.delta;
    if (cat.hasBuy && cat.hasSell) {
      buckets.mixed.sum += delta; buckets.mixed.n++;
      buckets.action.sum += delta; buckets.action.n++;
    } else if (cat.hasBuy) {
      buckets.buy.sum += delta; buckets.buy.n++;
      buckets.action.sum += delta; buckets.action.n++;
    } else if (cat.hasSell) {
      buckets.sell.sum += delta; buckets.sell.n++;
      buckets.action.sum += delta; buckets.action.n++;
    } else if (cat.isHold) {
      buckets.hold.sum += delta; buckets.hold.n++;
    } else {
      buckets.flat.sum += delta; buckets.flat.n++;
    }
  }
  const avg = b => b.n ? b.sum / b.n : null;
  return {
    action: { total: buckets.action.sum, avg: avg(buckets.action), count: buckets.action.n },
    buy:    { total: buckets.buy.sum,    avg: avg(buckets.buy),    count: buckets.buy.n },
    sell:   { total: buckets.sell.sum,   avg: avg(buckets.sell),   count: buckets.sell.n },
    mixed:  { total: buckets.mixed.sum,  avg: avg(buckets.mixed),  count: buckets.mixed.n },
    hold:   { total: buckets.hold.sum,   avg: avg(buckets.hold),   count: buckets.hold.n },
    flat:   { total: buckets.flat.sum,   avg: avg(buckets.flat),   count: buckets.flat.n },
  };
}
```

### 11. Rollups — `computeRollups(deltas, catMap, grouping)` (JS)

```javascript
function computeRollups(deltas, catMap, grouping) {
  // grouping: 'week' | 'month' | 'quarter'
  // Returns: [{ label, periodStart, periodEnd, totalPnl, trades, actionDays, holdDays, winRate }]
  const bucketMap = new Map();  // key → { deltas: [], rangeStart, rangeEnd }

  for (const d of deltas) {
    const key = bucketKey(d.date, grouping);
    if (!bucketMap.has(key)) bucketMap.set(key, { deltas: [], catCounts: {action:0, hold:0, flat:0}, wins:0, total:0 });
    const bucket = bucketMap.get(key);
    bucket.deltas.push(d);
    const cat = catMap.get(d.date) || {};
    if (cat.hasBuy || cat.hasSell) bucket.catCounts.action++;
    else if (cat.isHold)            bucket.catCounts.hold++;
    else                            bucket.catCounts.flat++;
    bucket.total++;
    if (d.delta > 0) bucket.wins++;
  }

  const rows = [];
  for (const [key, b] of bucketMap.entries()) {
    const totalPnl = b.deltas.reduce((s,x) => s + x.delta, 0);
    rows.push({
      label: formatBucketLabel(key, grouping),
      key,
      totalPnl,
      trades: countTradesForDeltas(b.deltas),    // from filtered positions
      actionDays: b.catCounts.action,
      holdDays:   b.catCounts.hold,
      tradingDays: b.total,
      winRate: b.total ? b.wins / b.total : null,
    });
  }

  // Sort reverse chronological
  rows.sort((a,b) => b.key.localeCompare(a.key));
  return rows;
}
```

**`bucketKey(dateStr, grouping)`**:
- `week`: ISO week → `YYYY-Www` (e.g., `2025-W10`). Uses standard ISO week calculation.
- `month`: `YYYY-MM`
- `quarter`: `YYYY-Qn` where n = Math.floor(month/3) + 1

**`formatBucketLabel(key, grouping)`**:
- `week`: `"Mar 3–7"` (Mon–Fri range) or `"Week 10, 2025"` as fallback
- `month`: `"March 2025"`
- `quarter`: `"Q1 2025"`

**Footer row**: Aggregate all rows — `totalPnl = Σ rows.totalPnl`, `trades = Σ rows.trades`, `actionDays = Σ rows.actionDays`, etc. Win rate in footer = `Σ wins / Σ tradingDays`.

### 12. Calendar Heatmap Enhancement — `computeHeatmapIntensity(deltas)` (JS)

```javascript
function computeHeatmapIntensity(dailyDeltaMap) {
  // dailyDeltaMap: Map<date, delta>  (derived from computeDailyDeltas output for the displayed month)
  // Returns: Map<date, { sign: 'pos'|'neg'|'neu', intensity: 0..1, alpha: 0.08..0.45 }>
  let maxAbs = 0;
  for (const v of dailyDeltaMap.values()) if (Math.abs(v) > maxAbs) maxAbs = Math.abs(v);

  const out = new Map();
  for (const [date, delta] of dailyDeltaMap.entries()) {
    if (maxAbs === 0 || Math.abs(delta) < 0.005) {
      out.set(date, { sign: 'neu', intensity: 0, alpha: 0 });
      continue;
    }
    const intensity = Math.abs(delta) / maxAbs;    // 0..1
    const alpha = 0.08 + (0.45 - 0.08) * intensity; // linear map to [0.08, 0.45]
    out.set(date, {
      sign: delta > 0 ? 'pos' : 'neg',
      intensity, alpha
    });
  }
  return out;
}
```

**Integration with `renderCalendar()`**: Instead of setting a fixed class like `.cal-day.green`, the cell rendering now sets an inline background color:

```javascript
const hm = heatmapMap.get(day);
if (hm && hm.sign !== 'neu') {
  const rgb = hm.sign === 'pos' ? '22,163,74' : '220,38,38';
  cell.style.backgroundColor = `rgba(${rgb},${hm.alpha})`;
} else {
  cell.style.backgroundColor = '';  // neutral
}
```

This preserves all existing cell content (day number, P&L value, trade count, category dots) — only the background tint intensity changes. The heatmap enhancement is active for both Calendar View and Analytics View (since the calendar is independent). Requirements 2.1–2.5 apply regardless of which view mode is active; the coloring is applied whenever `renderCalendar()` runs.

### 13. Period Bounds Resolution — `resolvePeriodBounds()` (JS)

Small helper that normalizes the period filter into concrete `[start, end]` dates:

```javascript
function resolvePeriodBounds() {
  if (currentPeriod === 'all') {
    // Walk filtered positions to find min open_date and max of (close_date || today)
    const today = new Date().toISOString().slice(0,10);
    let minStart = today, maxEnd = today;
    for (const p of filtered) {
      const od = (p.open_date || '').slice(0,10);
      const cd = (p.close_date || '').slice(0,10) || today;
      if (od && od < minStart) minStart = od;
      if (cd && cd > maxEnd)   maxEnd = cd;
    }
    return { start: minStart, end: maxEnd };
  }
  return { start: currentFrom, end: currentTo };  // existing period filter state
}
```

### 14. Rendering Sub-Functions

**`renderKeyMetrics(data)`** — 2×3 grid of metric cards:

```
┌────────────────────┬────────────────────┐
│ SHARPE RATIO       │ MAX DRAWDOWN       │
│ 1.24               │ -$1,250 (-8.5%)    │
│ 47 days / √252     │ Mar 12 → Mar 28    │
├────────────────────┼────────────────────┤
│ WIN RATE           │ TIME IN MARKET     │
│ 62.5% (20/32)      │ 73.2%  (41/56)     │
│ PF: 1.85           │ Flat: 15 days      │
├────────────────────┼────────────────────┤
│ AVG HOLD DURATION  │ TOTAL P&L          │
│ 12.4 days          │ +$3,420.50         │
│ Stocks: 14 / MF: 8 │                    │
└────────────────────┴────────────────────┘
```

Each card uses the existing `.stat-cell` pattern (label + value + sub).

**`renderActionVsHold(data)`** — grid of category comparison cards:

```
┌─────────────────┬─────────────────┐
│ ACTION DAYS     │ HOLD DAYS       │
│ +$1,240 (32)    │ +$2,180 (24)    │
│ Avg: +$38.75    │ Avg: +$90.83    │
├─────────────────┼─────────────────┤
│ Buy Days   (12) │ Sell Days  (8)  │
│ +$420 / Avg $35 │ +$680 / Avg $85 │
├─────────────────┴─────────────────┤
│ Mixed Days (12)                   │
│ +$140 / Avg $11.67                │
└───────────────────────────────────┘
```

**`renderRollupTable(selector, title, rows)`** — standard HTML table:

```html
<h4>{title} Rollup</h4>
<table class="rollup-table">
  <thead>
    <tr><th>Period</th><th class="num">P&L</th><th class="num">Trades</th>
        <th class="num">Action Days</th><th class="num">Hold Days</th><th class="num">Win %</th></tr>
  </thead>
  <tbody>
    <!-- rows -->
  </tbody>
  <tfoot>
    <tr class="total-row">
      <td>Total</td>
      <td class="num">...aggregate...</td>
      ...
    </tr>
  </tfoot>
</table>
```

Total P&L cells wrapped in `.badge-pos`/`.badge-neg`/`.badge-neu` (existing classes).

## Data Models

### No New Database Tables or Server Endpoints

This feature is entirely frontend. All data comes from:
- `data.js` (positions, trades, `equity_curve`, `pnl_by_date`, `pnl_by_dow` loaded on page load)
- `historicalPriceCache` (populated by Phase 1's `fetchHistoricalPrices()`)
- `livePrices` (populated by Phase 1's `fetchAllOpenPrices()`)

### Frontend In-Memory State (new)

```javascript
// Analytics collapsed section state (persisted in localStorage)
let analyticsCollapseState = {
  'key-metrics': false,
  'action-hold': false,
  'rollups':     false,
};
```

No other new state is required. Metrics are recomputed on every `applyFilters()` call — they are pure functions of `filtered`, the period bounds, and cached prices, so caching would add complexity without meaningful benefit.

### Computed Data Structures (ephemeral, per render)

**PeriodEquityCurveRow**:
```javascript
{ date: "2025-03-15", equity: 1420.50, dayStartEquity: 1380.00 }
```

**SharpeResult**:
```javascript
{ value: 1.24, reason: null, sampleSize: 47 }
// or: { value: null, reason: 'insufficient data' }
```

**DrawdownResult**:
```javascript
{ amount: -1250.00, percent: -8.5, peakDate: "2025-03-12", troughDate: "2025-03-28" }
// or: { value: null, reason: 'insufficient data' }
```

**WinStats**:
```javascript
{ winRate: 0.625, totalClosed: 32, winners: 20, losers: 12,
  avgWin: 150.00, avgLoss: -85.00, profitFactor: 1.85,
  grossProfit: 3000.00, grossLoss: 1020.00 }
```

**ActionVsHoldBreakdown**:
```javascript
{
  action: { total: 1240.00, avg: 38.75, count: 32 },
  buy:    { total: 420.00,  avg: 35.00, count: 12 },
  sell:   { total: 680.00,  avg: 85.00, count: 8 },
  mixed:  { total: 140.00,  avg: 11.67, count: 12 },
  hold:   { total: 2180.00, avg: 90.83, count: 24 },
  flat:   { total: 0,       avg: 0,     count: 15 }
}
```

**RollupRow**:
```javascript
{ label: "March 2025", key: "2025-03", totalPnl: 1420.50,
  trades: 18, actionDays: 12, holdDays: 10, tradingDays: 22, winRate: 0.636 }
```

**HeatmapIntensity** (per-day):
```javascript
{ sign: 'pos' | 'neg' | 'neu', intensity: 0..1, alpha: 0..0.45 }
```

### Reused Phase 1/2/3 Interfaces

| Function / Data | Used For |
|---|---|
| `fetchHistoricalPrices(symbols, dates)` | Fetching period's prices (cache-through) |
| `getPrice(symbol, date, ...)` | Price lookups in `computeDailyDeltas` |
| `computeDailyDeltas(positions, start, end, ...)` | Daily P&L + delta series for all metrics |
| `categorizeDays(positions, start, end)` | Aggregate buy/sell/hold day counts |
| `categorizeDaysMap(positions, start, end)` | Per-day category for action-vs-hold bucketing |
| `getTradingDaysInRange(start, end)` | Total trading day count for TIM percentage |
| `historicalPriceCache` / `livePrices` | Shared in-memory price caches |
| `DATA.equity_curve` | Full-range equity series |
| `DATA.pnl_by_dow` | Reference only — recomputed for period-specific views |
| `filtered` | Global state: positions matching all active filters |
| `currentPeriod`, `currentFrom`, `currentTo` | Existing period filter state |

<!-- Correctness Properties section follows below — populated after prework analysis -->


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Action-vs-Hold bucketing partition and aggregation

*For any* set of daily delta entries `[{date, delta}]` and any `categorizeDaysMap` result covering the same dates, `computeActionVsHoldBreakdown` SHALL partition every trading day into exactly one of the five buckets {buy, sell, mixed, hold, flat} such that:
- `buy` count = days where `hasBuy && !hasSell`
- `sell` count = days where `hasSell && !hasBuy`
- `mixed` count = days where `hasBuy && hasSell`
- `hold` count = days where `!hasBuy && !hasSell && isHold`
- `flat` count = days where `!hasBuy && !hasSell && !isHold`
- `action` count = `buy + sell + mixed`
- The sum of all five bucket totals equals the sum of all input deltas
- For any non-empty bucket, `avg = total / count`; for empty buckets, `avg` is null

**Validates: Requirements 1.3, 1.4, 1.5, 1.6**

### Property 2: Heatmap intensity formula and alpha mapping

*For any* map of daily deltas for a displayed month with maximum absolute value `M = max(|delta|)`, `computeHeatmapIntensity` SHALL produce, for each day:
- `intensity = |delta| / M` when `M > 0` and `|delta| >= 0.005`, otherwise `intensity = 0`
- `alpha = 0.08 + (0.45 - 0.08) × intensity` when `intensity > 0`, otherwise `alpha = 0`
- `sign = 'pos'` when `delta > 0`, `'neg'` when `delta < 0`, `'neu'` otherwise
- `alpha` SHALL always be in `[0, 0.45]`

**Validates: Requirements 2.1, 2.2, 2.3, 2.4**

### Property 3: Generalized rollup bucketing and aggregation

*For any* grouping ∈ {week, month, quarter}, any set of daily delta entries, and any categorizeDaysMap covering the same dates, `computeRollups(deltas, catMap, grouping)` SHALL produce a set of rollup rows such that:
- Every input date appears in exactly one bucket
- Each row's `totalPnl` equals the sum of deltas for dates assigned to that bucket
- Each row's `actionDays` equals the count of dates in that bucket with `hasBuy || hasSell`
- Each row's `holdDays` equals the count of dates in that bucket with `isHold && !hasBuy && !hasSell`
- Each row's `tradingDays` equals the total count of dates assigned to that bucket
- Each row's `winRate` equals `count(delta > 0) / tradingDays` when `tradingDays > 0`, else null
- Rows are sorted in descending order by bucket key (most recent first)
- The footer aggregate for any numeric column equals the sum of that column across all rows

**Validates: Requirements 3.1, 3.2, 3.4, 3.5, 4.1, 4.2, 4.4, 4.5, 5.1, 5.2, 5.4, 5.5**

### Property 4: Sharpe ratio formula

*For any* sequence of daily deltas paired with dayStartEquity values, `computeSharpeRatio` SHALL:
- Compute `dailyReturn[i] = delta[i] / dayStartEquity[i]` for each day where `dayStartEquity[i] > 0`
- Exclude days where `dayStartEquity <= 0` from the returns array
- Return `value = null` when fewer than 2 valid returns exist or when the sample standard deviation is zero
- Otherwise return `value = (mean(returns) / stddev(returns)) × sqrt(252)` where `stddev` is computed with Bessel's correction (n−1 divisor)

**Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5**

### Property 5: Max drawdown algorithm correctness

*For any* equity curve `[{date, equity}]` with at least two data points, `computeMaxDrawdown` SHALL return:
- `amount = -max(peak_equity - trough_equity)` over all valid `(peak_date, trough_date)` pairs where `peak_date <= trough_date` and `peak_equity` is the running maximum up to `peak_date`
- `percent = (amount / peak_equity_at_worst_drawdown) × 100`
- `peakDate` = the date at which the running maximum preceding the worst drawdown was established
- `troughDate` = the date of the lowest equity during the worst drawdown
- `amount = 0` when the equity curve is monotonically non-decreasing
- `value = null` when the equity curve has fewer than 2 data points

**Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6**

### Property 6: Win rate and trade statistics

*For any* set of positions filtered to those closed within a period, `computeWinRate` SHALL return:
- `winRate = count(realized_pnl > 0) / totalClosed` when `totalClosed > 0`, else null
- `winners + losers <= totalClosed` (zero-P&L closes are counted in neither)
- `avgWin = sum(winner pnl) / winners.length` when `winners > 0`, else null
- `avgLoss = -sum(|loser pnl|) / losers.length` when `losers > 0`, else null
- `profitFactor = grossProfit / grossLoss` when `grossLoss > 0`, else null or Infinity
- `grossProfit = sum(realized_pnl for positions with pnl > 0)`
- `grossLoss = |sum(realized_pnl for positions with pnl < 0)|`

**Validates: Requirements 8.1, 8.3, 8.4**

### Property 7: Win rate by day of week

*For any* set of daily deltas with known dates, `computeWinRateByDow` SHALL produce, for each weekday (Mon–Fri):
- `winRate[dow] = count(deltas where day-of-week(date) == dow AND delta > 0) / count(deltas where day-of-week(date) == dow)` when the denominator is positive
- `winRate[dow] = null` when no deltas have that day of week

**Validates: Requirements 8.2**

### Property 8: Time-in-market ratio and category identity

*For any* `categorizeDaysMap` result, `computeTimeInMarket` SHALL return:
- `total` = count of all entries in the map (equal to the number of trading days in the period)
- `inMarket` = count of entries where `hasBuy || hasSell || isHold` (days with any exposure)
- `flat` = count of entries where `!hasBuy && !hasSell && !isHold`
- `inMarket + flat == total` (identity — every day is either in-market or flat)
- `pct = (inMarket / total) × 100` when `total > 0`, else null

**Validates: Requirements 9.1, 9.6**

### Property 9: Average hold duration

*For any* set of positions filtered to those closed within a period, `computeAverageHoldDuration` SHALL return:
- `overall = sum(close_date - open_date in days) / totalClosed` when `totalClosed > 0`, else null
- For each asset type `t` present in the set: `byAssetType[t] = sum(durations for positions with asset_type == t) / count(positions with asset_type == t)`
- All per-asset-type averages are non-negative (close_date >= open_date is enforced by the data model)

**Validates: Requirements 9.2, 9.3, 9.4**

## Error Handling

### Missing or Insufficient Data

| Scenario | Behavior |
|---|---|
| Period has fewer than 2 trading days with valid dayStartEquity | Sharpe displayed as "N/A" |
| All daily returns in period are identical (zero variance) | Sharpe displayed as "N/A" |
| Period has fewer than 2 equity curve points | Max drawdown displayed as "N/A" |
| Period contains zero closed positions | Win rate, profit factor, avg win/loss, and average hold duration all show "N/A" |
| Period contains zero trading days (unlikely but possible with narrow custom range) | All metrics show "N/A"; time-in-market shows 0% |
| Historical prices unavailable for a symbol during period | `computeDailyDeltas` marks affected days as price-unavailable; those days contribute zero to unrealized delta (matching Phase 1 behavior) |
| `DATA.equity_curve` is empty or missing | Fall back to period-scoped equity curve from `computeDailyDeltas` |

### Rollup Edge Cases

| Scenario | Behavior |
|---|---|
| Period spans a partial week/month/quarter at the boundaries | The partial bucket appears with only the in-period dates; tradingDays count reflects only those dates |
| Bucket contains zero trading days | Bucket is omitted from the rollup (not rendered as an empty row) |
| Win rate denominator is zero within a bucket | Cell displays "—" |

### Heatmap Edge Cases

| Scenario | Behavior |
|---|---|
| All daily deltas in displayed month are zero | All cells render with neutral (no heatmap tint) |
| Month contains only a single non-zero delta | That day gets `alpha = 0.45`; all others get `alpha = 0` |
| Negative and positive deltas mixed | Each cell uses its own sign's color (green or red) at the computed alpha |

### View Toggle Edge Cases

| Scenario | Behavior |
|---|---|
| User switches to Analytics view while prices still loading | Panel shows a loading spinner until `fetchHistoricalPrices` completes |
| User switches views rapidly | Only the last requested render executes; earlier renders are superseded |
| `filtered` is empty after applying filters | All metrics show "N/A"; rollup tables show "No data" rows; heatmap has nothing to color |
| Period changes from Full Range to a specific window (or vice versa) | Analytics re-runs with appropriate equity curve source; collapsible section state is preserved |

### Section Collapse State

| Scenario | Behavior |
|---|---|
| User collapses a section, then switches views and returns | Collapsed state persists within the session (stored in `analyticsCollapseState`) |
| User reloads the page | Collapsed state may be persisted to localStorage (optional; if not persisted, defaults to all sections expanded) |

## Testing Strategy

### Property-Based Tests

Property-based testing is appropriate for this feature because the metric computations (Sharpe ratio, max drawdown, win rate, time-in-market, average hold duration, rollup aggregation, action-vs-hold bucketing, heatmap intensity) are all pure mathematical functions over well-defined input spaces. Input variation meaningfully reveals edge cases: unusual return distributions, monotonic vs. volatile equity curves, sparse vs. dense trade days, boundary dates across week/month/quarter transitions, and mixed asset types.

**Library**: Since the project is vanilla JS with no build tools or npm, property tests use a minimal test harness with `Math.random()`-based generators and fixed seeds for reproducibility. Tests run in Node.js or a browser console. This matches the convention established in Phase 2 (`calendar-view`).

**Configuration**: Minimum 100 iterations per property test.

**Tag format**: `Feature: performance-analytics, Property {N}: {title}`

| Property | Test Target | Generator Strategy |
|---|---|---|
| 1: Action-vs-Hold bucketing | `computeActionVsHoldBreakdown` | Random daily delta arrays and random category maps covering same dates |
| 2: Heatmap intensity formula | `computeHeatmapIntensity` | Random daily delta maps of varying size and magnitude, including all-zero case |
| 3: Rollup bucketing | `computeRollups` with each grouping | Random date ranges spanning week/month/quarter boundaries, with random deltas and category maps |
| 4: Sharpe ratio formula | `computeSharpeRatio` | Random daily delta arrays paired with random dayStartEquity sequences, including zero/negative baselines |
| 5: Max drawdown algorithm | `computeMaxDrawdown` | Random equity curves including monotonic increases, monotonic decreases, and volatile patterns |
| 6: Win rate and trade statistics | `computeWinRate` | Random sets of closed positions with varying realized_pnl distributions |
| 7: Win rate by day of week | `computeWinRateByDow` | Random daily delta arrays with dates spanning full weeks |
| 8: Time-in-market identity | `computeTimeInMarket` | Random category maps with varied hasBuy/hasSell/isHold distributions |
| 9: Average hold duration | `computeAverageHoldDuration` | Random position sets with varied open/close dates and mixed asset types |

### Unit Tests (Example-Based)

| Test | Validates |
|---|---|
| Analytics button added to view toggle | Req 10.1 |
| Clicking Analytics hides Table and Calendar, shows Analytics Panel | Req 10.2 |
| Analytics Panel contains three collapsible sections with correct headers | Req 10.3 |
| Section header click toggles `.collapsed` class | Req 10.3 |
| Period label displays current period's date range | Req 10.5 |
| Full Range period resolves to min(open_date) .. today | Req 10.6 |
| Filter change triggers `renderAnalytics()` re-run | Req 10.4 |
| Sharpe displays "N/A" when fewer than 2 valid returns | Req 6.4 |
| Sharpe displays "N/A" when stdev is zero | Req 6.5 |
| Sharpe rounds to 2 decimal places | Req 6.6 |
| Max drawdown displays "$0.00 (0.0%)" when monotonic | Req 7.5 |
| Max drawdown displays "N/A" with fewer than 2 data points | Req 7.6 |
| Max drawdown displays peak date → trough date range | Req 7.4 |
| Win rate color: green > 50%, red < 50%, gray == 50% | Req 8.5 |
| Average hold duration broken down by asset type when multiple present | Req 9.3 |
| Time-in-market shows total trading days alongside percentage | Req 9.5 |
| Rollup total P&L colored green/red/gray by sign | Req 3.3, 4.3, 5.3 |
| Empty category displays "—" for average and total | Req 1.8 |
| Calendar heatmap preserves existing cell content (day num, P&L, dots) | Req 2.5 |
| Day-type comparison section renders Buy/Sell/Mixed subdivisions | Req 1.2 |

### Integration Tests

| Test | Validates |
|---|---|
| Analytics view uses same `filtered` set as Table and Calendar | Req 10.4, 11.1 |
| `fetchHistoricalPrices()` is not called twice for same symbol+date during view switches | Req 11.6 |
| Full Range uses `DATA.equity_curve` for Sharpe/drawdown computation | Req 11.3 |
| Specific period uses `computeDailyDeltas` output for equity curve | Req 11.4 |
| Full Range uses `DATA.pnl_by_dow` for DOW win rate | Req 11.5 |
| `computeDailyDeltas` is called once per render (not per-metric) | Req 11.1 |
| `categorizeDays` and `categorizeDaysMap` are called from the analytics pipeline | Req 11.2 |
| Heatmap intensity applied when calendar renders (Phase 2 integration) | Req 2.1–2.4 |
