# Design Document: Benchmark Comparison

## Overview

Phase 10 adds a Benchmark Comparison layer to the Analytics panel so the user can see how their portfolio performed against a market benchmark (SPY by default) over the currently selected period. Up to this point, Analytics reports the portfolio in isolation — total P&L, Sharpe, drawdown, win rate, time-in-market. Those numbers are useful but they don't answer the question every self-directed trader eventually asks: "Did I beat the market?" Phase 10 answers that question with a full suite of benchmark-relative metrics — Beta, Alpha (annualized), Pearson Correlation, Tracking Error, Information Ratio — and a period-scoped return differential, plus an equity-curve overlay that visualizes the gap between "me" and the benchmark.

This feature is deliberately narrow. There is **zero schema change**, **zero new backend endpoints**, and only **two files touched**: `backfill_prices.py` (server-side) and `dashboard.html` (frontend). The benchmark's daily closes piggyback on the existing `daily_prices` table via the existing `(symbol, date)` UNIQUE key, so the backfill routine treats `SPY` as just another symbol. All metric computation happens in the browser from the period's aligned daily returns and only when the Analytics view is active — the Table and Calendar views pay zero cost.

The benchmark ticker is resolved in two places that do not share state: the server-side Backfill_Routine reads a module-level constant (`BENCHMARK_SYMBOL`, overridable via the `TJ_BENCHMARK_SYMBOL` environment variable) so it can cache closes during imports; the frontend reads `window.TJ_BENCHMARK` at Analytics render time so users can switch benchmarks without touching Python. Keeping these two lookups independent is intentional — the DB holds many tickers already, so caching more than one benchmark history is free, and the frontend simply reads whichever ticker is active.

## Architecture

### Data flow

```mermaid
sequenceDiagram
    participant Yahoo as Yahoo Finance v8
    participant Backfill as backfill_all()
    participant DB as daily_prices (SQLite)
    participant Server as /api/history
    participant DashAn as dashboard.html (Analytics)
    participant User

    Note over Backfill: Runs after every<br/>import_daily / import_tradeviz
    Backfill->>DB: Read MIN(open_date) per traded symbol
    Backfill->>Backfill: Build symbol set =<br/>traded ∪ { BENCHMARK_SYMBOL }
    Backfill->>Yahoo: Fetch missing closes per symbol
    Yahoo-->>Backfill: close_prices
    Backfill->>DB: INSERT OR IGNORE daily_prices

    User->>DashAn: Switch to Analytics view
    DashAn->>DashAn: resolveBenchmarkSymbol()
    DashAn->>DashAn: resolvePeriodBounds() → [start, end]
    DashAn->>Server: GET /api/history/SPY?from=start&to=end
    Server->>DB: SELECT * FROM daily_prices<br/>WHERE symbol='SPY' AND date BETWEEN …
    DB-->>Server: rows
    Server-->>DashAn: [{date, close_price}]
    DashAn->>DashAn: alignReturns(deltas, equityCurve, series)
    DashAn->>DashAn: computeBeta / Alpha / Corr / TE / IR
    DashAn->>DashAn: renderBenchmarkSection()
    DashAn->>DashAn: renderBenchmarkOverlay(chart)
    DashAn-->>User: Metrics grid + popovers + equity overlay
```

### Modified components

| Component | Changes |
|---|---|
| `backfill_prices.py` | Add `BENCHMARK_SYMBOL` constant (env-overridable); extend `backfill_all()` to always include the benchmark in the symbol set it backfills; log a one-line status; contain fetch errors |
| `dashboard.html` — CSS | New classes for the benchmark section, metric card tint, relative-return color, info-icon button, popover, retry banner, overlay legend |
| `dashboard.html` — HTML | A fourth `<section class="analytics-section" data-section="benchmark">` inside `#analytics-wrap`; a canvas `#an-equity-canvas` for the period-scoped equity chart that hosts the overlay; a `<div id="bench-popover-root">` attached to `<body>` for the popover |
| `dashboard.html` — JS | `resolveBenchmarkSymbol`, `benchmarkCache`, `fetchBenchmarkSeries`, `alignReturns`, `computeBeta`, `computeAlphaAnnualized`, `computeCorrelation`, `computeTrackingError`, `computeInformationRatio`, `computePeriodReturn`, `computeRelativeReturn`, `isSufficientSample`, `renderBenchmarkSection`, `renderBenchmarkUnavailable`, `showMetricInfo`, `hideMetricInfo`, `renderAnalyticsEquityChart`, `updateBenchmarkOverlay`, `METRIC_INFO` object; one new call in `renderAnalytics()`; one new line in `backfill_all()` |

### What does NOT change

- `server.py` — no new routes. The frontend uses the existing `/api/history/{SYMBOL}?from=&to=` path.
- `src/db.py` — no schema changes. The `(symbol, date)` UNIQUE constraint already supports arbitrary tickers.
- `import_daily.py` and `import_tradeviz.py` — both call `backfill_all()` already; the signature stays identical.
- `data.js` generation — no new fields.
- Phase 1/2/3/4 compute functions — reused read-only.
- Table View, Calendar View, Day Exploration — no benchmark UI added there _per Requirement 11.4_.
- Initial page load under Table or Calendar View — zero benchmark network activity _per Requirements 3.4 and 11.2_.

## Components and Interfaces

### 1. Backend — `backfill_prices.py`

#### Benchmark symbol resolution (server side)

A module-level constant with an environment-variable override keeps the Python side decoupled from the browser's `window.TJ_BENCHMARK`. Both are simply strings and both default to `SPY`, so they stay consistent in practice without sharing any state.

```python
# near the top of backfill_prices.py, below the existing constants
BENCHMARK_SYMBOL = (
    os.environ.get('TJ_BENCHMARK_SYMBOL', 'SPY').strip().upper() or 'SPY'
)
```

Rationale (maps to _Requirement 1.1, 1.2, 1.3, 1.5_): `window.TJ_BENCHMARK` is not visible from Python; coupling through a shared config file would violate the project's "no external dependencies" rule and add a migration surface. An env var keeps the override path obvious and scriptable (`TJ_BENCHMARK_SYMBOL=QQQ python import_daily.py`).

#### Extending `backfill_all()`

The function signature and callers (`import_daily.py`, `import_tradeviz.py`) remain untouched. The change is purely the set of symbols the function iterates over _per Requirement 2.1 and 2.4_:

```python
def backfill_all(quiet=False):
    if not os.path.exists(DB_PATH):
        return
    conn = sqlite3.connect(DB_PATH)
    try:
        ranges = get_symbol_date_ranges(conn)

        # ── NEW: always include the benchmark symbol ──
        # Benchmark range spans the whole portfolio history so the frontend
        # can compute benchmark returns for any period filter the user picks.
        _ensure_benchmark_in_ranges(conn, ranges)

        if not ranges:
            return

        today = datetime.now().strftime('%Y-%m-%d')
        fetched_total, errors_total = 0, 0
        for symbol, (earliest, latest) in sorted(ranges.items()):
            if latest > today:
                latest = today
            try:
                fetched, cached, errors = backfill_symbol(
                    conn, symbol, earliest, latest
                )
                fetched_total += fetched
                errors_total += errors
                if fetched > 0 and not quiet:
                    tag = ' [benchmark]' if symbol == BENCHMARK_SYMBOL else ''
                    print(f"  Backfilled {symbol}{tag}: {fetched} prices")
            except Exception as e:
                # Benchmark failure must not abort the rest of the backfill.
                errors_total += 1
                print(f"  ERROR backfilling {symbol}: {e}")
                continue
        # ...existing summary line...
    finally:
        conn.close()
```

`_ensure_benchmark_in_ranges(conn, ranges)` computes the benchmark's date range independently of whether the benchmark itself is traded:

```python
def _ensure_benchmark_in_ranges(conn, ranges):
    # Earliest open_date across ALL positions — benchmark must cover the
    # full portfolio history so any period filter resolves cleanly.
    row = conn.execute(
        "SELECT MIN(substr(open_date,1,10)) FROM positions"
    ).fetchone()
    earliest = row[0] if row else None
    if not earliest:
        # No positions yet → nothing to benchmark against; skip.
        return
    today = datetime.now().strftime('%Y-%m-%d')
    # If the user happens to trade the benchmark symbol, take the wider range.
    prior = ranges.get(BENCHMARK_SYMBOL)
    if prior:
        earliest = min(prior[0], earliest)
        latest = max(prior[1], today)
    else:
        latest = today
    ranges[BENCHMARK_SYMBOL] = (earliest, latest)
```

**Behavioral notes**:

- **Incremental fetch** — `backfill_symbol()` already skips cached dates _per Req 2.7_; the benchmark is no different.
- **New-DB retrofit** — on first run after the feature ships, the benchmark has zero cached rows and `backfill_symbol()` fetches the full `[earliest, today]` gap _per Req 2.6_.
- **Error isolation** — the new `try/except` around the per-symbol loop ensures a Yahoo 404 on `SPY` (or any other ticker) logs and moves on, never aborting the import _per Req 2.5, 10.5_.
- **Logging** — benchmark fetches are tagged `[benchmark]` so a reviewer scanning `import_log.txt` can confirm the benchmark was refreshed on this run.
- **Benchmark change** — a new `TJ_BENCHMARK_SYMBOL` on the next import simply adds rows for that ticker _per Req 10.4_; old benchmark history remains, harmlessly.

### 2. Frontend — `dashboard.html`

#### 2.1 Benchmark symbol resolution

```javascript
// Cache at module scope so we resolve once per page lifetime
// (Requirement 1.4 — exactly one Benchmark_Symbol per page lifetime).
let _resolvedBenchmarkSymbol = null;

function resolveBenchmarkSymbol() {
  if (_resolvedBenchmarkSymbol) return _resolvedBenchmarkSymbol;
  const raw = (typeof window.TJ_BENCHMARK === 'string' ? window.TJ_BENCHMARK : '')
              .trim().toUpperCase();
  if (raw) {
    _resolvedBenchmarkSymbol = raw;          // Requirement 1.2, 1.3
  } else {
    if (window.TJ_BENCHMARK !== undefined && raw === '') {
      console.warn('TJ_BENCHMARK resolved to empty string; falling back to SPY');  // Req 1.5
    }
    _resolvedBenchmarkSymbol = 'SPY';        // Requirement 1.1
  }
  return _resolvedBenchmarkSymbol;
}
```

#### 2.2 Benchmark series fetching and caching

```javascript
async function fetchBenchmarkSeries(symbol, from, to) {
  const key = symbol + '|' + from + '|' + to;
  if (benchmarkCache[key]) return benchmarkCache[key];             // Req 3.2, 3.3, 11.3
  const url = '/api/history/' + encodeURIComponent(symbol)
            + '?from=' + from + '&to=' + to;
  const resp = await fetch(url);
  if (!resp.ok) throw new Error('history fetch failed: ' + resp.status);
  const body = await resp.json();
  const series = (body.prices || body || [])
    .map(r => ({ date: (r.date || '').slice(0, 10), close: +r.close_price }))
    .filter(r => r.date && isFinite(r.close) && r.close > 0)
    .sort((a, b) => a.date < b.date ? -1 : a.date > b.date ? 1 : 0);
  benchmarkCache[key] = series;
  return series;
}

function purgeBenchmarkCacheFor(symbol) {
  // Called by the Retry button (Requirement 10.2).
  for (const k of Object.keys(benchmarkCache)) {
    if (k.startsWith(symbol + '|')) delete benchmarkCache[k];
  }
}
```

- **Lazy invocation** — called only from `renderAnalytics()`; Table, Calendar, Day Exploration paths never reach it _per Req 3.4, 11.1, 11.2_.
- **Independence from `historicalPriceCache`** — that cache is keyed `SYMBOL|YYYY-MM-DD` and stores scalar closes; `benchmarkCache` is keyed `SYMBOL|FROM|TO` and stores arrays. A benchmark close on a traded day may duplicate across the two caches, which is intentional because purging the benchmark view must not evict unrelated per-day data used by sparklines.

#### 2.3 Return alignment — `alignReturns(dailyDeltas, equityCurve, benchmarkSeries, periodBounds)`

Pure function. Produces the `Aligned_Return_Pairs` array used by every downstream metric _per Requirements 4.1, 4.2, 4.3, 4.4_.

**Inputs**
- `dailyDeltas: Array<{date, delta, totalPnl}>` — from `computeDailyDeltas()`.
- `equityCurve: Array<{date, equity, dayStartEquity}>` — from `resolveEquityCurve(deltas)`.
- `benchmarkSeries: Array<{date, close}>` — from `fetchBenchmarkSeries()`.
- `periodBounds: { start, end }` — from `resolvePeriodBounds()`.

**Output**
- `Array<{ date, portRet, benchRet }>` — one entry per trading day present in _both_ series, sorted ascending by date.

**Algorithm**

```
function alignReturns(dailyDeltas, equityCurve, benchmarkSeries, periodBounds):
  // 1. Period starting equity — first equity row whose date >= start.
  const startEq = equityCurve.length ? equityCurve[0].equity : 0
  if !(startEq > 0):                                // Requirement 4.5
    return { pairs: [], startingEquityUnusable: true, startEq }

  // 2. Map benchmark dates → close for O(1) lookup.
  const bClose = new Map(benchmarkSeries.map(r => [r.date, r.close]))

  // 3. Walk benchmarkSeries ONCE to derive prior-close pairs.
  //    benchRet[t] = (close[t] - close[t-1]) / close[t-1]  (Requirement 4.3)
  const benchRetByDate = new Map()
  for i in 1..benchmarkSeries.length - 1:
    const prev = benchmarkSeries[i - 1]
    const cur  = benchmarkSeries[i]
    if cur.date < periodBounds.start or cur.date > periodBounds.end: continue
    if prev.close <= 0 or !isFinite(prev.close): continue            // edge
    benchRetByDate.set(cur.date, (cur.close - prev.close) / prev.close)

  // 4. Portfolio daily return = delta / startingEquity   (Requirement 4.2)
  //    Intersect with benchmark dates                    (Requirement 4.4)
  const pairs = []
  for d of dailyDeltas:
    if d.date < periodBounds.start or d.date > periodBounds.end: continue
    if !benchRetByDate.has(d.date): continue
    const portRet = d.delta / startEq
    if !isFinite(portRet): continue
    pairs.push({ date: d.date, portRet, benchRet: benchRetByDate.get(d.date) })

  return { pairs, startingEquityUnusable: false, startEq }
```

Edge notes baked in above:
- First date of the benchmark series has no prior close → skipped (no return defined).
- Any benchmark row whose prior close is zero or non-finite → skipped (would divide by zero).
- Any portfolio day missing from the benchmark series → skipped (intersection).

#### 2.4 Metric primitives

All are pure functions over `pairs = Array<{portRet, benchRet}>`. Each returns either a finite `number` or `null` (meaning Unavailable_Marker) _per Requirement 6.8_.

```javascript
// Requirement 5.1 — Beta
function computeBeta(pairs) {
  if (pairs.length < 2) return null;
  const meanP = mean(pairs, 'portRet');
  const meanB = mean(pairs, 'benchRet');
  let cov = 0, varB = 0;
  for (const p of pairs) {
    cov  += (p.portRet  - meanP) * (p.benchRet - meanB);
    varB += (p.benchRet - meanB) * (p.benchRet - meanB);
  }
  if (varB === 0) return null;                       // Requirement 6.5
  return cov / varB;                                 // populations (n in both)
}

// Requirement 5.2, 5.3 — Alpha annualized
function computeAlphaAnnualized(pairs, beta) {
  if (pairs.length < 2 || beta == null) return null;
  const meanP = mean(pairs, 'portRet');
  const meanB = mean(pairs, 'benchRet');
  const intercept = meanP - beta * meanB;
  return intercept * 252;                            // fractional annualized
}

// Requirement 5.4 — Pearson correlation
function computeCorrelation(pairs) {
  if (pairs.length < 2) return null;
  const mp = mean(pairs, 'portRet'), mb = mean(pairs, 'benchRet');
  let sp = 0, sb = 0, spb = 0;
  for (const p of pairs) {
    const dp = p.portRet - mp, db = p.benchRet - mb;
    sp += dp * dp; sb += db * db; spb += dp * db;
  }
  if (sp === 0 || sb === 0) return null;             // Requirement 6.6
  return spb / Math.sqrt(sp * sb);
}

// Requirement 5.5 — Tracking error (annualized stddev of excess returns)
// Uses sample std dev (n-1) to match Sharpe's convention elsewhere in Analytics.
function computeTrackingError(pairs) {
  if (pairs.length < 2) return null;
  const ex = pairs.map(p => p.portRet - p.benchRet);
  const m  = ex.reduce((s, x) => s + x, 0) / ex.length;
  const v  = ex.reduce((s, x) => s + (x - m) * (x - m), 0) / (ex.length - 1);
  return Math.sqrt(v) * Math.sqrt(252);              // >= 0 by construction
}

// Requirement 5.6 — Information ratio
function computeInformationRatio(alphaAnnualized, trackingError) {
  if (alphaAnnualized == null || trackingError == null) return null;
  if (trackingError === 0) return null;              // Requirement 6.7
  return alphaAnnualized / trackingError;
}

// Requirement 5.7, 5.8 — period-level returns
function computePeriodReturn(equityStart, equityEnd) {
  if (!isFinite(equityStart) || equityStart === 0) return null;  // Requirement 4.5
  return (equityEnd - equityStart) / equityStart;
}

// Requirement 5.9 — relative return
function computeRelativeReturn(portReturn, benchReturn) {
  if (portReturn == null || benchReturn == null) return null;
  return portReturn - benchReturn;
}
```

`mean(pairs, field)` is a tiny helper `pairs.reduce((s, p) => s + p[field], 0) / pairs.length`.

Beta and Correlation use population covariance/variance (the `n` cancels in the ratio, so the choice is cosmetic). Tracking Error uses sample standard deviation (`n−1`) to match the Sharpe convention already in the Analytics codebase.

#### 2.5 Insufficient-data handling — `isSufficientSample(n)`

```javascript
function isSufficientSample(n) {
  const min = (typeof window.TJ_BENCHMARK_MIN_DAYS === 'number'
               && Number.isInteger(window.TJ_BENCHMARK_MIN_DAYS)
               && window.TJ_BENCHMARK_MIN_DAYS > 0)
            ? window.TJ_BENCHMARK_MIN_DAYS
            : 20;                                    // Requirement 6.2, 6.3
  return n >= min;
}
```

**Matrix — what renders when the sample is insufficient** _per Requirements 6.1 and 6.4_:

| Metric | Days < min | Days >= min but zero `var(bench)` | Days >= min but zero stddev in either series | Tracking_Error == 0 |
|---|---|---|---|---|
| Portfolio_Period_Return | render | render | render | render |
| Benchmark_Period_Return | render | render | render | render |
| Relative_Return | render | render | render | render |
| Beta | — | — (popover: "benchmark variance zero") | render | render |
| Alpha_Annualized | — | — | render | render |
| Correlation | — | render | — (popover: "zero variance") | render |
| Tracking_Error | — | render | render | render |
| Information_Ratio | — | — | render | — (popover: "division by zero") |
| Days_Compared | always render |

#### 2.6 Rendering — Benchmark Comparison Section

**HTML skeleton** (added inside `#analytics-wrap`, after the Rollups section) _per Requirement 7.1, 7.2_:

```html
<section class="analytics-section" data-section="benchmark">
  <div class="analytics-section-header">
    <span class="collapse-caret">▼</span>
    <h3>Benchmark Comparison <span id="bench-symbol-label" class="bench-sym"></span></h3>
  </div>
  <div class="analytics-section-body">
    <div id="bench-unavailable-banner" class="bench-banner" hidden></div>
    <div id="bench-metrics-grid"></div>
    <div class="bench-chart-wrap">
      <div class="bench-chart-header">
        <span class="bench-chart-title">Equity Curve — Portfolio vs Benchmark</span>
        <label class="bench-overlay-toggle">
          <input type="checkbox" id="bench-overlay-toggle" checked>
          Show benchmark
        </label>
      </div>
      <canvas id="an-equity-canvas" height="180"></canvas>
    </div>
  </div>
</section>
```

**Metric card template** (rendered by `renderBenchmarkSection()`):

```html
<div class="bench-card" data-metric="beta">
  <div class="bench-card-head">
    <span class="bench-card-label">Beta</span>
    <button type="button" class="bench-info-btn" aria-label="About Beta"
            data-metric="beta">ⓘ</button>
  </div>
  <div class="bench-card-value" data-cls="neu">1.24</div>
</div>
```

Relative Return gets the sign class applied to `.bench-card-value[data-metric="relative_return"]` _per Requirement 7.4_:

```javascript
function valueClass(metric, value) {
  if (metric !== 'relative_return' || value == null) return 'neu';
  return value > 0 ? 'pos' : value < 0 ? 'neg' : 'neu';
}
```

**CSS sketch** (extending the existing `.analytics-section` pattern):

```css
#bench-metrics-grid{
  display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;
}
.bench-card{background:var(--panel);border:1px solid var(--border);
  border-radius:6px;padding:10px 12px;}
.bench-card-head{display:flex;align-items:center;justify-content:space-between;
  font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.3px;}
.bench-info-btn{background:none;border:0;cursor:pointer;color:var(--muted);
  font-size:12px;padding:0 2px;line-height:1;}
.bench-info-btn:hover,.bench-info-btn:focus-visible{color:var(--accent);}
.bench-card-value{font-size:16px;font-weight:700;color:var(--text);margin-top:4px;}
.bench-card-value[data-cls="pos"]{color:var(--green);}
.bench-card-value[data-cls="neg"]{color:var(--red);}
.bench-card-value[data-cls="neu"]{color:var(--text);}
.bench-banner{background:var(--panel);border:1px solid var(--border);
  border-left:3px solid var(--red);border-radius:6px;padding:10px 12px;
  display:flex;gap:8px;align-items:center;margin-bottom:10px;}
.bench-banner .action-btn{margin-left:auto;}
.bench-chart-wrap{margin-top:14px;}
.bench-chart-header{display:flex;align-items:center;justify-content:space-between;
  font-size:11px;color:var(--muted);margin-bottom:6px;}
.bench-overlay-toggle{display:flex;align-items:center;gap:6px;user-select:none;
  cursor:pointer;}
```

**Collapse state**: The section reuses the existing `#analytics-wrap .analytics-section-header` click handler that toggles `.collapsed` — no new code needed _per Requirement 7.5_.

#### 2.7 Info Popovers — `showMetricInfo(metricKey, anchorEl, currentValue)`

A single popover element is appended once to `<body>` (outside the Analytics section so collapsing doesn't bury it) and reused.

```html
<div id="bench-popover-root" class="bench-popover" role="tooltip" hidden>
  <div class="bench-popover-title"></div>
  <div class="bench-popover-desc"></div>
  <div class="bench-popover-formula"></div>
  <div class="bench-popover-range"></div>
  <div class="bench-popover-context"></div>
</div>
```

```javascript
function showMetricInfo(metricKey, anchorEl, currentValue) {
  const info = METRIC_INFO[metricKey];
  if (!info) return;
  const root = document.getElementById('bench-popover-root');
  root.querySelector('.bench-popover-title').textContent = info.title;
  root.querySelector('.bench-popover-desc').textContent = info.description;
  root.querySelector('.bench-popover-formula').textContent = 'Formula: ' + info.formula;
  root.querySelector('.bench-popover-range').textContent = 'Good range: ' + info.goodRange;
  root.querySelector('.bench-popover-context').textContent =
    info.contextTemplate(currentValue);
  // Position under the anchor; clamp to viewport
  const r = anchorEl.getBoundingClientRect();
  root.style.top  = (window.scrollY + r.bottom + 6) + 'px';
  root.style.left = Math.max(8, window.scrollX + r.left - 120) + 'px';
  root.hidden = false;
  root.dataset.anchor = anchorEl.dataset.metric;
}

function hideMetricInfo() {
  const root = document.getElementById('bench-popover-root');
  if (root) { root.hidden = true; delete root.dataset.anchor; }
}
```

**Wiring** (at most one popover visible, dismissal, keyboard, a11y _per Requirement 8_):

```javascript
document.getElementById('bench-metrics-grid')
  .addEventListener('click', e => {
    const btn = e.target.closest('.bench-info-btn');
    if (!btn) return;                                 // Req 8.2, 8.7
    const root = document.getElementById('bench-popover-root');
    if (!root.hidden && root.dataset.anchor === btn.dataset.metric) {
      hideMetricInfo(); return;                       // toggle off
    }
    showMetricInfo(btn.dataset.metric, btn,
                   currentMetricValues[btn.dataset.metric]);
  });

document.addEventListener('click', e => {
  // Close on outside click (Req 8.4)
  const root = document.getElementById('bench-popover-root');
  if (root.hidden) return;
  if (root.contains(e.target)) return;
  if (e.target.closest('.bench-info-btn')) return;
  hideMetricInfo();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') hideMetricInfo();           // Req 8.4
});
// Native <button> covers tab-focus + Enter/Space (Req 8.5);
// role="tooltip" on the popover root handles screen reader semantics (Req 8.6).
```

#### 2.8 Equity Curve Overlay — `renderAnalyticsEquityChart()` and `updateBenchmarkOverlay()`

**Reuses the existing Chart.js dependency** (`chart.js@4.4.3` loaded via CDN and already used by the sidebar mini-charts). No new library.

The sidebar `#ch-equity` is dataset-wide and built once in `buildCharts()`; repainting it to show a period-scoped overlay would desync it from the rest of the sidebar stats. A new canvas `#an-equity-canvas` inside the Benchmark section hosts the period-scoped equity plus overlay. Requirement 9.1 is satisfied because the overlay is drawn on top of the equity curve chart _shown in Analytics_ — the sidebar mini-chart stays the dataset-wide summary it has always been.

```javascript
let _analyticsEquityChart = null;

function renderAnalyticsEquityChart(equityCurve, benchSeries, periodBounds, symbol) {
  if (!window.Chart) return;
  const canvas = document.getElementById('an-equity-canvas');
  if (!canvas) return;

  const labels   = equityCurve.map(r => r.date);
  const portData = equityCurve.map(r => r.equity);

  const datasets = [{
    label: 'Portfolio',
    data: portData,
    borderColor: '#6366f1', borderWidth: 1.75, fill: false,
    pointRadius: 0, tension: .25,
  }];

  const overlay = buildBenchmarkOverlayDataset(
    equityCurve, benchSeries, periodBounds, symbol
  );
  if (overlay) datasets.push(overlay);                // Req 9.1, 9.7

  if (_analyticsEquityChart) _analyticsEquityChart.destroy();
  _analyticsEquityChart = new Chart(canvas, {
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

**Rebase formula** _per Requirement 9.2_:

```javascript
function buildBenchmarkOverlayDataset(equityCurve, benchSeries, periodBounds, symbol) {
  if (!benchSeries || !benchSeries.length || !equityCurve.length) return null;
  const startEq = equityCurve[0].equity;
  // Find the first benchmark close whose date >= periodBounds.start.
  const firstBench = benchSeries.find(r => r.date >= periodBounds.start);
  if (!firstBench || firstBench.close <= 0) return null;
  const closeStart = firstBench.close;
  const byDate = new Map(benchSeries.map(r => [r.date, r.close]));

  const rebased = equityCurve.map(row => {
    const c = byDate.get(row.date);
    return (c != null && isFinite(c) && closeStart > 0)
      ? startEq * (c / closeStart)
      : null;                                          // gap day → Chart.js skips
  });
  return {
    label: symbol,                                     // Req 9.7
    data: rebased,
    borderColor: '#6b7280', borderWidth: 1.25,
    borderDash: [4, 3],                                // Req 9.3
    fill: false, pointRadius: 0, tension: .25,
  };
}

function updateBenchmarkOverlay(show) {
  // Toggle without re-fetching anything (Req 9.4, 9.5).
  if (!_analyticsEquityChart) return;
  const ds = _analyticsEquityChart.data.datasets;
  for (const d of ds) if (d.label !== 'Portfolio') d.hidden = !show;
  _analyticsEquityChart.update();
}
```

Toggle persistence: the `#bench-overlay-toggle` checkbox state is kept in a module-level `let benchOverlayVisible = true;`. Every subsequent `renderAnalytics()` re-applies it via `updateBenchmarkOverlay(benchOverlayVisible)`. No localStorage persistence across reloads (matches Phase 4 collapsible state behavior).

**No benchmark data available** _per Requirement 9.6_: `buildBenchmarkOverlayDataset` returns null, the chart renders portfolio-only, and `renderBenchmarkSection` emits a small note reading `Benchmark data unavailable` below the chart header.

#### 2.9 Error banner — `renderBenchmarkUnavailable(symbol)`

```javascript
function renderBenchmarkUnavailable(symbol) {
  const host = document.getElementById('bench-unavailable-banner');
  host.hidden = false;
  host.innerHTML =
    '<span class="bench-banner-msg">Benchmark ' + escapeHtml(symbol)
    + ' data unavailable</span>'
    + '<button type="button" class="action-btn bench-retry-btn">Retry</button>';
  host.querySelector('.bench-retry-btn').onclick = () => {
    purgeBenchmarkCacheFor(symbol);                    // Req 10.2
    host.hidden = true;
    renderAnalytics();                                 // re-invoke full pipeline
  };
}
```

Triggered when `fetchBenchmarkSeries` throws, returns empty, or returns a series where no date intersects the portfolio's trading days _per Requirement 10.1_.

#### 2.10 Integration with `renderAnalytics()`

The existing orchestrator gets one addition at the end, after the current three render calls:

```javascript
async function renderAnalytics() {
  // ...existing steps: resolvePeriodBounds, fetch prices, computeDailyDeltas,
  // categorizeDaysMap, resolveEquityCurve, compute existing metrics, render
  // Key Metrics / Action vs Hold / Rollups...

  // ── NEW: Benchmark Comparison ──
  try {
    const symbol = resolveBenchmarkSymbol();
    document.getElementById('bench-symbol-label').textContent = '(' + symbol + ')';
    let series;
    try {
      series = await fetchBenchmarkSeries(symbol, start, end);
    } catch (_) {
      series = null;
    }
    if (!series || series.length === 0) {
      renderBenchmarkUnavailable(symbol);              // Req 10.1
      renderAnalyticsEquityChart(equityCurve, null, { start, end }, symbol);
      return;
    }
    document.getElementById('bench-unavailable-banner').hidden = true;

    const aligned = alignReturns(deltas, equityCurve, series, { start, end });
    const metrics = deriveBenchmarkMetrics(aligned, equityCurve, series,
                                           { start, end });
    renderBenchmarkSection(symbol, aligned, metrics);
    renderAnalyticsEquityChart(equityCurve, series, { start, end }, symbol);
    updateBenchmarkOverlay(benchOverlayVisible);
  } catch (e) {
    console.error('benchmark render failed', e);
    renderBenchmarkUnavailable(resolveBenchmarkSymbol());
  }
}
```

`deriveBenchmarkMetrics` is a thin composer that calls each primitive, places the results in a single `{ beta, alpha, correlation, trackingError, infoRatio, portReturn, benchReturn, relativeReturn, daysCompared }` object, and stores that object in `currentMetricValues` so the popover context line can read the live value.

The existing collapse handler in `#analytics-wrap .analytics-section-header` already matches the new `<section data-section="benchmark">` — it binds on any element with that class, so no extra wiring is required _per Requirement 7.5_.

## Data Structures

### `benchmarkCache` entries

```javascript
{
  "SPY|2025-01-01|2025-03-31": [
    { date: "2025-01-02", close: 467.12 },
    { date: "2025-01-03", close: 470.05 },
    // ...
  ],
  "SPY|2024-01-01|2024-12-31": [ ... ]
}
```

### `Aligned_Return_Pairs`

```javascript
[
  { date: "2025-01-02", portRet:  0.0123, benchRet:  0.0091 },
  { date: "2025-01-03", portRet: -0.0044, benchRet:  0.0012 },
  // ...
]
```

### `METRIC_INFO`

Single source of truth for popover copy. One entry per metric key — `beta`, `alpha`, `correlation`, `tracking_error`, `info_ratio`, `portfolio_return`, `benchmark_return`, `relative_return`. Each entry has the shape `{ title, description, formula, goodRange, contextTemplate }` where `contextTemplate(value)` returns the final "your value" sentence given the live computed value (or `null`).

```javascript
const METRIC_INFO = {
  beta: {
    title: 'Beta',
    description: 'How much your portfolio moves when the benchmark moves 1%.',
    formula: 'cov(port, bench) / var(bench)',
    goodRange: '0.8 – 1.2 tracks the market; <1 is defensive; >1 is aggressive.',
    contextTemplate: v => v == null
      ? 'Not enough data to compute beta for this period.'
      : 'Your beta is ' + v.toFixed(2) + '.',
  },
  // ...seven more entries of the same shape...
};
```

### Module-level state attached to `window`

Nothing that affects cross-function correctness is attached to `window`; configuration hooks are read from `window` and cached locally:

| Name | Type | Purpose |
|---|---|---|
| `window.TJ_BENCHMARK` | string | User override for benchmark ticker; read by `resolveBenchmarkSymbol` |
| `window.TJ_BENCHMARK_MIN_DAYS` | positive integer | User override for Minimum_Sample_Size; read by `isSufficientSample` |

Non-exported module state (closure scope inside the main script block):

| Name | Type | Purpose |
|---|---|---|
| `_resolvedBenchmarkSymbol` | string &#124; null | Memoized benchmark resolution |
| `benchmarkCache` | `Record<string, Array>` | `(symbol, from, to)` → series |
| `_analyticsEquityChart` | `Chart` &#124; null | Chart.js instance for `#an-equity-canvas` |
| `benchOverlayVisible` | boolean (default true) | Persistent overlay toggle state _per Req 9.4, 9.5_ |
| `currentMetricValues` | object | Latest computed metrics, keyed by metric id, for popover context line |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Property-based testing applies cleanly here because every metric primitive is a pure function of the `pairs` array, and Requirement 12 already articulates the mathematical invariants the implementation must uphold. The derivations below are the consolidated set after reflection — redundant sub-properties (individual formula checks for each metric) are absorbed into the universal identity properties from Requirement 12 where possible, so each property below carries unique validation value.

### Property 1: Correlation is bounded in `[-1, 1]`

*For any* `Aligned_Return_Pairs` array of length ≥ 2 where both series have strictly positive variance, the value returned by `computeCorrelation(pairs)` SHALL be a finite number in the closed interval `[-1, 1]`.

**Validates: Requirements 12.1, 5.4**

### Property 2: Identical series yield β=1, ρ=1, α=0, TE=0

*For any* `Aligned_Return_Pairs` array of length ≥ 2 where `pair.portRet === pair.benchRet` for every pair and `var(benchRet) > 0`, the implementation SHALL produce `computeBeta(pairs) == 1.0`, `computeCorrelation(pairs) == 1.0`, `computeAlphaAnnualized(pairs, 1.0) == 0`, and `computeTrackingError(pairs) == 0`, each within a numerical tolerance of `1e-9`.

**Validates: Requirements 12.2**

### Property 3: Opposite series yield β=−1, ρ=−1

*For any* `Aligned_Return_Pairs` array of length ≥ 2 where `pair.portRet === -pair.benchRet` for every pair and `var(benchRet) > 0`, the implementation SHALL produce `computeBeta(pairs) == -1.0` and `computeCorrelation(pairs) == -1.0`, each within a numerical tolerance of `1e-9`.

**Validates: Requirements 12.3**

### Property 4: No NaN or Infinity under any input

*For any* `Aligned_Return_Pairs` array, for every metric produced by `computeBeta`, `computeAlphaAnnualized`, `computeCorrelation`, `computeTrackingError`, `computeInformationRatio`, `computePeriodReturn`, and `computeRelativeReturn`, the result SHALL be either a finite `number` or `null`. Under no input SHALL the result be `NaN`, `Infinity`, or `-Infinity`.

**Validates: Requirements 6.8, 12.4**

### Property 5: Tracking error is non-negative

*For any* `Aligned_Return_Pairs` array of length ≥ 2, the value returned by `computeTrackingError(pairs)` SHALL be either `null` or a finite number ≥ 0.

**Validates: Requirements 12.5, 5.5**

### Property 6: Relative return identity

*For any* finite numbers `portReturn` and `benchReturn`, `computeRelativeReturn(portReturn, benchReturn)` SHALL equal `portReturn − benchReturn` within a numerical tolerance of `1e-9`.

**Validates: Requirements 12.6, 5.9**

### Property 7: Information ratio identity when TE > 0

*For any* finite `alphaAnnualized` and any `trackingError > 0`, `computeInformationRatio(alphaAnnualized, trackingError)` SHALL equal `alphaAnnualized / trackingError` within a numerical tolerance of `1e-9`.

**Validates: Requirements 12.7, 5.6**

### Property 8: Benchmark dates superset of portfolio dates post-backfill

*For any* portfolio of positions with earliest `open_date` `E` and latest `close_date` or today `L`, after a successful invocation of `backfill_all()`, the set of dates present in `daily_prices` for the Benchmark_Symbol SHALL contain every weekday in `[E, L]` for which the benchmark ticker has a Yahoo close.

**Validates: Requirements 12.8, 2.1, 2.6**

### Property 9: `alignReturns` date partition and formulas

*For any* `dailyDeltas`, `equityCurve`, and `benchmarkSeries` covering overlapping date ranges with `equityCurve[0].equity > 0`, the `pairs` array returned by `alignReturns` SHALL satisfy:
- `pairs.map(p => p.date)` equals the set `{ d : d ∈ dailyDeltas.dates ∩ benchmarkSeries.dates[1..] ∩ [periodBounds.start, periodBounds.end] }` in ascending order
- For every pair `p`, `p.portRet == dailyDeltas.find(p.date).delta / equityCurve[0].equity`
- For every pair `p`, `p.benchRet == (close[p.date] − close[priorDate]) / close[priorDate]` where `priorDate` is the preceding date in `benchmarkSeries`
- All produced `portRet` and `benchRet` values are finite

**Validates: Requirements 4.2, 4.3, 4.4**

### Property 10: `fetchBenchmarkSeries` issues one network request per distinct triple

*For any* sequence of `fetchBenchmarkSeries(symbol, from, to)` invocations within a single page lifetime with no intervening `purgeBenchmarkCacheFor()` call, the number of distinct `(symbol, from, to)` triples requested SHALL equal the number of network calls made to `/api/history`.

**Validates: Requirements 3.2, 3.3, 11.3**

### Property 11: Equity overlay rebase formula

*For any* `equityCurve` with `equityCurve[0].equity > 0` and any `benchmarkSeries` whose first in-period close `C₀ > 0`, the `rebased[i]` value produced by `buildBenchmarkOverlayDataset` for each date `d` in `equityCurve` that has a matching benchmark close `C_d` SHALL equal `equityCurve[0].equity * (C_d / C₀)`; for dates where no matching benchmark close exists, `rebased[i]` SHALL be `null`.

**Validates: Requirements 9.2**

## Edge Cases Catalog

Enumerated from Requirements 5, 6, 9, 10, 11. Each row describes the triggering input shape and the defined behavior.

| # | Condition | Behavior |
|---|---|---|
| 1 | Period too short — `pairs.length < min` | Beta, Alpha, Corr, TE, IR render `—`; period returns still render _per Req 6.1, 6.4_ |
| 2 | Zero benchmark variance — all `benchRet` equal | Beta and Alpha render `—`, popover says "benchmark variance is zero" _per Req 6.5_ |
| 3 | Zero portfolio variance — all `portRet` equal | Correlation renders `—`, popover says "correlation undefined when either series has zero variance" _per Req 6.6_ |
| 4 | Zero tracking error — excess returns all equal | Information_Ratio renders `—`, popover says "division by zero" _per Req 6.7_ |
| 5 | Period starting equity ≤ 0 | `alignReturns` returns `startingEquityUnusable: true`; all regression metrics render `—` with a note "equity-based return normalization not possible" _per Req 4.5_ |
| 6 | Missing benchmark price on a portfolio trading day | Date skipped in the intersection; Days_Compared reflects the reduced count _per Req 4.4, 10.3_ |
| 7 | Missing benchmark price on every day (empty series / fetch 500) | Error banner with Retry; equity chart draws portfolio line only; overlay note shown _per Req 9.6, 10.1_ |
| 8 | Benchmark override to invalid ticker | Backend: backfill logs failure and leaves existing history untouched _per Req 10.5_. Frontend: `/api/history` returns empty → banner + Retry _per Req 10.1_ |
| 9 | Page reload mid-fetch | No persistent cache; the next Analytics view re-issues `fetchBenchmarkSeries`. Harmless. |
| 10 | Switching period filter during an in-flight fetch | Each `renderAnalytics()` call awaits its own fetch; an earlier in-flight call simply resolves into an orphaned `benchmarkCache` entry. The latest render wins because it overwrites the DOM last. |
| 11 | Toggling equity overlay during a re-compute | `updateBenchmarkOverlay` is defensive — it checks `_analyticsEquityChart` is non-null. If toggled before the first render completes, the next `renderAnalytics()` re-applies the toggle state _per Req 9.4, 9.5_ |
| 12 | Benchmark series prior close is zero or non-finite | That day's `benchRet` is skipped _per Req 4.3_; downstream metrics never see NaN |
| 13 | First date of benchmark series in period | Has no prior close → skipped (no return defined) |
| 14 | `window.TJ_BENCHMARK` set to empty string or whitespace | `resolveBenchmarkSymbol` falls back to `SPY` and logs a console warning _per Req 1.5_ |
| 15 | `window.TJ_BENCHMARK_MIN_DAYS` set to non-positive or non-integer | Ignored; default 20 used _per Req 6.2, 6.3_ |
| 16 | User never opens Analytics | No fetch, no compute, no DOM work _per Req 11.1, 11.2_. Backfill still runs on import (server-side) _per Req 11.6_ |

## Testing Strategy

### Property-based tests

Property-based testing applies cleanly to this feature: all metric computations are pure functions of the `pairs` array, and the universal properties listed in Requirement 12 map directly to PBT assertions. We use the `fast-check` library loaded via CDN in a standalone `tests/benchmark_pbt.html` harness — consistent with Phase 5 (`symbol-charts`).

**Library**: `fast-check` via `<script src="https://cdn.jsdelivr.net/npm/fast-check@3/lib/fast-check.min.js">`.

**Configuration**: minimum 100 iterations per property test. Each test carries a tag comment:

```javascript
// Feature: benchmark-comparison, Property 1: Correlation lies in [-1, 1]
fc.assert(fc.property( /* ... */ ), { numRuns: 200 });
```

| Property | Test target | Generator strategy |
|---|---|---|
| P1: correlation in `[-1, 1]` | `computeCorrelation` | Arbitrary `pairs` arrays of length 20..500 with finite floats; require both series have non-zero variance |
| P2: identical series → β=1, ρ=1, α=0, TE=0 | all primitives | Generate one float array; set `portRet = benchRet`; assert each equality within `1e-9` _per Req 12.2_ |
| P3: opposite series → β=−1, ρ=−1 | `computeBeta`, `computeCorrelation` | Generate one float array; set `portRet = −benchRet`; assert within `1e-9` _per Req 12.3_ |
| P4: constant zero portfolio → no NaN/Infinity | all primitives | Generate `benchRet` randomly, fix `portRet = 0`; every result must be finite or strictly `null` (never NaN, never Infinity) _per Req 12.4, 6.8_ |
| P5: tracking error ≥ 0 | `computeTrackingError` | Arbitrary `pairs`; assert result is `null` or `>= 0` _per Req 12.5_ |
| P6: `portReturn − benchReturn == relativeReturn` | `computeRelativeReturn` | Arbitrary finite floats; assert within `1e-9` _per Req 12.6_ |
| P7: `infoRatio == alpha / te` when `te > 0` | composite | Random `alpha`, random positive `te`; assert identity within `1e-9` _per Req 12.7_ |
| P8: benchmark dates superset of portfolio dates post-backfill | integration | Spin up sqlite in-memory, seed `positions` with random open/close dates, run `backfill_all()` against a mock Yahoo that returns a contiguous weekday series for `SPY`, assert every portfolio trading day in the period has a matching `daily_prices` row for `SPY` _per Req 12.8_ |

**Additional properties** beyond Req 12 that fall out of the design and are worth testing:

| Property | Rationale |
|---|---|
| `alignReturns` is pure | Calling twice with the same inputs yields identical output arrays |
| `benchmarkCache` idempotence | Two calls to `fetchBenchmarkSeries(symbol, from, to)` with the same args result in exactly one network request _per Req 3.2_ |
| `resolveBenchmarkSymbol` is deterministic after first call | _per Req 1.4_ |

### Unit tests (example-based)

Cover the edge-case catalog concretely:

| Test | Validates |
|---|---|
| Benchmark section hidden (`#benchmark` section not rendered) during Table/Calendar view | Req 11.1, 11.4 |
| Switching to Analytics triggers exactly one `/api/history` call for the benchmark | Req 3.1, 3.4 |
| `TJ_BENCHMARK = '  qqq '` resolves to `'QQQ'` | Req 1.3 |
| `TJ_BENCHMARK = ''` falls back to `SPY` and emits a console warning | Req 1.5 |
| Days_Compared = 5 with min = 20 → Beta/Alpha/Corr/TE/IR all render `—`; period returns render | Req 6.1, 6.4 |
| Zero `var(bench)` → Beta and Alpha render `—` with tooltip text "benchmark variance is zero" | Req 6.5 |
| Zero stddev in portfolio → Correlation renders `—` with tooltip | Req 6.6 |
| TE = 0 → IR renders `—` with tooltip "division by zero" | Req 6.7 |
| Period starting equity = 0 → all regression metrics `—`, explanatory note | Req 4.5 |
| Fetch failure → banner with Retry; Retry purges cache and re-fetches | Req 10.1, 10.2 |
| Benchmark with partial coverage → Days_Compared reflects the intersection | Req 10.3, 4.6 |
| Popover opens on click, closes on outside click, closes on Escape, closes previous one | Req 8.2, 8.4, 8.7 |
| Info button is reachable via Tab and activates on Enter/Space (native `<button>`) | Req 8.5 |
| Equity overlay toggle ON (default) shows the dashed line; OFF hides it without refetch | Req 9.4, 9.5 |
| Overlay legend entry is labeled with the resolved benchmark symbol | Req 9.7 |
| Filter change triggers `renderAnalytics()` → benchmark section recomputes | Req 7.6 |

### Integration tests

| Test | Validates |
|---|---|
| `backfill_all()` adds `SPY` to `daily_prices` on a DB with no prior benchmark rows | Req 2.1, 2.6 |
| `backfill_all()` is idempotent — second run fetches zero benchmark rows | Req 2.7 |
| Yahoo error for the benchmark ticker logs to import log and does not abort other symbols | Req 2.5, 10.5 |
| `TJ_BENCHMARK_SYMBOL=QQQ` env var causes `backfill_all()` to cache `QQQ` alongside `SPY` history | Req 10.4 |
| Setting `window.TJ_BENCHMARK = 'QQQ'` at runtime renders the Analytics section with `(QQQ)` label | Req 1.2, 7.2 |

### Test harness

- **Frontend PBT**: `tests/benchmark_pbt.html` — standalone page, fast-check via CDN, opened manually in a browser. Matches Phase 5 convention.
- **Python integration**: `tests/test_benchmark_backfill.py` — stdlib `unittest`, sqlite in-memory, monkey-patched `fetch_prices_from_yahoo`. Matches existing Phase 1/2 test conventions.

## Performance Considerations

**Budget**: < 50 ms for a one-year period (~ 252 Aligned_Return_Pairs) measured with `performance.now()` around the metric compute pass _per Requirements 5.10, 11.5_.

**Complexity**: Every primitive is O(n) in `pairs.length`.

- `alignReturns`: one pass over `dailyDeltas` + one pass over `benchmarkSeries` → O(n)
- `computeBeta`: one pass for means, one for covariance/variance → O(n)
- `computeCorrelation`: one pass for means, one for sums → O(n)
- `computeTrackingError`: one pass for excess, one for variance → O(n)
- `computeAlphaAnnualized`, `computeInformationRatio`: O(1) composition

Total ≈ 6 linear passes × 252 ≈ 1,500 float ops, which completes in well under 1 ms on any current CPU. The 50 ms budget is effectively a loose upper bound.

**The only real latency source is the network fetch** of the benchmark series on first view. Mitigations:

1. **Cache hit on subsequent views** — `benchmarkCache` keyed by `(symbol, from, to)` _per Req 3.2, 3.3, 11.3_.
2. **Lazy invocation** — no network traffic while Table or Calendar View is active _per Req 11.1, 11.2_.
3. **Server-side `/api/history` reads from `daily_prices`** which has been backfilled during the import — not from Yahoo at render time. The only time the frontend pays a Yahoo round-trip is if the user pastes a benchmark override whose history isn't cached yet, which is out of the happy path.

**Page-load impact**: zero. The benchmark module is defined as plain functions; no state initialization runs until `renderAnalytics()` is called, which only happens after the user clicks the Analytics view toggle _per Req 11.6_.

## Rollout and Compatibility

- **Existing DBs**: First post-upgrade run of any import script invokes `backfill_all()`, which now also backfills the benchmark's full history from the earliest `open_date` through today. No migration script needed _per Req 2.6_.
- **No Analytics users**: Users who only ever open Table or Calendar View pay zero frontend cost — no fetch, no compute, no DOM. The server-side backfill cost is a small increment over existing per-symbol backfill and runs only during imports.
- **Benchmark override**: Setting `window.TJ_BENCHMARK = 'QQQ'` in the browser (for example via a bookmarklet or a simple `<script>` appended to `dashboard.html`) switches the active benchmark without any code change. Setting `TJ_BENCHMARK_SYMBOL=QQQ` before running an import backfills `QQQ` history server-side.
- **Multiple benchmarks accumulate**: Changing benchmarks across runs leaves multiple tickers in `daily_prices` (old and new). That is harmless — the frontend only reads whichever ticker is active for the current page lifetime, and the rows obey the existing `(symbol, date)` UNIQUE constraint.
- **Backward compatibility**: `backfill_all()` signature is unchanged; `import_daily.py` and `import_tradeviz.py` keep calling it as before. `/api/history` and `/api/history-batch` are unchanged. Chart.js is already loaded.
- **Sidebar mini-chart unchanged**: `#ch-equity` still shows the dataset-wide realized equity curve. The Analytics benchmark overlay draws on a _new_ canvas (`#an-equity-canvas`) inside the Benchmark section, so the sidebar continues to match the rest of the sidebar stats.

## Deferred / Out of Scope

These were discussed and explicitly deferred; they are listed here so future phases can pick them up cleanly.

- **Multi-benchmark side-by-side view** — comparing against two or more benchmarks at once (e.g. SPY and QQQ in the same metric grid). Would require reshaping `benchmarkCache` and the metric grid.
- **Benchmark indicators on Table / Calendar / Day Exploration** — e.g. a day cell tinted if portfolio beat benchmark on that day. Deferred to keep the scope strictly inside Analytics.
- **Rolling-window Beta** — a time-series of Beta across the period (e.g. 30-day rolling) plotted as a chart. Valuable but requires a second chart and a different data model.
- **Treynor Ratio** — another risk-adjusted return variant. Easy to add once Beta is validated, but not in the Requirement 5 metric set.
- **Custom benchmark blending** — weighted mixes like 60% SPY + 40% AGG. Would require a frontend UI for weights and a downstream re-compute of `Benchmark_Daily_Return`.
- **Alpha confidence intervals / t-statistics** — regression diagnostics. Out of scope because they need a stats library or a careful hand-rolled implementation.
- **Persisted overlay toggle across reloads** — overlay toggle resets to ON on each reload (matches Phase 4 collapsible-section convention). A localStorage hook can be added cheaply if requested.
