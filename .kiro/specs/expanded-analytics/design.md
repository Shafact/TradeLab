# Design Document: Expanded Analytics Metrics

## Overview

Phase 9 extends TradeLab's existing Performance Analytics view (Phase 4) with five new Key Metrics tiles and a new "Advanced Rollups" collapsible section. The phase is strictly additive frontend work — no schema change, no new endpoints, no new dependencies, and the existing Analytics helpers (`computeSharpeRatio`, `computeWinRate`, etc.) are reused without modification.

Design principles:

- **Reuse Phase 4 primitives.** Every new metric composes from existing helpers. `winStats` from `computeWinRate` drives Expectancy + Avg Win/Loss Ratio. `equityCurve` from `resolveEquityCurve` + `drawdown` from `computeMaxDrawdown` drive Calmar. Daily returns used by Sharpe drive Sortino.
- **Pure functions.** Every new helper is a pure computation with `{ value, reason, sampleSize }` output shape matching the existing Sharpe/drawdown contract. No DOM access, no fetching.
- **Same info-popover pattern.** The `ⓘ` popovers reuse the existing `#bench-popover-root` + `METRIC_INFO` infrastructure from Phase 10, extended with a new `ADVANCED_METRIC_INFO` object.
- **Collapsible default.** Advanced Rollups section starts collapsed to keep the default Analytics view focused, mirroring the Benchmark section's UX.
- **Sortable Symbol Rollup.** The per-symbol table matches the main Position Table's sort UX — click a column header to toggle sort. The other two rollups (duration, DOW) have fixed order and don't need sort.

Single file touched: `dashboard.html`. No changes to `src/db.py`, `server.py`, or any importer.

## Architecture

### Data flow — new metrics in the Analytics paint

```mermaid
sequenceDiagram
    participant User
    participant Panel as Analytics view
    participant Renderer as renderAnalytics()
    participant Primitives as Phase 4 helpers
    participant New as Phase 9 helpers
    participant DOM as Key Metrics grid + Advanced Rollups

    User->>Panel: switch to Analytics
    Panel->>Renderer: resolve period + fetch prices
    Renderer->>Primitives: computeSharpeRatio, computeMaxDrawdown, computeWinRate, ...
    Primitives-->>Renderer: { value, reason, ... } for each
    Renderer->>New: computeSortinoRatio(deltas, equityCurve)
    Renderer->>New: computeCalmarRatio(equityCurve, drawdown, periodStart, periodEnd)
    Renderer->>New: computeExpectancy(winStats)
    Renderer->>New: computeAvgWinLossRatio(winStats)
    Renderer->>New: computeStreaks(closedPositionsInPeriod)
    Renderer->>New: computeSymbolRollup(closedPositionsInPeriod)
    Renderer->>New: computeHoldDurationRollup(closedPositionsInPeriod)
    Renderer->>New: computeDayOfWeekRollup(closedPositionsInPeriod, periodStart, periodEnd)
    Renderer->>DOM: renderKeyMetrics() extended + renderAdvancedRollups()
```

Everything runs in the same `renderAnalytics()` orchestrator. No new async paths, no new network calls.

### Advanced Rollups section placement

```
Analytics view (existing order):
  ┌ Key Metrics grid (existing 6 tiles + 5 new tiles) ┐
  ├ Action vs Hold ──────────────────────────────────┤
  ├ Rollup Summaries (weekly / monthly / quarterly) ─┤
  ├ Advanced Rollups (NEW, collapsed by default) ────┤
  │   Symbol Rollup                                  │
  │   Hold Duration Rollup                           │
  │   Day Of Week Rollup                             │
  └ Benchmark Comparison ────────────────────────────┘
```

## Components and Interfaces

### 1. `computeSortinoRatio(deltas, equityCurve)`

Same input shape as `computeSharpeRatio`. Reuses the daily-returns derivation (day-delta ÷ day-start equity, skip non-positive day-start).

```javascript
function computeSortinoRatio(deltas, equityCurve) {
  const returns = [];
  for (let i = 0; i < deltas.length; i++) {
    const dayStart = equityCurve[i]?.dayStartEquity;
    if (!(dayStart > 0)) continue;
    const r = deltas[i].delta / dayStart;
    if (!Number.isFinite(r)) continue;
    returns.push(r);
  }
  if (returns.length < 20) return { value: null, reason: 'insufficient_data', sampleSize: returns.length };

  const negatives = returns.filter(r => r < 0);
  if (negatives.length < 2) return { value: null, reason: 'no_downside', sampleSize: returns.length };

  // Downside deviation — sample stddev of negative returns.
  const mean = negatives.reduce((s, x) => s + x, 0) / negatives.length;
  const variance = negatives.reduce((s, x) => s + (x - mean) ** 2, 0) / (negatives.length - 1);
  const downsideStd = Math.sqrt(variance);
  if (downsideStd <= 0) return { value: null, reason: 'zero_downside_variance', sampleSize: returns.length };

  const overallMean = returns.reduce((s, x) => s + x, 0) / returns.length;
  const value = (overallMean / downsideStd) * Math.sqrt(252);
  return { value: Math.round(value * 10000) / 10000, reason: null, sampleSize: returns.length };
}
```

### 2. `computeCalmarRatio(equityCurve, drawdown, periodStart, periodEnd)`

```javascript
function computeCalmarRatio(equityCurve, drawdown, periodStart, periodEnd) {
  const n = equityCurve.length;
  if (n < 30) return { value: null, reason: 'insufficient_period', sampleSize: n };
  if (!drawdown || drawdown.percent == null || drawdown.percent === 0) {
    return { value: null, reason: 'no_drawdown', sampleSize: n };
  }
  const startEq = equityCurve[0]?.equity;
  const endEq   = equityCurve[n - 1]?.equity;
  if (!(startEq > 0) || !Number.isFinite(endEq)) {
    return { value: null, reason: 'undefined', sampleSize: n };
  }
  const annualized = Math.pow(endEq / startEq, 252 / n) - 1;
  const value = annualized / Math.abs(drawdown.percent);
  if (!Number.isFinite(value)) return { value: null, reason: 'undefined', sampleSize: n };
  return { value: Math.round(value * 10000) / 10000, reason: null, sampleSize: n };
}
```

### 3. `computeExpectancy(winStats)` and `computeAvgWinLossRatio(winStats)`

```javascript
function computeExpectancy(winStats) {
  if (!winStats || winStats.totalClosed === 0) return null;
  if (winStats.winRate == null || winStats.avgWin == null || winStats.avgLoss == null) return null;
  const exp = winStats.winRate * winStats.avgWin - (1 - winStats.winRate) * Math.abs(winStats.avgLoss);
  return Math.round(exp * 100) / 100;
}

function computeAvgWinLossRatio(winStats) {
  if (!winStats) return null;
  const aw = winStats.avgWin, al = winStats.avgLoss;
  if (aw == null || al == null) return null;
  if (Math.abs(al) < 0.005 || aw < 0.005) return null;
  const ratio = aw / Math.abs(al);
  if (!Number.isFinite(ratio)) return null;
  return Math.round(ratio * 100) / 100;
}
```

### 4. `computeStreaks(closedPositionsInPeriod)`

```javascript
function computeStreaks(closedPositionsInPeriod) {
  if (!closedPositionsInPeriod.length) return { longest_win: 0, longest_loss: 0, current: 0 };

  const sorted = [...closedPositionsInPeriod].sort((a, b) =>
    (a.close_date || '').localeCompare(b.close_date || ''));

  let longestWin = 0, longestLoss = 0;
  let currentWin = 0, currentLoss = 0;
  let current = 0;

  for (const p of sorted) {
    const pnl = p.realized_pnl || 0;
    if (pnl > 0.005) {
      currentWin++; currentLoss = 0;
      longestWin = Math.max(longestWin, currentWin);
      current = currentWin;
    } else if (pnl < -0.005) {
      currentLoss++; currentWin = 0;
      longestLoss = Math.max(longestLoss, currentLoss);
      current = -currentLoss;
    } else {
      currentWin = 0; currentLoss = 0;
      current = 0;
    }
  }
  return { longest_win: longestWin, longest_loss: longestLoss, current };
}
```

### 5. `computeSymbolRollup(closedPositionsInPeriod)`

```javascript
function computeSymbolRollup(closedPositionsInPeriod) {
  const bySym = new Map();
  for (const p of closedPositionsInPeriod) {
    const sym = p.symbol;
    if (!bySym.has(sym)) {
      bySym.set(sym, { symbol: sym, trades: 0, wins: 0, total: 0, best: -Infinity, worst: Infinity });
    }
    const row = bySym.get(sym);
    const pnl = p.realized_pnl || 0;
    row.trades++;
    if (pnl > 0.005) row.wins++;
    row.total += pnl;
    if (pnl > row.best) row.best = pnl;
    if (pnl < row.worst) row.worst = pnl;
  }
  const rows = [];
  for (const r of bySym.values()) {
    rows.push({
      symbol:   r.symbol,
      trades:   r.trades,
      winRate:  r.wins / r.trades,
      total:    r.total,
      avg:      r.total / r.trades,
      best:     r.best === -Infinity ? null : r.best,
      worst:    r.worst === Infinity ? null : r.worst,
    });
  }
  rows.sort((a, b) => b.total - a.total);  // default: Total P&L desc
  return rows;
}
```

### 6. `computeHoldDurationRollup(closedPositionsInPeriod)`

```javascript
function computeHoldDurationRollup(closedPositionsInPeriod) {
  const buckets = {
    intraday: { label: 'Intraday',  min: 0,  max: 1,   trades: 0, wins: 0, total: 0, holdSum: 0 },
    short:    { label: 'Short',     min: 2,  max: 7,   trades: 0, wins: 0, total: 0, holdSum: 0 },
    medium:   { label: 'Medium',    min: 8,  max: 30,  trades: 0, wins: 0, total: 0, holdSum: 0 },
    long:     { label: 'Long',      min: 31, max: Infinity, trades: 0, wins: 0, total: 0, holdSum: 0 },
  };
  for (const p of closedPositionsInPeriod) {
    const hold = daysBetween(p.open_date, p.close_date);
    let key;
    if (hold <= 1)      key = 'intraday';
    else if (hold <= 7) key = 'short';
    else if (hold <= 30) key = 'medium';
    else                 key = 'long';
    const b = buckets[key];
    b.trades++;
    if ((p.realized_pnl || 0) > 0.005) b.wins++;
    b.total += p.realized_pnl || 0;
    b.holdSum += hold;
  }
  return Object.values(buckets).map(b => ({
    label:    b.label,
    trades:   b.trades,
    winRate:  b.trades > 0 ? b.wins / b.trades : null,
    total:    b.total,
    avgHold:  b.trades > 0 ? b.holdSum / b.trades : null,
  }));
}
```

### 7. `computeDayOfWeekRollup(closedPositionsInPeriod, periodStart, periodEnd)`

Per-trade P&L by weekday PLUS per-calendar-day expectation. The denominator for Avg P&L/Day is the number of weekday calendar days in the period, not the number of trades — matching trader intuition.

```javascript
function computeDayOfWeekRollup(closedPositionsInPeriod, periodStart, periodEnd) {
  const names = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const buckets = { 1: {}, 2: {}, 3: {}, 4: {}, 5: {} };   // Mon-Fri only
  for (const dow of [1, 2, 3, 4, 5]) {
    buckets[dow] = { label: names[dow], trades: 0, wins: 0, total: 0, calendarDays: 0 };
  }

  // Count trades and wins by weekday.
  for (const p of closedPositionsInPeriod) {
    const d = new Date(p.close_date + 'T00:00:00');
    const dow = d.getDay();
    if (dow < 1 || dow > 5) continue;  // shouldn't happen for valid trading days, but guard
    const b = buckets[dow];
    b.trades++;
    if ((p.realized_pnl || 0) > 0.005) b.wins++;
    b.total += p.realized_pnl || 0;
  }

  // Count calendar weekdays in the active period.
  if (periodStart && periodEnd) {
    const start = new Date(periodStart + 'T00:00:00');
    const end   = new Date(periodEnd   + 'T00:00:00');
    for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
      const dow = d.getDay();
      if (dow >= 1 && dow <= 5) buckets[dow].calendarDays++;
    }
  }

  return [1, 2, 3, 4, 5].map(dow => ({
    label:        buckets[dow].label,
    trades:       buckets[dow].trades,
    winRate:      buckets[dow].trades > 0 ? buckets[dow].wins / buckets[dow].trades : null,
    total:        buckets[dow].total,
    avgPerDay:    buckets[dow].calendarDays > 0 ? buckets[dow].total / buckets[dow].calendarDays : null,
  }));
}
```

### 8. Key Metrics tile additions

`renderKeyMetrics` (existing function) is extended with five new tiles following the existing tile structure. The existing 6-tile grid becomes an 11-tile grid.

```javascript
// Inside renderKeyMetrics(), after the existing Total P&L tile:
//   sortinoTile   → value + info
//   calmarTile    → value + info
//   expectancyTile → $-formatted value + info
//   avgWinLossTile → ratio:1 + info
//   streakTile    → compact inline (Longest Win / Longest Loss / Current) + info
```

Each tile reuses the same outer `.km-tile` CSS class and has an inline `<span class="km-info-btn" data-metric="sortino">ⓘ</span>` icon that the existing info-popover handler picks up automatically once `ADVANCED_METRIC_INFO` is extended.

### 9. Info popovers (`ADVANCED_METRIC_INFO`)

Alongside the existing `METRIC_INFO` object used by Phase 10:

```javascript
const ADVANCED_METRIC_INFO = {
  sortino: {
    name:     'Sortino Ratio',
    formula:  'mean(daily returns) / std(negative returns) × √252',
    desc:     'Like Sharpe but only penalizes downside volatility. Upside volatility is not punished.',
    ranges:   'Good: > 2.0. Acceptable: 1.0–2.0. Concerning: < 1.0.',
    // `context` is a function: (value, reason) → string sentence for the current value
    context: (v, r) => v != null
      ? `Your value: ${v.toFixed(2)}`
      : r === 'insufficient_data' ? 'Needs 20+ trading days.'
      : r === 'no_downside'       ? 'No losing days in period — ratio undefined.'
      : 'Ratio undefined for this period.',
  },
  // ...calmar, expectancy, avg_win_loss, streaks
};
```

The popover-open handler already checks both `METRIC_INFO` and — after extension — `ADVANCED_METRIC_INFO` when resolving a `data-metric` key. The handler already exists (`showMetricInfo`), we just extend the lookup to check both objects.

### 10. Advanced Rollups section DOM scaffold

```html
<section class="analytics-section collapsed" data-section="advanced-rollups">
  <div class="analytics-section-header" role="button" tabindex="0">
    <span class="chevron">▸</span>
    <span class="section-title">Advanced Rollups</span>
    <span class="section-subtitle">Per-symbol, per-hold-duration, per-day-of-week breakdowns</span>
  </div>
  <div class="analytics-section-body">
    <div id="adv-symbol-rollup-wrap" class="adv-rollup-wrap">
      <div class="rollup-title">Symbol Rollup</div>
      <table id="adv-symbol-rollup" class="rollup-table"></table>
    </div>
    <div id="adv-duration-rollup-wrap" class="adv-rollup-wrap">
      <div class="rollup-title">Hold Duration Rollup</div>
      <table id="adv-duration-rollup" class="rollup-table"></table>
    </div>
    <div id="adv-dow-rollup-wrap" class="adv-rollup-wrap">
      <div class="rollup-title">Day of Week Rollup</div>
      <table id="adv-dow-rollup" class="rollup-table"></table>
    </div>
    <div id="adv-rollups-empty" class="adv-rollups-empty" hidden>
      No closed positions in this period — advanced rollups unavailable.
    </div>
  </div>
</section>
```

CSS reuses the existing `.rollup-table` class from Phase 4 so every table looks consistent.

### 11. Symbol Rollup sort UX

Click a column header → toggle sort direction. Visual indicator: arrow glyph in the header. Behavior matches the main Position Table.

```javascript
let _symRollupSort = { col: 'total', dir: -1 };

function renderSymbolRollupTable(rows) {
  const { col, dir } = _symRollupSort;
  rows.sort((a, b) => {
    const va = a[col], vb = b[col];
    if (typeof va === 'string') return (va < vb ? -1 : 1) * dir;
    return ((va || 0) - (vb || 0)) * dir;
  });
  // ... render thead with click handlers + tbody
}
```

### 12. Collapsible section — reuse Phase 4 pattern

The existing Phase 4 `.analytics-section` collapsible handler detects `role="button"` headers and toggles a `collapsed` class. Adding a fourth section piggybacks on this automatically.

## Data Structures

### Rollup row shapes

```javascript
// Symbol rollup row:
{ symbol: 'PLTR', trades: 5, winRate: 0.6, total: 1234.50, avg: 246.90, best: 800.00, worst: -250.00 }

// Hold duration rollup row:
{ label: 'Intraday', trades: 12, winRate: 0.5, total: 234.50, avgHold: 0.5 }

// DOW rollup row:
{ label: 'Mon', trades: 8, winRate: 0.625, total: 450.25, avgPerDay: 22.51 }
```

### Streaks shape

```javascript
{ longest_win: 5, longest_loss: 3, current: 2 }   // current: positive = winning, negative = losing
```

### Metric result shape (matches existing Phase 4 contract)

```javascript
{ value: number | null, reason: string | null, sampleSize: number }
```

## Edge Cases Catalog

| # | Condition | Behavior |
|---|---|---|
| 1 | Zero closed positions in period | All Advanced Rollups render empty state; streak tile shows all zeros; expectancy + avg_win_loss return null |
| 2 | One closed position (winner) | streak: `{longest_win: 1, longest_loss: 0, current: 1}`; expectancy = avgWin (avg loss null → still ok per guard) — actually expectancy returns null because avgLoss null; fallback `—` |
| 3 | Exactly 20 trading days (Sortino threshold boundary) | Sortino computes if ≥ 20 returns AND ≥ 2 negatives; edge case returns `insufficient_data` at exactly 19 |
| 4 | Period has huge positive run, zero drawdowns | Calmar returns null with reason `no_drawdown`; UI shows `—` |
| 5 | Symbol traded once | Symbol rollup shows trades=1, win% = 100% or 0%, best = worst = the one pnl |
| 6 | All positions intraday-held | Duration rollup shows Intraday row populated, other three rows show 0 trades / `—` |
| 7 | Period crosses a weekend | DOW rollup calendarDays count skips Saturday and Sunday correctly |
| 8 | A position with `close_date == open_date` | `daysBetween` returns 0 → Intraday bucket |
| 9 | `realized_pnl` exactly 0 (rare) | Treated as flat: doesn't count toward win or loss streak; breaks both |
| 10 | Sortino run where all returns are negative | `overallMean < 0`, downsideStd > 0 → returns a negative ratio. Valid (indicates negative downside-adjusted return) |
| 11 | Symbol rollup row with `best` when all trades are losses | `best` is the least-negative pnl (max of negatives); `worst` is most-negative. Renders negatively in both columns |
| 12 | Current streak is flat (last trade was 0 pnl) | `current: 0`; streak tile shows "Current: 0" in neutral color |
| 13 | Active period is "Full Range" (no currentFrom/currentTo set) | DOW rollup derives periodStart/End from the positions' min open / max close; still computes |

## Testing Strategy

### Property-based testing applicability

All seven properties listed in Requirements §12 are verifiable. In practice, the high-value ones are:

- **P1 Sortino ≥ Sharpe** — when both defined, Sortino ≥ Sharpe because downside stddev ≤ full stddev. Randomized returns test.
- **P6 Symbol Rollup consistency** — `Total = Trades × Avg` within 1¢. Randomized closed-position generator.
- **P7 DOW total conservation** — sum of weekday totals equals sum of all realized P&L in the period.

Lower-value properties (P2-P5) are tautologies from the formulas — skippable.

### Unit tests (example-based)

| Test | Validates |
|---|---|
| `computeSortinoRatio(deltas with only positive returns)` → `{value: null, reason: 'no_downside'}` | Req 2.3 |
| `computeSortinoRatio(deltas with constant -0.01)` → `{value: null, reason: 'zero_downside_variance'}` | Req 2.4 |
| `computeCalmarRatio(equityCurve=20days)` → `{value: null, reason: 'insufficient_period'}` | Req 3.2 |
| `computeCalmarRatio(flat equity curve)` → `{value: null, reason: 'no_drawdown'}` | Req 3.3 |
| `computeExpectancy({totalClosed: 0})` → null | Req 4.2 |
| `computeExpectancy({winRate: 0.6, avgWin: 100, avgLoss: -50, totalClosed: 10})` → `60 - 20 = 40` | Req 4.3 |
| `computeAvgWinLossRatio({avgWin: 100, avgLoss: -50})` → 2.00 | Req 4.6 |
| `computeAvgWinLossRatio({avgWin: 100, avgLoss: 0})` → null | Req 4.5 |
| `computeStreaks([])` → `{longest_win: 0, longest_loss: 0, current: 0}` | Req 5.5 |
| `computeStreaks([win, win, loss, win])` → `{longest_win: 2, longest_loss: 1, current: 1}` | Req 5.3 |
| `computeSymbolRollup([pltr+100, pltr-50, spy+200])` → PLTR total=50, SPY total=200, sorted | Req 6.1-6.8 |
| `computeHoldDurationRollup([5-day loss, 10-day win])` → Short: 1 trade, Medium: 1 trade, win rates right | Req 7.1-7.5 |
| `computeDayOfWeekRollup([Mon-win, Tue-loss, Mon-win], periodStart, periodEnd)` → Mon: 2 trades, Tue: 1 | Req 8.1-8.7 |

### Browser manual checklist

- Switch to Analytics. Expand Advanced Rollups. Confirm all three tables render.
- Change period to a range with only intraday trades; confirm duration rollup reflects it.
- Change period to a week; confirm DOW rollup shows 1 calendar day per weekday.
- Click Symbol Rollup column headers; confirm sort toggles.
- Click `ⓘ` on each new Key Metrics tile; confirm popover renders correct content.
- Narrow viewport (<720px); confirm tables scroll horizontally without layout break.

## Performance Considerations

- All helpers are O(n) in closed-position count for the period. A year with 1000 closed positions runs in <5ms.
- No network calls added.
- Advanced Rollups section defaults collapsed so the body DOM is not rendered until first expand — zero cost to users who never expand it.

## Rollout and Compatibility

- Phase 9 is frontend-only. Backend is unchanged.
- `dashboard.html` gains ~300 lines of JS (helpers + renderers) and ~50 lines of CSS.
- Zero breaking changes. Every existing metric and rollup renders identically.
- No new dependencies, no build step, no npm.
- Rollback: revert the code. Data is unaffected.

## Deferred / Out of Scope

- **Per-tag rollup** — would pair beautifully with the Phase 8 notes system. Deferred to a follow-up once notes/tags are ubiquitous.
- **Correlation matrix** — symbol-to-symbol P&L correlation. Deferred; more useful as its own phase.
- **Position sizing analysis** — P&L by trade-size bucket. Deferred.
- **Time-decay-of-edge** — per-trade-number-of-day. Deferred.
- **Setup-tag performance** — requires Phase 8 tags first.
- **Monte Carlo / bootstrap confidence intervals on metrics** — future phase for advanced users.
