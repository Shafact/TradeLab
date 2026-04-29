# TradeLab — Big Ideas

Living document for architectural thinking and feature concepts.
Updated as ideas evolve through discussion.

---

## Calendar View & Time-Based Performance

### The Problem
The current table view shows positions and their P&L, but doesn't answer
time-oriented questions like "how did I do last week?" or "what was happening
on March 15th?" Picking a time window for performance evaluation is
surprisingly hard because positions span across period boundaries.

### Period Performance Evaluation — Three Approaches

**1. Snapshot method**
Compare portfolio value at period start vs period end.
- Value = (positions held × price at date) + realized cash
- Pro: Standard fund-reporting method, clean single number
- Con: Requires historical price data at arbitrary dates

**2. Activity method**
Only count trades that occurred within the window.
- Realized P&L from closes during the period
- Ignores unrealized changes on held positions
- Pro: Simple, only uses existing trade data
- Con: Misses the "cost of holding" — a position that drops 20%
  during the window but wasn't sold shows zero impact

**3. Hybrid method (recommended)**
Realized P&L from trades in the window + unrealized change on positions
held during the window.
- For positions open at period start: unrealized Δ = (price at period end) − (price at period start)
- For positions opened during the period: unrealized Δ = (price at period end) − (buy price)
- For positions closed during the period: use actual realized P&L
- Pro: Answers "how much richer/poorer am I because of this time period?"
- Con: Requires price data at period boundaries (at minimum, period start date)

**Data requirement**: Historical prices at arbitrary dates. Options:
- Cache daily close prices from Yahoo Finance on each page load
- Store a `daily_prices` table that gets populated over time
- Use trade execution prices as approximations for dates with trades

### Calendar View Architecture

The calendar is a **second view mode** on the same underlying data, not a
separate data model. Toggle between `[Table View]` and `[Calendar View]`
in the main content area.

**Month grid view:**
- Each cell = one trading day
- Cell shows: daily realized P&L, trade count, color coding (green/red/gray)
- Weekend/holiday cells grayed out
- Navigation: ← prev month | month/year | next month →
- Click a day → expands to Day Detail

**Day detail panel:**
- All trades executed that day (same as the execution sub-table)
- Positions held but not traded ("no-action" holds)
- Daily P&L breakdown: realized + unrealized change
- Could be a slide-in panel (like the existing explore panel) or inline expansion

**Week/quarter views** (future):
- Week view: 5 columns (Mon–Fri), rows = symbols, cells = daily P&L per symbol
- Quarter view: 13 weeks as columns, summary stats per week

**Data flow:**
```
data.js (already has pnl_by_date, trades with dates, positions with open/close dates)
    │
    ├─ Calendar grid: iterate pnl_by_date for cell coloring
    ├─ Day detail: filter trades by date, filter positions by open_date ≤ date ≤ close_date
    └─ Period stats: aggregate over selected date range
```

### Trade Action Categorization

For any given day and symbol, categorize the "action" taken:

**1. Action day** — A buy or sell was executed.
- Sub-categories: open (new position), add (increase existing), trim (partial close),
  close (full close), flip (close + reverse direction)
- These are explicit decision points with measurable impact

**2. Hold day** — Position is open but no trades occurred.
- This is an implicit decision: choosing to maintain exposure
- Has P&L consequences (unrealized change for the day)
- Pattern analysis: "my hold days perform better than my action days" → overtrading signal

**3. Flat day** — No open positions, no trades for this symbol.
- Zero exposure, zero risk
- Useful for identifying "time in market" metrics

**Why this matters:**
- Enables "what did I actually do on this day?" view in the calendar
- Supports analysis like: action-day P&L vs hold-day P&L
- Helps identify overtrading patterns
- "No action" is a valid trading decision that should be visible

### Daily P&L Delta — The Cost of Holding

Each calendar day should show two numbers:
1. **Total P&L** — realized + unrealized as of that day's closing price
2. **Daily delta (Δ)** — change in total P&L from the previous trading day

The delta is the key storytelling metric. Example:

```
March 31:  Total +$20  (Δ +$2)
April 1:   Total +$18  (Δ -$2)  ← hold day, price dropped
April 2:   Total +$15  (Δ -$3)  ← hold day, price dropped more
```

A string of negative deltas on hold days makes the cost of inaction visible.
A string of positive deltas on hold days confirms the hold was the right call.

This reframes the question from "was my trade good?" to "was my decision
each day — whether to act or hold — good?" Every day you have exposure,
you're making a decision, and the delta measures its outcome.

### Implementation Phases

**Phase 1: Period filter enhancement**
- Improve the existing period filter to compute hybrid P&L for selected windows
- Add period-specific summary stats in the sidebar
- No new views, just better numbers for the existing filter

**Phase 2: Calendar grid view**
- Add Table/Calendar toggle to the main content area
- Month grid with daily P&L coloring and trade counts
- Click-to-expand day detail panel

**Phase 3: Day exploration page**
- Full day detail view with all trades, holds, and daily P&L breakdown
- Trade action categorization (action/hold/flat) per symbol per day
- Intraday timeline if trade timestamps are available

**Phase 4: Performance analytics integration**
- Action-day vs hold-day P&L comparison
- Time-in-market metrics
- Calendar heatmap (P&L intensity by day)
- Weekly/monthly/quarterly rollup views

---

## Design Decisions

### Unrealized P&L: period-end price vs today's price

**Decision: Use the price at the period end date, not today's price.**

Rationale: When evaluating "how did I do in March?", the measurement should
reflect what happened *during that period*. Using today's price contaminates
the period's evaluation with subsequent price movements — that's hindsight
bias baked into the numbers.

**Rules:**
- Fixed historical window (e.g., March 1–31): use closing price at period end date
- Rolling window ending today (e.g., last 30 days): use current live price
- All time up to today: use current live price (existing behavior)

This is standard "mark-to-market at period end" — the same method used by
fund managers and portfolio trackers.

**Implication:** This means we need historical closing prices for arbitrary
dates. For rolling windows ending today, the existing Yahoo Finance live
price proxy is sufficient. For historical windows, we need either:
- A `daily_prices` table that caches closing prices over time
- On-demand Yahoo Finance historical queries (they support `range` params)

---

## Open Questions

- Should historical prices be fetched on-demand or pre-cached in a `daily_prices` table?
- Should the calendar view replace the sidebar charts or coexist with them?
- How to handle weekends/holidays in the calendar grid — skip them or show as gray cells?

---

## Full Price History — OHLCV

### The Problem
Today `daily_prices` caches close-only, but Yahoo's v8 endpoint already returns open/high/low/close/volume in the same response. We're throwing away four fields. The immediate motivation is the TradingView-style market-data header in Day Exploration (`O 142.96  H 143.33  L 138.93  C 143.09  +1.52 (+1.07%)`), but OHLC unlocks several downstream features too.

### What OHLC unlocks
1. **Calendar heatmap tooltip** — hovering a day cell could show the day's high/low range in addition to the portfolio P&L delta, giving volatility context without adding visual noise.
2. **Sparklines with wick context** — Phase 5 sparklines draw close-only lines. With OHLC we can add faint wick-low / wick-high bands so a tight line with huge wicks looks different from a smooth line — surfaces intraday volatility at a glance.
3. **Retroactive stop-loss analysis** — the `stop_loss` column exists in the schema but is mostly unused. With intraday lows, we can answer "did the market hit my stop during the hold period?" — a risk-review feature.
4. **Entry-vs-day-range execution quality** — "you bought at $142.80; the day's range was $138.93–$143.33" tells a richer story about execution than just the close.
5. **Future: Dividends / splits** — Yahoo's `quoteSummary` returns those in the same payload. If we're upgrading the Yahoo fetch layer anyway, folding in dividends feels like a cheap add.

### Scope
- **Schema:** add `open REAL`, `high REAL`, `low REAL`, `volume INTEGER` to `daily_prices` via `ALTER TABLE ADD COLUMN` in the schema-init block. Additive, nullable, zero downtime.
- **Yahoo parse:** extend `backfill_symbol()` to pluck all five fields from `indicators.quote[0]`. No new API calls.
- **Migration strategy:** lazy — existing rows keep `open/high/low/volume = NULL` and only get populated on the next refetch. Optional `tools/backfill_ohlc.py` eager-rebuild script for users who want complete history now.
- **API:** `/api/history` returns the full tuple per row. Backward-compatible.
- **Frontend:** `fetchSymbolOhlc(symbol, date)` helper + TradingView-style header row in both action and hold symbol sections.

### Non-goals
- Rewriting the sparklines or calendar tooltips in this phase — those are explicit follow-ups that can consume OHLC later.
- Intraday data (minute bars). Yahoo's v8 endpoint supports it but the use case isn't there yet; daily is enough.

### Estimated effort
~2 focused hours. Lift is medium because the schema touch triggers the full spec ritual, but the actual code changes are small and additive.
