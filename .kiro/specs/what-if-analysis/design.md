# Design Document: What-If Strategy Analysis

## Overview

Phase 9 adds a fourth top-level view — **What-If** — alongside Table, Calendar, and Analytics. It answers *"What would my P&L have looked like if I'd applied rule X to my actual trades?"* The V1 rule is a **Trailing Stop-Loss (TSL)** parameterized by `%` or `$` off the running daily-close peak. Users can stack multiple strategy columns next to the Actual baseline and visualize each column's equity curve on a shared chart.

The feature is **pure frontend**. Zero schema changes, zero new backend endpoints. It consumes the OHLCV data already cached in `daily_prices` (Phase 7), the existing `/api/history/{symbol}?from=&to=` route, and the positions list already in memory (`DATA.positions` / `filtered`). Strategy implementations live in a **registry object**; adding HODL, Take-Profit, Bracket, or Time-Exit later is a drop-in without touching the simulation core or rendering code.

This phase also ships a **prerequisite side-fix** to the Analytics Benchmark chart (`#an-equity-canvas`): currently the canvas has no bounded height, so it stretches to whatever Chart.js decides based on the viewport, often making it unreadable. The fix caps its rendered height to 200–360px via `maintainAspectRatio: false` plus a CSS `height` on the wrapping element. This fix ships as a **standalone commit first**, before any What-If code, so it can be validated independently and because it improves an existing feature regardless of Phase 9.

### Key Design Decisions

1. **Fourth view mode, same switcher pattern as Analytics** — reuses `currentView` state, `applyFilters()` branching, and the existing `.view-btn` segmented control styling. No new routing, no new global state primitives.
2. **Zero new endpoints** — the simulator fetches OHLC via the existing `GET /api/history/{SYMBOL}?from=&to=` route. All computation is browser-side, mirroring the Phase 10 benchmark architecture.
3. **Strategy registry object, not class hierarchy** — a plain JS object keyed by `strategy_id`. Each value is `{label, paramSchema, simulate()}`. Keeps the surface inspectable from DevTools and consistent with the rest of the codebase (no classes anywhere else).
4. **Per-position simulation, per-column aggregation** — the simulator processes positions one at a time, producing per-position `{exitDate, exitPrice, pnl, triggered}` records. Metrics and equity series are aggregated downstream. Keeps the inner loop trivially testable.
5. **Use `daily_low` for trigger detection, `daily_close` for peak tracking** — gap-downs through the stop are realistic; peaks should match how most retail TSLs are set (on close). Hybrid approach unlocked by Phase 7's full OHLC cache.
6. **Fill price `min(open, trigger_price)`** — conservative handling of gap-downs. A stock that opens below the stop level fills at the open, not at the theoretical trigger. Matches real market behavior.
7. **Reuse existing Chart.js instance pattern** — model the What-If equity chart after Phase 10's `#an-equity-canvas` logic: one `Chart` object, `destroy()` and rebuild on column changes, `maintainAspectRatio: false` with a height-capped wrapper.
8. **Single-file implementation** — everything in `dashboard.html`. Consistent with project convention.
9. **Benchmark chart fix as standalone commit** — decouples a pre-existing UX bug from the new Phase 9 surface. The fix is 3 lines of CSS + 1 line of Chart.js options; shipping it first leaves a clean, reviewable commit.

## Architecture

### System Flow

```mermaid
sequenceDiagram
    participant User
    participant Toggle as View Toggle
    participant WIV as What-If View
    participant Registry as STRATEGIES
    participant Engine as simulateColumn()
    participant OHLC as ohlcSeriesCache
    participant API as /api/history/{sym}
    participant Chart as Chart.js

    User->>Toggle: Click "What-If"
    Toggle->>WIV: currentView='whatif'; show #whatif-wrap
    WIV->>WIV: ensureActualBaselineColumn()
    WIV->>Engine: simulateColumn('actual_baseline', {}, filtered, {})
    Engine-->>WIV: {metrics, equitySeries, positions}
    WIV->>WIV: renderResultsTable(columns)
    WIV->>Chart: renderWhatIfEquityChart(columns)

    User->>WIV: Click "Add strategy" → TSL 8%
    WIV->>Registry: STRATEGIES['trailing_stop_loss']
    WIV->>WIV: addColumn('trailing_stop_loss', {mode:'%', value:8})
    WIV->>OHLC: getOhlcForSymbols(unique_symbols, bounds)
    OHLC->>API: GET /api/history/AAPL?from=&to=  (for each new symbol)
    API-->>OHLC: [{date, open_price, high_price, low_price, close_price}]
    WIV->>Engine: simulateColumn('trailing_stop_loss', params, filtered, ohlcCache)
    Engine->>Engine: For each position → walk OHLC → track peak → detect trigger
    Engine-->>WIV: {metrics, equitySeries, positions}
    WIV->>WIV: renderResultsTable(columns)
    WIV->>Chart: updateWhatIfEquityChart(columns)

    User->>WIV: Click column ✕
    WIV->>WIV: removeColumn(columnId)
    WIV->>WIV: renderResultsTable(columns)
    WIV->>Chart: updateWhatIfEquityChart(columns)
```

### Modified Components

| Component | Changes |
|---|---|
| `dashboard.html` — HTML | Fourth view-toggle button; new `#whatif-wrap` container with Full_Range toggle, Add_Strategy control, `#whatif-results-table`, `#whatif-equity-canvas`; 🎯 button additions in Explore Panel and Day Exploration cards |
| `dashboard.html` — CSS | `.whatif-wrap`, `.whatif-controls`, `.whatif-col-header`, `.whatif-col-remove`, `.whatif-col-edit`, `.whatif-delta-indicator`, `.whatif-chart-wrap`, small-sample banner styling; **benchmark-chart-wrap height cap** (prerequisite fix) |
| `dashboard.html` — JS | `STRATEGIES` registry, `simulateColumn()`, `simulateTrailingStopLoss()`, `simulateActualBaseline()`, `getOhlcForSymbols()`, `computeColumnMetrics()`, `buildColumnEquitySeries()`, `renderWhatIfView()`, `renderResultsTable()`, `renderWhatIfEquityChart()`, `addColumn()`, `removeColumn()`, `editColumnParams()`, `onWhatIfSymbolShortcut()`, one-line addition to `applyFilters()` branch, constant updates to Analytics Benchmark chart options |
| `docs/*` | CHANGELOG, ARCHITECTURE, HANDOFF, BACKLOG, KNOWN_ISSUES updates |

### What Does NOT Change

- `server.py` — no new routes.
- `src/db.py` — no schema changes; `daily_prices` already has OHLC.
- `data.js` generation — no new fields.
- Phase 1/2/3/4/7/10 compute functions — reused.
- Table, Calendar, Analytics views — untouched except for the (independent) benchmark-chart height cap.

## Components and Interfaces

### 0. Prerequisite: Benchmark Chart Height Fix

**Diagnosis.** The current Analytics Benchmark chart (`#an-equity-canvas`) is instantiated with `options.maintainAspectRatio: false` but its parent `.bench-chart-wrap` has no `height` or `max-height`. Chart.js then sizes the canvas to fill the available vertical space, which on a tall viewport produces a 600–900px chart that dwarfs everything else in Analytics.

**Fix (3 lines CSS + 1 JS attribute ensure, zero logic changes):**

```css
/* dashboard.html — existing CSS block for .bench-chart-wrap */
.bench-chart-wrap {
  margin-top: 14px;
  height: 280px;         /* NEW — between 200 and 360 per requirement */
  max-height: 360px;     /* NEW — safety cap for future expansion */
}
@media (max-width: 720px) {
  .bench-chart-wrap { height: 220px; }  /* NEW — narrow-viewport scaled */
}
```

Plus, confirm the existing `renderAnalyticsEquityChart()` has `maintainAspectRatio: false` (it already does per Phase 10 design). No JS changes required if that's the case. If missing, add it.

**Commit strategy.** Ships as a **standalone commit** before Phase 9 work:

```
fix: cap Analytics benchmark chart height for usable sizing

The Benchmark chart rendered at an unbounded height because the
wrapping .bench-chart-wrap had no CSS height constraint, causing
Chart.js to fill the viewport. Cap at 280px (220px on narrow).
```

This is Task 1 in the implementation plan and must land before any What-If code.

### 1. Strategy Registry

A plain JS object in `dashboard.html`. Each entry follows the schema below:

```javascript
const STRATEGIES = {
  actual_baseline: {
    label: 'Actual',
    paramSchema: [],
    simulate: simulateActualBaseline,
  },
  trailing_stop_loss: {
    label: 'Trailing Stop-Loss',
    paramSchema: [
      { name: 'mode',  label: 'Mode',  type: 'select', default: '%', options: ['%', '$'] },
      { name: 'value', label: 'Value', type: 'number', default: 8,   min: 0.1, max: 50, step: 0.5 },
    ],
    simulate: simulateTrailingStopLoss,
  },
};
```

**Rationale:** paramSchema is declarative so the form can be auto-generated, and new strategies plug in by adding an entry. `actual_baseline` is in the registry with empty paramSchema so the column is treated uniformly by the rendering pipeline — the renderer never special-cases baseline except to disable the ✕ button.

### 2. Simulation Engine Contract

```typescript
simulateColumn(
  strategy_id: string,
  params: Object,                       // e.g., {mode: '%', value: 8}
  positions: Array<Position>,           // the filtered set
  ohlcCache: Map<string, Array<OhlcRow>> // symbol → daily rows sorted ascending
): SimulationEnvelope
```

**SimulationEnvelope:**
```typescript
{
  columnId: string;          // unique per column instance, e.g., 'tsl_pct_8_0'
  strategy_id: string;
  params: Object;
  label: string;             // e.g., 'TSL 8%'
  positions: Array<{
    id: number;
    symbol: string;
    openDate: string;
    exitDate: string;
    exitPrice: number;
    pnl: number;
    triggered: boolean;
    passThrough: boolean;    // true when OHLC was insufficient
  }>;
  metrics: {
    totalPnl: number;
    winRate: number | null;     // wins / total_closed-equivalent
    maxDrawdown: { amount: number; percent: number; peakDate: string | null; troughDate: string | null } | null;
    triggeredCount: number;     // 0 for actual_baseline
    avgHoldDays: number | null;
  };
  equitySeries: Array<{ date: string; equity: number }>;  // cumulative pnl by date
}
```

**Dispatch inside `simulateColumn`:**
```javascript
function simulateColumn(strategy_id, params, positions, ohlcCache) {
  const entry = STRATEGIES[strategy_id];
  if (!entry) throw new Error('Unknown strategy: ' + strategy_id);
  const positionResults = entry.simulate(positions, params, ohlcCache);
  const metrics = computeColumnMetrics(positionResults);
  const equitySeries = buildColumnEquitySeries(positionResults);
  return {
    columnId: makeColumnId(strategy_id, params),
    strategy_id,
    params,
    label: formatColumnLabel(strategy_id, params),
    positions: positionResults,
    metrics,
    equitySeries,
  };
}
```

`formatColumnLabel`:
- `actual_baseline` → `'Actual'`
- `trailing_stop_loss` with `{mode:'%', value:8}` → `'TSL 8%'`
- `trailing_stop_loss` with `{mode:'$', value:2.5}` → `'TSL $2.50'`

`makeColumnId` is `strategy_id + '_' + sortedParamsHash` so duplicate-add detection (Req 9.6) is a set membership check.

### 3. `simulateActualBaseline(positions, params, ohlcCache)`

Pure pass-through — reads from the position's own fields. Open positions are marked-to-market using the latest cached close (consistent with the rest of the app):

```javascript
function simulateActualBaseline(positions, _params, _ohlcCache) {
  const today = new Date().toISOString().slice(0, 10);
  return positions.map(p => {
    if (p.status === 'closed') {
      return {
        id: p.id,
        symbol: p.symbol,
        openDate: p.open_date.slice(0, 10),
        exitDate: (p.close_date || '').slice(0, 10),
        exitPrice: +p.close_price || 0,
        pnl: +p.realized_pnl || 0,
        triggered: false,
        passThrough: false,
      };
    }
    // Open position → mark to latest live price or latest cached close
    const latest = resolveLatestPrice(p.symbol);   // reuse livePrices / historicalPriceCache
    const pnl = latest != null
      ? (latest - (+p.avg_cost || 0)) * (+p.quantity || 0)
      : (+p.unrealized_pnl || 0);
    return {
      id: p.id,
      symbol: p.symbol,
      openDate: p.open_date.slice(0, 10),
      exitDate: today,
      exitPrice: latest || 0,
      pnl,
      triggered: false,
      passThrough: false,
    };
  });
}
```

### 4. `simulateTrailingStopLoss(positions, params, ohlcCache)`

The core V1 simulator. One OHLC walk per position:

```javascript
function simulateTrailingStopLoss(positions, params, ohlcCache) {
  const { mode, value } = params;
  if (!(value > 0)) throw new Error('TSL value must be positive');
  const today = new Date().toISOString().slice(0, 10);
  return positions.map(p => {
    // V1: longs only, quantity > 0 required
    const qty = +p.quantity || 0;
    if (qty <= 0) return passThroughRecord(p);

    const sym = p.symbol;
    const openDate = p.open_date.slice(0, 10);
    const closeDate = (p.close_date || '').slice(0, 10) || today;
    const ohlc = ohlcCache.get(sym) || [];
    if (ohlc.length === 0) return passThroughRecord(p);

    // Walk OHLC from openDate onwards (exclusive of openDate itself — open day fills at open_price)
    let peak = +p.open_price || 0;
    let fillDate = null, fillPrice = null;

    for (const row of ohlc) {
      if (row.date <= openDate) continue;
      if (row.date > closeDate) break;

      // Check trigger BEFORE updating peak: use yesterday's peak
      const offset = mode === '%' ? peak * (value / 100) : value;
      const triggerPrice = peak - offset;

      const low = row.low_price;
      const open = row.open_price;
      if (low != null && isFinite(low) && low <= triggerPrice) {
        fillDate = row.date;
        fillPrice = (open != null && isFinite(open)) ? Math.min(open, triggerPrice) : triggerPrice;
        break;
      }
      // Not triggered — update peak if close available
      const cl = row.close_price;
      if (cl != null && isFinite(cl) && cl > peak) peak = cl;
    }

    if (fillDate) {
      const pnl = (fillPrice - (+p.avg_cost || 0)) * qty;
      return {
        id: p.id, symbol: sym, openDate,
        exitDate: fillDate, exitPrice: fillPrice,
        pnl, triggered: true, passThrough: false,
      };
    }
    // No trigger → fall back to Actual Baseline treatment
    return simulateActualBaseline([p], {}, null)[0];
  });
}

function passThroughRecord(p) {
  const base = simulateActualBaseline([p], {}, null)[0];
  base.passThrough = true;
  return base;
}
```

**Edge cases covered:**
- `ohlc` empty → pass-through (Req 4.10, 10.5).
- `low` or `open` NULL on a given day → that day skipped for trigger; peak updates only if close is non-null (Req 4.8, Prop 7).
- No trigger in window → Actual fallback (Req 4.6, 4.7, Prop 4).
- Short positions / zero-quantity → pass-through (Req 4.9).
- Tighter stops trigger earlier given the same peak series (Prop 2).
- `Fill_Price ≤ Trigger_Price` always (Prop 3).

### 5. OHLC Fetching — `getOhlcForSymbols(symbols, bounds)`

Mirrors the Phase 10 `fetchBenchmarkSeries` pattern but keyed per-symbol per page lifetime (not per `from|to` pair, because the TSL walk benefits from having the full symbol history once fetched):

```javascript
const ohlcSeriesCache = new Map();   // symbol → Array<{date, open, high, low, close}>

async function getOhlcForSymbols(symbols, bounds) {
  const need = symbols.filter(s => !ohlcSeriesCache.has(s));
  await Promise.all(need.map(async s => {
    const url = `/api/history/${encodeURIComponent(s)}?from=${bounds.start}&to=${bounds.end}`;
    try {
      const resp = await fetch(url);
      if (!resp.ok) throw new Error('fetch ' + s + ' failed: ' + resp.status);
      const body = await resp.json();
      const rows = (body.prices || body || [])
        .map(r => ({
          date: (r.date || '').slice(0, 10),
          open: +r.open_price,
          high: +r.high_price,
          low:  +r.low_price,
          close:+r.close_price,
        }))
        .filter(r => r.date)
        .sort((a, b) => a.date < b.date ? -1 : a.date > b.date ? 1 : 0);
      ohlcSeriesCache.set(s, rows);
    } catch (e) {
      console.warn('OHLC fetch failed for', s, e);
      ohlcSeriesCache.set(s, []);   // cache empty so we don't retry endlessly
    }
  }));
  // Return a Map adapted to the simulator's field names (low_price etc.)
  const out = new Map();
  for (const s of symbols) {
    const rows = ohlcSeriesCache.get(s) || [];
    out.set(s, rows.map(r => ({
      date: r.date,
      open_price: r.open,
      high_price: r.high,
      low_price:  r.low,
      close_price:r.close,
    })));
  }
  return out;
}
```

**Bounds:** for simplicity, the fetch window is `[earliest open_date across filtered, today]`. This is usually what we'd want anyway and simplifies caching.

### 6. Metrics and Equity Series

**`computeColumnMetrics(positionResults)`:**

```javascript
function computeColumnMetrics(positionResults) {
  const totalPnl = positionResults.reduce((s, r) => s + (r.pnl || 0), 0);
  const closedLike = positionResults.filter(r => r.exitDate);
  const wins = closedLike.filter(r => r.pnl > 0).length;
  const winRate = closedLike.length ? wins / closedLike.length : null;
  const triggeredCount = positionResults.filter(r => r.triggered).length;
  const totalHoldDays = closedLike.reduce((s, r) => s + daysBetween(r.openDate, r.exitDate), 0);
  const avgHoldDays = closedLike.length ? totalHoldDays / closedLike.length : null;
  const maxDrawdown = computeMaxDrawdownFromEquity(buildColumnEquitySeries(positionResults));
  return { totalPnl, winRate, maxDrawdown, triggeredCount, avgHoldDays };
}
```

`computeMaxDrawdownFromEquity` is the same logic as Phase 4's `computeMaxDrawdown()`, reused. Declaring it as a tiny local helper if the existing export isn't accessible — simpler than refactoring Phase 4.

**`buildColumnEquitySeries(positionResults)`:**

```javascript
function buildColumnEquitySeries(positionResults) {
  // Group by exitDate, then cumsum.
  const byDate = new Map();
  for (const r of positionResults) {
    if (!r.exitDate) continue;
    byDate.set(r.exitDate, (byDate.get(r.exitDate) || 0) + (r.pnl || 0));
  }
  const dates = [...byDate.keys()].sort();
  const out = [];
  let cum = 0;
  for (const d of dates) {
    cum += byDate.get(d);
    out.push({ date: d, equity: cum });
  }
  return out;
}
```

**Property 8 check:** `equitySeries[last].equity === metrics.totalPnl` by construction.

### 7. View Container and UI

**HTML skeleton (inserted after `#analytics-wrap`):**

```html
<div id="whatif-wrap" style="display:none;padding:16px;">
  <div class="whatif-controls">
    <button id="whatif-full-range-btn" class="action-btn" data-active="false">Full Range</button>
    <span class="whatif-period-label" id="whatif-period-label"></span>
    <span class="spacer" style="flex:1 1 auto;"></span>
    <div class="whatif-add-strategy">
      <select id="whatif-strategy-select">
        <!-- options populated from STRATEGIES -->
      </select>
      <span id="whatif-param-slot"></span>  <!-- dynamic input fields from paramSchema -->
      <button id="whatif-add-btn" class="action-btn">+ Add strategy</button>
    </div>
  </div>
  <div id="whatif-small-sample-banner" class="whatif-banner" hidden>
    Small sample — interpret carefully
  </div>
  <div id="whatif-results-wrap">
    <table id="whatif-results-table" class="whatif-results-table">
      <!-- rendered dynamically -->
    </table>
  </div>
  <div class="whatif-chart-wrap">
    <div class="whatif-chart-header">
      <span class="whatif-chart-title">Equity Curve — strategies compared</span>
    </div>
    <canvas id="whatif-equity-canvas"></canvas>
  </div>
</div>
```

**CSS sketch:**

```css
.whatif-wrap { padding: 16px; }
.whatif-controls {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 0; border-bottom: 1px solid #2a2a2a;  /* hex literals per cross-device rule */
  flex-wrap: wrap;
}
.whatif-results-table { width: 100%; border-collapse: collapse; }
.whatif-results-table th, .whatif-results-table td {
  border: 1px solid #2a2a2a; padding: 8px 12px; text-align: right;
  font-variant-numeric: tabular-nums;
}
.whatif-results-table th:first-child, .whatif-results-table td:first-child {
  text-align: left; font-weight: 600;
}
.whatif-col-header {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
}
.whatif-col-remove, .whatif-col-edit {
  background: none; border: 0; color: #9ca3af; cursor: pointer; padding: 0 4px;
}
.whatif-col-remove:hover { color: #dc2626; }
.whatif-col-edit:hover { color: #6366f1; }
.whatif-delta-indicator {
  display: block; font-size: 11px; color: #9ca3af; margin-top: 2px;
}
.whatif-delta-indicator.pos { color: #16a34a; }
.whatif-delta-indicator.neg { color: #dc2626; }
.whatif-banner {
  background: #2a2320; border: 1px solid #b45309; border-radius: 6px;
  padding: 8px 12px; margin: 10px 0; font-size: 13px;
}
.whatif-chart-wrap {
  margin-top: 18px;
  height: 280px;         /* mirrors benchmark-chart-wrap post-fix */
  max-height: 360px;
}
@media (max-width: 720px) {
  .whatif-chart-wrap { height: 220px; }
  #whatif-results-wrap { overflow-x: auto; }
}
```

### 8. Rendering — `renderResultsTable(columns)`

```javascript
function renderResultsTable(columns) {
  const table = document.getElementById('whatif-results-table');
  const baseline = columns[0];   // actual_baseline is always at index 0
  const rows = [
    { key: 'totalPnl',       label: 'Total P&L',          fmt: _fmtDollar, delta: true },
    { key: 'winRate',        label: 'Win Rate',           fmt: _fmtPct,    delta: true },
    { key: 'maxDrawdown',    label: 'Max Drawdown',       fmt: _fmtDrawdown, delta: false },
    { key: 'triggeredCount', label: '# Triggered',        fmt: v => v === 0 && columns[0] === /*baseline*/ ? '—' : String(v), delta: false },
    { key: 'avgHoldDays',    label: 'Avg Hold (days)',    fmt: v => v == null ? 'N/A' : v.toFixed(1), delta: false },
  ];
  // Header row
  let html = '<thead><tr><th></th>';
  for (const col of columns) {
    const removable = col.strategy_id !== 'actual_baseline';
    html += `<th>
      <div class="whatif-col-header">
        <span>${escapeHtml(col.label)}</span>
        ${removable ? `<span>
          <button class="whatif-col-edit" data-col="${col.columnId}" title="Edit">✎</button>
          <button class="whatif-col-remove" data-col="${col.columnId}" title="Remove">✕</button>
        </span>` : ''}
      </div>
    </th>`;
  }
  html += '</tr></thead><tbody>';
  // Data rows
  for (const r of rows) {
    html += `<tr><td>${r.label}</td>`;
    for (const col of columns) {
      const value = r.key === 'triggeredCount'
        ? (col.strategy_id === 'actual_baseline' ? '—' : col.metrics.triggeredCount)
        : col.metrics[r.key];
      const formatted = typeof value === 'string' ? value : r.fmt(value);
      let delta = '';
      if (r.delta && col !== baseline) {
        const bv = baseline.metrics[r.key];
        if (typeof bv === 'number' && typeof value === 'number' && bv !== 0) {
          const d = value - bv;
          const cls = d > 0 ? 'pos' : d < 0 ? 'neg' : '';
          delta = `<span class="whatif-delta-indicator ${cls}">${r.key === 'totalPnl' ? _fmtDollar(d, true) : _fmtPct(d, true)}</span>`;
        }
      }
      html += `<td>${formatted}${delta}</td>`;
    }
    html += '</tr>';
  }
  html += '</tbody>';
  table.innerHTML = html;
  wireColumnButtons();  // event delegation
}
```

### 9. Chart — `renderWhatIfEquityChart(columns)`

Mirrors Phase 10's `renderAnalyticsEquityChart` exactly — one Chart instance, destroy+rebuild on update:

```javascript
let _whatIfChart = null;

function renderWhatIfEquityChart(columns) {
  if (!window.Chart) return;
  const canvas = document.getElementById('whatif-equity-canvas');
  if (!canvas) return;
  // Union of all dates across all columns' equitySeries → x-axis labels
  const dateSet = new Set();
  for (const c of columns) for (const pt of c.equitySeries) dateSet.add(pt.date);
  const labels = [...dateSet].sort();

  const colors = ['#6366f1', '#dc2626', '#16a34a', '#f59e0b', '#06b6d4', '#a855f7'];
  const datasets = columns.map((c, i) => {
    const byDate = new Map(c.equitySeries.map(p => [p.date, p.equity]));
    let last = 0;
    const data = labels.map(d => {
      if (byDate.has(d)) last = byDate.get(d);
      return last;
    });
    return {
      label: c.label,
      data,
      borderColor: colors[i % colors.length],
      borderWidth: i === 0 ? 1.75 : 1.25,
      borderDash: i === 0 ? [] : [4, 3],
      fill: false, pointRadius: 0, tension: .25,
    };
  });

  if (_whatIfChart) _whatIfChart.destroy();
  _whatIfChart = new Chart(canvas, {
    type: 'line',
    data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      plugins: {
        legend: { display: true, position: 'bottom', labels: { boxWidth: 12 } },
        tooltip: { enabled: true, mode: 'index', intersect: false },
      },
      scales: { x: { display: false }, y: { display: true } },
    },
  });
}
```

Cross-device note: per-dataset colors are **hex literals**, no `var()` in SVG attributes, satisfying Req 12.1, 12.5.

### 10. Add / Remove / Edit Column Orchestration

```javascript
const whatIfColumns = [];   // ordered, index 0 is always actual_baseline

function addColumn(strategy_id, params) {
  if (whatIfColumns.filter(c => c.strategy_id !== 'actual_baseline').length >= 5) {
    showToast('Limit of 5 strategies reached'); return;
  }
  const newId = makeColumnId(strategy_id, params);
  if (whatIfColumns.some(c => c.columnId === newId)) {
    showToast('Duplicate strategy'); return;
  }
  recomputeAndRender();  // single entry point that fetches OHLC then simulates all columns
}

function removeColumn(columnId) {
  const idx = whatIfColumns.findIndex(c => c.columnId === columnId);
  if (idx <= 0) return;    // never remove baseline
  whatIfColumns.splice(idx, 1);
  renderResultsTable(whatIfColumns);
  renderWhatIfEquityChart(whatIfColumns);
}

async function recomputeAndRender() {
  const bounds = resolveWhatIfBounds();
  const symbols = [...new Set(filtered.map(p => p.symbol))];
  const ohlc = await getOhlcForSymbols(symbols, bounds);
  // Rebuild all columns from scratch — cheap because simulation is per-position and the sets are small
  const specs = whatIfColumns.map(c => ({ strategy_id: c.strategy_id, params: c.params }));
  whatIfColumns.length = 0;
  for (const spec of specs) whatIfColumns.push(simulateColumn(spec.strategy_id, spec.params, filtered, ohlc));
  renderResultsTable(whatIfColumns);
  renderWhatIfEquityChart(whatIfColumns);
  updateSmallSampleBanner(whatIfColumns);
}
```

Edit is `removeColumn(oldId)` followed by `addColumn(strategy_id, newParams)` wrapped in a single `recomputeAndRender()`.

### 11. Full Range Toggle — `resolveWhatIfBounds()`

```javascript
let whatIfFullRange = false;

function resolveWhatIfBounds() {
  if (whatIfFullRange) {
    const today = new Date().toISOString().slice(0, 10);
    let minStart = today;
    for (const p of DATA.positions || []) {
      const od = (p.open_date || '').slice(0, 10);
      if (od && od < minStart) minStart = od;
    }
    return { start: minStart, end: today };
  }
  return resolvePeriodBounds();   // reuse Phase 4 helper
}

document.getElementById('whatif-full-range-btn').addEventListener('click', () => {
  whatIfFullRange = !whatIfFullRange;
  document.getElementById('whatif-full-range-btn').dataset.active = String(whatIfFullRange);
  recomputeAndRender();
});
```

### 12. Per-Symbol Shortcuts

**In Explore Panel, add next to existing buttons:**

```html
<button class="action-btn whatif-symbol-btn" data-sym="${escapeHtml(pos.symbol)}">🎯 What-If this symbol</button>
```

**In Day Exploration symbol cards, add adjacent to 🔍 Explore button:**

```html
<button class="symbol-whatif-btn" data-sym="${escapeHtml(sym)}" title="What-If this symbol">🎯 What-If</button>
```

**Handler (shared):**

```javascript
function onWhatIfSymbolShortcut(sym) {
  currentSymbolFilter = sym;   // reuses existing global symbol filter
  setActiveView('whatif');
  if (whatIfColumns.filter(c => c.strategy_id !== 'actual_baseline').length === 0) {
    whatIfColumns.push({ strategy_id: 'trailing_stop_loss', params: { mode: '%', value: 8 }, _stub: true });
  }
  applyFilters();   // re-runs filtered then recomputeAndRender
}
```

The `_stub` marker is just a placeholder — `recomputeAndRender()` walks the specs and replaces the stub with a real envelope.

### 13. Small-Sample Banner

```javascript
function updateSmallSampleBanner(columns) {
  const banner = document.getElementById('whatif-small-sample-banner');
  const hasSimulated = columns.some(c => c.strategy_id !== 'actual_baseline');
  const sample = columns[0].positions.filter(r => r.exitDate && filtered.some(p => p.id === r.id)).length;
  banner.hidden = !(hasSimulated && sample < 5);
}
```

## Data Models

### No New Database Tables, No New Endpoints

This feature is entirely frontend. Reads from:
- `DATA.positions`, `filtered` — from `data.js` page-load
- `daily_prices` — via existing `/api/history/{sym}?from=&to=` route
- `livePrices` — Phase 1 live prices cache (for mark-to-market of open positions)

### New Frontend State

```javascript
// Module-scope
const STRATEGIES = { /* see §1 */ };
const ohlcSeriesCache = new Map();   // symbol → Array<OhlcRow>
const whatIfColumns = [];             // ordered, index 0 always actual_baseline
let   whatIfFullRange = false;
let   _whatIfChart = null;
```

No localStorage persistence in V1 — the What-If view resets on page reload (matches Analytics collapse-state behavior).

### New Intermediate Types

Already described in §2 (SimulationEnvelope, position result record). No new DB or server types.

## Error Handling

| Situation | Behavior |
|---|---|
| `/api/history` returns 500 | `getOhlcForSymbols` caches empty array for that symbol; positions for that symbol fall through as pass-through (see Req 10.5). No error surfaced to user. |
| OHLC rows have NULL `low_price` on all days in walk | Simulator never triggers; position falls back to Actual Baseline (Req 4.6, Property 4). |
| User enters invalid param (e.g., TSL value = -1) | `addColumn()` validates against `paramSchema.min`; on failure, shows inline error next to input and rejects the add (Req 9.4). |
| Duplicate column request | `addColumn()` detects same `columnId` and rejects (Req 9.6). |
| Filtered positions array is empty | Actual baseline renders `Total P&L: $0.00`, `Win Rate: N/A`; no simulated columns auto-run. |
| Chart.js missing (e.g., CDN down) | `renderWhatIfEquityChart()` returns early; table still renders. |

## Testing Strategy

- **Manual integration tests** on Windows Chrome + macOS Chrome at 1440px and <720px.
- **Cross-device grep**: `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` return zero matches post-commit.
- **Smoke tests** documented in `tasks.md` per part (simulation correctness on a known small dataset, column add/remove, chart toggle, shortcut buttons).
- **Optional PBT**: properties 1–5, 8, 9 are encodable as browser-console tests invoking `simulateColumn` with hand-built position fixtures. Starred `*` tasks per project MVP convention — deferred, not shipped in V1.

## Migration / Rollout

- No migration. No schema change. No data transformation.
- First ship the Benchmark chart height fix as a standalone commit.
- Then ship Phase 9 in parts (A–E per the task plan) with manual validation at each checkpoint.
- No feature flag — the What-If tab appears immediately on deploy.

## Open Questions / Known Limitations

- **Averaging-down positions** — V1 treats each `positions` row as atomic. Positions with multiple entry lots at different prices are simulated using weighted-average cost basis, not per-lot. Documented in `docs/KNOWN_ISSUES.md` and added to `docs/BACKLOG.md` (Req 11.4, 11.5).
- **Short positions** — excluded from V1 simulation (pass-through). Future enhancement in BACKLOG.
- **Intraday fills** — V1 uses daily bars only. A strategy that would have been triggered intraday but recovered by close is detected via `daily_low`; a strategy that needed minute-level precision (e.g., "sell if drops 5% within 30 min") is out of scope.
- **Transaction costs** — V1 ignores commissions and slippage. Realistic but not critical for strategy comparison.
