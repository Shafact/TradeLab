# TradeLab — Changelog

Entries in reverse chronological order (most recent first).

---

## 2026-04-28 — FEATURE: Positions by Account breakdown in the Explore panel
**What changed:**
- New **Positions by Account** section in the Explore panel, sitting between Trade Statistics and Tags. Shows an all-time per-account breakdown for the active symbol: one row per `(brokerage, account)` pair that ever held it, plus a totals row.
- Columns: Account (nickname + brokerage), Direction, Open Qty, Avg Open Px (qty-weighted from `fifo_avg_buy_open`), Market Value (live), Unrealized P&L (live, $ and %), Realized P&L lifetime, Status (Open / Closed), Last Trade date.
- Rows sort by open first (descending open qty), then closed by most recent activity. Totals row shows qty-weighted average across accounts and live aggregated Market Value + Unrealized P&L.
- **Pure frontend compute** — reads from `DATA.positions` (unconsolidated). Works whether the header Account filter is set to "All accounts" or a specific one; zero schema change, zero new endpoint, zero extra network calls. Live-price cells hook into the existing `updateLivePriceCells()` dispatch via two new `data-live-field` values (`pba-mktval`, `pba-unrealized`), so market value and unrealized P&L auto-refresh as prices arrive.
- Closed-everywhere symbols still render (Open Qty = 0, Market Value / Unrealized = `—`, Status = Closed, Last Trade shown) — preserves historical context without needing to flip the header filter.
- Why this matters: today the consolidated-by-symbol row gives you the total but hides the per-account split. Real questions like "which account should I sell from for the lowest capital gains" or "did my IRA or my taxable account drive the winning lot" couldn't be answered without leaving the panel and changing filters.
**Files affected:** `dashboard.html` (HTML section + CSS + `renderExplorePositionsByAccount()` + 2 new `updateLivePriceCells` branches), `docs/CHANGELOG.md`.

---

## 2026-04-28 — REFACTOR: `TradesViz` rebranded to `Manual` + new manual-entry workflow
**What changed:**
- Partial revert of the Scope-A TradesViz removal (commit `048b5d9`). The `TradesViz` brokerage label carried no meaning for anyone who wasn't already a TradesViz user; renaming it `Manual` makes the semantics obvious: "a row that didn't come from a raw brokerage CSV".
- Schema defaults: `trades.brokerage` and `positions.brokerage` defaults changed from `'TradesViz'` to `'Manual'` in `src/db.py`.
- Constants renamed: `TRADEVIZ` → `MANUAL_BROK` in `src/importers/common.py` and `tools/dedupe.py`. `_resolve_duplicate`'s priority ladder is unchanged in behavior (real brokerage wins over placeholder), just re-described as "real brokerage wins over Manual". When skipping a same-brokerage dupe or replacing a Manual placeholder with a real brokerage row, user-entered tags/notes are still carried forward via `_merge_tags_notes_into_existing`.
- `tools/dedupe.py`: `find_real_vs_tradeviz` → `find_real_vs_manual`, `print_real_vs_tradeviz_report` → `print_real_vs_manual_report`, `delete_tradeviz_dupes` → `delete_manual_dupes`. CLI output labels updated.
- **New Manual CSV importer** at `src/importers/manual.py` — accepts the shape `date,symbol,side,price,quantity,account,commission,fees,asset_type,tags,notes`. Extra columns ignored. Comment rows (symbol starting with `#`) skipped. qty stored as `abs()` to match the other importers; hash includes brokerage + account so the same manual row imported twice under different accounts stays distinct.
- **New CSV template** at `testdata/Manual_Template.csv` — one worked example with inline comments explaining each column. Served from the dev server via the `STATIC` map at `/testdata/Manual_Template.csv` so the dashboard's Download button works with no extra endpoint.
- **Dashboard Tools menu** (`dashboard.html`) gained two new items above Bulk Tag:
  - **➕ Add Manual Trade** — calls `openTradeModalBlank()` which resets every field in the pre-existing `#trade-modal` and opens it for a brand-new symbol. The existing per-row `⊕` button still pre-fills from an existing position.
  - **📄 Download Manual CSV Template** — calls `downloadManualTemplate()` which triggers a standard `<a download>` on `/testdata/Manual_Template.csv`.
- `sniff_format()` in `src/importers/detect.py` now has a last-resort `manual` branch — returns `'manual'` when the headers contain all five of `date/symbol/side/price/quantity` and none of the brokerage-specific markers. `import_daily.py` wires the branch to `import_manual_csv()`.
- **New migration script** at `tools/migrate_tradesviz_to_manual.py` — one-shot `UPDATE ... SET brokerage='Manual' WHERE brokerage='TradesViz'` across `trades`, `positions`, and `accounts`. Idempotent, auto-backs up `trades.db` before touching anything, prompts for confirmation unless `--dry-run`. Run once on each device that had legacy TradesViz rows.
- **Migration ran on the local dev DB:** 18 trades + 10 positions updated; backup written to `trades.db.backup-20260428-212332`.
- Tests: `tests/test_benchmark_backfill.py`'s DB default literal updated to `'Manual'`. Cash-flow smoke test unchanged — passes. Manual importer smoke-tested against the template CSV.
- Docs updated: `docs/README.md` (supported-formats list + new "Manual trade entry" section), `docs/HANDOFF.md`, `docs/CHANGELOG.md`.
**Files affected:** `src/db.py`, `src/importers/common.py`, `src/importers/detect.py`, `src/importers/manual.py` (new), `import_daily.py`, `tools/dedupe.py`, `tools/migrate_tradesviz_to_manual.py` (new), `testdata/Manual_Template.csv` (new), `dashboard.html`, `server.py`, `tests/test_benchmark_backfill.py`, `docs/README.md`, `docs/HANDOFF.md`, `docs/CHANGELOG.md`.

---

## 2026-04-28 — BREAKING: TradesViz CSV importer removed
**What changed:**
- Raw brokerage exports (Fidelity, Robinhood) import cleaner and produce more accurate positions than TradesViz-exported CSVs, so the TradesViz CSV importer has been removed as a supported format going forward.
- **Deleted:** `src/importers/tradeviz.py`, `import_tradeviz.py` (backward-compat entry point), `testdata/TradesViz_TestData.csv`.
- `sniff_format()` no longer returns `'tradeviz'` — the branch and its header heuristics (`spread_id`, `asset_type + side`) were removed. Unknown CSVs now print a clear error listing the supported formats instead of silently falling back to the TradesViz parser.
- `import_daily.py` no longer imports the TradesViz module and no longer has a `fmt == 'tradeviz'` branch. Unknown formats exit with code 2 and a message directing the user to Fidelity / Robinhood raw exports.
- `tools/dedupe.py` now imports `rebuild_positions` and `generate_data_js` directly from `src.db` (it previously re-exported them via the deleted `import_tradeviz.py`). The **TradesViz-vs-real brokerage** dedup pass is retained — users with legacy TradesViz rows in their DB can still clean them up by running `python3 tools/dedupe.py --run`.
- **Legacy data preserved.** `brokerage = 'TradesViz'` is still a valid value in the schema (remains the default on the `trades` and `positions` tables). Existing TradesViz rows continue to display in the dashboard and calendar with no changes. The `TRADEVIZ` constant in `src/importers/common.py` stays so `_resolve_duplicate` keeps "real brokerage wins over TradesViz" behavior — useful if a user re-imports from their real brokerage after previously using TradesViz.
- Dashboard "no trades found" empty state now instructs `python import_daily.py inputs/your_export.csv` (was `import_tradeviz.py`). The `fmtDurTV` function keeps its name — it formats hold durations in the TradesViz-inspired `3058D 17H` style, unrelated to imports.
- `docs/README.md` + `docs/HANDOFF.md` updated to list only Fidelity and Robinhood as supported formats.
**Files affected:** `import_daily.py`, `src/importers/detect.py`, `tools/dedupe.py`, `dashboard.html`, `docs/README.md`, `docs/HANDOFF.md`, `docs/CHANGELOG.md`; deleted `import_tradeviz.py`, `src/importers/tradeviz.py`, `testdata/TradesViz_TestData.csv`.

---

## 2026-04-27 — FEATURE: Robinhood corporate-action support (CONV / REC / SPL) + new cash-flow codes
**What changed:**
- **The 2018 Apex → Robinhood clearing-firm conversion now imports.** Each `CONV` row in the Robinhood CSV (e.g., `AAPL 7 CONV`, `AMZN 1 CONV`, `BRK.B 5 CONV`, etc.) was previously dropped by `src/importers/robinhood.py` because `CONV` wasn't in the recognized trans-code list. Result: 9 opening lots for symbols transferred in on 11/12/2018 showed no starting position and historical P&L was broken.
- New trade-importer codes land in `trades` with `price=NULL` and auto-tagged for follow-up:
  - `CONV` → `buy`, tag `transfer-in`, note = original description (with CUSIP preserved).
  - `REC` → `buy`, tag `transfer-in` (spin-off / share receipt).
  - `SPL` → `buy` if qty positive, `sell` if negative; tag `stock-split`. Price is intentionally NULL — splits re-denominate existing lots, they don't have their own cost basis.
- Filter by tag `transfer-in` in the dashboard to find rows that need a cost-basis update via the Edit Trade modal.
- **New cash-flow codes in `src/importers/robinhood_cash_flows.py`:**
  - `DTAX` → `FEE` (ADR foreign tax withholding).
  - `DFEE` → `FEE` (ADR sponsored processing fee).
  - `CONV` with empty Instrument → `INTERNAL_TRANSFER` (the $62.25 cash-balance row from the Apex → RHS conversion). Per-symbol `CONV` rows are disambiguated to the trade importer.
- **Spending-account codes explicitly skipped:** `NOA` and `CARD` (Robinhood Cash Card / spending-account activity — debit card purchases, employer ACH, bill payments) now log as `SKIP-SPENDING-ACCOUNT` instead of polluting the unknown bucket. They're not brokerage cash flows.
- Also normalized Robinhood trade qty to `abs()` on insert to match the 2026-04-27 Fidelity cross-source fix.
**Files affected:** `src/importers/robinhood.py`, `src/importers/robinhood_cash_flows.py`, `docs/CHANGELOG.md`

---

## 2026-04-27 — BUGFIX: Fidelity cross-source duplicates (single-account vs all-accounts CSVs)
**What changed:**
- Previously, re-importing the same Fidelity trade via a different CSV shape (e.g. first via a single-account `History_for_Account_*.csv`, then via an all-accounts CSV to pick up cash flows) could insert a duplicate trade row. Three things conspired:
  1. `import_fidelity` stored sell quantities as-is (could be negative) while `import_fidelity_all` always stored `abs(qty)` — so the fuzzy-dedup SELECT's `ABS(quantity - ?)` missed when signs differed.
  2. `import_fidelity_all`'s fuzzy SELECT filtered by `account=?`, but the two paths can derive the account field differently, so the existing row wasn't found.
  3. When the user had already tagged the first row, the tag was lost on the duplicate and there was no logic to carry it forward.
- `src/importers/fidelity.py`: both paths now `abs()` qty before insert and hash. Fuzzy SELECTs compare `ABS(ABS(quantity) - ?)` so legacy rows with negative qty still match. `import_fidelity_all` dropped the `account=?` filter.
- `src/importers/common.py` `_resolve_duplicate`: when skipping a same-brokerage dupe, now merges any tags/notes from the new row into the existing row if the existing row is missing them. Preserves user-entered metadata across re-imports.
- `src/importers/robinhood.py`: same `ABS(ABS())` fix on the fuzzy SELECT and tags/notes now flow through to `_resolve_duplicate`.
- `tools/dedupe.py`: new **same-brokerage cross-source** pass alongside the existing TradesViz / cross-brokerage passes. Auto-keeps the tagged row and merges tags/notes forward. One-shot cleanup for existing DBs: `python3 tools/dedupe.py --dry-run`, then `--run`.
**Files affected:** `src/importers/common.py`, `src/importers/fidelity.py`, `src/importers/robinhood.py`, `tools/dedupe.py`, `docs/CHANGELOG.md`, `docs/KNOWN_ISSUES.md`

---

## 2026-04-26 — BUGFIX: Robinhood trade cancellations (BCXL / SCXL) now reverse prior trades
**What changed:**
- Previously, Robinhood `BCXL` (Buy Cancelled) and `SCXL` (Sell Cancelled) rows were silently dropped by the trade importer, which meant the buy they cancelled stayed in the DB — producing positions with double the real share count (e.g., PGY showed 20 shares after a Buy + BCXL + replacement-Buy sequence that actually ended in 10 shares).
- New two-pass `src/importers/robinhood.py`:
  - **Pass 1** (`_resolve_cancellations`): walks every row once, finds each cancellation, and pairs it with the most recent prior un-cancelled Buy/Sell of the same `(symbol, quantity, activity_date)`. Both the cancellation row and its paired trade are marked for skip.
  - **Pass 2**: inserts only rows not in the skip set.
- Unmatched cancellations (no prior trade in the CSV matches) are logged to `import_log.txt` as `UNMATCHED` and swallowed — won't corrupt an unrelated trade.
- `BCXL` → cancels a `Buy`; `SCXL` → cancels a `Sell`. Same-day Buy+Sell (a true round-trip, not a cancellation) is preserved correctly because sign-direction differs.
- Regression-tested against the exact PGY sequence from user's real CSV: Buy $31.32 + BCXL $31.33 + Buy $31.33 → only the surviving $31.33 Buy lands. CVX same-day round-trip preserved. Unmatched BCXL correctly dropped.
**Files affected:** `src/importers/robinhood.py`, `docs/CHANGELOG.md`, `docs/BACKLOG.md`

---

## 2026-04-26 — FEATURE: Robinhood cash-flow import (Phase 13 preview)
**What changed:**
- New `src/importers/robinhood_cash_flows.py` ingests non-trade rows from Robinhood CSVs into the Phase 11 `cash_flows` table. Runs automatically after the Robinhood trade importer when `import_daily.py` detects a Robinhood CSV.
- Supported Trans Codes: `CDIV` (dividends), `INT`/`MINT` (interest), `DCF` (external debit-card deposit), `ACH` (deposit OR withdrawal — sign-directed), `RTP` (instant bank transfer), `GOLD`/`AFEE` (fees), cash-settled `OEXP` (option expiration with non-zero Amount).
- Worthless `OEXP` (Quantity=`1S`, empty Amount) correctly skipped — position-only event, no cash flow.
- Trade-code rows (`BUY`, `SELL`, `BTO`, `STO`, `BTC`, `STC`, `SPUR`, `SSUR`, `OASGN`, `BCXL`, `SCXL`) passed through to the trade importer; they don't leak into `cash_flows`.
- Unknown codes logged to `import_log.txt` with an `UNKNOWN Robinhood row` tag so future Robinhood-only trans codes can be added as they surface.
- Idempotent dedup via the same SHA-256 `import_hash` scheme as Fidelity. `source_file` excluded from the hash so renamed CSVs don't re-insert. `description` included because Robinhood's DCF rows can genuinely repeat same-day same-amount (the card-ending-in differs).
- New test fixture: `testdata/Robinhood_CashFlows_TestData.csv` covering every supported code.
- Fixed pre-existing Robinhood trade-importer bug where the trailing disclaimer row's `None` CSV key crashed with `AttributeError: 'NoneType' object has no attribute 'strip'`. Now filters `k is not None` in the dict-comprehension like Fidelity's importer does.
- Zero schema change, zero new endpoints, zero new dependencies.
**Files affected:** `src/importers/robinhood_cash_flows.py` (new), `src/importers/robinhood.py`, `import_daily.py`, `testdata/Robinhood_CashFlows_TestData.csv` (new), `docs/CHANGELOG.md`

---

## 2026-04-26 — FEATURE: Account Equity + TWR / IRR / Active Return (Phase 12)
**What changed:**
- Analytics now computes real account equity per day from `cash_flows + realized_pnl + mark_to_market`, replacing the cumulative-P&L denominator that produced the 1,604% Portfolio Return / Beta 125 / Tracking Error 2,289% on mixed-use accounts in Phase 10.
- Three new return metrics rendered as tiles in the Key Metrics grid:
  - **Portfolio Return (TWR)** — Time-Weighted Return via daily chain-linking. Industry-standard, deposit-timing neutral, comparable to fund benchmarks.
  - **Money-Weighted Return (IRR)** — Newton-Raphson solver with ACT/365 day counting; falls back to simple period return when no external cash flows. Shows "(deposits timing neutral)" sub-line when within 0.5% of TWR.
  - **Active Return** — Total Δ / Average Deployed Capital, excluding money-market fund parked cash (SPAXX, FDRXX, FCASH, VMFXX, …). Shows "on avg $X deployed" sub-line so you can see how much capital was actually at work.
- Each of the three new tiles has an ⓘ info popover (reuses Phase 10 `METRIC_INFO` + `showMetricInfo` infrastructure) explaining the formula, good range, and a contextual sentence about your value.
- Benchmark chart normalized to percentage — Portfolio and SPY both start at 100%. Tooltip shows both $ and % for the hovered date. "(normalized to 100%)" label next to the chart header.
- Sharpe Ratio and Max Drawdown now consume the Phase 12 equity curve; their formulas didn't change, but the inputs did — so the numbers are now meaningful.
- Beta / Alpha / Tracking Error / Information Ratio get corrected denominators automatically via the new `alignReturns()` which uses equity-based daily returns (`portRet = (equity − dayStartEquity − netExternalCashFlow) / dayStartEquity`). Phase 10 pipeline otherwise unchanged.
- Anomaly badges (⚠ tooltip) on Beta (|β| > 5), Alpha (|α| > 200%), Tracking Error (> 200%), and TWR (any day |r| > 500%). The prior blown-up regime trips these loudly; normal markets never will.
- New **Account scope dropdown** at the top of Analytics: "All tradable" (default) plus one entry per non-external account. Switches the equity-curve denominator without affecting the global header Account filter — per Req 7.6 these are intentionally separate dimensions.
- New **Sidebar Account Equity card** always visible across every view (Table / Calendar / Analytics / What-If / Cash Flows). Five rows: Current Equity, Period Δ, Deposits, Withdrawals, Net Gain (trading). Shares the global Account filter, not the Analytics scope dropdown. Refreshes on every `applyFilters()` call.
- Schema migration: `accounts` table gains `opening_balance REAL NOT NULL DEFAULT 0` + `opening_date TEXT` via idempotent `ALTER TABLE ADD COLUMN` loop in `init_db()`. Existing rows default to 0 (equity curve starts at 0 and accumulates).
- New `accounts_meta` array in `data.js` exposes the `accounts` table (brokerage, account, is_external, display_name, opening_balance, opening_date) to the frontend. Keeps existing `data.accounts` field for backward compat.
- `_EXECUTE_ALLOW` regex extended for `UPDATE accounts SET opening_balance|opening_date`; no new endpoints.
- New CLI helper `tools/set_opening_balance.py`:
  - List mode (no args): prints all accounts + current values.
  - Update mode: `python tools/set_opening_balance.py <account> <balance> [YYYY-MM-DD]` with confirm prompt. Multi-brokerage disambiguation.
- Users whose account predates their earliest imported CSV should set an opening balance to anchor the equity curve; users with full history can leave it at 0.
- New Phase 12 compute module in `dashboard.html`: `buildAccountEquityCurve`, `computeTWR`, `computeIRR`, `computeActiveReturn`, `fetchCashFlowsForAnalytics`, `_resolveAccountScope`, `_collapseInternalPairsAtScope`, `_sumRealizedForScopeOnDate`, `_markToMarketForScopeOnDate`, `buildOpenPositionsByDate`, `_mmfSet`, `_isExternalCashFlow`, `_populateAnalyticsScopeDropdown`, `renderAccountEquityCard`, `refreshSidebarEquityCard`, plus `DEFAULT_MMF_SYMBOLS` and `EXTERNAL_CF_TYPES` constants.
- Zero new Python dependencies, zero new frontend dependencies, zero new build steps.
- **Fixes:** Phase 11's cumulative-P&L-denominator known issue (see KNOWN_ISSUES.md) is now resolved; Beta / Alpha / TE / IR on mixed-use accounts return to sensible ranges.
**Files affected:** `src/db.py`, `server.py`, `tools/set_opening_balance.py` (new), `dashboard.html`, `docs/*`, `.kiro/specs/account-equity-twr-irr/*` (new)

---

## 2026-04-26 — FEATURE: Cash Flows V1 (Phase 11)
**What changed:**
- New `cash_flows` SQLite table ingests deposits, withdrawals, internal transfers, dividends, interest, reinvestments, fees, tax withholdings, contributions, rollovers, and Roth conversions from Fidelity CSVs. These rows were previously silently skipped by the importer.
- New `accounts` metadata table with `is_external` flag; employer 401(k) plan accounts (matching `401(K) PLAN`) are auto-tagged external so their differently-shaped rows are excluded in V1.
- 14 Fidelity `Action` column patterns routed via a declarative `CASH_FLOW_PATTERNS` registry in `src/importers/fidelity_cash_flows.py`. Adding a new pattern = one line.
- **Matched-pair detection** at import time: internal transfers (`TRANSFERRED FROM/TO VS`) get `paired_flow_id` cross-linked via VS-pattern prefix match; Fidelity Crypto transfers pair via text-cue match; dividend-reinvestment pairs (`DIVIDEND RECEIVED ...` + `REINVESTMENT ...` on same date/account/symbol/amount) also get linked. Both sides of each pair are stored so per-account and household views work without re-parsing.
- `MERGER MER ` rows skipped with a log line (backlog item for corporate actions).
- New **Cash Flows view** — fifth top-level tab alongside Table / Calendar / Analytics / What-If. Filter bar (account dropdown, per-type checkboxes, internal-transfer collapse toggle, reinvestment collapse toggle, period filter), summary bar (Total In / Total Out / Net / Count), chronological table with per-type color badges.
- Paired rows render as a single `⇄` row by default with both account names shown; toggle off to see both halves.
- **Per-day cash-flows section** in Day Exploration — shows any deposits/withdrawals/transfers/dividends that hit on the active date, hidden when no flows.
- New `GET /api/cash-flows?from=&to=&account=&brokerage=&types=` endpoint — parameterized SQL, hydrates paired-flow summaries in one query for frontend collapse-rendering. Cash flows fetched on-demand (NOT bundled into `data.js`).
- `_EXECUTE_ALLOW` regex extended for `UPDATE accounts SET is_external|display_name|notes` so future UI can manage the external flag via the existing `/api/db` endpoint.
- Import pipeline skips `rebuild_positions()` + `generate_data_js()` when a Fidelity re-import produces zero new trades (cash-flow-only re-imports are cheap).
- New `stamp_cash_flow_stats()` helper writes per-type counts under a top-level `cash_flows` key in `import_status.json`.
- **Deliberate non-goal:** zero Analytics change in this phase. The cumulative-P&L denominator bug that makes Portfolio Return show 1,604% stays in place. Phase 12 (Account Equity + TWR/IRR) is where the numbers get fixed.
- Properties validated by regression smoke test (`tests/test_cashflows_import_smoke.py`): pair symmetry (Prop 1), zero-sum at household level (Prop 2), dividend-reinvest zero-sum (Prop 3), hash uniqueness (Prop 4), trade-before-cash-flow classification (Prop 5/6), idempotent re-import (Prop 7), 401(k) isolation (Prop 8).
- Zero new Python dependencies, zero new frontend dependencies, zero build steps. Stdlib only: `re`, `csv`, `sqlite3`, `hashlib`, `json`, `datetime`, `collections`, `urllib.parse`.
- New module: `src/importers/fidelity_cash_flows.py` (340 lines).
- New helpers: `upsert_account()`, `stamp_cash_flow_stats()` in `src/importers/common.py`.
- New server handler: `_api_cash_flows_list()` in `server.py`.
- New frontend functions in `dashboard.html`: `fetchCashFlows`, `renderCashFlowView`, `renderCashFlowTable`, `renderCashFlowSummary`, `_cfApplyCollapsing`, `_cfAccountLabel`, `_cfBadgeClass`, `_cfRender`, `_cfEnsureControls`, `populateDayCashFlows`. New `CASHFLOW_TYPES` constant. View-toggle + `applyFilters()` + `_hideAllViews()` all extended to cover the fifth view.
- Fixture CSV added: `testdata/Fidelity_CashFlows_TestData.csv` — 32 rows covering every supported pattern, both transfer pair types, reinvestment pair, 401(k) skip, merger skip.
- **Side-fix:** rewrote `update.ps1` to use ASCII-only characters and `-f` format operator instead of string interpolation. Root cause was Windows PowerShell 5.1 reading the file as Windows-1252 (no UTF-8 BOM) and choking on `═`, `✓`, `•`, `✗` characters, which cascaded into spurious parse errors further down.
**Files affected:** `src/db.py`, `src/importers/fidelity_cash_flows.py` (new), `src/importers/common.py`, `server.py`, `import_daily.py`, `dashboard.html`, `update.ps1`, `testdata/Fidelity_CashFlows_TestData.csv` (new), `tests/test_cashflows_import_smoke.py` (new), `docs/*`, `.kiro/specs/cash-flows-v1/*` (new)

---

## 2026-04-26 — FEATURE: What-If Strategy Analysis (Phase 9)
**What changed:**
- New fourth top-level view **What-If** alongside Table / Calendar / Analytics. Retrospective strategy simulation — compares your actual trades against one or more hypothetical exit rules side-by-side.
- V1 strategy: **Trailing Stop-Loss** parameterized by `%` or `$` offset from the running daily-close peak. Walks Phase 7 OHLCV bars per position; triggers when `daily_low ≤ peak − offset`; fill price `min(open, trigger_price)` to honor gap-downs.
- **Strategy registry pattern**: `STRATEGIES` object keyed by `strategy_id`. Adding HODL / Take-Profit / Bracket / Time-Exit later = drop-in entry, no engine or UI changes. V1 ships `actual_baseline` and `trailing_stop_loss`.
- Results table: Actual column (always first, never removable) plus stackable simulated columns (up to 5). Metrics: Total P&L, Win Rate, Max Drawdown, # Triggered, Avg Hold (days). Delta-vs-baseline indicators on simulated columns for Total P&L and Win Rate.
- Per-column ✎ edit + ✕ remove on each simulated column header. Limit-of-5 and duplicate-strategy rejections with inline error messages.
- Equity-curve overlay: one Chart.js line per column, Actual solid + simulated dashed, shared x-axis via union of exit dates with carry-forward cumulative P&L.
- Full Range toggle inside the view overrides the global period filter for long-horizon comparisons. Global symbol / account / period filters continue to propagate via `applyFilters()`.
- Per-symbol shortcuts: 🎯 button in Explore Panel next to Open Chart, and 🎯 compact button on every Day Exploration symbol card next to 🔍. Pre-filters What-If to that symbol and auto-adds a default `TSL 8%` column so the comparison is non-trivial on first open.
- Small-sample banner ("Small sample — interpret carefully") when a simulated column runs against fewer than 5 positions.
- Engine is longs-only in V1 (shorts pass through as Actual). OHLC gap-tolerant — NULL low_price skips trigger check, NULL close skips peak update. Missing-OHLC positions fall through to Actual values.
- Zero backend changes, zero schema changes, zero new endpoints, zero new dependencies. Reuses the existing `/api/history/{SYM}?from=&to=` route (Phase 7 OHLCV shape) and the in-memory filtered positions list.
- **Prerequisite fix (shipped as standalone commit `69be043`)**: capped Analytics Benchmark chart height at 280px (220px on <720px viewports) via CSS on `.bench-chart-wrap`. Was rendering unbounded because Chart.js `maintainAspectRatio:false` had no height ceiling.
- New helpers in `dashboard.html`: `STRATEGIES` registry, `simulateColumn`, `simulateActualBaseline`, `simulateTrailingStopLoss`, `getOhlcForSymbols`, `computeColumnMetrics`, `buildColumnEquitySeries`, `resolveWhatIfBounds`, `renderWhatIfView`, `recomputeAndRender`, `renderResultsTable`, `renderWhatIfEquityChart`, `addColumn`, `removeColumn`, `editColumn`, `_whatIfRenderParamSlot`, `_whatIfCollectParams`, `_whatIfInitControls`, `onWhatIfSymbolShortcut`, `updateSmallSampleBanner`, `_whatIfMaxDrawdown`, format helpers.
- New state: `ohlcSeriesCache` Map, `whatIfColumns` array, `whatIfFullRange` bool, `_whatIfChart` Chart.js instance.
**Files affected:** `dashboard.html`, `docs/*`, `.kiro/specs/what-if-analysis/*` (new)

---

## 2026-04-26 — FEATURE: Notes System (Phase 8)
**What changed:**
- Two new SQLite tables: `day_notes` (per-date journal, markdown body) and `attachments` (image metadata; files at `attachments/YYYY/MM/{uuid}.{ext}` on disk)
- Six new endpoints: `GET/PUT /api/day-note/{date}`, `GET /api/day-notes?from=&to=`, `POST /api/attachment` (multipart), `DELETE /api/attachment/{id}`, `GET /attachments/*`
- Handler class gains `do_PUT` and `do_DELETE` methods; OPTIONS extends to allow `PUT, DELETE`
- New `_parse_multipart` helper uses stdlib `email.parser.BytesParser` (avoids deprecated `cgi.FieldStorage`)
- Path-traversal guards on attachment upload + file server; canonical-path check on `/attachments/*`
- Atomic file writes (tmp file + `os.replace`) survive server crashes mid-upload
- New frontend `renderNoteMarkdown(text)` — pure ~60-line markdown renderer with `**bold**`, `*italic*`, `` `code` ``, lists (`- ` / `N. `), autolinks, `![alt](/attachments/...)` images. HTML-escape first for XSS safety; images restricted to `/attachments/` URL prefix
- **Day_Note_Panel** in Day Exploration — read / empty / edit modes with 2s debounced auto-save, clipboard-image paste-to-upload, attachment chips with delete, attachment upload button
- **Calendar indicator** — gray dot on any cell whose date has a note (one `/api/day-notes` fetch per month, memoized)
- **Position notes upgrade** in Explore panel — markdown rendering + Edit toggle; save via existing `/api/db` UPDATE path
- **Image lightbox** — body-level overlay, click any `.note-img` to expand, Escape or click overlay to close. Reused across both note surfaces
- Zero new Python packages (stdlib `uuid`, `email.parser`, `mimetypes`, `shutil`, `os`), zero new frontend deps
- `attachments/` added to `.gitignore`
- New helpers in `dashboard.html`: `renderNoteMarkdown`, `loadDayNotePanel`, `renderDayNotePanel`, `enterDayNoteEditMode`, `exitDayNoteEditMode`, `renderDayNoteAttachmentChips`, `saveDayNote`, `setAutosaveStatus`, `scheduleDayNoteAutosave`, `uploadDayNoteAttachment`, `deleteDayNoteAttachment`, `fetchDayNoteDatesForMonth`
- New server helpers: `_parse_multipart`, `_db`, six endpoint methods plus `_serve_attachment`
**Files affected:** `src/db.py`, `server.py`, `dashboard.html`, `.gitignore`, `docs/*`, `.kiro/specs/notes-system/*` (new)

---

## 2026-04-26 — FEATURE: OHLCV Price History (Phase 7)
**What changed:**
- `daily_prices` table extended from close-only to full OHLCV via idempotent `ALTER TABLE ADD COLUMN` migration — adds `open`, `high`, `low` (REAL), `volume` (INTEGER), all nullable. `close_price` stays canonical.
- Migration runs on every `init_db()` call, guarded by `PRAGMA table_info` — no version tracking table, no manual step. Fresh installs get the columns from the CREATE TABLE; upgraded databases get them via the ALTER loop.
- `backfill_prices.py::fetch_prices_from_yahoo` now yields five-tuples `(date_str, open, high, low, close, volume)`; INSERT writes all five fields. Zero new Yahoo round-trips — we were already throwing away four fields per row.
- `server.py` gained `_parse_yahoo_ohlcv(result_obj)` shared helper; every SELECT and INSERT in `_proxy_history` now handles the full OHLCV tuple.
- `GET /api/history/{SYM}` responses extended additively — single-date and range responses both include `open`, `high`, `low`, `volume` alongside existing keys. Old consumers reading `close_price` keep working unchanged.
- `server.py` `__main__` now calls `init_db()` on startup so the migration runs before the first /api/history request.
- `_EXECUTE_ALLOW` regex gained `UPDATE daily_prices` so future frontend-driven OHLC corrections are allowed.
- New optional CLI: `python tools/backfill_ohlc.py` UPDATEs every row with NULL OHLCV (keeps `close_price` untouched). Flags `--symbol SYM` and `--dry-run`. Rate-limited at 0.5s per chunk.
- Frontend: new `fetchSymbolOHLC(symbol, date)` memoized helper (`_ohlcMemo` Map) returns `{open, high, low, close, volume, priorClose}` or `null`. 10-day lookback for priorClose. Invalid inputs short-circuit to `null` without hitting the network.
- Frontend: new `buildOHLCVHeaderRow(ohlc)` pure renderer produces a TradingView-style `O 142.96  H 143.33  L 138.93  C 143.09  +1.52 (+1.07%)` line. Per-field `—` placeholder for missing values. Unicode minus for visual alignment. Hex literals only.
- Frontend: new `populateOHLCVHeaders(root)` async populator swaps every `.ohlcv-header.loading` placeholder in place after the Day Exploration panel paints. Guarded against panel close mid-fetch via `el.isConnected`. Never blocks the panel's initial render.
- Day Exploration symbol cards (Action + Hold) now emit an OHLCV placeholder at the top of each card; `symData.dateStr` plumbed through so the placeholder knows which date to fetch.
- Zero new Python dependencies, zero new frontend dependencies, zero new build steps. `shutil`, `sqlite3`, `urllib`, `argparse` all stdlib.
- Lazy migration default: pre-Phase-7 cached rows keep `open/high/low/volume = NULL` and render `—` placeholders until organically refetched. Run `python tools/backfill_ohlc.py` for eager one-shot rebuild.
- New helpers in `dashboard.html`: `fetchSymbolOHLC`, `buildOHLCVHeaderRow`, `populateOHLCVHeaders`, `_shiftIsoDate`; new module-level state: `_ohlcMemo`.
- New Python helper: `server.py::_parse_yahoo_ohlcv`.
- New CLI tool: `tools/backfill_ohlc.py`.
**Files affected:** `src/db.py`, `server.py`, `backfill_prices.py`, `tools/backfill_ohlc.py` (new), `dashboard.html`, `docs/*`, `.kiro/specs/ohlcv-price-history/*` (new)

---

## 2026-04-26 — FEATURE: UI Polish (Phase 6)
**What changed:**
- Three-row header: Row_1 (logo + status + Tools ▾ + help), Row_2 (filters + Today + Reset), Row_3 (contextual — shows only when col filters or bulk mode are active)
- New Tools dropdown consolidates Bulk Tag, Export Edits, Accounts, Import Log, and Backup DB (one keyboard-reachable menu, mirrors the existing Period popover pattern)
- `closeAllPopovers()` helper wired into every Open_Popover_Set member — at most one popover open at a time (Tools / Period / ImportLog / ColFilter / SymFilter / TagFilter / BulkTag)
- New **Today** button in Row_2 that calls `selectPeriod('today')` (single `applyFilters()` per click, `.active` state in sync with `currentPeriod`)
- **Clickable dates** across every surface: Analytics rollup rows (week → Monday, month/quarter → first trading day), Position table Open / Close Date columns, expanded execution sub-rows, Explore panel's executions. One delegated document-level `click` + `keydown` listener handles the whole file via `[data-jump-date]`
- **Resizable TradingView chart hosts** via a custom full-width bottom-edge drag handle (mouse + touch) — replaces the corner-only native `resize:vertical` for a more ergonomic grab area. Per-scope heights persist in localStorage on drag-end; corrupted / out-of-range values fall back to the scope's default. `max-height: 70vh` ensures the expanded chart never completely hides the cards below it, and `scrollIntoView({block:'nearest'})` on mount keeps the chart visible on first open.
- **Brighter calendar heatmap**: alpha formula `0.15 + 0.60 × intensity` (was `0.08 + 0.37 × intensity`); text colors switched to `#15803d` / `#b91c1c` for AA contrast against the brighter cell backgrounds
- New `POST /api/backup-db` endpoint copies `trades.db` → `trades.db.backup-YYYYMMDD-HHMMSS` via `shutil.copy2`, cleans up partial files on failure
- New localStorage keys: `tj_tv_explore_height`, `tj_tv_daydetail_height`
- Zero schema change, zero new frontend dependencies, zero build steps
- New helpers in `dashboard.html`: `closeAllPopovers`, `openToolsDropdown` / `closeToolsDropdown` / `toggleToolsDropdown`, `runToolsAction`, `exportEdits`, `doBackupDb`, `toggleImportLog` / `closeImportLog`, `closeSymFilterPopover`, `closeTagFilterPopover`, `updateRow3Visibility`, `refreshColFiltersCount`, `buildClickableDate`, `handleClickableDateActivation`, `resolveFirstDay`, `applyPersistedChartHostHeight`, `persistChartHostHeight`, `ensureChartHostResizeHandle`; new constants `TV_HOST_DEFAULTS` and `TV_HOST_STORAGE_KEYS`
- New server helper in `server.py`: `_api_backup_db()`
**Files affected:** `dashboard.html`, `server.py`

---

## 2026-04-25 — FEATURE: Benchmark Comparison (Phase 10)
**What changed:**
- New "Benchmark Comparison" section inside Analytics, fourth collapsible after Key Metrics / Action vs Hold / Rollups
- Compares portfolio return against a market benchmark (default SPY) over the active period using six regression metrics: Beta, Alpha (annualized), Pearson Correlation, Tracking Error, Information Ratio, Relative Return
- Plus Portfolio Return %, Benchmark Return %, and Days Compared
- Every metric has an `ⓘ` info popover with description, formula, good-range guidance, and a contextual sentence about the user's value
- Equity curve overlay on `#an-equity-canvas` (Chart.js 4.4.3, already loaded) — dashed benchmark line rebased to portfolio's period-starting equity, toggle to hide/show (default ON), no re-fetch on toggle
- Server-side benchmark backfill folded into existing `backfill_all()` — SPY (or user override) is always backfilled alongside traded symbols on every import
- Zero schema change, zero new backend endpoints — benchmark prices live in the existing `daily_prices` table, fetched via existing `/api/history/{SYMBOL}?from=&to=` endpoint
- Zero impact on initial page load — no benchmark work until the user switches to Analytics view
- Graceful error handling: banner with Retry button when benchmark data is unavailable; metrics fall back to `—` when the period has fewer than 20 trading days (regression metrics) or when variance is zero; period returns still display on short periods
- New overrides (no code change required):
  - `window.TJ_BENCHMARK` — runtime override (e.g. `window.TJ_BENCHMARK = 'QQQ'`)
  - `window.TJ_BENCHMARK_MIN_DAYS` — minimum sample size for regression metrics (default 20)
  - `TJ_BENCHMARK_SYMBOL=QQQ` — import-time env var that changes which ticker `backfill_all()` caches
- New functions in `dashboard.html`: `resolveBenchmarkSymbol`, `fetchBenchmarkSeries`, `purgeBenchmarkCacheFor`, `alignReturns`, `computeBeta`, `computeAlphaAnnualized`, `computeCorrelation`, `computeTrackingError`, `computeInformationRatio`, `computePeriodReturn`, `computeRelativeReturn`, `isSufficientSample`, `deriveBenchmarkMetrics`, `renderBenchmarkSection`, `renderBenchmarkUnavailable`, `showMetricInfo`, `hideMetricInfo`, `buildBenchmarkOverlayDataset`, `renderAnalyticsEquityChart`, `updateBenchmarkOverlay`, plus a `METRIC_INFO` copy-source object
- New helper in `backfill_prices.py`: `_ensure_benchmark_in_ranges()` + `BENCHMARK_SYMBOL` constant; `backfill_all()` now wraps per-symbol fetches in try/except so one bad ticker can't abort an import
**Files affected:** `backfill_prices.py`, `dashboard.html`

---

## 2026-04-25 — FEATURE: Symbol Charts (Phase 5)
**What changed:**
- **Part A — Sparklines:** inline SVG price charts with buy/sell markers rendered in the Day Exploration symbol cards and Explore panel header. Reads from the existing `historicalPriceCache`; falls back to a single batched `/api/history-batch` call when dates are missing. Pure SVG, zero dependencies, green/red trend coloring based on first-vs-last price.
- **Part B — TradingView widget:** full interactive chart (candles + MA20/50/200 + RSI + MACD) lazy-loaded from `s3.tradingview.com/tv.js` on first click. Strict single-active-widget invariant — mounting a second chart disposes the first. Charts auto-dispose when their host panel closes (Explore back button, Day Detail close, Escape key).
- Chart buttons hidden for mutual funds and options (`_isChartable()`) since TradingView doesn't quote those instruments.
- Optional `window.TJ_CHART_CONFIG.exchangeMap` lets users pin ambiguous tickers to a specific exchange (e.g. `{ AAPL: 'NASDAQ' }` → `NASDAQ:AAPL`).
- Zero impact on initial page load — no `tv.js` request until the user clicks Open Chart.
- New helper functions: `buildSparklineSVG`, `nearestIdx`, `renderSparkline`, `prefetchSparklineDataForSymbols`, `loadTradingView`, `resetTradingViewLoader`, `disposeActiveWidget`, `mountTradingViewWidget`, `tvSymbol`, `_isChartable`.
**Files affected:** `dashboard.html`

---

## 2026-04-25 — FEATURE: Performance Analytics (Phase 4)
**What changed:**
- New Analytics view mode, third tab alongside Table and Calendar
- Collapsible panel with three sections: Key Metrics, Action vs Hold Comparison, Rollup Summaries
- Key metrics: Sharpe ratio, max drawdown, win rate, time-in-market, avg hold duration, total P&L
- Action vs Hold: P&L and averages for action/buy/sell/mixed/hold/flat days
- Weekly, monthly, quarterly rollup tables with aggregate footers (P&L / trades / action days / hold days / win %)
- Calendar heatmap: day cells now use continuous opacity proportional to |delta| / max(|delta|) in the displayed month
- All computation reuses existing Phase 1-3 functions; no backend or schema changes
- New helper functions: `resolvePeriodBounds`, `buildPeriodEquityCurve`, `resolveEquityCurve`, `computeActionVsHoldBreakdown`, `computeHeatmapIntensity`, `computeSharpeRatio`, `computeMaxDrawdown`, `computeWinRate`, `computeWinRateByDow`, `computeTimeInMarket`, `computeAverageHoldDuration`, `bucketKey`, `formatBucketLabel`, `computeRollups`, `renderPeriodLabel`, `renderKeyMetrics`, `renderActionVsHold`, `renderRollupTable`, `renderAnalytics` (orchestrator)
**Files affected:** `dashboard.html`

---

## 2026-04-25 — FEATURE: Day Exploration panel (Phase 3)
**What changed:**
- Enhanced the existing Phase 2 Day Detail panel into a full Day Exploration page
- Trade action classification per symbol per day: open, add, trim, close, flip, hold, flat (via `classifyTradeAction()`)
- Per-symbol grouped view — all activity for each symbol in one card, sorted by |P&L impact| desc
- Per-symbol P&L delta computation (`computePerSymbolDelta()`) — realized + unrealized components
- Enhanced summary header: Total P&L, Daily Δ, Realized, Unrealized Δ
- Action summary bar — counts of traded/held symbols, per-action-type breakdown, total executions
- Hold position details — entry price, close price, qty, total unrealized, day Δ, hold streak (consecutive days held without trading)
- Intraday timeline — chronological trade visualization when timestamps have time-of-day precision
- Day-to-day navigation — prev/next trading day buttons within the panel with period boundary clamping
- All logic driven by new helper functions: `classifyTradeAction`, `computePerSymbolDelta`, `computeHoldStreak`, `nextTradingDay`, `hasTimePrecision`, `formatTradeTime`, `renderIntradayTimeline`, `renderActionSymbolSection`, `renderHoldSymbolSection`, `renderActionSummaryBar`
**Files affected:** `dashboard.html`

---

## 2026-04-25 — TESTS: Property-based tests for core P&L math
**What changed:**
- Three test files added to close the P&L math coverage gap
- `test_pnl_period_computation.py` — 150-iteration property test verifying periodTotalPnl = periodRealized + periodUnrealizedDelta decomposition across all three position categories (opened-before, opened-within, closed-within period)
- `test_pnl_daily_deltas.py` — 100-iteration property test verifying the telescoping invariant: sum(daily deltas) == final totalPnl, plus delta/totalPnl consistency and weekday-only output
- `test_pnl_edge_cases.py` — 9 explicit edge cases (18 assertions): mid-period open uses avg_buy_price, pre-period open uses prior-day price, missing prices, close on periodEnd, day trades, zero/negative remaining_qty
**Files affected:** `tests/test_pnl_*.py` (new)

---

## 2026-04-24 — FEATURE: Calendar View (Phase 2)
**What changed:**
- Calendar grid view as a second view mode in the main content area, toggled via a segmented button control
- Month grid renders daily P&L deltas with green/red/neutral color coding, trade counts, and buy/sell/hold category indicator dots
- Month navigation (prev/next) with bidirectional period filter synchronization
- Day Detail slide-in panel showing all trades, held positions, and P&L breakdown for a clicked day
- Monthly summary bar with total P&L, realized, unrealized delta, trade count, and day category counts
- New helper functions: `categorizeDaysMap()` (per-day category data), `countTradesPerDay()`
- Nine property-based tests (Python, stdlib only) covering grid structure, navigation, color coding, category indicators, trade counts, day detail filtering, P&L aggregation, period sync, and monthly summary
**Files affected:** `dashboard.html`, `tests/test_calendar_*.py` (new)

---

## 2026-04-24 — FEATURE: Period-scoped P&L system (Phase 1)
**What changed:**
- New `daily_prices` table in SQLite for caching historical closing prices
- New `/api/history/{SYMBOL}` endpoint with cache-through Yahoo Finance fetching (single date and date range)
- Hybrid P&L engine in dashboard: computes period-specific realized + unrealized P&L per position
- Period filter now uses overlap-based inclusion (shows all positions active during the window, not just those opened within it)
- Two new columns: "Period P&L" and "Period Unrealized Δ" — visible only when a period is active, hidden on Full Range
- Period summary card in sidebar showing total period P&L, realized, unrealized delta, and position counts
- Daily P&L delta computation (day-over-day change)
- Day categorization: action days (trades executed), hold days (positions open, no trades), flat days (no exposure)
- Day counts displayed in the period summary card
- Historical price cache with 5-day fallback for weekends/holidays
- `applyFilters()` converted to async to support historical price fetching
**Files affected:** `src/db.py`, `server.py`, `dashboard.html`

---

## 2026-04-24 — IMPROVEMENT: Cross-platform scripts + code hardening
**What changed:**
- Added PowerShell equivalents for all shell scripts: `start.ps1`, `stop.ps1`, `update.ps1`, `sync.ps1`
- Added `stop.sh` / `stop.ps1` to cleanly kill the server process
- Added `tj.bat` as a quick-launch shortcut on Windows
- Fixed Robinhood importer: added occurrence-based hash counting (was silently dropping duplicate executions)
- Added SQL guards on `/api/db`: `query` restricted to SELECT, `execute` restricted to allowlisted DML
- Added `pending_edits.json` to server's writable files list
- Unified import pipeline: TradesViz now goes through the same post-import path as Fidelity/Robinhood (stamp, pending edits, rebuild, generate)
- Atomic `data.js` writes via temp file + `os.replace`
- Defensive `sniff_format()`: rejects non-CSV files, empty files, missing files with clear errors
- Fixed `update.sh` error messages referencing old `brokerage_raw_data/` folder name
- Updated KNOWN_ISSUES.md and BACKLOG.md
- Added `docs/IDEAS.md` for architectural thinking and feature planning
- Added `.kiro/steering/project-conventions.md` for project-wide coding standards
- Created spec for period-performance feature (Phase 1)
**Files affected:** `src/importers/robinhood.py`, `server.py`, `src/importers/tradeviz.py`, `import_daily.py`, `import_tradeviz.py`, `src/db.py`, `src/importers/detect.py`, `update.sh`, `start.sh`, `start.ps1`, `stop.sh`, `stop.ps1`, `update.ps1`, `sync.ps1`, `tj.bat`, `docs/*`, `.kiro/*`

---

## 2026-04-19 — FEATURE: Project documentation system
**What changed:** Created `/docs` folder with README, ARCHITECTURE, CHANGELOG, KNOWN_ISSUES, BACKLOG, and HANDOFF documents. Added a `?` help button in the dashboard header linking to README.md.
**Why:** Project had grown to ~2300 lines of HTML and multiple Python files with no written record of design decisions. Documentation makes future changes safer.
**Files affected:** `docs/` (new), `dashboard.html`

---

## 2026-04-19 — FEATURE: Import status bar
**What changed:** A 24px status bar appears below the main header showing last import time, per-account brokerage labels, latest trade date, and trade count. A colored dot (green/yellow/red) indicates data freshness (today / 1–7 days / older). `import_status.json` is written after every import. `server.py` serves it. `dashboard.html` fetches and renders it on load.
**Why:** No way to know at a glance whether the data was fresh or stale.
**Files affected:** `import_tradeviz.py`, `import_daily.py`, `server.py`, `dashboard.html`

---

## 2026-04-19 — FEATURE: Fidelity CSV import support
**What changed:** `import_daily.py` now fully supports Fidelity brokerage history CSV exports. Handles: disclaimer footer stripping, action-to-side mapping (YOU BOUGHT / YOU SOLD / REINVESTMENT), account number extraction from filename, mutual fund detection (5-char symbols ending in X), occurrence-based hash deduplication, and interactive fuzzy duplicate detection with import logging to `import_log.txt`.
**Why:** Fidelity's CSV export uses a different format than TradesViz.
**Files affected:** `import_daily.py`

---

## 2026-04-19 — FEATURE: Column formatting — combined PnL columns
**What changed:** "Realized PnL" and "Total PnL Est. $" columns now show `$xxx.xx (+xx.xx%)` on one line (same style as PnL/Qty). "Realized Return %" and "Total PnL Return %" standalone columns removed. "Unrealized PnL ($/%) " similarly combines dollar + % in one cell. Return rate % columns across the board set to `font-weight:400` (not bold).
**Why:** Fewer columns, more information density. Cleaner to read than split columns.
**Files affected:** `dashboard.html`

---

## 2026-04-19 — BUGFIX: Market Price and Value column grey background
**What changed:** Market Price (renamed "Last Price") and Value cells no longer show a grey badge background after price loads. Placeholder shows subtle muted `…` text only. Update handler clears `el.className` before setting content.
**Why:** `badge-na` class was applied to the wrapper span and never removed on live update, causing a permanent grey pill background even after the price loaded.
**Files affected:** `dashboard.html`

---

## 2026-04-19 — FEATURE: Column renames
**What changed:** "Market Price" → "Last Price". "Open Price" → "Avg. Cost (Open Pos)". "Potential Total PnL" → "Total PnL Est. $". "Potential Total Return %" → "Total PnL Return %". "Potential Total Ann. Return %" → "Total PnL Ann. Return %".
**Why:** Labels were unclear or inconsistent with the data they showed.
**Files affected:** `dashboard.html`

---

## 2026-04-19 — FEATURE: Position Type column shows Closed badge
**What changed:** Position Type column now shows three states: Long (green), Short (red), Closed (gray). Previously only showed Long/Short regardless of whether the position was closed. `_pos_type` computed field added to `computeExtras()`.
**Why:** A closed position is neither Long nor Short — showing Long for a closed trade was misleading.
**Files affected:** `dashboard.html`

---

## 2026-04-19 — BUGFIX: STRD position — hash deduplication dropped 3 real trades
**What changed:** `import_tradeviz_csv()` now uses occurrence-based hashing: if two rows produce the same base hash (identical date/symbol/side/price/qty from same source file), subsequent occurrences get `_{N}` appended. STRD had 3 buy trades on different dates but same price/qty, causing 2 of them to be silently skipped.
**Why:** STRD showed as -50 short (open) instead of 0 (fully closed), because 50 buy shares were missing from the DB.
**Files affected:** `import_tradeviz.py`

---

## 2026-04-18 — BUGFIX: Multi-account consolidation not working on initial load
**What changed:** The `boot()` function initialized `filtered` directly from `DATA.positions` without calling `consolidateBySymbol()`. Only subsequent filter changes triggered consolidation. Fixed by running consolidation on initial load too.
**Why:** CRCL still showed as two rows on first page load even after the consolidation logic was added.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: Multi-account symbol consolidation
**What changed:** When "All" accounts is selected (or when a specific account is chosen), all positions for the same symbol are merged into one display row by `consolidateBySymbol()`. Merges: sums quantities, bases, P&L, commissions; FIFO avg buy prices are qty-weighted across sub-positions; open_date = earliest, close_date = latest.
**Why:** CRCL appeared as two rows (one closed, one open) because it was traded across two sequential positions. The user wanted a unified symbol-level view.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — BUGFIX: PnL/Qty weighted average for closed positions
**What changed:** PnL/Qty for closed positions was using `last_sell_price` (only the final sell execution price). Changed to use `avg_sell_price` = `sell_cost_basis / total_sell_qty`, which is the true weighted average across all sells.
**Why:** RDW had two sell executions at different prices. Using only the last sell price was materially wrong.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: PnL/Qty column with FIFO-accurate calculation
**What changed:** New "PnL/Qty" column shows per-share P&L as `$xxx.xx (+xx.xx%)`. For closed positions: `avg_sell_price - fifo_avg_buy_closed`. For open/partial: `live_price - fifo_avg_buy_open`, updated dynamically. Three new columns added to `positions` table: `fifo_avg_buy_closed`, `fifo_avg_buy_open`, `last_sell_price`. `_fifo()` now tracks matched buy cost/qty during sell processing.
**Why:** Previous PnL/Qty was `realized_pnl / total_sell_qty` — wrong because it didn't use the correct FIFO cost basis.
**Files affected:** `import_tradeviz.py`, `dashboard.html`

---

## 2026-04-18 — FEATURE: Column drag-to-reorder and per-column filters
**What changed:** All columns (except the frozen Symbol column) can be dragged to reorder. Column order persists in localStorage (`tj_col_order`). Every column has an inline filter (text / number range / select / date range), persisted in localStorage (`tj_col_filters`). Filter types auto-assigned based on column data type.
**Why:** Different users care about different columns in different orders. Filters needed to work on every column, not just global ones.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: server.py — local HTTP proxy + launcher
**What changed:** `server.py` created: serves `dashboard.html`, `data.js`, `import_status.json`, and proxies Yahoo Finance price requests with CORS headers. `start.sh` created: starts server in background, polls until ready, opens browser.
**Why:** Browsers block cross-origin requests to Yahoo Finance (no CORS headers). A local proxy on the same origin (`localhost:8765`) solves this without any external dependencies.
**Files affected:** `server.py` (new), `start.sh` (new)

---

## 2026-04-18 — FEATURE: Live market prices for all positions
**What changed:** Market Price column fetches Yahoo Finance prices for every symbol in the filtered view, not just open positions. Closed positions show the last-known price for reference.
**Why:** Useful to see current price even on closed trades (to see how far it moved since you sold).
**Files affected:** `dashboard.html`

---

## 2026-04-18 — BUGFIX: BRK.B showing N/A for market price
**What changed:** Yahoo Finance uses `BRK-B` but the brokerage CSV uses `BRK.B`. Added `.replace(/\./g, '-')` symbol normalization before sending to the proxy.
**Why:** Yahoo Finance API returns 404 for symbols with dots.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: Market Price and Value columns
**What changed:** Added "Last Price" (live from Yahoo Finance, updates every 60s) and "Value" (open position qty × live price) columns after Open Position. Both sortable and filterable via `computeLiveVal()`.
**Why:** Essential for understanding current portfolio value of open positions.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: Basis column
**What changed:** "Basis" column = `remaining_qty × fifo_avg_buy_open` (cost of the open portion). "Open Value" renamed to "Value".
**Why:** Cost basis of the open position is needed to calculate unrealized P&L manually and to understand exposure.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: P&L column redesign
**What changed:** Removed old single PnL and Return% columns. Added eight columns: Realized PnL, Realized Return %, Realized Ann. Return %, Unrealized PnL, Unrealized Return %, Unrealized Ann. Return %, Total PnL Est. $, Total PnL Return %, Total PnL Ann. Return %. Live columns update dynamically via placeholder spans and `updateLivePriceCells()`.
**Why:** Previous single PnL column didn't distinguish realized vs unrealized, and had no annualized return.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: Per-execution realized P&L in sub-table
**What changed:** The expanded execution sub-table shows realized P&L per trade row. `_fifo()` computes `exec_pnl` per trade during matching and writes it back with `UPDATE trades SET realized_pnl=?`. `realized_pnl` column added to `trades` table.
**Why:** Per-trade P&L is essential for understanding which specific sell closed a profit vs. a loss.
**Files affected:** `import_tradeviz.py`, `dashboard.html`

---

## 2026-04-18 — FEATURE: Expanded execution sub-table
**What changed:** Clicking the ▶ expand button opens an inline sub-table showing all executions for that position: date, side (BUY/SELL badge), price, qty, realized P&L, account, tag, note. Commission and Fees columns removed from sub-table in favor of Account, Tag, Note.
**Why:** Need to see the individual trades that make up a position.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: Three row action buttons
**What changed:** Each row has three action buttons: ▶ (quick expand — inline execution sub-table), 🔍 (explore — full slide-in panel), ✏️ (edit — modal for stop loss, profit target, tags, notes).
**Why:** Different levels of detail needed: quick glance vs deep dive vs annotation.
**Files affected:** `dashboard.html`

---

## 2026-04-18 — FEATURE: Open Position, Position Type columns
**What changed:** "Position Type" column shows Long/Short/Closed badge (green/red/gray). "Open Position" column shows `total_buy_qty - total_sell_qty` (always positive). Both computed in `computeExtras()`.
**Why:** "Direction" field from DB was always long/short and didn't reflect closed positions. Open position quantity is important for sizing context.
**Files affected:** `dashboard.html`

---

## 2026-04-17 — FEATURE: 35-column main table
**What changed:** Full table with all columns: Symbol, Position Type, Open Position, Last Price, Value, Basis, all P&L columns, Buy/Sell Qty, Duration, Open/Close Date, Status, Avg. Cost (Open Pos), Close Price, Buy/Sell Basis, Tags, Notes, Commission, Fees, PnL/Qty, Account %, R-Value, Stop Loss, Target, and more. Column widths, sort functions, filter types defined per column.
**Why:** Needed comprehensive view of all position data in one place.
**Files affected:** `dashboard.html`

---

## 2026-04-17 — FEATURE: FIFO position builder
**What changed:** `rebuild_positions()` and `_fifo()` in `import_tradeviz.py`. Groups trades by `(symbol, account, brokerage)`. Walks trades chronologically, maintaining a lot queue. Handles long positions, short positions, and partial closes. Stores `avg_buy_price`, `avg_sell_price`, `realized_pnl`, `remaining_qty` per position.
**Why:** Brokerage CSVs contain raw executions; positions must be derived by matching buys against sells.
**Files affected:** `import_tradeviz.py`

---

## 2026-04-17 — FEATURE: Database schema + import pipeline
**What changed:** `trades.db` (SQLite), `trades` table, `positions` table, `position_trades` join table. `import_tradeviz.py` parses TradesViz execution export CSVs, normalizes headers, deduplicates via SHA-256 hash, and inserts into the DB. `data.js` generator queries the DB and writes a JS file loaded by the dashboard.
**Why:** Need persistent storage that survives browser refreshes and supports re-import without duplicates.
**Files affected:** `import_tradeviz.py` (new), `trades.db` (generated), `data.js` (generated)

---

## 2026-04-17 — FEATURE: Initial dashboard build
**What changed:** `dashboard.html` created. Single-file frontend with embedded CSS and JavaScript. Light theme. Fixed header with period/account/type filters. Stats bar with key P&L metrics. Sortable, scrollable table with frozen Symbol column. Left sidebar with charts (equity curve, P&L by day/hour/weekday). Explore panel (slide-in from right).
**Why:** Need a way to visualize trade data without a cloud service.
**Files affected:** `dashboard.html` (new)

---

## 2026-04-17 — FEATURE: Project initialization
**What changed:** Folder structure created: `TradeLab/`, `brokerage_raw_data/`, `Inputs/`. `update.sh` created. `import_daily.py` skeleton created with format auto-detection.
**Why:** Starting the project.
**Files affected:** All (new)
