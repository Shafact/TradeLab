# TradeLab — Known Issues

Status as of 2026-04-25.

---

## OPEN

### Phase 12 — Mark-to-market uses close prices only
**Status:** Open — accepted V1 limitation as of 2026-04-26.
**Symptom:** The Phase 12 equity curve marks open positions to each day's closing price. Intraday swings (an intraday drawdown that recovered, a spike that reverted) aren't reflected in the equity curve or any downstream metric (TWR, IRR, Active Return, Sharpe, Drawdown).
**Workaround:** None. Day-close granularity is sufficient for daily TWR chain-linking — which is what every industry standard uses.
**Fix needed:** Out of scope for V1. Would require intraday price snapshots (minute bars or tick data), which is a very different data pipeline than Phase 7's daily OHLCV.

### Phase 12 — RSU vesting not modeled
**Status:** Open — accepted V1 limitation as of 2026-04-26.
**Symptom:** When RSUs vest, shares appear in the account without a corresponding cash flow. The Phase 11 importer captures the `TAX_WITHHOLDING` leg, but the vesting event itself (shares arriving) is invisible to the equity curve. Users who vest meaningful RSU volume will see Phase 12 equity undercount their true position size until the shares are sold.
**Workaround:** For accurate TWR on RSU-heavy accounts, set an `opening_balance` that includes the current vested share value and use a post-vesting `opening_date`. Cosmetic workaround; doesn't help historical accuracy.
**Fix needed:** Phase 13 — corporate-action / vesting event handling. Requires either parsing the vesting row in the Fidelity CSV or a manual-entry UI for vesting events.

### Phase 12 — Options Active Return uses premium, not notional
**Status:** Open — accepted V1 behavior as of 2026-04-26.
**Symptom:** Active Return's "Deployed Capital" for options positions is `|premium × quantity|` (the cash actually parked), not notional exposure. For a 10-contract AAPL call at $5 premium with AAPL trading at $180, the engine counts $5,000 deployed, not $180,000 notional. This is correct for "how much cash did I tie up" but undercounts the effective market exposure of the position.
**Workaround:** None in V1. Options exposure analysis deferred.
**Fix needed:** Backlog item — per-asset-type deployment weighting, or a separate "Notional Active Return" metric.

### Phase 12 — Opening balance UX is CLI-only
**Status:** Open — V1 scope choice as of 2026-04-26.
**Symptom:** Setting `opening_balance` + `opening_date` on an account requires running `python tools/set_opening_balance.py <account> <balance> [YYYY-MM-DD]` — there's no dashboard editor. Fine for infrequent changes, mildly painful for users who want to dial in balances iteratively.
**Workaround:** Use the CLI. Or hit `/api/db` directly with an `UPDATE accounts SET opening_balance=?, opening_date=? WHERE ...` statement.
**Fix needed:** Phase 13 or later — an Accounts panel in the Tools dropdown with editable opening-balance fields.

### Cash Flows V1 — Robinhood and TradesViz cash flows not supported
**Status:** Partially fixed 2026-04-26 — Robinhood supported as of Phase 13 preview. TradesViz still open.
**Symptom:** TradesViz CSV imports currently skip all non-trade rows. (TradesViz is probably trade-only by design; this may not be a real gap.)
**Workaround:** Use your Fidelity + Robinhood direct exports for cash-flow tracking.
**Fix needed:** TradesViz support has a low-priority `BACKLOG.md` entry; may not be needed at all.

### Cash Flows V1 — Employer 401(k) plan rows skipped
**Status:** Open — accepted V1 limitation as of 2026-04-26.
**Symptom:** Rows from any employer 401(k) plan account (whose name matches `401(K) PLAN`, e.g. `EMPLOYER 401(K) PLAN`) — `Contributions`, `Withdrawals`, `Change in Market Value` — are skipped entirely during cash-flow import and don't appear in the Cash Flows view. The account itself is auto-flagged `is_external=1` in the new `accounts` table.
**Reproduction:** Import any Fidelity CSV containing rows where the Account column matches `401(K) PLAN`.
**Workaround:** The 401(k) balance and contributions won't be reflected in Phase 12's equity calculations either. Track 401(k) activity separately until the schema lift lands.
**Fix needed:** Special-case the 401(k) row layout (Amount column in a different position, pseudo-rows for "Change in Market Value", "Transfers" with zero amount). Phase 13 backlog item.

### Cash Flows V1 — Corporate actions skipped
**Status:** Open — V1 scope choice as of 2026-04-26.
**Symptom:** Rows with `Action` starting `MERGER MER ` (e.g., share-for-share mergers, ticker changes) are skipped with a log line. Share quantity changes from these actions aren't reflected anywhere.
**Reproduction:** Import a Fidelity CSV containing a merger event (the user's sample has an ATAI → N0731H103 merger).
**Workaround:** Track corporate actions manually until the phase that handles them ships. Backlog item.

### Cash Flows V1 — Return of Capital classified as DIVIDEND
**Status:** Open — V1 simplification as of 2026-04-26.
**Symptom:** Rows starting `RETURN OF CAPITAL ` are stored with `type='DIVIDEND'` and the raw action preserved in `description`. Technically ROC reduces cost basis rather than being dividend income.
**Workaround:** None for cost-basis tax accuracy. For cash-flow visibility it's correct (money did come in). Reprocess from `raw_action='RETURN OF CAPITAL*'` in a later phase to split DIVIDEND vs ROC properly.

### What-If V1 — averaging-down positions simulated atomically
**Status:** Open — accepted V1 limitation as of 2026-04-26.
**Symptom:** Positions with multiple entry lots at different prices (e.g., averaged-down adds) are simulated using their single weighted-average cost basis, not lot-by-lot. A TSL that would have triggered on the first lot but not on the averaged-down second lot is modeled as a single all-or-nothing exit, which can understate or overstate what the strategy would have actually produced.
**Reproduction:** Any position whose `total_buy_qty` came from two or more buy trades at different prices. Run Phase 9 TSL simulation against it — the fill treats the whole position as a single atomic unit.
**Workaround:** None in V1. For high-fidelity backtests on averaged positions, inspect `trades[]` manually or wait for the per-lot enhancement (see `BACKLOG.md` → Averaging-down / per-lot simulation).
**Fix needed:** V2 engine enhancement — split positions into sub-lots via the `trades` array, simulate each lot's TSL independently with its own entry date + price, aggregate P&L.

### What-If V1 — short positions pass through as Actual
**Status:** Open — accepted V1 scope choice as of 2026-04-26.
**Symptom:** Positions with `direction === 'short'` (or `quantity ≤ 0`) are not simulated by the TSL engine; their contribution to any simulated column equals their Actual baseline contribution.
**Workaround:** None in V1. Short TSL is symmetrical (trail from trough, trigger on upward moves) and will be added as a follow-up.
**Fix needed:** Branch in `simulateTrailingStopLoss` on `p.direction`; see `BACKLOG.md` → Short-position TSL.

### Action card P&L delta centered on macOS Chrome
**Status:** Open as of 2026-04-25. Tried CSS fixes in commits `56b46f8` and `3619c9d` — neither stuck.
**Symptom:** In Day Exploration, the per-symbol P&L delta on action cards (with FLIP / ADD / OPEN / CLOSE / TRIM badges) floats in the middle of the header row between the symbol/badge on the left and the Chart button on the right. Expected: delta right next to the badge, free space pushed to the right margin before the Chart button.
**Reproduction:** macOS Chrome, Day Exploration panel, any day with traded symbols.
**Notes:** Not observed on Windows Chrome. Previous fixes attempted: remove `margin-left:auto` from `.dd-sym-delta`, scope `margin-left:auto` to `.dd-sym-header .tj-chart-btn`. Hold card works — same pattern, different result on this one.
**Next:** Inspect computed styles in DevTools on the Mac; look for an inherited `margin`, `flex`, or `justify-content` rule higher in the cascade. Consider replacing the flex layout with an explicit grid or adding a `flex:1 1 auto` spacer between delta and chart button.

---

## RESOLVED

### ~~Cash Flows V1 — Analytics numbers still use cumulative-P&L denominator~~
**Status:** Fixed 2026-04-26 (Phase 12).
**Root cause:** Phase 10 Analytics used cumulative P&L as the denominator for every percentage-return metric. On mixed-use accounts (where a $10K opening balance grew from $50 trading profit), the denominator was $50 instead of $10K — producing Portfolio Returns of 1,604%, Beta of 125, Tracking Error of 2,289%.
**Fix:** Phase 12 introduced the real Account Equity Curve (`buildAccountEquityCurve`) computed from `accounts.opening_balance` + `cash_flows` + realized P&L + mark-to-market. All Analytics metrics now derive from this curve. TWR / IRR / Active Return added as first-class return metrics; Sharpe / Drawdown / Beta / Alpha / TE / IR automatically get sensible denominators via the rewritten `alignReturns()`. See `docs/ARCHITECTURE.md` → Account Equity + TWR / IRR / Active Return (Phase 12).

### ~~Fidelity cross-source duplicates when re-importing via different CSV shapes~~
**Status:** Fixed 2026-04-27.
**Root cause:** Three issues combined: (1) `import_fidelity` stored sell quantities as-is (negative on some CSVs) while `import_fidelity_all` stored `abs(qty)`, so the fuzzy-dedup SELECT's `ABS(quantity - ?)` missed when signs differed; (2) `import_fidelity_all`'s fuzzy SELECT filtered by `account=?`, but the two paths derive the account field differently; (3) when a tagged row was the existing match, tags were neither preserved nor carried forward.
**Fix:** Both paths now `abs()` qty before insert and hash; fuzzy SELECTs use `ABS(ABS(quantity) - ?)` so legacy rows match; `import_fidelity_all` dropped the `account` filter; `_resolve_duplicate` now merges tags/notes from the new row into the existing row on same-brokerage dupes. One-shot cleanup for existing DBs: `python3 tools/dedupe.py --dry-run` then `--run` (includes a new same-brokerage pass that auto-keeps the tagged row).

### ~~STRD position showing as -50 (short) instead of 0 (closed)~~
**Status:** Fixed 2026-04-19.
**Root cause:** Hash-based deduplication treated 3 legitimate buy trades (same date/price/qty but genuinely separate executions) as duplicates, skipping 2 of them. 50 missing buy shares caused `remaining_qty = -50`.
**Fix:** Occurrence-based hash suffix (`_2`, `_3`) in `import_tradeviz_csv()`.

### ~~CRCL showing as two rows when All accounts selected~~
**Status:** Fixed 2026-04-19.
**Root cause:** `boot()` set `filtered` directly from `DATA.positions` on initial load, bypassing `consolidateBySymbol()`. Only later filter changes triggered consolidation.
**Fix:** Both `boot()` and `applyFilters()` now run `consolidateBySymbol()`.

### ~~BRK.B market price showing N/A~~
**Status:** Fixed 2026-04-18.
**Root cause:** Yahoo Finance requires `BRK-B`; the brokerage CSV stores `BRK.B`.
**Fix:** `.replace(/\./g, '-')` normalization in `fetchPrice()`.

### ~~Robinhood importer missing occurrence-based hash counting~~
**Status:** Fixed 2026-04-24.
**Root cause:** Unlike TradesViz and Fidelity importers, Robinhood did not use a `hash_count` counter. Two identical executions on the same day would collide and the second would be silently dropped.
**Fix:** Added `defaultdict(int)` hash counting with `_2`, `_3` suffixes, matching the pattern in the other importers.

### ~~`/api/db` endpoint accepted arbitrary SQL~~
**Status:** Fixed 2026-04-24.
**Root cause:** The `POST /api/db` endpoint had no guards — `action: "query"` could run `DROP TABLE` and `action: "execute"` could run any DML/DDL.
**Fix:** `query` now requires `SELECT` prefix; `execute` is restricted to an allowlist of `UPDATE/INSERT/DELETE` on `trades`, `positions`, and `position_trades`.

### ~~TradesViz importer did its own rebuild, skipping pending edits~~
**Status:** Fixed 2026-04-24.
**Root cause:** `import_tradeviz_csv()` called `rebuild_positions()` and `generate_data_js()` internally, and `import_file()` returned early for TradesViz — skipping `_stamp_last_imported()` and `apply_pending_edits()`.
**Fix:** Removed rebuild from the TradesViz importer; all formats now go through the same post-import path in `import_file()`.

### ~~`update.sh` showed stale folder name in error messages~~
**Status:** Fixed 2026-04-24.
**Root cause:** Error messages referenced `brokerage_raw_data/` but the actual folder is `inputs/`.
**Fix:** Updated error messages to say `inputs/`.

---

## ACTIVE

### server.py must be running for live prices to work
**Severity:** Medium — dashboard loads fine, but all price-dependent columns show `…` forever.
**Detail:** The Yahoo Finance proxy at `/api/price/` only exists when `server.py` is running. Opening `dashboard.html` as a `file://` URL causes CORS errors for price fetches and the live columns never populate.
**Workaround:** Always use `./start.sh` to open the dashboard. The status bar shows whether the server is running by the fact that `import_status.json` loads (it's served by the same server).
**Fix needed:** Add a visible banner if `/api/price/` calls are failing (detect in `fetchPrice()` error handler).

### Unrealized P&L occasionally shows stale or zero values
**Severity:** Low — affects display only, not stored data.
**Detail:** `updateLivePriceCells()` depends on `livePrices` cache being populated first. On slow connections, the cache may not be ready when the first render pass runs. Also, mutual funds (e.g. FTQGX) may return EOD prices from the prior day.
**Workaround:** Wait a few seconds after page load for prices to fetch; or click the header to trigger a re-sort, which calls `updateLivePriceCells()` again.
**Fix needed:** Add a loading spinner or "prices loading" indicator; retry failed fetches.

### Mutual fund prices via Yahoo Finance are unreliable
**Severity:** Low.
**Detail:** Mutual funds (FTQGX, FSELX, SPAXX) are not exchange-traded; Yahoo Finance does not provide real-time prices. The fallback chain (`previousClose` / `chartPreviousClose`) usually returns yesterday's NAV, but sometimes returns null.
**Workaround:** N/A badge is shown when no price is available. Accept that mutual fund live prices are T-1.

### Options / multi-leg spreads not supported
**Severity:** Medium — options trades import but P&L calculation is incorrect.
**Detail:** FIFO matching treats option contracts the same as stock. For spreads, the `spread_id` field exists in the schema but is not used in P&L calculation. The option symbol format (e.g. `DJT NOV 01, 2024 60.00 CALL`) is long and overflows the Symbol column.
**Workaround:** Option positions appear in the table but unrealized P&L and position sizing are not meaningful.
**Fix needed:** Implement per-spread P&L grouping; truncate long option symbols in the display.

### Column filter state lost after page refresh on Safari
**Severity:** Low.
**Detail:** Column filters are persisted in `localStorage` as `tj_col_filters`. Safari's ITP (Intelligent Tracking Prevention) may clear localStorage for `localhost` in some configurations.
**Workaround:** Use Chrome or Firefox.

### Equity curve in left sidebar uses close_date, not settlement date

**Severity:** Low — creates a ~2 day lag for the equity curve.
**Detail:** `pnl_by_date` in `generate_data_js()` uses `close_date` (the trade execution date), not the settlement date. For equities this is T+1 or T+2.
**Workaround:** Cosmetic only; totals are correct.
