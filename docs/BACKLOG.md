# TradeLab — Backlog

Planned features, roughly in priority order.

---

## Cash Flows follow-ons (Phase 11 → Phase 12 → Phase 13)

### Phase 12 — Account Equity + TWR / IRR / Active Return — SHIPPED 2026-04-26
Real account equity per day from `accounts.opening_balance + cash_flows + realized_pnl + mark_to_market`. Three new return tiles in Analytics: **Portfolio Return (TWR)**, **Money-Weighted Return (IRR)**, and **Active Return** (return on deployed capital, excluding parked cash in MMFs). Benchmark chart normalized to %. Sidebar Account Equity card (Current Equity / Period Δ / Deposits / Withdrawals / Net Gain). Account scope dropdown in Analytics. Opening balance per-account via `tools/set_opening_balance.py` CLI. See `docs/ARCHITECTURE.md` → Account Equity + TWR / IRR / Active Return (Phase 12) for the full surface.

### Phase 12 follow-ons (backlog)
- **Per-symbol return attribution** — "how much of my TWR came from NVDA vs AAPL this period?"
- **Rolling-window returns** — 30-day and 90-day TWR sparklines next to the main tiles.
- **TWR benchmark info popover** — show the benchmark's TWR next to the portfolio's in the info popover, not just the card.
- **Deployed Capital sparkline** — small inline chart under Active Return showing deployed capital over the period. Helps users see when they were in cash vs deployed.
- **Opening-balance editor in the dashboard** — an Accounts panel in the Tools dropdown with editable opening-balance + opening-date fields. Avoids the CLI for infrequent users.

### Phase 13 — Polish + extensions
**Why:** Phase 11 and 12 leave several rough edges.
**Work:**
- **Manual cash-flow entry UI** — add/edit/delete rows that aren't in any CSV (Venmo, paper cash, brokerage statements not exported to CSV).
- **Robinhood cash-flow import** — ~~done 2026-04-26~~ in `src/importers/robinhood_cash_flows.py`.
- **Robinhood option expiration (OEXP) position close** — worthless option expirations (`Quantity='1S'`, empty Amount) are correctly excluded from cash flows but the trade importer doesn't close the option position either. The Day Exploration panel will show a stale "open" option until the user manually edits it. Emit a synthetic sell trade at price 0 on the expiration date, quantity = remaining open contracts, so FIFO closes the position cleanly. Options with cash-settled exercise (non-zero Amount) need the same treatment on the position side even though the cash flow is already captured.
- **401(k) plan row support** — employer 401(k) plan rows have a different column layout (Amount in a different position, "Change in Market Value" pseudo-rows). Currently skipped via `is_external=1`.
- **Corporate actions** — `MERGER MER ` rows and stock splits. Neither trades nor cash flows in the tight sense; affect holdings.
- **Return-of-Capital cost-basis adjustment** — ROC is currently stored as DIVIDEND for simplicity. Proper tax-accurate handling reduces cost basis on the underlying position.
- **Deposit/withdrawal calendar indicators** — small dollar-sign icons on calendar cells with cash-flow activity.
- **Cross-batch retroactive pair linking** — if half of an internal transfer pair landed in a different CSV import than the other half, link them retroactively. Currently both halves only pair if they're in the same import batch.
- **Tag / flag cash flows** — user-editable labels on deposits ("Year-end bonus", "Tax refund") for later reporting.
- **Editable account `is_external`** — UI for flipping the external flag instead of raw `/api/db` calls.

### TradesViz cash-flow import (low priority)
**Why:** TradesViz is a journaling service; its exports are trade-only by design. Probably not needed.

---

## What-If Strategy Analysis — follow-ons (Phase 9+)

### Averaging-down / per-lot simulation (V1 limitation)
**Why:** Phase 9 V1 treats each `positions` row atomically using weighted-average cost basis. Positions with multiple entry lots at different prices aren't simulated lot-by-lot, so a TSL that would have triggered on one lot but not another is modeled as a single all-or-nothing exit.
**Work:** Split positions into sub-lots via the `trades` array, simulate each lot's TSL independently using its own entry date + price, then aggregate P&L. Engine change only — no UI change needed. Biggest complication: the exit of one lot may affect the remaining lots' running peak if we want realism; start with independent-lot simulation as V2, revisit if needed.

### HODL strategy
**Why:** "What if I'd just held through the whole window?" is the most basic counterfactual.
**Work:** Add `STRATEGIES.hodl = {label: 'HODL', paramSchema: [], simulate: (positions, _, ohlc) => { ... }}`. For each position, use the last cached close as the exit price; closed positions get marked to today-equivalent close instead of their actual exit. Drop-in via the registry — zero engine or UI changes.

### Fixed Take-Profit
**Why:** Symmetric counterpart to TSL. "What if I'd taken profit at +10%?"
**Work:** Register `take_profit` strategy; simulator checks `daily_high ≥ entry * (1 + pct/100)` (or `entry + dollar_offset`), fills at `max(open, target_price)` to honor gap-ups.

### Bracket (TSL + Take-Profit together)
**Why:** Most real-world exits combine a stop and a target. Walk OHLC comparing both thresholds each day; whichever triggers first wins.
**Work:** `bracket` strategy with two param groups (`{tsl_mode, tsl_value, tp_mode, tp_value}`). Engine: on each day check TP first (upside), then TSL (downside); record which triggered.

### Time-Based Exit
**Why:** "What if I'd closed every position after 10 trading days?"
**Work:** `time_exit` strategy with `{days}` param. Walk OHLC until `openDate + N trading days`, fill at that day's close.

### Position-Sizing What-If
**Why:** "What if I'd put 2× the size into my winners and half into my losers?" Separate axis from exit-rule strategies.
**Work:** Second dimension on the comparison — sizing rule per position. May need a second `STRATEGIES_SIZING` registry to keep axes cleanly separated.

### Short-position TSL
**Why:** Phase 9 V1 excludes shorts. Symmetrical trailing stop from trough, trigger on upward moves makes sense.
**Work:** In `simulateTrailingStopLoss`, branch on `p.direction`. For shorts: track trough on daily_close, trigger when `daily_high ≥ trough + offset`, fill at `max(open, trigger_price)`.

### Tag / Symbol filter replay
**Why:** "Run my TSL 8% only against my tech trades."
**Work:** Already partially supported via the global filter system — What-If respects `filtered`. This item captures the need for a more granular per-column filter override ("run this strategy only on X symbols even though the global filter is Y").

---

## High Priority

### Retry / error indicator for failed price fetches
**Why:** Currently prices that fail silently stay as `…` forever with no indication.
**Work:** In `fetchPrice()` error handler, set `livePrices[sym] = null` explicitly and update cells to show a subtle ⚠ icon with tooltip "Price unavailable".

### Options / spreads P&L
**Why:** Options trades are already imported but P&L calculation is wrong. `spread_id` field exists in schema but is unused.
**What's needed:**
- Group legs by `spread_id` when present
- P&L = premium received/paid × 100 (contract multiplier)
- Handle assignment / expiration as special close events
- Truncate long option symbol strings in the display column

### Export to CSV
**Why:** Useful for tax prep and for getting data into Excel.
**Work:** Add an "Export" button that calls `CSV.stringify` on the current `filtered` array and triggers a download.

---

## Medium Priority

### Robinhood CSV support (complete)
**Why:** `import_daily.py` has a skeleton `import_robinhood()` function but it's been lightly tested.
**Work:** Get a real Robinhood CSV export and validate field mapping, date format, and trans code coverage.

### Tax report generation
**Why:** At year-end, need to know realized P&L split by short-term vs long-term (held >1 year).
**What's needed:**
- Query `trades` for all closed positions in a given tax year
- Classify as short-term (holding < 365 days) or long-term
- Group by symbol, show cost basis, proceeds, gain/loss
- Export as CSV or formatted PDF

### Mobile-responsive layout
**Why:** Useful to check positions on phone.
**Work:** The current layout uses a fixed sidebar + scrollable table which breaks on narrow screens. Would need a responsive breakpoint that hides the sidebar and collapses the table to key columns.

### Explore panel — full trade detail
**Why:** The explore panel (🔍 icon) opens a slide-in panel but some sections are placeholder.
**Work:** Complete the explore panel with: individual execution chart (price over time with buy/sell markers), holding period visualization, trade notes timeline.

### Mini charts in left sidebar
**Why:** The sidebar has placeholder sections for charts by symbol that currently show nothing.
**Work:** Use the `pnl_by_date` data already in `data.js` to draw small sparklines per symbol.

### Sharpe ratio and max drawdown
**Why:** Core performance metrics that contextualize returns.
**Work:**
- Sharpe = mean(daily returns) / std(daily returns) × √252
- Max drawdown = largest peak-to-trough decline in equity curve
- Both computable from `equity_curve` data already in `data.js`

---

## Lower Priority

### Crypto asset type support
**Why:** Crypto trades differ from stocks: 24/7 market, no fractional lot FIFO (uses cost basis tracking), different tax rules.
**Work:** Add `'crypto'` as an `asset_type`. Yahoo Finance supports major crypto tickers (BTC-USD, ETH-USD). Need to handle `asset_type = 'crypto'` in FIFO — crypto uses FIFO by default but some users prefer HIFO.

### Dark theme toggle
**Why:** Some users prefer dark mode.
**Work:** CSS custom properties (`--bg`, `--panel`, etc.) are already defined centrally; toggling would just swap those values. Add a toggle button to the header and persist to localStorage.

### Dividend / income tracking
**Why:** Total return should include dividend income, especially for mutual funds and REITs.
**Work:** `import_fidelity()` already skips `DIVIDEND RECEIVED` — instead of skipping, store these as a separate `income` record type. Show a separate "Income" column and include in total return calculation.

### iCloud / Dropbox sync
**Why:** Running on one Mac is limiting; backup is manual.
**Work:** Move `trades.db`, `data.js`, `import_status.json` to a synced folder. `server.py` would need a configurable `BASE_DIR`.

### Performance analytics page
**Why:** Deeper analysis beyond P&L: win rate by day of week, average hold time by asset type, P&L per dollar risked.
**Work:** Add a second "Analytics" tab or expand the left sidebar. Data is largely already available in `data.js` (`pnl_by_hour`, `pnl_by_dow`, etc.).
