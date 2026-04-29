# TradeLab

A self-hosted portfolio workbench for traders and anyone curious about trading who wants institutional-grade visibility into their own book.

Import trades from **Fidelity** and **Robinhood** (or enter manually). Get FIFO-accurate realized P&L, live Yahoo Finance prices, proper return metrics (TWR, IRR, Active Return), benchmark comparison, retrospective strategy simulation, and six dashboard views — all running locally on your machine with zero external Python dependencies.

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
![Python 3](https://img.shields.io/badge/Python-3.8%2B-blue.svg)
![No dependencies](https://img.shields.io/badge/dependencies-stdlib--only-green.svg)
![Status](https://img.shields.io/badge/status-active_personal_project-purple.svg)

## Why I Built This

I'm actively learning to trade, and the dashboards my brokerages give me don't cut it. I can see what I hold right now, but not what I actually made on trades I've closed, not how timing-sensitive my returns were, and definitely not what my performance would look like if I'd stuck to a different exit rule.

Coming from a finance background, I knew what I wanted to track — FIFO-accurate realized P&L, time-weighted vs money-weighted returns, active return that strips out cash drag, benchmark regression with proper denominators, and the ability to run sensitivity analysis on my actual trade history.

I looked for tools that did all of this. I didn't find one. So I built it — and kept building it as I learn, because every new feature teaches me something about trading, accounting, or portfolio math that I wouldn't have learned otherwise.

TradeLab was built with assistance from Claude Code, Kiro, and LLM-driven spec-first development — every major feature has a full spec in `.kiro/specs/` documenting requirements, design, and task breakdown before any code was written. The result is a local-first tool that treats any trader's book the way an institutional desk would: as something that deserves real analysis.

## What This Project Demonstrates

For anyone browsing this as a portfolio piece, concrete things TradeLab shows I can do:

- **Finance domain depth** — FIFO cost-basis accounting, time-weighted return with daily chain-linking, IRR via Newton-Raphson, active return vs deployed capital, benchmark regression (Beta, Alpha, Sharpe, Tracking Error, Information Ratio) with proper denominators, equity curve construction from cash flows + realized P&L + mark-to-market
- **Data engineering** — multi-broker CSV ingestion with format auto-detection, hash-based + fuzzy deduplication across sources, idempotent re-imports, cross-source tag preservation, SQLite schema design with additive migrations
- **Product thinking** — six coherent dashboard views (Table, Calendar, Day Exploration, Analytics, What-If, Cash Flows) built with a single design language; UX patterns like drill-downs, popovers, and persistent state; manual-entry fallback for data not covered by brokerage exports
- **Engineering discipline** — spec-first development with `.kiro/specs/` documenting every feature's requirements + design before code, property-based test reports, zero external Python dependencies, cross-platform (Mac/Linux/Windows), atomic writes for crash safety, SQL injection guards on the write endpoint
- **AI-assisted development** — shipped with Claude Code + Kiro as collaborators; specs are human-authored, code is LLM-drafted then iterated

## Quick Start

```bash
# Mac/Linux
./start.sh

# Windows PowerShell
.\start.ps1
```

Then import a CSV: `./update.sh inputs/your_export.csv`

## Dashboard Views

- **Table** — sortable, filterable positions with live prices and expandable execution details
- **Calendar** — monthly P&L heatmap with day-detail drill-down
- **Day Exploration** — per-symbol action cards, OHLCV headers, journal notes with markdown + images
- **Analytics** — TWR, IRR, Active Return, benchmark comparison (Beta/Alpha/Sharpe), equity curve
- **What-If** — retrospective strategy simulation (trailing stop-loss vs actual)
- **Cash Flows** — deposits, withdrawals, dividends, transfers with auto-pairing

## Documentation

- [Full README](docs/README.md) — features, setup, file structure, how to add a brokerage
- [Architecture](docs/ARCHITECTURE.md) — DB schema, FIFO logic, data flow, server endpoints
- [Changelog](docs/CHANGELOG.md) — full history of changes
- [Known Issues](docs/KNOWN_ISSUES.md) — current bugs and limitations
- [Backlog](docs/BACKLOG.md) — planned features
- [Handoff Guide](docs/HANDOFF.md) — deep technical overview
- [License (AGPL-3.0)](LICENSE)

## Project Status

TradeLab is an **active personal project**. I use it daily on my own trades and keep extending it as I learn. The code is shared publicly under AGPL-3.0 so others can learn from it, fork it for their own use, or build on it — but I'm not currently accepting outside contributions. If you find a bug or have a question, feel free to open an issue; I read them but I can't promise a response on any particular timeline.

If you fork it and build something interesting, I'd love to hear about it.
