# Requirements Document: Account Equity + TWR / IRR / Active Return (Phase 12)

## Introduction

Phase 12 is the second of a three-phase push to correctly model capital deployment in TradeLab. Phase 11 (Cash Flows V1) put deposits, withdrawals, transfers, dividends, interest, and reinvestments into the `cash_flows` table. Phase 12 uses that foundation to compute real account equity over time, which then feeds correct percentage-return metrics in Analytics.

The headline problem: today's Analytics shows **Portfolio Return 1,604%**, **Beta 125**, **Tracking Error 2,289%**. These are all symptoms of the same bug — every percentage metric divides by "cumulative P&L since first trade" (which starts near zero and grows) rather than by actual account equity (deposits + P&L − withdrawals, which starts at your real starting balance). Phase 12 replaces the broken denominator with the right one.

Three return metrics ship in Phase 12, each answering a different question:

- **Time-Weighted Return (TWR%)** — "how did my whole portfolio do, ignoring when I deposited". Industry standard. Becomes the new "Portfolio Return" tile.
- **Money-Weighted Return / IRR%** — "what did my actual dollars earn, timing-sensitive". Newton-Raphson iteration over cash flows.
- **Active Return %** — "how did my trading do when I was actually deploying capital" — addresses cash-drag when you deliberately hold cash between trades.

Plus: new `Account Equity` sidebar card, Analytics account-scope dropdown ("All tradable" default), benchmark chart normalized to % return, correct denominators for Beta / Alpha / Tracking Error / Correlation / Information Ratio.

**Deliberate non-goals:** no new UI tabs, no new top-level views, no corporate-action support, no manual cash-flow entry UI (those are Phase 13). The Cash Flows tab from Phase 11 is untouched.

## Definitions

- **Tradable_Account** — an account where the user actively trades. Identified by `accounts.is_external = 0`. In V1 this is every account except the employer 401(k) plan. A user can flip an account's `is_external` flag to exclude it.
- **Account_Scope** — the Analytics filter that determines which account(s) contribute to metrics. Values: `'all'` (all Tradable_Accounts summed), or a specific `(account, brokerage)` tuple.
- **Opening_Balance** — the equity in an account on its `opening_date`. Defaults to 0; user-configurable via a new column on `accounts`. Needed because for accounts that existed before the earliest imported CSV, our `cash_flows + realized P&L` series starts mid-history and won't reconstruct back to zero.
- **Account_Equity_Curve** — per-trading-day time series of `{date, equity, cash_flow_in, cash_flow_out, realized_pnl_delta, unrealized_pnl_delta}` for a given Account_Scope. `equity` at day N = `opening_balance + Σ cash_flows_up_to_N + Σ realized_pnl_up_to_N + mark_to_market_unrealized_at_N`.
- **External_Cash_Flow** — a cash flow that represents new money entering or leaving the tradable universe from outside. Deposits, withdrawals, rollovers, contributions, conversions are external. Dividends, interest, reinvestments, fees, tax withholdings are NOT external (they're income on existing capital; included in P&L). Internal transfers between tradable accounts are NOT external at the household level (they cancel).
- **Time_Weighted_Return (TWR)** — `(∏(1 + daily_return_i)) − 1` where `daily_return_i = daily_delta_i / equity_at_start_of_day_i`. Chain-linking at day boundaries neutralizes deposit timing. Annualized via `(1 + TWR)^(252/N) − 1` when the period is at least 252 trading days.
- **Money_Weighted_Return (IRR)** — the interest rate `r` that makes `Σ cash_flow_i / (1+r)^(t_i / 365) = final_equity / (1+r)^(T/365) − initial_equity`. Solved via Newton-Raphson. Expressed as annualized percentage.
- **Active_Return** — return on average deployed capital. `Total_P&L / Average_Deployed_Capital × (252/N)`. `Deployed_Capital` on day D = `Σ |position_i.cost_basis|` for all positions open on day D (excludes cash and money-market fund balances).
- **Deployed_Capital** — per-day sum of the absolute cost basis of all open positions on that day, excluding money-market-fund positions (SPAXX, FDRXX, FCASH, QPIFQ) which represent parked cash.
- **Sufficient_Sample** — regression metrics (Beta, Alpha, Correlation, Tracking Error, Information Ratio) require at least 20 aligned trading days (same as Phase 10). Period returns (TWR, IRR, Active Return) display on any period length.
- **Benchmark_Rebase_Percentage** — both Portfolio and Benchmark equity curves normalized so their starting values equal 100%, then expressed as `(equity / starting_equity) × 100`. Replaces Phase 10's dollar-scale rebase that made SPY visually flat.

## Requirements

### Requirement 1: Opening balance + opening date on accounts

**User Story:** As a user, I want to set an opening balance and date for each account so pre-CSV account history is reflected in equity calculations.

#### Acceptance Criteria

1. WHEN `init_db()` runs THEN the `accounts` table SHALL gain two new columns via idempotent `ALTER TABLE ADD COLUMN`:
   - `opening_balance REAL NOT NULL DEFAULT 0`
   - `opening_date TEXT` (ISO date, NULL when unset)
2. WHEN the migration runs on an existing Phase 11 database THEN it SHALL preserve all existing `accounts` rows and populate the new columns with `opening_balance=0`, `opening_date=NULL`.
3. WHEN `opening_date` is NULL THEN equity calculations SHALL infer it as the earliest date in `cash_flows` or `trades` for that account, whichever is earlier.
4. WHEN the user updates `opening_balance` for an account via `/api/db` THEN the `_EXECUTE_ALLOW` regex SHALL permit it (already covered by the Phase 11 extension `UPDATE accounts SET is_external|display_name|notes` — extended to also cover `opening_balance|opening_date`).
5. WHEN a new CLI helper `python tools/set_opening_balance.py <account> <balance> [date]` runs THEN it SHALL look up the account by account number, prompt for confirmation, and UPDATE the `accounts` row. `date` defaults to today when omitted.

### Requirement 2: Account equity curve derivation

**User Story:** As a developer, I want a canonical function that produces per-day account equity from cash flows + positions + prices so every Phase 12 metric can derive from the same series.

#### Acceptance Criteria

1. WHEN `buildAccountEquityCurve(accountScope, periodStart, periodEnd)` is called THEN it SHALL return an array of `{date, equity, cashFlowIn, cashFlowOut, realizedPnlDelta, unrealizedPnlDelta}` entries, one per trading day in `[periodStart, periodEnd]`.
2. WHEN `accountScope === 'all'` THEN the function SHALL sum contributions across every row in `accounts` where `is_external = 0`.
3. WHEN `accountScope` is a specific `(account, brokerage)` tuple THEN the function SHALL only include cash flows + positions + opening balance for that account.
4. WHEN internal transfer pairs (both halves present in the scope) appear in the cash flows THEN their contributions SHALL cancel to zero at the scope level — `cashFlowIn + cashFlowOut` from internal-transfer pairs SHALL contribute 0 to net.
5. WHEN a single side of an internal transfer pair is in scope (e.g., scoped to Joint WROS, the Cash Management partner is out of scope) THEN only that side counts toward the scope's equity curve. This matches household-level reality — money moved into the scope from outside it is a real inflow.
6. WHEN realized P&L is derived THEN it SHALL sum `trades.realized_pnl` for trades in scope whose `date <= day`.
7. WHEN unrealized P&L is derived THEN it SHALL compute `(price_at_day − avg_cost) × quantity` for every open position in scope on that day, using `daily_prices.close_price` via the existing `getPrice()` helper.
8. WHEN `equity` at day N is computed THEN it SHALL equal `opening_balance + Σ cash_flows + Σ realized_pnl + unrealized_pnl_today` for the scope.
9. WHEN a day has no trading activity AND no cash flows AND no position mark-to-market change THEN its equity SHALL equal the prior trading day's equity (equity curve is piecewise-constant across flat days).
10. WHEN the earliest date in the period precedes any account's `opening_date` THEN equity before the `opening_date` SHALL be treated as 0 for that account (it didn't exist yet in our records).

### Requirement 3: TWR (Time-Weighted Return) computation

**User Story:** As a user, I want a Portfolio Return metric that ignores when I deposited money so I can compare my performance to funds and benchmarks fairly.

#### Acceptance Criteria

1. WHEN `computeTWR(equityCurve, cashFlowsByDate)` is called THEN it SHALL compute daily returns chained across the period: `daily_return_i = (equity_i − equity_{i-1} − net_external_cash_flow_i) / equity_{i-1}`.
2. WHEN `equity_{i-1}` is zero or negative THEN day `i` SHALL be excluded from the chain (no division by zero; the chain resumes on the next valid day).
3. WHEN the period has fewer than 2 valid days THEN TWR SHALL return null with reason `'insufficient_data'`.
4. WHEN any daily return exceeds an absolute value of 5.0 (i.e., ±500% in one day) THEN that day SHALL be flagged in the output (`anomalous_days: [date1, ...]`) but still included. Purpose: surface data-quality issues in the UI without silently dropping real days.
5. WHEN all valid daily returns are collected THEN `TWR = ∏(1 + r_i) − 1`.
6. WHEN the period is >= 252 trading days THEN an annualized value SHALL ALSO be returned: `TWR_annualized = (1 + TWR)^(252/N) − 1`.
7. WHEN the period is < 252 trading days THEN only the period-cumulative TWR is returned (not annualized).
8. WHEN the return value is a fraction THEN all downstream display code SHALL multiply by 100 for `%` rendering. Internal computations keep the fractional form.

### Requirement 4: IRR (Money-Weighted Return) computation

**User Story:** As a user, I want to know what my actual dollars earned — sensitive to when I deposited — as a secondary return metric alongside TWR.

#### Acceptance Criteria

1. WHEN `computeIRR(openingEquity, cashFlows, closingEquity, periodStart, periodEnd)` is called THEN it SHALL solve for `r` via Newton-Raphson such that `NPV(r) = 0`, where NPV is the net present value of all cash flows + opening + closing equity, day-counted in ACT/365.
2. WHEN cash flows are collected THEN only External_Cash_Flow types SHALL be included (`DEPOSIT`, `WITHDRAWAL`, `ROLLOVER`, `ROTH_CONVERSION`, `CONTRIBUTION`). `DIVIDEND`, `INTEREST`, `REINVESTMENT`, `FEE`, `TAX_WITHHOLDING` are income/cost within the portfolio and SHALL NOT count as cash flows for IRR purposes.
3. WHEN the Newton-Raphson iteration fails to converge within 100 iterations OR produces a non-finite intermediate THEN IRR SHALL return null with reason `'did_not_converge'`.
4. WHEN the sum of external cash flows equals zero (no deposits or withdrawals in period) THEN IRR SHALL gracefully fall back to the simple period return `(closing − opening) / opening`, equivalent to TWR for that period.
5. WHEN the initial guess for `r` is chosen THEN it SHALL default to the period's TWR to speed convergence.
6. WHEN the period is less than 30 days THEN IRR SHALL NOT be annualized (too noisy); otherwise expressed as an annualized rate.

### Requirement 5: Active Return computation

**User Story:** As a user, I want to see my trading performance measured against capital I actually deployed (not against idle cash), so cash-parking doesn't deflate the number.

#### Acceptance Criteria

1. WHEN `computeActiveReturn(equityCurve, openPositionsByDate)` is called THEN it SHALL:
   - Compute `Daily_Deployed_Capital` on each day as `Σ |position_i.cost_basis|` for positions open on that day, excluding money-market funds.
   - Compute `Average_Deployed_Capital = mean(Daily_Deployed_Capital)` across the period.
   - Compute `Total_Delta = Σ (realized_pnl_delta_i + unrealized_pnl_delta_i)` across the period.
   - Return `Active_Return = Total_Delta / Average_Deployed_Capital`.
2. WHEN the period is >= 252 trading days THEN an annualized value SHALL ALSO be returned: `Active_Return_annualized = Active_Return × (252 / N_days)`.
3. WHEN `Average_Deployed_Capital` is zero (the user had no positions open in the period) THEN Active Return SHALL return null with reason `'no_deployment'`.
4. WHEN identifying money-market funds THEN the symbol set SHALL be configurable. V1 defaults: `['SPAXX', 'FDRXX', 'FCASH', 'QPIFQ', 'FZFXX', 'VMFXX', 'VUSXX']` — all Fidelity/Vanguard sweep / MMF tickers. Override via `window.TJ_MMF_SYMBOLS` array for runtime changes.
5. WHEN a position's `asset_type` is `'mutual fund'` AND its symbol matches the MMF set THEN it SHALL be excluded from Deployed_Capital.
6. WHEN the info popover for Active Return is shown THEN it SHALL explain: "Return on the capital you actually had deployed into positions, not against idle cash. Answers: how good was my trading when I was actually trading? Complements TWR% by isolating trading skill from cash-allocation choices."

### Requirement 6: Benchmark metrics use correct denominators

**User Story:** As a user, I want Beta, Alpha, Tracking Error, Correlation, and Information Ratio to produce sane values because their denominators will no longer be broken.

#### Acceptance Criteria

1. WHEN daily portfolio returns are computed for regression purposes THEN they SHALL use `(daily_delta − net_external_cash_flow) / prior_day_equity` from the Account_Equity_Curve, not `delta / starting_equity` as in Phase 10.
2. WHEN a day has `prior_day_equity <= 0` OR `prior_day_equity` is missing THEN that day SHALL be excluded from regression inputs (same exclusion as TWR).
3. WHEN the period has fewer than 20 valid return pairs after exclusions THEN Beta / Alpha / Correlation / Tracking Error / Information Ratio SHALL render "—" (same Insufficient_Sample matrix from Phase 10).
4. WHEN the computation produces a value with absolute magnitude > 10.0 for Beta OR > 50 for annualized Alpha OR > 5.0 for Tracking Error (500%) THEN the value SHALL still display BUT an `anomaly_badge` SHALL render next to it with tooltip "unusual value — check data". Protects against latent issues without silently clamping.
5. WHEN all computations are done THEN the `deriveBenchmarkMetrics()` function contract stays the same (returns `{beta, alphaAnnualized, correlation, trackingError, informationRatio}`) — only the input `Aligned_Return_Pairs` changes to use the corrected daily returns.

### Requirement 7: Account scope selector in Analytics

**User Story:** As a user, I want to switch the Analytics view between "All tradable accounts" and individual accounts so I can drill into per-account performance.

#### Acceptance Criteria

1. WHEN the Analytics view loads THEN a new account dropdown SHALL appear at the top of the view, above the Key Metrics section.
2. WHEN the dropdown is populated THEN it SHALL include exactly these options in order:
   - "All tradable" (sums all accounts where `is_external = 0`)
   - One entry per tradable account, labeled via `account_nicknames.json` with fall-back to raw account number
3. WHEN the user selects a different option THEN ALL Analytics metrics SHALL recompute against the new scope — key metrics, action-vs-hold, rollups, and benchmark comparison.
4. WHEN the scope changes THEN the selection SHALL persist in a module-scope `_analyticsAccountScope` variable but SHALL NOT persist across page reloads. Matches the existing collapsed-section-state behavior.
5. WHEN the scope is a single account THEN the Benchmark Comparison section SHALL continue to function but the scope label SHALL display (e.g., "Benchmark Comparison (SPY) — Joint WROS - TOD").
6. WHEN the existing "Account" filter in the main header changes THEN the Analytics account scope SHALL NOT auto-sync to it — the two filters serve different use cases (header filter affects trades display, Analytics scope affects equity math). Intentional divergence; documented.

### Requirement 8: Key Metrics rewrite (four return tiles)

**User Story:** As a user, I want the Key Metrics row to show the three return metrics + total P&L so I understand my performance through multiple lenses.

#### Acceptance Criteria

1. WHEN the Key Metrics section renders THEN it SHALL display exactly these tiles in order, replacing the current "Total P&L" standalone tile:
   - **Total P&L $** — raw dollars (realized + unrealized). Unchanged from current behavior.
   - **Portfolio Return (TWR %)** — from `computeTWR()`. Info popover: "Time-Weighted Return — the industry-standard 'how did my portfolio do' metric. Ignores when you deposited. Comparable to fund returns and benchmarks."
   - **Money-Weighted Return (IRR %)** — from `computeIRR()`. Info popover: "Internal Rate of Return — what your actual dollars earned, sensitive to deposit timing. If you deposited $10k in December and it went up 10% in January, IRR is higher than TWR."
   - **Active Return %** — from `computeActiveReturn()`. Info popover per Req 5.6.
2. WHEN a metric returns null (insufficient data, non-convergence, zero deployment) THEN the tile SHALL render "N/A" with an info tooltip explaining why.
3. WHEN TWR and IRR are within 0.5% of each other AND sum of external cash flows in period is non-zero THEN a small note "(deposits timing was neutral)" SHALL appear below the IRR tile.
4. WHEN the existing Sharpe Ratio, Max Drawdown, Win Rate, Time in Market, Avg Hold Duration tiles render THEN they SHALL use the new equity curve (for Sharpe + Drawdown) rather than the period-scoped cumulative-P&L curve.
5. WHEN Max Drawdown is recomputed on the new equity curve THEN its `peakDate` and `troughDate` SHALL refer to dates in the actual account equity series, not in the cumulative-P&L series. Values may differ significantly from current Phase 4 behavior.

### Requirement 9: Benchmark chart normalization

**User Story:** As a user, I want the Benchmark equity chart to show Portfolio vs SPY on the same percentage scale so I can visually see relative performance.

#### Acceptance Criteria

1. WHEN `renderAnalyticsEquityChart()` runs THEN both Portfolio and Benchmark datasets SHALL be normalized so their starting values equal 100.0 (not dollars).
2. WHEN data is transformed for display THEN each value SHALL be computed as `(value / first_value) × 100`.
3. WHEN the chart renders THEN the y-axis SHALL show percentage values formatted as "100%", "150%", etc.
4. WHEN tooltips render on the chart THEN they SHALL display both absolute ($) and percentage values for the hovered date.
5. WHEN the starting value is zero OR non-finite for either series THEN that series SHALL NOT be normalized; it SHALL display a small warning icon in the legend with tooltip "normalization unavailable — check opening balance".
6. WHEN the Portfolio line starts at a configured `opening_balance` THEN normalization SHALL use the opening balance as the denominator, not the first trading-day equity — provides a more accurate baseline.

### Requirement 10: Account Equity sidebar card

**User Story:** As a user, I want a sidebar card showing my current equity, period change, and deposit/withdrawal activity so I can see at a glance how much of my wealth change came from trading vs deposits.

#### Acceptance Criteria

1. WHEN the dashboard renders THEN a new `#sidebar-equity-card` SHALL appear in the left sidebar, above the existing stats cards.
2. WHEN the card renders THEN it SHALL display five values:
   - **Current Equity** — latest point in the Account_Equity_Curve for scope = `'all'` (or the header's Account filter if narrowed).
   - **Period Δ** — `equity_end − equity_start` over the active period. Colored pos/neg.
   - **Deposits in Period** — sum of positive external cash flows in the period. Displayed as `+$X,XXX`.
   - **Withdrawals in Period** — sum of negative external cash flows. Displayed as `-$X,XXX`.
   - **Net Gain** — `Period Δ − (Deposits − |Withdrawals|)`. "How much of the equity change is from trading vs. deposits."
3. WHEN the Account filter in the header changes THEN the card SHALL recompute against the filter.
4. WHEN the period is "Full Range" THEN "Period Δ" SHALL show the total equity change since the earliest data.
5. WHEN the card cannot compute a value (no cash flows, no trades) THEN "—" SHALL render in place of the value.
6. WHEN the card renders THEN each value SHALL have an info popover briefly explaining it.

### Requirement 11: Retroactive employer 401(k) and external handling

**User Story:** As a user, I want the employer 401(k) plan (marked `is_external=1` in Phase 11) to remain excluded from Analytics so its different-format data doesn't contaminate calculations.

#### Acceptance Criteria

1. WHEN Account_Scope is `'all'` THEN accounts with `is_external = 1` SHALL be excluded.
2. WHEN the account dropdown is populated THEN accounts with `is_external = 1` SHALL NOT appear in the list.
3. WHEN a user later sets `accounts.EMPLOYER_401K.is_external = 0` via `/api/db` THEN the next Analytics re-render SHALL include the 401(k) — even though its trades don't exist (no 401(k) trades imported in V1). Effect: opening balance 0, no cash flows, no trades → contributes 0 to equity. Harmless but documented.
4. WHEN no tradable accounts exist (fresh install, before any import) THEN Analytics SHALL render a friendly empty state per the existing Phase 4 pattern.

### Requirement 12: Opening balance CLI helper

**User Story:** As a user, I want a simple CLI command to set opening balances for my accounts so I can reflect pre-CSV account history without writing SQL.

#### Acceptance Criteria

1. WHEN `python tools/set_opening_balance.py` runs with no args THEN it SHALL print a table of all accounts with their current `opening_balance` and `opening_date` values, plus usage help.
2. WHEN invoked as `python tools/set_opening_balance.py <account_number> <balance> [YYYY-MM-DD]` THEN the script SHALL:
   - Look up the account by `account_number`; 404-equivalent error if not found
   - Display current values and new values
   - Prompt for `y/n` confirmation
   - On `y`, execute `UPDATE accounts SET opening_balance=?, opening_date=? WHERE account=? AND brokerage=?` and commit
   - On `n`, abort with no DB change
3. WHEN `[YYYY-MM-DD]` is omitted THEN the date SHALL default to today.
4. WHEN the balance is 0 AND the date is NULL THEN the UPDATE SHALL NOT be executed (no-op prompt cancels).
5. WHEN multiple accounts match the supplied account_number (shouldn't normally happen — `(account, brokerage)` is a composite PK) THEN the script SHALL list them with nicknames and ask which one to update.

### Requirement 13: Cross-device + project-conventions compliance

**User Story:** As a user, I need Phase 12 UI to render correctly on both Windows Chrome and macOS Chrome.

#### Acceptance Criteria

1. WHEN any new UI is rendered THEN no SVG presentation attribute shall contain `var(--...)` — hex literals only.
2. WHEN the new Account_Equity sidebar card is rendered THEN any flex container SHALL have at most one `margin-left: auto`.
3. WHEN the dashboard commit lands THEN `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` SHALL return zero matches.
4. WHEN Phase 12 ships THEN zero new Python dependencies and zero new frontend dependencies SHALL be added. Everything uses stdlib.
5. WHEN the Benchmark chart renders in percent-normalized mode THEN its height SHALL remain bounded by the CSS fix committed in `69be043` (280px with 220px narrow-viewport fallback).

### Requirement 14: Documentation updates

**User Story:** As a user and as a future developer, I want Phase 12 documented so future work can build on it.

#### Acceptance Criteria

1. WHEN Phase 12 ships THEN `docs/CHANGELOG.md` SHALL gain an entry covering schema migration (opening_balance + opening_date), the three return metrics, the account scope dropdown, the Benchmark chart normalization, and the sidebar card.
2. WHEN Phase 12 ships THEN `docs/ARCHITECTURE.md` SHALL gain an "Account Equity + TWR/IRR/Active Return (Phase 12)" section documenting the equity curve contract, metric formulas, and the retroactive resolution of the "1,604% portfolio return" issue.
3. WHEN Phase 12 ships THEN `docs/HANDOFF.md` SHALL explain:
   - How to set opening balances via CLI
   - That TWR is the "honest" return for benchmarking
   - That Active Return isolates trading skill from cash allocation
   - Phase 13 is still pending for manual cash-flow entry + Robinhood cash flows + calendar indicators
4. WHEN Phase 12 ships THEN the current `docs/KNOWN_ISSUES.md` entries for "Cash Flows V1 — Analytics still uses cumulative-P&L denominator" SHALL be marked RESOLVED with a pointer to this phase.
5. WHEN Phase 12 ships THEN `docs/BACKLOG.md` SHALL gain new entries for:
   - **Per-symbol return attribution** — which symbols contributed how much to TWR / Active Return
   - **Rolling-window returns** (30-day / 90-day trailing) — trend visibility
   - **Cash-flow calendar indicators** (originally in Phase 13 backlog — re-confirm still planned)
   - **TWR benchmark-comparison info popover** explaining why a higher TWR with lower equity outperforms a lower TWR with higher equity
   - **"Deployed Capital" sparkline** — per-day deployment visualization (stretch; shows cash-vs-positions ratio over time)

## Correctness Properties

*Properties are invariants that should hold across all valid executions.*

### Property 1: Equity curve additivity

*For any* partition of Tradable_Accounts into two disjoint subsets A and B, the sum of their per-day equity curves *shall equal* the equity curve for their union, to within floating-point tolerance ($0.01). Internal-transfer pairs that cross subset boundaries *shall* contribute to the cross-subset sum but cancel in the household union.

### Property 2: TWR and IRR converge to the same value when no cash flows

*For any* period where `Σ external_cash_flows = 0`, TWR *shall equal* IRR to within 1e-6 absolute tolerance. (They're mathematically equivalent when capital is stable.)

### Property 3: TWR annualization consistency

*For any* period of `N >= 252` trading days, `(1 + TWR_annualized)^(N/252) − 1` *shall equal* `TWR` (the period-cumulative value) to within 1e-6.

### Property 4: Active Return nonnegativity of denominator

*For any* valid Average_Deployed_Capital, the denominator *shall be* >= 0. (Cost basis is absolute; negative cost basis would be a data error.)

### Property 5: Benchmark chart normalization

*For any* Portfolio_Equity_Curve and Benchmark_Series both starting at non-zero values, the percent-normalized values on day 0 *shall be* 100.0 to within 1e-6 for both series.

### Property 6: Opening balance additivity

*For any* account whose `opening_balance = B` at `opening_date = D`, the equity on day D *shall equal* `B + cash_flows_on_D + unrealized_pnl_on_D`. Opening balance anchors the start of the series; prior days have equity 0 for that account.

### Property 7: External cash flow classification

*For any* row in `cash_flows`, its inclusion as an External_Cash_Flow for IRR purposes *shall be* determined ONLY by its `type`. The classification is deterministic: `DEPOSIT`, `WITHDRAWAL`, `ROLLOVER`, `ROTH_CONVERSION`, `CONTRIBUTION` are external; all other types are not.

### Property 8: Internal transfer neutrality at household scope

*For any* INTERNAL_TRANSFER pair (a, b) where both sides have their `account` in the scope, `a.amount + b.amount` *shall equal* zero to within $0.005. Therefore the pair contributes zero to the equity curve at the household level (Phase 11 Property 2 inherited).

### Property 9: Active Return denominator exclusion completeness

*For any* valid period, the sum of money-market-fund cost basis on any day *shall* NOT contribute to `Deployed_Capital` for that day. The MMF filter is strict — symbols matching the configured MMF set are always excluded regardless of other fields.

### Property 10: Metric null propagation

*For any* metric that receives a null input (e.g., null equity curve, null cash-flow stream), the metric *shall return* null — never crash, never emit NaN or Infinity. Null is the explicit "cannot compute" signal, consistent with Phase 4 and Phase 10 conventions.
