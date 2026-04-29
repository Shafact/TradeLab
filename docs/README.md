# TradeLab

A self-hosted portfolio workbench for traders and anyone curious about trading who wants institutional-grade visibility into their own book.
No cloud, no subscriptions, no data sharing. Your trades stay on your device.

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
![Python 3](https://img.shields.io/badge/Python-3.8%2B-blue.svg)
![No dependencies](https://img.shields.io/badge/dependencies-stdlib--only-green.svg)

---

## What It Does

TradeLab imports raw execution history from your brokerage, applies FIFO matching to compute accurate realized P&L per trade, and shows everything in a browser-based dashboard with live market prices from Yahoo Finance.

Most brokerage dashboards show unrealized gains on positions you still hold but obscure what you made (or lost) when you closed a trade, how timing-sensitive your returns were, or what your performance would look like under a different exit rule. TradeLab answers all three — realized, unrealized, and counterfactual — with the return metrics a finance desk would actually use (TWR, IRR, Active Return, Beta, Alpha, Sharpe, Max Drawdown).

---

## Features

### Six Dashboard Views

**Table** — the main positions table. Every column is sortable, filterable, and drag-to-reorder. Expand any row to see individual executions with per-trade realized P&L. Live market prices update automatically via Yahoo Finance.

**Calendar** — monthly heatmap of daily P&L. Color intensity scales with magnitude. Click any day to drill into Day Exploration. Monthly summary row shows total P&L, win/loss count, and best/worst day.

**Day Exploration** — deep dive into a single trading day. Per-symbol action cards (BUY/SELL/FLIP/ADD/TRIM/OPEN/CLOSE badges), OHLCV market-data headers, intraday timeline, per-day journal notes with markdown and image attachments, and a cash-flows section showing any deposits/withdrawals/dividends that hit that day.

**Analytics** — portfolio-level performance metrics powered by a real account equity curve (not just cumulative P&L). Includes:
- **TWR (Time-Weighted Return)** — industry-standard, deposit-timing neutral
- **IRR (Money-Weighted Return)** — what your actual dollars earned
- **Active Return** — return on capital you actually deployed (excludes idle cash in money-market funds)
- **Benchmark Comparison** — Beta, Alpha, Sharpe Ratio, Max Drawdown, Tracking Error, Information Ratio vs SPY (configurable)
- **Equity curve chart** with benchmark overlay, normalized to percentage
- **Rollup tables** — weekly, monthly, quarterly P&L breakdowns with clickable dates

**What-If** — retrospective strategy simulation. Compare your actual trades against hypothetical exit rules side-by-side. V1 ships Trailing Stop-Loss (% or $ offset from running peak, walks OHLCV bars, honors gap-downs). Up to 5 simulated columns stackable. Equity-curve overlay, per-column metrics (Total P&L, Win Rate, Max Drawdown, # Triggered, Avg Hold).

**Cash Flows** — deposits, withdrawals, internal transfers, dividends, interest, reinvestments, fees, tax withholdings, contributions, rollovers, and Roth conversions. Auto-pairs internal transfers and dividend-reinvestment sweeps. Collapse toggles for paired rows. Per-type filter checkboxes.

### Position Deep-Dive (Explore Panel)

Click 🔍 on any position to open a full-screen panel with:
- Trade statistics (open/close price, cost basis, P&L, R-value, expected loss/profit)
- **Positions by Account** — all-time per-account breakdown showing open qty, avg open price, live market value, unrealized P&L, realized P&L, and status across every account that ever held the symbol, with a totals row
- Tags and notes (markdown with image attachments)
- Full execution history table with per-trade P&L
- TradingView chart embed (resizable, height persisted)

### Import & Deduplication

- **Fidelity** — single-account (`History_for_Account_*.csv`) and all-accounts exports. Cash flows auto-ingested on the same pass.
- **Robinhood** — full activity CSV including corporate actions (ACAT transfers via `CONV`, stock splits via `SPL`, spin-off receipts via `REC`). Cash flows (dividends, interest, ACH, fees) auto-ingested. Spending-account codes (`NOA`, `CARD`) cleanly skipped.
- **Manual entry** — dashboard modal (Tools → Add Manual Trade) for single trades, or download the CSV template (Tools → Download Manual CSV Template) for bulk backfill.
- **Smart deduplication** — hash-based with occurrence counting (handles legitimate same-day same-price fills), plus fuzzy cross-source matching (catches the same trade imported via different CSV shapes). Real-brokerage rows auto-replace Manual placeholders. Tags and notes are always carried forward on dedup.

### Notes System

Per-day journal entries and per-position notes with markdown rendering (bold, italic, code, lists, links) and image attachments (paste from clipboard or upload). Auto-saves every 2 seconds while typing. Calendar cells with notes show a dot indicator.

### Account Equity Sidebar

Always-visible card showing Current Equity, Period Δ, Deposits, Withdrawals, and Net Gain (trading) for the accounts in scope. Updates on every filter change.

### Tools Menu

Bulk Tag, Export Edits, Accounts Manager, Import Log viewer, Backup DB, Add Manual Trade, Download Manual CSV Template — all accessible from the ⚙️ Tools dropdown.

---

## Technology Stack

| Layer | Technology | Why |
|---|---|---|
| Database | SQLite 3 | Zero-config, single file, full SQL, built into Python |
| Backend | Python 3 stdlib only | No dependencies to install; `http.server` for local serving |
| Frontend | Vanilla HTML/CSS/JS | No build step, no framework, easy to read and edit |
| Charts | Chart.js 4.4.3 (CDN) | Equity curves and benchmark overlays; graceful fallback if offline |
| Prices | Yahoo Finance v8 API | Free, no API key, covers stocks + ETFs + mutual funds |
| CORS proxy | `server.py` | Browser can't call Yahoo directly; proxy adds CORS headers |

---

## How to Run

### First time

**Mac/Linux:**
```bash
./start.sh
```

**Windows (PowerShell):**
```powershell
.\start.ps1
```

This starts the local server on port 8765 and opens `http://localhost:8765` in your browser.

To stop: `./stop.sh` (Mac) or `.\stop.ps1` (Windows).

### Daily workflow

1. Export your trade history CSV from your brokerage
2. Drop the CSV into `inputs/`
3. Run:
   ```bash
   # Mac/Linux
   ./update.sh inputs/your_file.csv
   
   # Windows
   .\update.ps1 inputs\your_file.csv
   ```
4. Refresh the browser (Ctrl+Shift+R for a hard reload)

The importer auto-detects the CSV format. Fidelity cash flows and Robinhood cash flows are ingested automatically on the same pass.

### Manual trade entry

For trades not captured by a brokerage export:

- **Single trade:** Dashboard → Tools → ➕ Add Manual Trade
- **Bulk backfill:** Dashboard → Tools → 📄 Download Manual CSV Template → fill it in → `python import_daily.py inputs/your_template.csv`

When a real brokerage CSV later lands with the same trade, the dedup layer auto-replaces the Manual placeholder — tags and notes carry forward.

---

## File Structure

```
TradeLab/
├── src/
│   ├── db.py                   # Schema, FIFO engine, data.js generator
│   └── importers/
│       ├── common.py           # Logging, duplicate resolution, pending edits
│       ├── detect.py           # CSV format auto-detection
│       ├── fidelity.py         # Fidelity single + all-accounts importers
│       ├── fidelity_cash_flows.py  # Fidelity cash-flow ingestion
│       ├── robinhood.py        # Robinhood trade + corporate-action importer
│       ├── robinhood_cash_flows.py # Robinhood cash-flow ingestion
│       └── manual.py           # Manual CSV template importer
├── dashboard.html              # Entire frontend (single HTML file, ~12K lines)
├── import_daily.py             # Entry point: auto-detect format and import
├── server.py                   # Local HTTP server + Yahoo Finance proxy
├── backfill_prices.py          # Historical price backfill for all traded symbols
├── start.sh / start.ps1        # One-click launcher
├── stop.sh / stop.ps1          # Stop the server
├── update.sh / update.ps1      # One-command import
├── sync.sh / sync.ps1          # Git pull/commit/push helper
├── tools/
│   ├── dedupe.py               # Cross-source duplicate remover
│   ├── backfill_ohlc.py        # Backfill OHLCV data for existing symbols
│   ├── set_opening_balance.py  # CLI to set account opening balances
│   └── migrate_tradesviz_to_manual.py  # One-shot legacy migration
├── testdata/                   # Test fixtures + Manual CSV template
├── tests/                      # Smoke tests + property-based test reports
├── docs/                       # Documentation
│   ├── README.md               # ← you are here
│   ├── ARCHITECTURE.md         # DB schema, FIFO logic, data flow, endpoints
│   ├── CHANGELOG.md            # Full history of changes
│   ├── KNOWN_ISSUES.md         # Current bugs and limitations
│   ├── BACKLOG.md              # Planned features
│   └── HANDOFF.md              # For anyone picking up this project
└── .kiro/                      # Spec-driven development artifacts
    ├── specs/                  # Feature specs (requirements, design, tasks)
    ├── hooks/                  # Agent automation hooks
    └── steering/               # Project conventions
```

**Generated files** (gitignored, never edit by hand):
`data.js`, `import_status.json`, `trades.db`, `import_log.txt`

---

## How to Add a New Brokerage

1. Create `src/importers/mybroker.py` following the pattern of existing importers
2. Add a detection rule in `sniff_format()` in `src/importers/detect.py`
3. Wire it in `import_file()` in `import_daily.py`
4. Test: `python import_daily.py your_test_file.csv`

See `docs/ARCHITECTURE.md` for the DB schema and `docs/HANDOFF.md` for coding conventions.

---

## License

Copyright (C) 2026 Sharon Zhou.

Licensed under the **GNU Affero General Public License v3.0 or later** (AGPL-3.0-or-later).
See [LICENSE](../LICENSE) for full terms.

You are free to use, modify, and distribute this software. If you run a modified version as a network service, you must make your source code available to users of that service.

---

## Contributing

TradeLab is an active personal project I use daily on my own trades. The code is shared publicly under AGPL-3.0 so others can learn from it, fork it, or build on it — but I'm not currently accepting outside contributions.

If you find a bug or have a question, feel free to open an issue. I read them, but I can't promise a response on any particular timeline.

If you fork it and build something, I'd love to hear what you made.

Constraints to keep in mind if you fork:

- Zero-dependency: Python 3 stdlib only, vanilla JS/HTML/CSS, no build step.
- Run `python tests/test_cashflows_import_smoke.py` to verify importers still pass.
- Follow the patterns in existing importers when adding a new brokerage format.
- Cross-platform: every new `.sh` needs a matching `.ps1`.

By forking and distributing modified versions, you agree to the AGPL-3.0 terms — including the requirement that if you host a modified version as a network service, you must make your modifications' source code available to users of that service.
