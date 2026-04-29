# Implementation Plan: Account Equity + TWR / IRR / Active Return (Phase 12)

## Overview

Phase 12 rewires Analytics to use real account equity as the denominator for every percentage-return metric. Fixes the 1,604% Portfolio Return + Beta 125 + Tracking Error 2,289% reported in Phase 10's Benchmark section. Adds three new return metrics (TWR, IRR, Active Return), a sidebar Account Equity card, an account scope dropdown, and the new opening balance per-account knob.

Five parts:

- **Part A — Schema + Python helpers** adds `opening_balance` + `opening_date` columns to `accounts`, serializes `accounts_meta` into `data.js`, extends `_EXECUTE_ALLOW`, adds the `set_opening_balance.py` CLI helper.
- **Part B — Compute layer** adds `buildAccountEquityCurve`, `computeTWR`, `computeIRR`, `computeActiveReturn`, rewires Phase 10's `alignReturns` for corrected denominators.
- **Part C — Analytics UI rewrite** adds the account scope dropdown, replaces single Portfolio Return tile with four return tiles, wires info popovers, normalizes the Benchmark chart to %.
- **Part D — Sidebar Account Equity card** adds the new card above existing stats cards.
- **Part E — Docs + final checkpoint** CHANGELOG, ARCHITECTURE, HANDOFF, BACKLOG, KNOWN_ISSUES updates + final commit.

Zero new Python dependencies, zero new frontend dependencies, zero build steps.

## Tasks

### Part A — Schema + Python helpers

- [x] 1. Add `opening_balance` + `opening_date` columns to `accounts` in `src/db.py`
  - Extend `SCHEMA` string's `CREATE TABLE accounts` to include the two new columns (fresh-install path)
  - Add `_ACCOUNTS_COLS` tuple per design §1 and extend `init_db()` with the idempotent `ALTER TABLE ADD COLUMN` migration loop (upgrade path)
  - Verify re-running `init_db()` is a no-op via `PRAGMA table_info`
  - _Requirements: 1.1, 1.2_

- [x] 2. Extend `generate_data_js()` to expose `accounts_meta`
  - Query `SELECT account, brokerage, is_external, COALESCE(display_name,'') AS display_name, COALESCE(opening_balance,0) AS opening_balance, opening_date FROM accounts ORDER BY brokerage, account`
  - Add `data['accounts_meta'] = [dict(r) for r in rows]` before the JSON dump
  - Preserve existing `data.accounts` field (derived from `trades`) for backward compatibility
  - _Requirements: 2.2, 7.2_

- [x] 3. Extend `_EXECUTE_ALLOW` regex in `server.py` for opening-balance updates
  - Add `opening_balance|opening_date` to the existing `UPDATE accounts SET (...)` alternation
  - No new routes; uses existing `/api/db` endpoint
  - _Requirements: 1.4_

- [x] 4. Implement `tools/set_opening_balance.py` CLI helper
  - List mode: no args → print table of all accounts with nicknames + current values + usage help
  - Update mode: `<account> <balance> [YYYY-MM-DD]` → prompt confirm, `UPDATE accounts` on yes
  - Handle multi-match case (account number appears under multiple brokerages) by prompting which
  - Date defaults to today when omitted
  - _Requirements: 1.5, 12.1, 12.2, 12.3, 12.4, 12.5_

- [x] 5. Part A checkpoint — migration smoke test
  - Create a throwaway DB with `SCHEMA` + import a small cash-flow fixture
  - Verify `PRAGMA table_info(accounts)` returns the 6 columns including `opening_balance` and `opening_date`
  - Run `init_db()` a second time — no errors, no schema changes
  - Run `python tools/set_opening_balance.py` with no args — prints account table
  - Run with `<account> 1000 2025-01-01 y` confirm — verify SQL ran
  - `getDiagnostics` clean on `src/db.py`, `server.py`, `tools/set_opening_balance.py`
  - _Requirements: 1, 2, 12_

### Part B — Compute layer

- [x] 6. Implement `buildAccountEquityCurve(scope, periodStart, periodEnd)` in `dashboard.html`
  - Resolve scope to in-scope accounts via `_resolveAccountScope()` helper reading `DATA.accounts_meta`
  - Fetch cash flows for the window via `fetchCashFlowsForAnalytics(scope, from, to)`
  - Collapse internal-transfer pairs per `_collapseInternalPairsAtScope()` per design §2
  - Walk trading days, accumulate `cashFlowIn`, `cashFlowOut`, `netExternalCashFlow`, `realizedPnlDelta`, `unrealizedPnlDelta`, `equity`, `dayStartEquity`
  - Opening balance sums across scope; anchors equity at period start
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10_

- [x] 7. Implement helper `fetchCashFlowsForAnalytics(scope, from, to)`
  - GET `/api/cash-flows?from=&to=&account=&brokerage=` (if scope specific)
  - Return `rows` array
  - Errors swallow → return empty array with console warn
  - _Requirements: 2.1_

- [x] 8. Implement helper `_resolveAccountScope(scope)` + `_collapseInternalPairsAtScope(rows, accounts)`
  - `_resolveAccountScope('all')` → all accounts with `is_external=0`
  - `_resolveAccountScope({account, brokerage})` → single-account filter
  - `_collapseInternalPairsAtScope` per design §2 — cancels paired rows when BOTH sides in scope
  - _Requirements: 2.2, 2.4, 2.5_

- [x] 9. Implement helpers `_sumRealizedForScopeOnDate()` + `_markToMarketForScopeOnDate()`
  - `_sumRealizedForScopeOnDate(scopedAccounts, day)`: walks `DATA.positions.trades` for in-scope, sum `realized_pnl` from sell trades on `day`
  - `_markToMarketForScopeOnDate(scopedAccounts, day)`: for every open position in scope on `day`, compute `(close_price_on_day - avg_buy_price) * abs(remaining_qty)`. Use existing `getPrice(symbol, day, historicalPriceCache, livePrices)`
  - _Requirements: 2.6, 2.7_

- [x] 10. Implement `computeTWR(equityCurve, cashFlowsByDate)`
  - Daily returns: `(equity_i − equity_{i-1} − netFlow_i) / equity_{i-1}` per design §3
  - Exclude days with `prior_equity <= 0`
  - Flag anomalous days (|r| > 5.0) in `anomalousDays` array but include in product
  - Annualize when >= 252 trading days via `(1 + TWR)^(252/N) − 1`
  - Return `{value, annualized?, sampleSize, anomalousDays, reason?}`
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8_

- [x] 11. Implement `computeIRR(openingEquity, cashFlows, closingEquity, periodStart, periodEnd)`
  - Fall-back to simple period return when `Σ external_cashflows == 0` per Req 4.4
  - Newton-Raphson with TWR as initial guess; 100 iteration cap; 1e-8 convergence
  - Clamp `r > -0.999` each iteration to prevent divergence
  - Return `null` on non-convergence or non-finite intermediate per Req 4.3
  - Only include External_Cash_Flow types per Property 7 (DEPOSIT, WITHDRAWAL, ROLLOVER, ROTH_CONVERSION, CONTRIBUTION)
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

- [x] 12. Implement `computeActiveReturn(equityCurve, openPositionsByDate)`
  - Use `_mmfSet()` (Phase 12 new helper) to exclude money-market-fund symbols from Deployed_Capital
  - Sum `|avg_buy_price × quantity|` per open position per day; excluded MMF positions don't count
  - `Average_Deployed_Capital = totalDeployed / deployedDays`
  - `Total_Delta = Σ (realizedPnlDelta + unrealizedPnlDelta)` across the curve
  - `Active_Return = Total_Delta / Average_Deployed_Capital`
  - Annualize per Req 5.2 via × (252/N)
  - Return null on `deployedDays == 0` or `totalDeployed == 0`
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

- [x] 13. Implement helper `_mmfSet()`
  - Read `window.TJ_MMF_SYMBOLS` array (user override), fall back to `DEFAULT_MMF_SYMBOLS` hard-coded set
  - Return a `Set<string>` of uppercase symbols
  - _Requirements: 5.4_

- [x] 14. Build `openPositionsByDate` helper — Map<date, Position[]>
  - Walk `DATA.positions` (scope-filtered), for each position compute the range `[open_date, close_date || today]` and add to every day in that range
  - Cached per-render; not memoized across filter changes
  - Optimize: skip positions outside `[periodStart, periodEnd]`
  - _Requirements: 5.1_

- [x] 15. Rewire `alignReturns()` to use new equity-based daily returns
  - Replace existing Phase 10 implementation per design §6
  - Signature stays identical → `deriveBenchmarkMetrics(pairs)` pipeline works unchanged
  - Input swaps from `(deltas, equityCurve, benchmarkSeries, periodBounds)` to `(equityCurve, benchmarkSeries, periodBounds)` since equity curve now carries everything needed
  - _Requirements: 6.1, 6.2, 6.3, 6.5_

- [x] 16. Update Phase 4 `computeSharpeRatio` + `computeMaxDrawdown` call sites
  - `computeSharpeRatio(deltas, equityCurve)` call site in `renderAnalytics()` — pass new equity curve that now has `dayStartEquity` populated from cash-flow-aware math
  - `computeMaxDrawdown(equityCurve)` — same
  - Do NOT modify the compute functions themselves; only their call site's data source
  - _Requirements: 8.4, 8.5_

- [x] 17. Add anomaly detection + badging
  - Wrap the four new tile values with anomaly check per Req 6.4
  - TWR / Alpha / Beta / TE all get `_anomaly` flag when magnitude exceeds thresholds
  - UI renders an ⚠ badge next to anomalous values; tooltip: "unusual value — check data"
  - _Requirements: 6.4_

- [x] 18. Part B checkpoint — compute smoke test
  - In DevTools console: `buildAccountEquityCurve('all', '2026-01-01', '2026-04-26')` → verify non-empty array, `equity` monotonically includes deposits
  - `computeTWR(curve, new Map())` → verify `{value, annualized}` both finite numbers in [-1, 10]
  - `computeIRR(100000, [], 120000, '2026-01-01', '2026-04-26')` → expect 20% / simple period return
  - `computeActiveReturn(curve, positionsByDate)` → expect finite value, `avgDeployed > 0`
  - `alignReturns(curve, benchmarkSeries, bounds)` → pairs length > 20
  - `getDiagnostics` clean on `dashboard.html`
  - _Requirements: 2, 3, 4, 5, 6_

### Part C — Analytics UI rewrite

- [x] 19. Add account scope dropdown HTML + CSS
  - `.analytics-scope-row` and `#analytics-account-scope` per design §8 at the top of `#analytics-wrap`
  - Initial options: `<option value="all">All tradable</option>` (populated dynamically from `accounts_meta`)
  - Hex literals only per cross-device rule
  - _Requirements: 7.1, 7.2, 13.1_

- [x] 20. Implement `_populateAnalyticsScopeDropdown()` + change handler
  - Seed dropdown from `DATA.accounts_meta` filtered to `is_external=0`
  - Use `getNickname()` for display labels
  - Change handler sets `_analyticsAccountScope` (module state), calls `renderAnalytics()`
  - Persist across renders but not page reloads — `let _analyticsAccountScope = 'all'` module-scope
  - _Requirements: 7.2, 7.3, 7.4_

- [x] 21. Replace existing Total P&L tile with four return tiles
  - Implement `renderFourReturnTiles(totalPnl, twr, irr, activeRet)` per design §9
  - Extend METRIC_INFO with `twr`, `irr`, `active` entries per design §9 with formula + context template
  - Show "(deposits timing neutral)" sub-line when |TWR − IRR| < 0.5% AND non-zero external flows
  - Show "on avg $X deployed" sub-line under Active Return
  - Reuse Phase 10's `showMetricInfo()` + popover infrastructure; no new popover wiring
  - _Requirements: 8.1, 8.2, 8.3_

- [x] 22. Wire info-button click handlers for TWR / IRR / Active
  - Delegate to existing `.an-info-btn` click handler on `#analytics-wrap` (reuse existing pattern from Benchmark section)
  - Confirm existing dismiss-on-outside-click and Escape handlers cover the new popovers
  - _Requirements: 8.1_

- [x] 23. Rewrite `renderAnalytics()` orchestrator to use equity curve
  - Call `buildAccountEquityCurve(_analyticsAccountScope, bounds.start, bounds.end)` as the primary data source
  - Pass equity curve to `computeSharpeRatio`, `computeMaxDrawdown`, `alignReturns`, `computeTWR`, `computeIRR`, `computeActiveReturn`
  - Build `openPositionsByDate` map for Active Return
  - Fetch cash flows once per render, reuse across IRR + sidebar card
  - Pass the correct curve to `renderAnalyticsEquityChart`
  - _Requirements: 2.1, 3.1, 4.1, 5.1, 7.3, 8.1, 8.4_

- [x] 24. Normalize Benchmark chart to percentage return
  - Update `renderAnalyticsEquityChart()` per design §7 with `normalize` flag defaulting to true
  - Y-axis ticks format as percentages (`v => v.toFixed(0) + '%'`)
  - Tooltips show both $ and % values for the hovered date
  - Handle opening_balance vs first-day-equity precedence for the denominator
  - Missing-starting-value → render warning icon on Portfolio legend
  - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6_

- [x] 25. Update `#an-equity-canvas` label to reflect percentage scale
  - "Equity Curve — Portfolio vs Benchmark" unchanged
  - Add subtle "normalized to 100%" note below the chart header when normalization is active
  - _Requirements: 9.3_

- [x] 26. Part C checkpoint — browser smoke test
  - Open Analytics with an account scope of "All tradable"
  - Verify four return tiles render: Total P&L, TWR%, IRR%, Active Return%
  - Info popovers open on ⓘ click for each of the three return tiles; dismiss on outside click + Escape
  - Switch scope to "Joint WROS - TOD" — metrics recompute; numbers change
  - Verify Benchmark chart now shows Portfolio + SPY both starting at 100%; tooltips show $ and %
  - Verify Beta now in [−3, +3] range; Tracking Error below 50%
  - Test that `anomaly` badges appear when sample data has a >500% day (inject via console)
  - `getDiagnostics` clean; grep no `var(` in SVG
  - _Requirements: 6, 7, 8, 9, 13_

### Part D — Sidebar Account Equity card

- [x] 27. Add `#sidebar-equity-card` HTML to the sidebar
  - Insert at the top of `#sidebar-stats` section, above existing stat cards
  - Five rows per design §10 + Req 10.2 (Current Equity, Period Δ, Deposits, Withdrawals, Net Gain)
  - `.sidebar-equity-card` + `.cf-breakdown-row` + `.cf-breakdown-row.net` styles
  - Hex literals only
  - _Requirements: 10.1, 10.2, 13.1_

- [x] 28. Implement `renderAccountEquityCard(equityCurve, cashFlows)`
  - Per design §10
  - Called from `renderAnalytics()` + when the header Account filter changes
  - Also called on initial page load (not just Analytics view — sidebar is always visible)
  - Info popovers on each value briefly explaining it
  - `_isExternalCashFlow(cf)` helper centralizes the type-classification list for IRR + sidebar
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6_

- [x] 29. Wire the card into the global filter flow
  - Hook into `applyFilters()` so a header account filter change triggers `renderAccountEquityCard()` even when the user is on Table View or another tab
  - Card shares the same account scope as the header Account filter (not the Analytics scope dropdown — per Req 7.6 these are intentionally separate)
  - _Requirements: 10.3_

- [x] 30. Part D checkpoint — sidebar smoke test
  - Card visible on Table View (default), Calendar View, Analytics, What-If, Cash Flows
  - Values update when:
    - Header Account filter changes
    - Period filter changes
  - Net Gain shows positive when trading profit exceeds deposits
  - "—" placeholder when no cash flows exist
  - _Requirements: 10_

### Part E — Docs + final checkpoint

- [x] 31. Update `docs/CHANGELOG.md` with Phase 12 entry
  - Schema migration (opening_balance + opening_date)
  - Three new return metrics + formulas + info popovers
  - Account scope dropdown
  - Benchmark chart normalization to %
  - Sidebar Account Equity card
  - Correction to Phase 10 metrics (Beta, Alpha, TE, IR) via the corrected denominator
  - Call out "this fixes the 1604% Portfolio Return" explicitly
  - _Requirements: 14.1_

- [x] 32. Update `docs/ARCHITECTURE.md` with Phase 12 section
  - "Account Equity + TWR/IRR/Active Return (Phase 12)" after the Cash Flows section
  - Document the equity curve contract, each metric formula
  - Note retroactive fix of Phase 10's denominator issue
  - _Requirements: 14.2_

- [x] 33. Update `docs/HANDOFF.md`
  - New operational section "Account Equity + Return Metrics (Phase 12)"
  - How to set opening balances via CLI
  - What each return metric answers + when to use which
  - Active Return explanation for cash-drag case (user's exact question)
  - Phase 13 still pending for Robinhood cash flows + 401(k) + manual entry
  - _Requirements: 14.3_

- [x] 34. Update `docs/KNOWN_ISSUES.md` — mark Phase 11's cumulative-P&L denominator issue as RESOLVED
  - Move the "Cash Flows V1 — Analytics numbers still use cumulative-P&L denominator" entry from OPEN to RESOLVED with pointer to this phase
  - Add new V1 limitations for Phase 12:
    - Mark-to-market is daily close only (no intraday)
    - RSU vesting not modeled (only the tax-withholding leg flows through)
    - Options Active Return uses premium not notional
  - _Requirements: 14.4_

- [x] 35. Update `docs/BACKLOG.md`
  - New entries: per-symbol return attribution, rolling-window returns (30/90-day), TWR benchmark info popover, Deployed Capital sparkline
  - Reconfirm Phase 13 items still in backlog
  - _Requirements: 14.5_

- [x] 36. Final checkpoint — end-to-end validation
  - `getDiagnostics` clean on all modified files
  - Cross-device grep — zero matches
  - Full manual flow: open Analytics with "All tradable" scope, verify all tiles are sane values on real data (Portfolio Return should be 10-40% for a year; Beta ~1.0-1.5; TE < 50%)
  - Switch scope to Joint WROS only — numbers recompute; Active Return differs from TWR because of cash drag
  - Benchmark chart — Portfolio + SPY both start at 100%
  - Sidebar Account Equity card shows current equity, period Δ, deposit/withdrawal breakdown
  - Commit Phase 12 as `feat: Account equity + TWR/IRR/Active Return (Phase 12)`
  - _Requirements: All_

## Optional / Deferred (starred — skipped per MVP convention)

- [ ]* 37. Property-based test: equity curve additivity (Property 1)
- [ ]* 38. Property-based test: TWR/IRR equivalence when no cash flows (Property 2)
- [ ]* 39. Property-based test: TWR annualization consistency (Property 3)
- [ ]* 40. Property-based test: internal transfer zero-sum at household scope (Property 8)
- [ ]* 41. Integration test: fixture with known opening balance + one mid-period deposit + two trades → verify TWR + IRR + Active Return against hand-computed values

## Notes

- Tasks 1-36 are REQUIRED. Starred tasks 37-41 are OPTIONAL and skipped per project convention; test debt documented as acceptable.
- Part A + Part B can ship independently without user-facing changes — schema migration + compute functions. Part C is where user sees the difference.
- Part D (sidebar) can ship any time after Part B is complete; it's independent of Part C but shares the equity-curve engine.
- No npm, no bundlers, no new Python deps.
- The compute engine is pure frontend. If TWR / IRR math needs to be exposed via an API later (e.g., for a future report export), it's trivially server-portable.
- User's existing Phase 11 data (191 cash flows + 505 trades) is the real regression test — after Phase 12 the Benchmark section's Portfolio Return must be in a reasonable range.
