# Design Document: Account Equity + TWR / IRR / Active Return (Phase 12)

## Overview

Phase 12 takes the Phase 11 cash-flow foundation and uses it to compute real account equity over time. Once we have that, every broken Analytics percentage-return metric gets a sane denominator — Portfolio Return drops from an absurd 1,604% to a plausible number, Beta falls from 125 back into the [−3, +3] range, and Tracking Error collapses from 2,289% to something like 10-30%.

The phase ships four new functions in the compute layer (`buildAccountEquityCurve`, `computeTWR`, `computeIRR`, `computeActiveReturn`), rewires the existing benchmark regression pipeline to use the new equity-derived daily returns, adds an account-scope dropdown at the top of Analytics, replaces the existing single "Portfolio Return" tile with four return tiles (Total $, TWR %, IRR %, Active Return %), rebases the Benchmark chart to percentage, and adds an Account Equity sidebar card.

The phase is additive: two new columns on `accounts`, zero new tables, zero new endpoints, zero new top-level views. The Cash Flows view from Phase 11 is untouched.

### Key design decisions

1. **Pure frontend math.** Every new compute function runs in the browser against data already in `data.js` (positions, trades) plus a single `/api/cash-flows` fetch. No new server endpoints. Keeps the backend surface minimal.
2. **Opening balance as per-account config.** Users who imported CSVs that capture their full account history can leave `opening_balance = 0`. Users like Sharon whose account predates the CSV cutoff can set an opening balance to anchor the equity curve. Defaults to 0 so the system works with zero configuration, degrades gracefully, and provides an obvious knob for users who need it.
3. **Three return metrics side-by-side, not one.** TWR answers "how did the strategy perform" (industry standard, comparable to funds). IRR answers "what did my actual money earn" (timing-sensitive). Active Return answers "how good is my trading when I'm actually trading" (isolates skill from cash allocation). No single metric captures all three questions; showing them together plus info popovers lets the user pick the right lens.
4. **Account scope as Analytics-local state, not global filter.** The existing header Account filter affects the trades display; the new Analytics scope affects equity math. Trying to unify them would force trade-off decisions ("should switching to ROTH in the header narrow the Table too?") that are better left as two explicit dimensions.
5. **MMF exclusion from Deployed_Capital is configurable.** Active Return needs to know which symbols are "parked cash" vs "deployed". A hard-coded list covers Fidelity + Vanguard sweep funds. `window.TJ_MMF_SYMBOLS` override lets users add their own.
6. **Benchmark chart normalized to %, not dual-axis.** Visually simpler; matches industry convention; makes relative performance instantly readable.
7. **Newton-Raphson IRR with TWR as starting guess.** Converges fast on normal portfolios, falls back to `null` cleanly on pathological cases. The fallback path (no external cash flows → IRR = TWR) avoids unnecessary iteration.
8. **Daily TWR chain-linking, not per-cash-flow.** Matches the Sharpe math already in the code, differs from per-cash-flow by <0.1% for typical deposit patterns, simpler to implement and test.
9. **Opening_Date auto-inferred when null.** Users set `opening_balance` without worrying about `opening_date` in most cases; the system defaults to the earliest observed date in the account's cash_flows + trades. Reduces cognitive load while preserving user control when they need it.
10. **No schema touch to `trades`, `positions`, `cash_flows`.** Every Phase 12 addition lives on `accounts` (two columns) or in the frontend compute + render layer.

## Architecture

### System flow

```mermaid
sequenceDiagram
    participant User
    participant Analytics as Analytics View
    participant Scope as Account Scope Dropdown
    participant API as /api/cash-flows
    participant Engine as buildAccountEquityCurve()
    participant Returns as computeTWR / computeIRR / computeActiveReturn
    participant Regression as alignReturns + deriveBenchmarkMetrics
    participant Chart as renderAnalyticsEquityChart

    User->>Analytics: Switch to Analytics view
    Analytics->>Scope: Read _analyticsAccountScope (default 'all')
    Analytics->>API: GET /api/cash-flows?from=&to=&account= (if scoped)
    API-->>Analytics: {rows: [...], total}
    Analytics->>Engine: buildAccountEquityCurve(scope, period)
    Engine->>Engine: Walk trading days, apply cash flows, mark-to-market
    Engine-->>Analytics: [{date, equity, cashFlowIn, cashFlowOut, ...}]
    Analytics->>Returns: computeTWR(equityCurve, cashFlowsByDate)
    Analytics->>Returns: computeIRR(opening, cashFlows, closing, period)
    Analytics->>Returns: computeActiveReturn(equityCurve, openPositionsByDate)
    Returns-->>Analytics: {value, annualized, reason?}
    Analytics->>Regression: alignReturns(equityCurve, benchmarkSeries)
    Regression-->>Analytics: pairs with corrected daily returns
    Analytics->>Analytics: deriveBenchmarkMetrics(pairs)
    Analytics->>Chart: renderAnalyticsEquityChart(equityCurve, benchmark, normalize=true)
    Analytics-->>User: Four return tiles + corrected Benchmark metrics + % chart
```

### Modified components

| Component | Changes |
|---|---|
| `src/db.py` | Add `opening_balance REAL NOT NULL DEFAULT 0` + `opening_date TEXT` ALTER TABLE migrations to `accounts` (idempotent, guarded). |
| `server.py` | Extend `_EXECUTE_ALLOW` regex to permit `UPDATE accounts SET opening_balance\|opening_date`. |
| `tools/set_opening_balance.py` (new) | CLI helper to set `opening_balance` + `opening_date` with confirmation. |
| `dashboard.html` — HTML | Account scope dropdown inside `#analytics-wrap`, four Key Metrics tiles (Total $, TWR %, IRR %, Active Return %), Account Equity sidebar card, info popovers for new metrics. |
| `dashboard.html` — CSS | `.analytics-scope-row`, `.sidebar-equity-card`, `.cf-breakdown-row`. Extends existing `.stat-cell` + popover styles. |
| `dashboard.html` — JS | `buildAccountEquityCurve`, `computeTWR`, `computeIRR`, `computeActiveReturn`, `renderAccountEquityCard`, `renderFourReturnTiles`, `_twrAnomalyCheck`, `_mmf_set`, `fetchCashFlowsForAnalytics`. Rewires `renderAnalytics()` to use the new equity curve as the source of truth. Rewires `alignReturns()` and `renderAnalyticsEquityChart()` for correct denominators and % normalization. Updates existing `computeMaxDrawdown` and `computeSharpeRatio` call sites to pass the new equity curve. |
| `docs/*` | CHANGELOG, ARCHITECTURE, HANDOFF, BACKLOG, KNOWN_ISSUES updates. |

### What does NOT change

- `trades`, `positions`, `position_trades`, `daily_prices`, `day_notes`, `attachments`, `cash_flows` tables
- FIFO logic, position rebuild, `data.js` generation
- Table view, Calendar view, What-If view, Cash Flows view, Day Exploration, Explore panel, Notes system
- `/api/price`, `/api/history`, `/api/day-note`, `/api/attachment`, `/api/rebuild`, `/api/file`, `/api/backup-db`, `/api/db`, `/api/cash-flows`, `/api/history-batch` endpoints
- Phase 4 functions `computeSharpeRatio`, `computeMaxDrawdown`, `computeWinRate`, `computeActionVsHoldBreakdown`, `computeRollups` — their signatures stay the same; only the equity curve they receive as input changes
- Phase 10 functions `resolveBenchmarkSymbol`, `fetchBenchmarkSeries`, `computeBeta`, `computeAlphaAnnualized`, `computeCorrelation`, `computeTrackingError`, `computeInformationRatio`, `computePeriodReturn`, `computeRelativeReturn` — pure metric primitives reused verbatim
- Phase 11 pattern registry, importer, schema, API endpoint

## Components and Interfaces

### 1. Schema migration

Two new columns on `accounts`, added via idempotent `ALTER TABLE ADD COLUMN`:

```python
# In src/db.py, extend the migration block after the existing OHLCV migration
_ACCOUNTS_COLS = (
    ('opening_balance', 'REAL NOT NULL DEFAULT 0'),
    ('opening_date',    'TEXT'),
)

def init_db(conn):
    conn.executescript(SCHEMA)
    # Phase 7 OHLCV migration (existing)
    existing_dp = {row['name'] for row in conn.execute("PRAGMA table_info(daily_prices)")}
    for col, decl in _OHLCV_COLS:
        if col not in existing_dp:
            conn.execute(f"ALTER TABLE daily_prices ADD COLUMN {col} {decl}")

    # Phase 12 accounts migration
    existing_ac = {row['name'] for row in conn.execute("PRAGMA table_info(accounts)")}
    for col, decl in _ACCOUNTS_COLS:
        if col not in existing_ac:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {col} {decl}")
    conn.commit()
```

Fresh installs already have the columns via the updated `CREATE TABLE` in `SCHEMA`; upgraded databases get them via the ALTER loop. Existing `accounts` rows keep `opening_balance = 0`, `opening_date = NULL`.

### 2. Account equity curve — `buildAccountEquityCurve(scope, periodStart, periodEnd)`

The core new function. Returns a deterministic per-trading-day series.

```javascript
/**
 * Build the account equity curve for a given scope over a period.
 *
 * scope: 'all' | { account: '<num>', brokerage: '<brok>' }
 * periodStart, periodEnd: ISO YYYY-MM-DD
 *
 * Returns: Array<{
 *   date: string,
 *   equity: number,            // cumulative equity at END of day
 *   dayStartEquity: number,    // equity at START of day (= prior day's equity)
 *   cashFlowIn: number,        // positive external cash flows on this day
 *   cashFlowOut: number,       // negative external cash flows on this day (signed)
 *   netExternalCashFlow: number, // cashFlowIn + cashFlowOut
 *   realizedPnlDelta: number,  // realized P&L recognized on this day
 *   unrealizedPnlDelta: number,// change in mark-to-market vs prior day
 * }>
 */
function buildAccountEquityCurve(scope, periodStart, periodEnd) {
  const scopedAccounts = _resolveAccountScope(scope);
  const tradingDays = getTradingDaysInRange(periodStart, periodEnd);

  // Aggregate opening balances for in-scope accounts
  const openingByAccount = new Map();
  let totalOpening = 0;
  for (const acct of scopedAccounts) {
    openingByAccount.set(_acctKey(acct), acct.opening_balance || 0);
    totalOpening += acct.opening_balance || 0;
  }

  // Gather cash flows for the full [earliestNeeded, periodEnd] window so we
  // can back-compute equity at periodStart even when it falls mid-history.
  const earliest = _earliestDate(openingByAccount, periodStart);
  const allCashFlows = await fetchCashFlowsForAnalytics(scope, earliest, periodEnd);

  // Filter: at scope='all' or multi-account scope, cancel internal transfer pairs
  // where BOTH sides are in scope. At single-account scope, only the in-scope
  // side appears (the other side was filtered by the /api/cash-flows query).
  const effectiveCashFlows = _collapseInternalPairsAtScope(allCashFlows, scopedAccounts);

  // Walk trading days
  const out = [];
  let runningEquity = totalOpening;
  let priorMTM = 0;

  for (const day of tradingDays) {
    // 1. Cash flows hitting today
    let cashFlowIn = 0, cashFlowOut = 0;
    for (const cf of effectiveCashFlows) {
      if (cf.date.slice(0, 10) !== day) continue;
      if (cf.amount > 0) cashFlowIn += cf.amount;
      else               cashFlowOut += cf.amount;
    }
    const netExternalCashFlow = cashFlowIn + cashFlowOut;
    runningEquity += netExternalCashFlow;

    // 2. Realized P&L from sells that executed today in-scope
    const realizedToday = _sumRealizedForScopeOnDate(scopedAccounts, day);
    runningEquity += realizedToday;

    // 3. Mark-to-market unrealized P&L for open positions in-scope on this day
    const mtmToday = _markToMarketForScopeOnDate(scopedAccounts, day);
    const unrealizedDelta = mtmToday - priorMTM;
    runningEquity += unrealizedDelta;
    priorMTM = mtmToday;

    // 4. Record the day
    out.push({
      date: day,
      equity: runningEquity,
      dayStartEquity: out.length > 0 ? out[out.length - 1].equity : totalOpening,
      cashFlowIn,
      cashFlowOut,
      netExternalCashFlow,
      realizedPnlDelta: realizedToday,
      unrealizedPnlDelta: unrealizedDelta,
    });
  }

  return out;
}
```

Helper functions:

```javascript
function _resolveAccountScope(scope) {
  const all = (DATA.accounts_meta || []).filter(a => !a.is_external);
  if (scope === 'all') return all;
  return all.filter(a => a.account === scope.account && a.brokerage === scope.brokerage);
}

function _acctKey(acct) { return acct.brokerage + '|' + acct.account; }

async function fetchCashFlowsForAnalytics(scope, fromDate, toDate) {
  const params = new URLSearchParams({ from: fromDate, to: toDate });
  if (scope !== 'all') {
    params.set('account', scope.account);
    params.set('brokerage', scope.brokerage);
  }
  const resp = await fetch('/api/cash-flows?' + params);
  if (!resp.ok) throw new Error('cash-flows fetch failed: ' + resp.status);
  return (await resp.json()).rows || [];
}

function _collapseInternalPairsAtScope(rows, scopedAccounts) {
  const scopedKeys = new Set(scopedAccounts.map(a => a.account + '|' + a.brokerage));
  const pairsSeen = new Set();
  const out = [];
  for (const r of rows) {
    if (r.type === 'INTERNAL_TRANSFER' && r.paired_flow_id) {
      const partnerAcct = r.paired_flow ? r.paired_flow.account : r.counterparty_account;
      const partnerBrok = r.paired_flow ? r.paired_flow.brokerage : r.brokerage;
      const partnerKey = partnerAcct + '|' + partnerBrok;
      if (scopedKeys.has(partnerKey)) {
        // Both halves in scope → cancel — skip both
        const canon = Math.min(r.id, r.paired_flow_id);
        pairsSeen.add(canon);
        continue;
      }
      // Only this side in scope → real external flow; keep
    }
    out.push(r);
  }
  return out;
}
```

`_sumRealizedForScopeOnDate` and `_markToMarketForScopeOnDate` compose from `filtered`-equivalent position queries, scoped by account. Full bodies in the task list; they're ~20 lines each using existing `getPrice()` + `DATA.positions` walks.

### 3. TWR — `computeTWR(equityCurve, cashFlowsByDate)`

```javascript
function computeTWR(equityCurve, cashFlowsByDate) {
  if (!equityCurve || equityCurve.length < 2) {
    return { value: null, reason: 'insufficient_data' };
  }

  const dailyReturns = [];
  const anomalousDays = [];

  for (let i = 1; i < equityCurve.length; i++) {
    const prev = equityCurve[i - 1].equity;
    const cur  = equityCurve[i];
    const netFlow = cur.netExternalCashFlow || 0;

    if (!(prev > 0)) continue;  // cannot divide; skip this day

    // Return on the DOLLARS THAT WERE THERE AT START OF DAY
    // (cur.equity − prev) includes both P&L and cash flows, so subtract
    // cash flows to isolate the % change attributable to investment returns.
    const r = (cur.equity - prev - netFlow) / prev;
    if (!isFinite(r)) continue;

    if (Math.abs(r) > 5.0) anomalousDays.push(cur.date);
    dailyReturns.push(r);
  }

  if (dailyReturns.length < 2) {
    return { value: null, reason: 'insufficient_data' };
  }

  // Chain-link: TWR = ∏(1 + r_i) − 1
  let product = 1;
  for (const r of dailyReturns) product *= (1 + r);
  const twr = product - 1;

  const result = {
    value: twr,
    sampleSize: dailyReturns.length,
    anomalousDays,
    annualized: null,
  };

  // Annualize if the period is long enough
  if (dailyReturns.length >= 252) {
    result.annualized = Math.pow(1 + twr, 252 / dailyReturns.length) - 1;
  }

  return result;
}
```

### 4. IRR — `computeIRR(openingEquity, cashFlows, closingEquity, periodStart, periodEnd)`

Newton-Raphson solver over NPV. `cashFlows` is a list of `{date, amount}` (external only). Opening and closing equities are the endpoints of the equity curve. Day-counting in ACT/365.

```javascript
function computeIRR(openingEquity, cashFlows, closingEquity, periodStart, periodEnd) {
  // Build cash-flow series with signs: opening as negative outflow (money in),
  // closing as positive inflow (money out), deposits as negative, withdrawals positive.
  // Standard IRR convention: NPV(r) = Σ CF_t / (1+r)^(t/365) = 0
  const flows = [];
  flows.push({ days: 0, amount: -openingEquity });
  for (const cf of cashFlows) {
    const d = (cf.date || '').slice(0, 10);
    const days = _daysBetween(periodStart, d);
    // Deposits (amount > 0, money in) are negative in NPV convention
    flows.push({ days, amount: -cf.amount });
  }
  const totalDays = _daysBetween(periodStart, periodEnd);
  flows.push({ days: totalDays, amount: closingEquity });

  // If no external cash flows, fall back to simple period return
  const externalSum = cashFlows.reduce((s, cf) => s + cf.amount, 0);
  if (Math.abs(externalSum) < 0.005) {
    if (!(openingEquity > 0)) return { value: null, reason: 'zero_opening' };
    return {
      value: (closingEquity - openingEquity) / openingEquity,
      annualized: null,  // caller can annualize if period is long enough
      sampleSize: cashFlows.length,
    };
  }

  // Newton-Raphson
  const npv = r => flows.reduce((s, f) => s + f.amount / Math.pow(1 + r, f.days / 365), 0);
  const dnpv = r => flows.reduce((s, f) => s - f.days * f.amount /
                                    (365 * Math.pow(1 + r, f.days / 365 + 1)), 0);

  let r = 0.1;  // initial guess: 10% annualized (revised below)
  // Better initial guess: period TWR normalized to annual
  try {
    const tentativeTWR = (closingEquity + externalSum - openingEquity) / openingEquity;
    r = Math.max(-0.99, Math.min(10, tentativeTWR));
  } catch {}

  for (let i = 0; i < 100; i++) {
    const n  = npv(r);
    const d  = dnpv(r);
    if (!isFinite(n) || !isFinite(d) || d === 0) return { value: null, reason: 'did_not_converge' };
    const rn = r - n / d;
    if (Math.abs(rn - r) < 1e-8) {
      return { value: rn, sampleSize: cashFlows.length, annualized: rn };
    }
    if (rn <= -0.999) rn = -0.999;  // prevent divergence to r=-1
    r = rn;
  }
  return { value: null, reason: 'did_not_converge' };
}

function _daysBetween(d1, d2) {
  const a = new Date(d1 + 'T00:00:00');
  const b = new Date(d2 + 'T00:00:00');
  return Math.round((b - a) / (1000 * 60 * 60 * 24));
}
```

### 5. Active Return — `computeActiveReturn(equityCurve, openPositionsByDate)`

```javascript
const DEFAULT_MMF_SYMBOLS = new Set([
  'SPAXX', 'FDRXX', 'FCASH', 'QPIFQ', 'FZFXX', 'VMFXX', 'VUSXX'
]);

function _mmfSet() {
  const override = window.TJ_MMF_SYMBOLS;
  if (Array.isArray(override)) return new Set(override.map(s => s.toUpperCase()));
  return DEFAULT_MMF_SYMBOLS;
}

function computeActiveReturn(equityCurve, openPositionsByDate) {
  const mmf = _mmfSet();
  let totalDeployed = 0;
  let deployedDays = 0;
  let totalDelta = 0;

  for (const row of equityCurve) {
    const positions = openPositionsByDate.get(row.date) || [];
    let dayDeployed = 0;
    for (const p of positions) {
      if (p.asset_type === 'mutual fund' && mmf.has((p.symbol || '').toUpperCase())) continue;
      const cost = Math.abs(p.avg_buy_price || p.fifo_avg_buy_open || 0) * Math.abs(p.quantity || 0);
      dayDeployed += cost;
    }
    if (dayDeployed > 0) {
      totalDeployed += dayDeployed;
      deployedDays++;
    }
    totalDelta += (row.realizedPnlDelta || 0) + (row.unrealizedPnlDelta || 0);
  }

  if (deployedDays === 0 || totalDeployed === 0) {
    return { value: null, reason: 'no_deployment' };
  }

  const avgDeployed = totalDeployed / deployedDays;
  const ret = totalDelta / avgDeployed;

  const result = {
    value: ret,
    avgDeployed,
    sampleSize: deployedDays,
    annualized: null,
  };

  if (equityCurve.length >= 252) {
    result.annualized = ret * (252 / equityCurve.length);
  }

  return result;
}
```

`openPositionsByDate` is a pre-built `Map<date, Array<position>>` that the orchestrator composes once per render (small enough not to bother memoizing across renders).

### 6. Corrected benchmark regression — new `alignReturns()`

Phase 10's `alignReturns()` currently uses `delta / starting_equity`. Replace with `delta / dayStartEquity` from the new equity curve. Signature stays identical so `deriveBenchmarkMetrics` (which computes Beta, Alpha, etc.) is reused verbatim.

```javascript
// Phase 12 replacement (existing function location unchanged)
function alignReturns(equityCurve, benchmarkSeries, periodBounds) {
  const pairs = [];

  // Build benchmark daily return lookup (unchanged from Phase 10)
  const benchRetByDate = new Map();
  for (let i = 1; i < benchmarkSeries.length; i++) {
    const prev = benchmarkSeries[i - 1];
    const cur  = benchmarkSeries[i];
    if (cur.date < periodBounds.start || cur.date > periodBounds.end) continue;
    if (!(prev.close > 0) || !isFinite(prev.close)) continue;
    benchRetByDate.set(cur.date, (cur.close - prev.close) / prev.close);
  }

  // Portfolio returns — Phase 12 uses equity-based daily return
  for (const row of equityCurve) {
    if (row.date < periodBounds.start || row.date > periodBounds.end) continue;
    if (!(row.dayStartEquity > 0)) continue;
    const netFlow = row.netExternalCashFlow || 0;
    const portRet = (row.equity - row.dayStartEquity - netFlow) / row.dayStartEquity;
    if (!isFinite(portRet)) continue;
    if (!benchRetByDate.has(row.date)) continue;
    pairs.push({ date: row.date, portRet, benchRet: benchRetByDate.get(row.date) });
  }

  return { pairs, startingEquityUnusable: equityCurve.length === 0 };
}
```

Beta, Alpha, Correlation, Tracking Error, Information Ratio — all unchanged primitives; they just receive correct inputs now.

### 7. Benchmark chart normalization — `renderAnalyticsEquityChart()`

```javascript
function renderAnalyticsEquityChart(equityCurve, benchSeries, periodBounds, symbol, opts = {}) {
  if (!window.Chart) return;
  const canvas = document.getElementById('an-equity-canvas');
  if (!canvas) return;

  const normalize = opts.normalize !== false;  // default true in Phase 12

  const portFirst = equityCurve[0]?.equity || 0;
  const benchFirst = benchSeries.find(r => r.date >= periodBounds.start)?.close || 0;

  const labels = equityCurve.map(r => r.date);
  const portData = equityCurve.map(r =>
    (normalize && portFirst !== 0) ? (r.equity / portFirst) * 100 : r.equity
  );

  const benchByDate = new Map(benchSeries.map(r => [r.date, r.close]));
  const benchData = labels.map(d => {
    const c = benchByDate.get(d);
    if (c == null || !isFinite(c) || benchFirst === 0) return null;
    return normalize ? (c / benchFirst) * 100 : portFirst * (c / benchFirst);
  });

  const yAxisConfig = normalize
    ? { display: true, ticks: { callback: v => v.toFixed(0) + '%' } }
    : { display: true };

  // ... rest of chart construction identical to Phase 10
  // Tooltip extended to show both $ and % values:
  tooltip: {
    enabled: true, mode: 'index', intersect: false,
    callbacks: {
      label: (ctx) => {
        const d = labels[ctx.dataIndex];
        if (ctx.dataset.label === 'Portfolio') {
          const eq = equityCurve[ctx.dataIndex].equity;
          const pct = portFirst ? ((eq / portFirst) - 1) * 100 : 0;
          return `Portfolio: $${eq.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}  (${pct > 0 ? '+' : ''}${pct.toFixed(1)}%)`;
        } else {
          const c = benchByDate.get(d);
          if (c == null) return null;
          const pct = benchFirst ? ((c / benchFirst) - 1) * 100 : 0;
          return `${symbol}: $${c.toFixed(2)}  (${pct > 0 ? '+' : ''}${pct.toFixed(1)}%)`;
        }
      }
    }
  },
```

### 8. Account scope dropdown — HTML + JS

Added at the top of `#analytics-wrap`:

```html
<div class="analytics-scope-row">
  <label class="analytics-scope-label">Account:
    <select id="analytics-account-scope">
      <option value="all">All tradable</option>
    </select>
  </label>
  <span id="analytics-scope-note" class="analytics-scope-note"></span>
</div>
```

```javascript
let _analyticsAccountScope = 'all';

function _populateAnalyticsScopeDropdown() {
  const sel = document.getElementById('analytics-account-scope');
  if (!sel) return;
  const meta = (DATA.accounts_meta || []).filter(a => !a.is_external);
  // Clear existing options except "All tradable"
  const keep = sel.querySelector('option[value="all"]');
  sel.innerHTML = '';
  sel.appendChild(keep);
  for (const a of meta) {
    const opt = document.createElement('option');
    opt.value = a.brokerage + '|' + a.account;
    opt.textContent = getNickname(a.brokerage, a.account);
    sel.appendChild(opt);
  }
  sel.value = (typeof _analyticsAccountScope === 'object')
    ? _analyticsAccountScope.brokerage + '|' + _analyticsAccountScope.account
    : 'all';
  sel.addEventListener('change', () => {
    _analyticsAccountScope = sel.value === 'all'
      ? 'all'
      : (([b, a]) => ({ brokerage: b, account: a }))(sel.value.split('|'));
    renderAnalytics();
  });
}
```

`DATA.accounts_meta` is new data exposed from `generate_data_js()` — serializes the `accounts` table so the frontend has the full list including `is_external` and `opening_balance`.

### 9. Four return tiles — `renderFourReturnTiles()`

Replaces the existing Total P&L tile in the Key Metrics grid:

```javascript
function renderFourReturnTiles(totalPnl, twr, irr, activeRet) {
  const fmt = v => v == null ? '—' : (v >= 0 ? '+' : '') + (v * 100).toFixed(1) + '%';
  const fmtDollar = v => (v >= 0 ? '+' : '') + '$' + Math.abs(v).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');

  return `
    <div class="stat-cell" data-metric="total-pnl">
      <div class="lbl">Total P&L</div>
      <div class="val">${fmtDollar(totalPnl)}</div>
    </div>
    <div class="stat-cell" data-metric="twr">
      <div class="lbl">Portfolio Return (TWR)
        <button class="an-info-btn" data-metric="twr" aria-label="About TWR">ⓘ</button>
      </div>
      <div class="val ${twr.value >= 0 ? 'pos' : 'neg'}">${fmt(twr.value)}</div>
      ${twr.annualized != null ? `<div class="sub">${fmt(twr.annualized)} annualized</div>` : ''}
    </div>
    <div class="stat-cell" data-metric="irr">
      <div class="lbl">Money-Weighted Return (IRR)
        <button class="an-info-btn" data-metric="irr" aria-label="About IRR">ⓘ</button>
      </div>
      <div class="val ${irr.value >= 0 ? 'pos' : 'neg'}">${fmt(irr.value)}</div>
      ${_closeToTWR(twr, irr) ? '<div class="sub">(deposits timing neutral)</div>' : ''}
    </div>
    <div class="stat-cell" data-metric="active">
      <div class="lbl">Active Return
        <button class="an-info-btn" data-metric="active" aria-label="About Active Return">ⓘ</button>
      </div>
      <div class="val ${activeRet.value >= 0 ? 'pos' : 'neg'}">${fmt(activeRet.value)}</div>
      ${activeRet.avgDeployed != null ? `<div class="sub">on avg $${activeRet.avgDeployed.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')} deployed</div>` : ''}
    </div>
  `;
}
```

Info popovers reuse the Phase 10 `showMetricInfo()` + `METRIC_INFO` pattern. New entries added to `METRIC_INFO`:

```javascript
METRIC_INFO.twr = {
  title: 'Portfolio Return (Time-Weighted Return, TWR)',
  description: 'Industry-standard portfolio performance. How did my whole portfolio do, ignoring when I deposited money? Comparable to fund returns and benchmarks.',
  formula: 'TWR = ∏(1 + r_i) − 1, where r_i = (equity_today − equity_yesterday − cash_flow_today) / equity_yesterday',
  goodRange: 'Beats the benchmark',
  contextTemplate: v => v == null ? 'Not enough data' :
    v > 0 ? `You earned ${(v * 100).toFixed(1)}% on your invested capital this period.` :
            `You lost ${Math.abs(v * 100).toFixed(1)}% on your invested capital this period.`,
};

METRIC_INFO.irr = {
  title: 'Money-Weighted Return (Internal Rate of Return, IRR)',
  description: 'What your actual dollars earned. Sensitive to timing: if you deposited right before a gain, IRR is higher than TWR.',
  formula: 'The rate r such that Σ CF_t / (1+r)^(t/365) = 0 across all external cash flows + opening/closing equity',
  goodRange: 'Close to TWR when deposit timing is neutral',
  contextTemplate: v => v == null ? 'Not enough data' :
    `Your actual dollars grew at ${(v * 100).toFixed(1)}% annualized, accounting for when you deposited.`,
};

METRIC_INFO.active = {
  title: 'Active Return',
  description: 'Return on the capital you actually had deployed into positions, not against idle cash. Answers: how good was my trading when I was actually trading? Complements TWR by isolating trading skill from cash-allocation choices.',
  formula: 'Active Return = Total P&L / Average Deployed Capital; Deployed Capital = Σ |position.cost_basis| excluding money-market funds',
  goodRange: 'Higher than TWR when you hold cash between trades',
  contextTemplate: v => v == null ? 'No positions deployed' :
    `On the dollars you actually put into positions, you earned ${(v * 100).toFixed(1)}%.`,
};
```

### 10. Account Equity sidebar card — `renderAccountEquityCard()`

```javascript
function renderAccountEquityCard(equityCurve, cashFlows) {
  const host = document.getElementById('sidebar-equity-card');
  if (!host || equityCurve.length === 0) {
    if (host) host.style.display = 'none';
    return;
  }
  host.style.display = '';

  const current = equityCurve[equityCurve.length - 1].equity;
  const start   = equityCurve[0].dayStartEquity;
  const periodDelta = current - start;
  const deposits   = cashFlows.filter(cf => cf.amount > 0 && _isExternalCashFlow(cf))
                              .reduce((s, cf) => s + cf.amount, 0);
  const withdrawals = cashFlows.filter(cf => cf.amount < 0 && _isExternalCashFlow(cf))
                               .reduce((s, cf) => s + cf.amount, 0);
  const netGain = periodDelta - (deposits + withdrawals);  // trading-only gain

  host.innerHTML = `
    <div class="sc-label">Account Equity</div>
    <div class="sc-value">$${current.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}</div>
    <div class="cf-breakdown-row">
      <span>Period Δ</span>
      <span class="${periodDelta >= 0 ? 'pos' : 'neg'}">${_fmtSignedDollar(periodDelta)}</span>
    </div>
    <div class="cf-breakdown-row">
      <span>Deposits</span>
      <span class="pos">${_fmtSignedDollar(deposits)}</span>
    </div>
    <div class="cf-breakdown-row">
      <span>Withdrawals</span>
      <span class="neg">${_fmtSignedDollar(withdrawals)}</span>
    </div>
    <div class="cf-breakdown-row net">
      <span>Net Gain (trading)</span>
      <span class="${netGain >= 0 ? 'pos' : 'neg'}">${_fmtSignedDollar(netGain)}</span>
    </div>
  `;
}

function _isExternalCashFlow(cf) {
  return ['DEPOSIT', 'WITHDRAWAL', 'ROLLOVER', 'ROTH_CONVERSION', 'CONTRIBUTION'].includes(cf.type);
}
```

Added to sidebar HTML at the top of the stats stack.

### 11. `generate_data_js()` — expose `accounts_meta`

Small extension to Python data generation so the frontend knows about `opening_balance` + `is_external`:

```python
# In generate_data_js(), before the final 'data' dict assembly
accounts_meta = conn.execute("""
    SELECT account, brokerage,
           is_external, COALESCE(display_name, '') AS display_name,
           COALESCE(opening_balance, 0) AS opening_balance,
           opening_date
    FROM accounts
    ORDER BY brokerage, account
""").fetchall()
# ...
data['accounts_meta'] = [dict(r) for r in accounts_meta]
```

Matches the existing `accounts` field (which comes from `trades` distinct); `accounts_meta` adds the metadata for Phase 12 consumers. Keeps the existing `accounts` field for backward compatibility with any code that reads it.

### 12. CLI helper — `tools/set_opening_balance.py`

```python
"""
Phase 12 CLI helper — set opening_balance + opening_date for an account.

Usage:
    python tools/set_opening_balance.py
    python tools/set_opening_balance.py <account_number> <balance> [YYYY-MM-DD]
"""
import os, sys, sqlite3
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.db import get_conn, init_db


def list_accounts(conn):
    print(f'{"Account":<15} {"Brokerage":<12} {"Opening":>12} {"Date":<12} {"External"}')
    print('-' * 65)
    for r in conn.execute('SELECT * FROM accounts ORDER BY brokerage, account'):
        d = dict(r)
        print(f'{d["account"]:<15} {d["brokerage"]:<12} '
              f'${d.get("opening_balance", 0):>10.2f} '
              f'{d.get("opening_date") or "-":<12} '
              f'{"yes" if d.get("is_external") else "no"}')


def set_balance(conn, acct_num, balance, date):
    rows = conn.execute(
        'SELECT * FROM accounts WHERE account = ? ORDER BY brokerage',
        (acct_num,)
    ).fetchall()
    if not rows:
        print(f'No account {acct_num!r} found.')
        sys.exit(1)
    if len(rows) > 1:
        print(f'Multiple matches for {acct_num!r}:')
        for i, r in enumerate(rows):
            print(f'  [{i}] {r["brokerage"]} — {r.get("display_name") or r["account"]}')
        choice = int(input('Which? '))
        row = rows[choice]
    else:
        row = rows[0]

    print(f'Current: {row["brokerage"]}|{row["account"]} '
          f'opening=${row.get("opening_balance", 0):.2f} date={row.get("opening_date")}')
    print(f'New:     opening=${balance:.2f} date={date}')
    if input('Apply? [y/N] ').lower() != 'y':
        print('Cancelled.')
        return
    conn.execute(
        'UPDATE accounts SET opening_balance = ?, opening_date = ? '
        'WHERE account = ? AND brokerage = ?',
        (balance, date, row['account'], row['brokerage'])
    )
    conn.commit()
    print('Updated.')


if __name__ == '__main__':
    conn = get_conn()
    init_db(conn)
    try:
        if len(sys.argv) == 1:
            list_accounts(conn)
        elif len(sys.argv) >= 3:
            acct = sys.argv[1]
            bal = float(sys.argv[2])
            date = sys.argv[3] if len(sys.argv) >= 4 else datetime.now().strftime('%Y-%m-%d')
            set_balance(conn, acct, bal, date)
        else:
            print(__doc__)
            sys.exit(1)
    finally:
        conn.close()
```

## Data Models

### No new tables — two new columns on `accounts`

| Column | Type | Notes |
|---|---|---|
| `opening_balance` | `REAL NOT NULL DEFAULT 0` | Per-account opening equity, used to anchor the equity curve when pre-CSV history isn't available |
| `opening_date` | `TEXT` (nullable) | ISO date; NULL means infer from earliest cash-flow / trade date |

### New data.js field — `accounts_meta`

An array of `{account, brokerage, is_external, display_name, opening_balance, opening_date}` serialized from the `accounts` table. Consumed by `_populateAnalyticsScopeDropdown` and `_resolveAccountScope`. Keeps the existing `data.accounts` field (brokerage + account pairs derived from `trades`) for backward compatibility.

### New in-memory types

**EquityCurveRow:** `{date, equity, dayStartEquity, cashFlowIn, cashFlowOut, netExternalCashFlow, realizedPnlDelta, unrealizedPnlDelta}`

**TWRResult:** `{value, annualized?, sampleSize, anomalousDays?, reason?}`

**IRRResult:** `{value, annualized?, sampleSize, reason?}`

**ActiveReturnResult:** `{value, annualized?, avgDeployed, sampleSize, reason?}`

## Error Handling

| Situation | Behavior |
|---|---|
| `prior_day_equity <= 0` on some days | Those days excluded from TWR + regression |
| Newton-Raphson IRR fails to converge | Return `null` with reason `'did_not_converge'`; UI shows "N/A" with popover |
| No external cash flows in period | IRR falls back to simple period return (equivalent to TWR) |
| No positions deployed in period | Active Return returns null; UI shows "N/A" |
| Period has no days in common with benchmark | Benchmark metrics show "—" (Phase 10 `Insufficient_Sample` matrix unchanged) |
| Opening balance = 0 AND earliest observed equity is 0 | Normalized Benchmark chart shows "normalization unavailable" icon on Portfolio legend |
| `accounts_meta` is empty (fresh install) | Analytics shows friendly empty state (Phase 4 pattern unchanged) |
| User manually corrupts `opening_balance` (e.g., negative) | Migration + UPDATE handle as-is; engine allows negative; displays normally. Not a V1 concern. |
| Anomalous day flagged (>500% single-day return) | Day is still in TWR; UI badge on the affected metric tile tooltips "unusual value — check data" |

## Testing Strategy

- **Manual integration**: Run against the user's real DB (~530 trades, 191 cash flows) and verify new Portfolio Return % is in a reasonable range (10-40% for a full-year window).
- **Hand-computed fixtures**: Small test fixture with 3 months, $10K opening, one $5K deposit mid-month, two trades → verify TWR / IRR / Active Return match spreadsheet calculations.
- **Property tests** (starred `*`, deferred per convention):
  - Property 1 (additivity): sum of per-account equity curves = household curve
  - Property 2 (TWR/IRR equivalence when no cash flows)
  - Property 3 (TWR annualization consistency)
  - Property 8 (internal transfer zero-sum at household scope)
- **Regression on Phase 11 smoke test**: `tests/test_cashflows_import_smoke.py` must still pass (unchanged — Phase 12 adds no cash-flow semantics).
- **Cross-device grep**: `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` return zero.

## Migration / Rollout

- No migration from the user's perspective. Schema migration runs on first `python import_daily.py` or `python server.py` startup after Phase 12 lands.
- All existing `accounts` rows get `opening_balance = 0`, `opening_date = NULL` by default. Analytics works against these defaults — numbers may look slightly off for accounts that existed before the earliest imported CSV; user sets opening balance to fix.
- Existing Phase 11 Cash Flows view untouched.
- Existing Phase 10 Benchmark metrics will display different numbers after Phase 12 lands — this is the whole point.

## Open Questions / Known Limitations (to be documented)

- **Mark-to-market uses close_price only.** Intraday equity swings aren't captured. Sufficient for daily TWR.
- **Options and spreads have the same P&L quirks documented in Phase 9 KNOWN_ISSUES.** Active Return deployment is based on `avg_buy_price × quantity`; for options this is the premium, which is correct for the cash deployed but isn't the notional exposure.
- **Dividend income already flows through `cash_flows`.** When scope includes the receiving account, dividends show as cash inflow AND contribute to equity growth. That's correct — dividends are income on existing capital.
- **RSU vesting is complex.** Currently the TAX_WITHHOLDING cash-flow type captures the tax leg, but the vesting itself (shares appearing in the account without a corresponding cash flow) isn't modeled. For users who vest RSUs, Phase 12 equity will undercount until vesting is modeled as a corporate-action-like event.
- **Employer 401(k) remains excluded.** Users who want its equity in Analytics must wait for Phase 13 (401k row-schema support).
- **Per-symbol return attribution deferred.** "How much of my TWR came from NVDA vs AAPL?" is a future phase.
