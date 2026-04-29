# Design Document: Symbol Charts

## Overview

This feature adds visual price context to TradeLab in two forms, each tuned for a different cost/benefit tradeoff:

1. **Sparklines** — small inline SVGs (≈120–280px wide) drawn purely in the browser from the already-cached `daily_prices` data. They carry the user's entry/exit markers, cost nothing on the wire after the first fetch, and render everywhere a single symbol already has visual real estate: Day Exploration symbol cards and the Explore panel header.
2. **TradingView Advanced Chart widget** — a full interactive candle chart loaded on demand. The `tv.js` script is injected exactly once per page, only when the user explicitly asks for a chart. Only one widget is kept alive at a time.

Both parts live entirely in `dashboard.html`. No new backend endpoints, no new DB tables, no npm, no bundlers. Sparklines reuse the existing `/api/history/{SYMBOL}?from=…&to=…` and `/api/history-batch` endpoints; TradingView is a third-party script loaded straight from `s3.tradingview.com`.

### Key Design Decisions

1. **Sparklines ship with the dashboard; TradingView is lazy.** Sparklines are pure SVG (strings of `<path>`, `<polygon>`, `<polyline>`), so they cost essentially nothing — a few KB of JS — and can render synchronously once price data is in the in-memory cache. TradingView's script is ~800KB and blocks the main thread on parse; it must not ride along with the initial page load.

2. **Sparkline data fetching piggybacks on `fetchHistoricalPrices`.** Every place that renders sparklines collects its `(symbol, from, to)` triples first, then hands the complete symbol + date list to one `fetchHistoricalPrices(symbols, dates)` call. That function already coalesces in-memory hits and batches server requests through `/api/history-batch`. We do not build a second cache.

3. **Rendering is deterministic and layout-free.** The sparkline builder takes an array of `{date, price}` points and trade markers, and returns an SVG string. No DOM reads, no layout computations, no ResizeObservers. Dimensions come from CSS attributes on the Chart_Host and are passed in as plain numbers.

4. **TradingView script has exactly one loader with a cached Promise.** `loadTradingView()` returns a shared `Promise<void>` that resolves when `window.TradingView` is defined. Subsequent calls return the same Promise. A 10-second timeout rejects with a retryable error. On retry, the old `<script>` tag is removed and a fresh one is injected.

5. **Only one widget, tracked by a module-level handle.** `activeWidget = { hostId, widget }` is the single source of truth. Any code path that wants to mount a widget first calls `disposeActiveWidget()`, which removes the container's children and nulls the handle. The TradingView API provides a `.remove()` method on widget instances that we call when available.

6. **Symbol normalization is a small, overridable function.** `tvSymbol(symbol, pos)` returns a TradingView-formatted symbol (`NASDAQ:AAPL`, `NYSE:BRK.B`, or bare `AAPL` when unknown). A `window.TJ_CHART_CONFIG.exchangeMap` hook lets the user override the mapping without touching the code.

7. **Sparklines never render in Table View or Calendar View.** Those cells are too cramped and the table already renders hundreds of rows; injecting an SVG into each would hurt layout performance. Sparklines only appear inside panels the user has explicitly opened.

8. **Single-file implementation.** Everything lives in `dashboard.html` — HTML hook points, CSS in the `<style>` block, JS in the shared `<script>` block — consistent with the project's zero-build-tools architecture.

## Architecture

### System flow — sparkline rendering in Day Exploration

```mermaid
sequenceDiagram
    participant User
    participant Panel as Day Exploration Panel
    participant Spark as Sparkline Renderer
    participant Fetch as fetchHistoricalPrices
    participant Cache as historicalPriceCache
    participant Server as server.py

    User->>Panel: Click calendar day
    Panel->>Panel: Build symbol list + date ranges
    Panel->>Fetch: fetchHistoricalPrices(symbols, dates)
    Fetch->>Cache: Lookup cached prices
    alt Cache miss
        Fetch->>Server: POST /api/history-batch
        Server-->>Fetch: { prices: { SYM: [...] } }
        Fetch->>Cache: Populate
    end
    Fetch-->>Panel: Resolved price map
    loop For each symbol card
        Panel->>Spark: buildSparklineSVG(points, trades, dims)
        Spark-->>Panel: SVG string
        Panel->>Panel: Inject into .dd-sym-spark container
    end
```

### System flow — TradingView widget first open

```mermaid
sequenceDiagram
    participant User
    participant Button as Open Chart Button
    participant Loader as TradingView Loader
    participant Head as document.head
    participant TV as tv.js (external)
    participant Host as Chart Host

    User->>Button: Click "Open Chart"
    Button->>Loader: loadTradingView()
    alt First call this page
        Loader->>Host: Render "Loading chart…" indicator
        Loader->>Head: Inject <script src="s3.tradingview.com/tv.js">
        Loader->>Loader: Start 10s timeout
        Head->>TV: Download + parse
        TV-->>Loader: window.TradingView defined
        Loader-->>Button: Promise resolves
    else Already loaded
        Loader-->>Button: Cached Promise resolves
    end
    Button->>Button: disposeActiveWidget()
    Button->>Host: new TradingView.widget({ symbol, ... })
    Button->>Button: activeWidget = { hostId, widget }
```

### Modified components

| Component | Changes |
|---|---|
| `dashboard.html` — CSS | New classes for sparkline container, sparkline polyline/area/markers, chart host, open-chart button, loading indicator |
| `dashboard.html` — HTML | Add `<div class="tv-chart-host">` below `#explore-header`; add "Open Chart" button to `#explore-header`; add sparkline placeholder and chart host to each `.dd-sym-section`; add sparkline to `#explore-header` |
| `dashboard.html` — JS | New functions: `buildSparklineSVG`, `renderSparkline`, `loadTradingView`, `mountTradingViewWidget`, `disposeActiveWidget`, `tvSymbol`, `hookSparklinesForDayExploration`, `hookChartForExplorePanel` |

### What does NOT change

- `server.py` — no new routes. Sparklines reuse `/api/history-batch` and `/api/history`.
- `src/db.py` — no schema changes.
- `data.js` generation — no new fields.
- Existing `fetchHistoricalPrices`, `historicalPriceCache`, `periodToDates`, `_fmtDollarPnl` — reused as-is.
- Table View, Calendar View rendering — no sparklines added.
- Initial page load — no TradingView script, no new `/api/history` calls.

## Components and Interfaces

### 1. Sparkline SVG Builder — `buildSparklineSVG(points, trades, opts)` (JS, pure function)

Produces a self-contained SVG string from a series of price points and trade markers. Pure: no DOM reads, no side effects.

**Inputs**
- `points: Array<{ date: string, price: number }>` — price series, sorted ascending by date. May be empty.
- `trades: Array<{ date: string, side: 'buy'|'sell', quantity: number, price: number }>` — executions to mark. May be empty.
- `opts: { width: number, height: number, ariaLabel: string }`

**Output**: string containing a complete `<svg …>…</svg>` element.

**Algorithm**

```
function buildSparklineSVG(points, trades, opts):
  const { width, height, ariaLabel } = opts
  const PAD_X = 2, PAD_Y = 3                        // small padding so markers don't clip

  // Empty / insufficient state
  if points.length < 2:
    return `<svg width="${width}" height="${height}" role="img" aria-label="${ariaLabel}">
              <text x="${width/2}" y="${height/2}" text-anchor="middle"
                    fill="var(--muted)" font-size="10">No price data</text>
            </svg>`

  // Y-axis scale — include trade prices so off-curve markers don't clip
  const allPrices = [...points.map(p => p.price), ...trades.map(t => t.price)]
  const yMin = Math.min(...allPrices)
  const yMax = Math.max(...allPrices)
  const yRange = (yMax - yMin) || 1   // guard against flat series

  // X-axis scale — linear by index (not by calendar date)
  const n = points.length
  const xAt = (i) => PAD_X + (i / (n - 1)) * (width - 2 * PAD_X)
  const yAt = (price) => (height - PAD_Y) - ((price - yMin) / yRange) * (height - 2 * PAD_Y)

  // Color: green if last >= first, else red
  const color = points[n-1].price >= points[0].price ? 'var(--green)' : 'var(--red)'

  // Polyline points string
  const polyPts = points.map((p, i) => `${xAt(i).toFixed(2)},${yAt(p.price).toFixed(2)}`).join(' ')

  // Filled area: same polyline plus bottom-right + bottom-left corners
  const areaPts = polyPts + ` ${xAt(n-1).toFixed(2)},${height - PAD_Y} ${xAt(0).toFixed(2)},${height - PAD_Y}`

  // Trade markers — map trade.date to nearest point index
  const dateToIdx = new Map(points.map((p, i) => [p.date, i]))
  const markers = trades.map(t => {
    const idx = dateToIdx.has(t.date) ? dateToIdx.get(t.date) : nearestIdx(points, t.date)
    const x = xAt(idx)
    // If we have a price for that date, use it; otherwise fall back to the trade price
    const basePrice = dateToIdx.has(t.date) ? points[idx].price : t.price
    const y = yAt(basePrice)
    const fill = t.side === 'buy' ? 'var(--green)' : 'var(--red)'
    const triPts = t.side === 'buy'
      ? `${x},${y-3.5} ${x-3},${y+2.5} ${x+3},${y+2.5}`     // upward triangle
      : `${x},${y+3.5} ${x-3},${y-2.5} ${x+3},${y-2.5}`     // downward triangle
    const title = `${t.side.toUpperCase()} ${t.quantity} @ $${t.price.toFixed(2)} on ${t.date}`
    return `<polygon points="${triPts}" fill="${fill}" stroke="#fff" stroke-width="0.5">
              <title>${escapeHtml(title)}</title>
            </polygon>`
  }).join('')

  return `<svg class="tj-spark" width="${width}" height="${height}"
               viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(ariaLabel)}">
            <polygon points="${areaPts}" fill="${color}" fill-opacity="0.12"/>
            <polyline points="${polyPts}" fill="none" stroke="${color}" stroke-width="1.25"/>
            ${markers}
          </svg>`
```

`nearestIdx(points, date)` returns the index of the point whose date is closest to the given date (simple linear scan; series are at most a few hundred points).

### 2. Sparkline Orchestrator — `renderSparkline(host, symbol, from, to, trades)` (JS)

Renders a sparkline into a host element, either synchronously (cache hit) or after a single fetch (cache miss).

```javascript
async function renderSparkline(host, symbol, from, to, trades) {
  const w = parseInt(host.getAttribute('data-w') || '160', 10);
  const h = parseInt(host.getAttribute('data-h') || '40', 10);
  const aria = `Price chart for ${symbol} from ${from} to ${to}`;

  // 1. Compute the set of dates we need (all trading days in range)
  //    We reuse getTradingDaysInRange() already defined for Phase 1.
  const dates = getTradingDaysInRange(from, to);

  // 2. Fast path — all prices already cached
  let allCached = true;
  const points = [];
  for (const d of dates) {
    const key = symbol + '|' + d;
    if (historicalPriceCache[key] === undefined) { allCached = false; break; }
    points.push({ date: d, price: historicalPriceCache[key] });
  }

  if (allCached) {
    host.innerHTML = buildSparklineSVG(points, trades, { width: w, height: h, ariaLabel: aria });
    return;
  }

  // 3. Slow path — fetch, then render
  try {
    await fetchHistoricalPrices([symbol], dates);
  } catch (_) {
    host.innerHTML = `<span class="tj-spark-err">Price unavailable</span>`;
    return;
  }

  const pts2 = dates
    .map(d => ({ date: d, price: historicalPriceCache[symbol + '|' + d] }))
    .filter(p => p.price !== undefined);

  if (pts2.length < 2) {
    host.innerHTML = buildSparklineSVG([], [], { width: w, height: h, ariaLabel: aria });
    return;
  }

  host.innerHTML = buildSparklineSVG(pts2, trades, { width: w, height: h, ariaLabel: aria });
}
```

### 3. Batch Sparkline Prefetch — `prefetchSparklineDataForSymbols(specs)` (JS)

For Day Exploration where many sparklines render at once, collect all `(symbol, from, to)` triples up front and fetch them in one batch before starting to paint individual sparklines.

```javascript
async function prefetchSparklineDataForSymbols(specs) {
  // specs: Array<{symbol, from, to}>
  if (!specs.length) return;
  const symbols = [...new Set(specs.map(s => s.symbol))];
  const dateSet = new Set();
  for (const s of specs) {
    for (const d of getTradingDaysInRange(s.from, s.to)) dateSet.add(d);
  }
  const dates = [...dateSet].sort();
  await fetchHistoricalPrices(symbols, dates);
}
```

The caller in `openDayDetail()` awaits this once, then calls `renderSparkline()` for each card — all subsequent renders hit the cache synchronously.

### 4. TradingView Script Loader — `loadTradingView()` (JS)

Returns a cached Promise that resolves when `window.TradingView` is defined, or rejects after 10 seconds.

```javascript
let _tvPromise = null;   // cached Promise<void>
let _tvScript = null;    // the <script> element (for removal on retry)

function loadTradingView() {
  if (_tvPromise) return _tvPromise;

  _tvPromise = new Promise((resolve, reject) => {
    _tvScript = document.createElement('script');
    _tvScript.src = 'https://s3.tradingview.com/tv.js';
    _tvScript.async = true;

    const timeout = setTimeout(() => {
      _tvPromise = null;       // allow retry
      reject(new Error('TradingView script load timed out'));
    }, 10000);

    _tvScript.onload = () => {
      clearTimeout(timeout);
      if (window.TradingView) resolve();
      else {
        _tvPromise = null;
        reject(new Error('TradingView global missing after load'));
      }
    };
    _tvScript.onerror = () => {
      clearTimeout(timeout);
      _tvPromise = null;
      reject(new Error('TradingView script failed to load'));
    };

    document.head.appendChild(_tvScript);
  });

  return _tvPromise;
}

function resetTradingViewLoader() {
  // Called when the user clicks Retry on a load failure.
  if (_tvScript && _tvScript.parentNode) _tvScript.parentNode.removeChild(_tvScript);
  _tvScript = null;
  _tvPromise = null;
}
```

### 5. Single Active Widget — `activeWidget` state + `disposeActiveWidget()` (JS)

```javascript
let activeWidget = null;   // { hostId, widget, container }

function disposeActiveWidget() {
  if (!activeWidget) return;
  try {
    // TradingView widgets expose a .remove() method
    if (activeWidget.widget && typeof activeWidget.widget.remove === 'function') {
      activeWidget.widget.remove();
    }
  } catch (_) { /* ignore */ }
  if (activeWidget.container) {
    activeWidget.container.innerHTML = '';
    activeWidget.container.style.display = 'none';
  }
  activeWidget = null;
}
```

`disposeActiveWidget()` is called:
- At the start of `mountTradingViewWidget()`
- When the Explore panel closes (if the active widget is inside it)
- When the Day Exploration panel closes (if the active widget is inside it)
- On click of a different Chart_Host's Open_Chart_Button

### 6. TradingView Widget Mount — `mountTradingViewWidget(host, symbol, pos)` (JS)

```javascript
async function mountTradingViewWidget(host, symbol, pos) {
  // No-op if this host already holds the active widget
  if (activeWidget && activeWidget.hostId === host.id) return;

  disposeActiveWidget();
  host.style.display = 'block';
  host.innerHTML = `<div class="tv-loading" role="status" aria-live="polite">Loading chart…</div>`;

  try {
    await loadTradingView();
  } catch (e) {
    const retryBtn = document.createElement('button');
    retryBtn.className = 'action-btn';
    retryBtn.textContent = 'Retry';
    retryBtn.onclick = () => { resetTradingViewLoader(); mountTradingViewWidget(host, symbol, pos); };
    host.innerHTML = `<div class="tv-error">Chart failed to load </div>`;
    host.querySelector('.tv-error').appendChild(retryBtn);
    return;
  }

  // Host needs an inner div with a stable id for TradingView to target
  const inner = document.createElement('div');
  inner.id = host.id + '-inner';
  inner.style.width = '100%';
  inner.style.height = '100%';
  host.innerHTML = '';
  host.appendChild(inner);

  const cfg = Object.assign({
    autosize: true,
    symbol: tvSymbol(symbol, pos),
    interval: 'D',
    theme: 'light',
    style: '1',                        // candles
    locale: 'en',
    container_id: inner.id,
    studies: ['MASimple@tv-basicstudies', 'MASimple@tv-basicstudies',
              'MASimple@tv-basicstudies', 'RSI@tv-basicstudies', 'MACD@tv-basicstudies'],
    // Note: tv-basicstudies MAs use default periods; the user can override via
    // window.TJ_CHART_CONFIG.studies for finer control.
  }, (window.TJ_CHART_CONFIG && window.TJ_CHART_CONFIG.studiesOverride) || {});

  const widget = new TradingView.widget(cfg);
  activeWidget = { hostId: host.id, widget, container: host };
}
```

### 7. Symbol Normalization — `tvSymbol(symbol, pos)` (JS)

```javascript
function tvSymbol(symbol, pos) {
  // Dots stay as-is — TradingView uses dots too (BRK.B).
  const userMap = (window.TJ_CHART_CONFIG && window.TJ_CHART_CONFIG.exchangeMap) || {};
  if (userMap[symbol]) return userMap[symbol] + ':' + symbol;

  // Infer exchange from brokerage metadata if we have it. We don't have a
  // reliable source, so default to no prefix (TradingView will resolve most
  // common US tickers by search).
  return symbol;
}
```

### 8. Open Chart Button — placement and wiring

**In the Explore panel header** (`#explore-header`):

```html
<button class="action-btn tj-chart-btn"
        id="explore-open-chart-btn"
        aria-label="Open TradingView chart">📈 Open Chart</button>
```

Wired inside `openExplore(idx)`:
```javascript
const chartBtn = el('explore-open-chart-btn');
chartBtn.onclick = () => {
  const host = document.getElementById('explore-chart-host');
  mountTradingViewWidget(host, pos.symbol, pos);
};
chartBtn.style.display = _isChartable(pos) ? '' : 'none';
chartBtn.disabled = navigator.onLine === false;
```

Chart_Host below the header:
```html
<div id="explore-chart-host" class="tv-chart-host" style="display:none"></div>
```

**In each Day Exploration symbol card** (`.dd-sym-section` with trades):

During `renderActionSymbolSection(symData)`:
```html
<div class="dd-sym-header">
  <span class="dd-sym-name">AAPL</span>
  <span class="action-badge-add">ADD</span>
  <span class="dd-sym-delta pos">+$142.50</span>
  <button class="action-btn tj-chart-btn"
          aria-label="Open TradingView chart for AAPL"
          data-sym="AAPL">📈 Chart</button>
</div>
<div class="dd-sym-spark" data-w="160" data-h="40"></div>
<!-- trades table -->
<div class="tv-chart-host dd-sym-chart-host" id="dd-chart-host-AAPL"
     style="display:none;height:360px"></div>
```

The chart button is wired via event delegation on `#day-detail-symbols`:
```javascript
document.getElementById('day-detail-symbols').addEventListener('click', e => {
  const btn = e.target.closest('.tj-chart-btn');
  if (!btn) return;
  const sym = btn.dataset.sym;
  const host = document.getElementById('dd-chart-host-' + sym);
  const pos = filtered.find(p => p.symbol === sym);
  mountTradingViewWidget(host, sym, pos);
});
```

### 9. Panel-Close Hooks

Extend the existing close handlers to dispose the active widget when it's inside a closing panel:

```javascript
// Existing: document.getElementById('explore-back').onclick closes explore-panel
// Additional cleanup:
document.getElementById('explore-back').addEventListener('click', () => {
  if (activeWidget && document.getElementById('explore-panel').contains(activeWidget.container)) {
    disposeActiveWidget();
  }
});

// Existing: closeDayDetailPanel() closes day-detail-panel
// Wrap to dispose if needed:
const _origCloseDayDetail = closeDayDetailPanel;
closeDayDetailPanel = function() {
  if (activeWidget && document.getElementById('day-detail-panel').contains(activeWidget.container)) {
    disposeActiveWidget();
  }
  _origCloseDayDetail();
};
```

### 10. Sparkline Placement Hooks

**Day Exploration cards (`.dd-sym-section`)**: Each rendered section gets a `<div class="dd-sym-spark" data-symbol="AAPL" data-from="…" data-to="…" data-w="160" data-h="40">`. After the section renders, we walk all `.dd-sym-spark` elements and call `renderSparkline` on each. The enclosing `openDayDetail` calls `prefetchSparklineDataForSymbols(specs)` once beforehand so every subsequent `renderSparkline` hits the cache.

**Explore panel header**: A `<div id="explore-spark" data-w="280" data-h="60">` lives below the headline. At the end of `openExplore(idx)`, we call `renderSparkline(exploreSparkDiv, pos.symbol, pos.open_date, pos.close_date || today, pos.trades)`.

### 11. CSS

```css
/* Sparklines */
.tj-spark { display:block; }
.tj-spark-err, .tj-spark-empty {
  display:inline-block; font-size:10px; color:var(--muted);
  line-height:40px; padding:0 4px;
}
.dd-sym-spark { margin:6px 0 8px 0; min-height:40px; }
#explore-spark { margin-top:6px; }

/* TradingView chart host */
.tv-chart-host {
  border:1px solid var(--border); border-radius:6px;
  background:var(--panel); margin:10px 0; height:420px; overflow:hidden;
}
.dd-sym-chart-host { height:360px; margin-top:10px; }
.tv-loading, .tv-error {
  display:flex; align-items:center; justify-content:center;
  height:100%; color:var(--muted); font-size:12px; gap:10px;
}
.tv-error .action-btn { color:var(--accent); }

/* Open chart button — inherits .action-btn look */
.tj-chart-btn { margin-left:auto; }
```

## Data Models

### No new persistent state

This feature is entirely frontend. All data comes from:
- `data.js` (positions + trades loaded on page load)
- `historicalPriceCache` (populated by `fetchHistoricalPrices()` via `/api/history-batch` or `/api/history`)
- Ephemeral module-level state: `_tvPromise`, `_tvScript`, `activeWidget`

### Trade object (from `data.js`, used for markers)

```javascript
{
  date: "2024-12-04T00:00:00+0000",   // ISO 8601
  symbol: "AAPL",
  side: "buy" | "sell",
  price: 185.20,
  quantity: 50,
  // …other fields unused by sparklines
}
```

For marker placement, only the date (sliced to `YYYY-MM-DD`), side, price, and quantity are read.

### Computed Sparkline input

```javascript
points: Array<{ date: "YYYY-MM-DD", price: number }>    // sorted ascending
trades: Array<{ date: "YYYY-MM-DD", side: "buy"|"sell", quantity: number, price: number }>
opts:   { width: number, height: number, ariaLabel: string }
```

### Active widget handle

```javascript
activeWidget: {
  hostId: "explore-chart-host" | "dd-chart-host-AAPL" | …,
  widget: TradingView.widget,
  container: HTMLElement
} | null
```

### TradingView config object

```javascript
{
  autosize: true,
  symbol: "NASDAQ:AAPL",
  interval: "D",
  theme: "light",
  style: "1",
  locale: "en",
  container_id: "explore-chart-host-inner",
  studies: [
    "MASimple@tv-basicstudies",       // MA20
    "MASimple@tv-basicstudies",       // MA50
    "MASimple@tv-basicstudies",       // MA200
    "RSI@tv-basicstudies",
    "MACD@tv-basicstudies"
  ]
}
```

User overrides flow through `window.TJ_CHART_CONFIG.studiesOverride` (merged via `Object.assign`) and `window.TJ_CHART_CONFIG.exchangeMap` (consulted by `tvSymbol`).

## Correctness Properties

PBT applies to parts of this feature: the sparkline SVG builder and the symbol normalization function are pure functions with clear input/output behavior, so they are well-suited to property-based tests. The TradingView loader and widget mounting are side-effect-heavy interactions with an external script and the DOM — those are covered by integration tests with mocks, not PBT.

<!-- Prework analysis performed via the prework tool below. -->

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Sparkline polyline color reflects trend

*For any* array of two or more price points with strictly defined first and last prices, the `buildSparklineSVG` output SHALL contain `stroke="var(--green)"` when `last >= first` and `stroke="var(--red)"` when `last < first`, on the `<polyline>` element.

**Validates: Requirements 1.5**

### Property 2: Sparkline renders placeholder on insufficient data

*For any* input where `points.length < 2`, the `buildSparklineSVG` output SHALL contain the literal text `No price data` and SHALL NOT contain a `<polyline>` element.

**Validates: Requirements 1.3, 1.4**

### Property 3: All trade markers are rendered

*For any* `trades` array with at least one buy or sell whose date falls within or adjacent to the `points` range, the `buildSparklineSVG` output SHALL contain exactly `trades.length` `<polygon>` elements that are triangle markers (excluding the one `<polygon>` used for the filled area), each with a `<title>` child containing the trade side, quantity, price, and date.

**Validates: Requirements 2.1, 2.4, 2.5**

### Property 4: Trade markers are colored by side

*For any* buy trade in the `trades` array, the corresponding marker `<polygon>` SHALL have `fill="var(--green)"`; for any sell trade, it SHALL have `fill="var(--red)"`.

**Validates: Requirements 2.2, 2.3**

### Property 5: Sparkline coordinates stay within SVG bounds

*For any* valid input (`points.length >= 2`, finite prices, positive dimensions), every `x,y` coordinate emitted in the polyline, area, and marker elements SHALL satisfy `0 <= x <= width` and `0 <= y <= height`.

**Validates: Requirements 1.3, 2.6**

### Property 6: Sparkline cache idempotence

*For any* symbol and date range, calling `renderSparkline` twice in sequence with identical arguments SHALL result in exactly one call to `fetchHistoricalPrices` across the two invocations (the second invocation is served entirely from `historicalPriceCache`).

**Validates: Requirements 1.7, 4.3**

### Property 7: TradingView loader injects script at most once

*For any* sequence of N > 1 calls to `loadTradingView()` within a single page lifetime where no intervening `resetTradingViewLoader()` is called, the number of `<script src="https://s3.tradingview.com/tv.js">` elements appended to `document.head` SHALL be exactly 1.

**Validates: Requirements 5.2, 5.3**

### Property 8: Single active TradingView widget

*For any* sequence of calls to `mountTradingViewWidget(host, …)` across any combination of hosts, the count of non-null `activeWidget` handles SHALL never exceed 1, and any previously-active widget's container SHALL have been emptied before a new widget is constructed.

**Validates: Requirements 6.1, 6.2**

### Property 9: Same-host re-open is a no-op

*For any* host that currently holds the active widget, a subsequent call to `mountTradingViewWidget` with the same host SHALL NOT construct a new TradingView widget and SHALL leave `activeWidget` unchanged.

**Validates: Requirements 6.3**

### Property 10: Sparkline batch fetch deduplicates requests

*For any* collection of sparkline specs passed to `prefetchSparklineDataForSymbols`, the number of distinct `(symbol, date)` pairs requested from `fetchHistoricalPrices` SHALL equal the size of the union of `(symbol, date)` pairs across all specs (no duplicates sent).

**Validates: Requirements 4.2**

### Property 11: Symbol normalization preserves the ticker

*For any* symbol string, the value returned by `tvSymbol(symbol, pos)` SHALL end with `symbol` (optionally preceded by `"EXCHANGE:"`), and SHALL NOT alter dots or any other character inside the ticker.

**Validates: Requirements 9.1, 9.2**

## Error Handling

### Sparkline rendering errors

| Condition | Behavior |
|---|---|
| `/api/history` or `/api/history-batch` network failure | `renderSparkline` catches the rejected Promise and sets `host.innerHTML = '<span class="tj-spark-err">Price unavailable</span>'`. |
| Server returns 502 (Yahoo upstream failure) | `fetchHistoricalPrices` already handles this silently (no-op); `renderSparkline` falls through, finds fewer than 2 cached points, and renders the "No price data" placeholder. |
| Fewer than 2 points available in range | Placeholder "No price data" rendered in `--muted`. |
| Zero-variance price series (all identical prices) | `yRange` is clamped to 1 so division does not produce `NaN`; polyline renders as a flat horizontal line at the vertical midpoint. |
| Trade date absent from price series | `nearestIdx` finds the nearest date; marker is positioned at that x and at the trade's own price on the y scale. |
| Empty `trades` array | Zero markers rendered; polyline and area render normally. |

### TradingView loader errors

| Condition | Behavior |
|---|---|
| Script download times out after 10s | `loadTradingView` Promise rejects; `mountTradingViewWidget` renders `<div class="tv-error">Chart failed to load <button>Retry</button></div>`. |
| Script loads but `window.TradingView` is undefined | Same as timeout — promise rejects. |
| User clicks Retry | `resetTradingViewLoader()` removes old `<script>` tag, clears cached Promise; a new `loadTradingView()` call injects fresh. |
| Browser is offline (`navigator.onLine === false`) | Open Chart button is disabled. Attempting programmatic mount fails fast at `loadTradingView` level and renders the error indicator. |
| TradingView API throws inside `new TradingView.widget(...)` | The construction is not wrapped in try/catch by default. We add a try/catch; on failure, the same error indicator is rendered and `activeWidget` is set to null. |

### Widget disposal edge cases

| Condition | Behavior |
|---|---|
| `activeWidget.widget.remove()` throws | Caught and ignored; the DOM container is still cleared so no widget remains visible. |
| Panel closed while script is still loading | `disposeActiveWidget` runs, clearing the container. The eventual `TradingView.widget(...)` call still targets the (now-empty) container — but the container is hidden. Acceptable degenerate case; on next open, a fresh mount overrides. |

### Unchartable asset types

Positions with `asset_type === 'mutual fund'` or `asset_type === 'option'`: `_isChartable(pos)` returns false and the Open Chart button is hidden via `style.display = 'none'`.

## Testing Strategy

### Dual testing approach

- **Property-based tests**: Cover the pure sparkline builder (`buildSparklineSVG`), the symbol normalizer (`tvSymbol`), and the caching / disposal invariants (asserted via instrumented fakes in the PBT harness).
- **Example-based unit tests**: Cover specific UI wiring — button click triggers mount, panel close triggers dispose, retry re-injects script — with the TradingView global mocked.
- **Integration tests**: None — this feature has no backend changes.

### Property-based testing library

The project runs Python backend tests with Hypothesis. The frontend has no test runner today. Given the single-file, no-bundler constraint, we use **fast-check** loaded via a CDN `<script>` tag in a standalone `tests/symbol_charts_pbt.html` harness — consistent with the approach taken for prior frontend-only features (or we embed fast-check in a `tests/` runner page the user opens in the browser). Each property test runs at least 100 iterations.

### Test tagging

Each property test carries a comment referencing the design property:

```javascript
// Feature: symbol-charts, Property 1: Sparkline polyline color reflects trend
fc.assert(fc.property(/* ... */), { numRuns: 100 });
```

### Unit tests (example-based)

| Test | Validates |
|---|---|
| Clicking Open Chart in Explore panel injects `tv.js` exactly once across two panels | Req 5.2, 5.3 |
| Opening a second chart disposes the first widget's container | Req 6.1, 6.2 |
| Closing the Explore panel while widget is mounted calls `widget.remove()` | Req 6.4 |
| Closing the Day Exploration panel while widget is mounted calls `widget.remove()` | Req 6.5 |
| Retry button removes old script tag and injects a new one | Req 5.7 |
| Open Chart button is hidden when `asset_type === 'mutual fund'` | Req 9.3 |
| Open Chart button is disabled when `navigator.onLine === false` | Req 8.5 |
| Sparkline in Explore panel has `aria-label` matching `Price chart for SYMBOL from DATE to DATE` | Req 11.1 |

### Property tests (fast-check)

Implemented against `buildSparklineSVG` and `tvSymbol` as pure functions, plus instrumented fakes for `fetchHistoricalPrices`, `loadTradingView`, and `activeWidget`:

| Property | Generator | Count |
|---|---|---|
| Property 1: color reflects trend | random price arrays (len ≥ 2, floats) | 100 |
| Property 2: placeholder on insufficient data | price arrays with len 0 and 1 | 100 |
| Property 3: every trade yields a marker polygon | random trades array + random points | 100 |
| Property 4: marker color by side | random trades with mixed buy/sell | 100 |
| Property 5: coordinates within bounds | random prices + random dims 20–400 | 100 |
| Property 6: cache idempotence | instrumented `fetchHistoricalPrices` counter | 100 |
| Property 7: script injected at most once | instrumented `document.head` + N random call counts | 100 |
| Property 8: single active widget | random sequences of mount calls across hosts | 100 |
| Property 9: same-host reopen no-op | fixed host + repeated mounts | 100 |
| Property 10: batch fetch dedup | random specs with overlapping ranges | 100 |
| Property 11: symbol preservation | arbitrary ASCII tickers including dots | 100 |

### Performance verification

| Test | Validates |
|---|---|
| `performance.now()` measurement: opening the Day Exploration panel with 10 symbols does not issue any `/api/history` request that wasn't already in flight for existing period features | Req 4.2, 12.2 |
| `network` panel assertion: no request to `s3.tradingview.com` fires until the user clicks Open Chart | Req 5.1, 12.1 |
| Table View opens with zero sparkline DOM nodes | Req 3.5, 12.3 |

### Accessibility verification

Manual and axe-core automated checks:
- Sparklines have `role="img"` and a descriptive `aria-label`
- Open Chart buttons are keyboard-focusable and activate on Enter/Space (native `<button>` semantics)
- TradingView loading indicator uses `role="status"` and `aria-live="polite"`
