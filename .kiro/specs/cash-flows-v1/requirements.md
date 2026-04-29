# Requirements Document: Cash Flows V1 (Phase 11)

## Introduction

Phase 11 is the **foundation** of a three-phase push (11 → 12 → 13) to correctly model capital deployment in TradeLab. Today the app only tracks *trades*, which means every percent-return metric uses cumulative P&L as its denominator — producing numbers like "1,604% portfolio return" that are mathematically correct but misleading. The real cause is that the app has no idea how much money was actually deployed at any point in time, because it doesn't know about deposits, withdrawals, or inter-account transfers.

Phase 11 ingests and displays cash flows from Fidelity CSVs. It does **not** change any Analytics numbers. That rewrite happens in Phase 12, which depends on this foundation. Phase 11's deliverables are:

- A new `cash_flows` SQLite table with matched-pair detection for internal transfers
- Extended Fidelity importer that routes the cash-flow action patterns (14 distinct types identified from the real user CSV) into `cash_flows` instead of being silently skipped
- A new fifth top-level view — **Cash Flows** — showing deposits, withdrawals, transfers, dividends, interest, fees, and tax withholdings filterable by account, type, and period
- Documentation — architecture notes, import-pattern registry, known limitations
- Zero change to trades, positions, Analytics, Benchmark, or What-If

Phase 11 ships alone and is valuable on its own — the user can finally see their cash-flow history in one place, which today requires opening the raw Fidelity CSV.

## Definitions

- **Cash_Flow** — a row in the new `cash_flows` table representing a cash movement that is NOT a trade. Types include deposit, withdrawal, internal transfer (pair), dividend, interest, reinvestment, fee, tax withholding, return of capital, contribution, rollover, conversion.
- **Action_Pattern** — a Fidelity `Action` column string that the importer recognizes (e.g., `DIRECT DEPOSIT …`, `TRANSFERRED FROM VS …`, `DIVIDEND RECEIVED …`). The importer's pattern registry maps regex → (Cash_Flow type, sign convention, notes).
- **Internal_Transfer_Pair** — two cash-flow rows with equal absolute amount, opposite sign, same date, and account numbers that appear in each other's `Action` string (e.g., `TRANSFERRED FROM VS X93-763419-1` in account `X94593847` pairs with `TRANSFERRED TO VS X94-593847-1` in account `X93763419`). The importer links them via `paired_flow_id`.
- **Cash_Flow_Type** — one of: `DEPOSIT`, `WITHDRAWAL`, `INTERNAL_TRANSFER`, `DIVIDEND`, `INTEREST`, `REINVESTMENT`, `FEE`, `TAX_WITHHOLDING`, `RETURN_OF_CAPITAL`, `CONTRIBUTION`, `ROLLOVER`, `ROTH_CONVERSION`, `OTHER`.
- **Cash_Flow_View** — new fifth top-level view (`#cashflow-wrap`) alongside Table, Calendar, Analytics, What-If. Displays `cash_flows` rows with per-type styling, account filter, period filter, and internal-transfer collapse toggle.
- **Dividend_Reinvestment_Pair** — a `DIVIDEND RECEIVED X (SPAXX)` row immediately followed (same date, same account, same absolute amount) by a `REINVESTMENT X (SPAXX)` row. The two net to zero cash but represent a real dividend. The importer stores both rows with `paired_flow_id` linking them; the Cash Flows view collapses the pair by default to show only the dividend.
- **External_Account** — a flag (`accounts.is_external`) that marks accounts whose cash flows should be ingested for visibility but not counted toward the user's equity calculations in Phase 12. V1 defaults: employer 401(k) plan accounts (matching `401(K) PLAN`) are external because their row schema differs enough to warrant deferral.
- **Cash_Flow_Source** — the CSV file that produced the row, used for re-import deduplication and troubleshooting.

## Requirements

### Requirement 1: `cash_flows` schema

**User Story:** As a developer, I want a dedicated SQLite table for cash flows, so that deposits, withdrawals, and transfers have a permanent first-class home separate from `trades`.

#### Acceptance Criteria

1. WHEN `init_db()` runs THEN a `cash_flows` table SHALL exist with these columns:
   - `id INTEGER PRIMARY KEY`
   - `date TEXT NOT NULL` — ISO 8601, same format as `trades.date`
   - `account TEXT NOT NULL` — matches `trades.account` / `positions.account`
   - `brokerage TEXT NOT NULL` — matches `trades.brokerage` / `positions.brokerage`
   - `type TEXT NOT NULL` — one of the Cash_Flow_Type enum values
   - `amount REAL NOT NULL` — signed: positive = money into the account, negative = money out
   - `symbol TEXT` — NULL for most types; populated for dividends, reinvestments, interest-from-symbol
   - `description TEXT` — the raw Fidelity `Description` + `Action` text for audit
   - `counterparty_account TEXT` — for internal transfers, the account on the other side of the pair
   - `paired_flow_id INTEGER` — foreign key to the matching row in `cash_flows.id`; NULL when unpaired; used for internal-transfer pairs and dividend-reinvestment pairs
   - `source_file TEXT` — origin CSV filename
   - `import_hash TEXT UNIQUE NOT NULL` — SHA-256 of key fields for dedup
   - `raw_action TEXT` — the raw Fidelity `Action` cell, preserved verbatim
   - `created_at TEXT NOT NULL` — import timestamp
2. WHEN the table is created THEN these indices SHALL be created for query performance:
   - `CREATE INDEX idx_cf_account ON cash_flows(account, brokerage)`
   - `CREATE INDEX idx_cf_date ON cash_flows(date)`
   - `CREATE INDEX idx_cf_type ON cash_flows(type)`
3. WHEN the migration runs on an existing database THEN it SHALL use `CREATE TABLE IF NOT EXISTS` so re-running is idempotent.
4. WHEN a row has `paired_flow_id` set THEN the corresponding paired row SHALL also reference back (both rows point at each other, forming a closed loop).
5. WHEN the migration runs THEN no existing `trades`, `positions`, `position_trades`, `daily_prices`, `day_notes`, or `attachments` table SHALL be touched.

### Requirement 2: `accounts` metadata table

**User Story:** As a user, I want to tag some accounts as "external" (like the 401k plan) so future phases can exclude them from my core trading equity analysis.

#### Acceptance Criteria

1. WHEN `init_db()` runs THEN an `accounts` table SHALL exist with:
   - `account TEXT NOT NULL`
   - `brokerage TEXT NOT NULL`
   - `is_external INTEGER NOT NULL DEFAULT 0` — 1 means exclude from equity/return analysis
   - `display_name TEXT` — optional override; falls back to `account_nicknames.json` then to the raw `account`
   - `notes TEXT`
   - `PRIMARY KEY (account, brokerage)`
2. WHEN a new account first appears during cash-flow or trade import THEN an `accounts` row SHALL be created with `is_external = 0` by default.
3. WHEN a Fidelity account whose name matches `401(K) PLAN` (e.g. `EMPLOYER 401(K) PLAN`) is first seen THEN its row SHALL be created with `is_external = 1`.
4. WHEN the user edits `accounts.is_external` THEN the edit SHALL persist across `rebuild_positions()` runs (the existing `pending_edits.json` pattern is NOT used here; the `accounts` table is authoritative).
5. WHEN Phase 11 ships THEN no UI for editing `is_external` is required (can be done via the `/api/db` endpoint or direct SQL for now); Phase 13 adds a proper UI.

### Requirement 3: Fidelity cash-flow action pattern registry

**User Story:** As a developer, I want a declarative table of Fidelity action-string patterns so adding new patterns is a one-line change and the logic stays readable.

#### Acceptance Criteria

1. WHEN the Fidelity importer module loads THEN a module-level `CASH_FLOW_PATTERNS` list SHALL exist where each entry has `{pattern: re.Pattern, cf_type: str, sign_hint: str, notes: str}`.
2. WHEN the importer processes a row that does not match the existing `YOU BOUGHT` / `YOU SOLD` / `REINVESTMENT` trade detection THEN it SHALL walk `CASH_FLOW_PATTERNS` in order and dispatch on the first match.
3. WHEN V1 ships THEN `CASH_FLOW_PATTERNS` SHALL include at minimum these patterns (grouped by Cash_Flow_Type):

   **DEPOSIT** (money in, external):
   - `^DIRECT DEPOSIT .* PAYROLL` — payroll income
   - `^DIRECT DEPOSIT .* P2P` — peer-to-peer transfer in
   - `^DIRECT DEPOSIT SoFi` — SoFi external bank deposit
   - `^DIRECT DEPOSIT .*NFCU` — credit union deposit
   - `^DIRECT DEPOSIT .*Redemption` — credit card rewards
   - `^DIRECT DEPOSIT Bilt Tech` — Bilt verification micro-deposits
   - `^CHECK RECEIVED`

   **WITHDRAWAL** (money out, external):
   - `^DIRECT DEBIT ` — any direct debit (credit card, mortgage, utility autopays)
   - `^WIRE TRANSFER TO BANK`

   **INTERNAL_TRANSFER**:
   - `^TRANSFERRED FROM VS ` — incoming from another of your Fidelity accounts
   - `^TRANSFERRED TO VS ` — outgoing to another of your Fidelity accounts
   - `^OTHER DEBIT transfer to Fidelity Crypto` — crypto account outgoing
   - `^OTHER CREDIT transfer from Fidelity Crypto` — crypto account incoming
   - `^Transfer in from brokerage a/c` — crypto-side incoming (Fidelity Crypto® rows)
   - `^Transfer out to brokerage a/c` — crypto-side outgoing
   - `^TRANSFERRED FROM TO BROKERAGE OPTION` — BrokerageLink transfers

   **DIVIDEND**:
   - `^DIVIDEND RECEIVED `

   **INTEREST**:
   - `^INTEREST EARNED `

   **REINVESTMENT**:
   - `^REINVESTMENT ` (without the `YOU BOUGHT` prefix — dividend reinvestments only)

   **FEE**:
   - `^FOREIGN TAX PAID`
   - `^TAX WITHHELD `

   **TAX_WITHHOLDING**:
   - `^JOURNALED RSU ` — RSU vesting tax withholdings

   **RETURN_OF_CAPITAL**:
   - `^RETURN OF CAPITAL ` — classified as DIVIDEND per Req 5 simplification; registry keeps the pattern tagged RETURN_OF_CAPITAL but the row is stored with `type='DIVIDEND'` and the raw action preserved in `description`

   **CONTRIBUTION**:
   - `^CASH CONTRIBUTION `
   - `^CO CONTR ` — HSA employer contribution
   - `^PARTIC CONTR ` — HSA participant contribution
   - `^PART CONTRIB ` — variant spelling

   **ROLLOVER**:
   - `^ROLLOVER CASH `

   **ROTH_CONVERSION**:
   - `^CONV TO ROTH `
   - `^ROTH CONVERSION `

4. WHEN a row's `Action` does not match any pattern AND is not a trade THEN it SHALL be logged to `import_log.txt` with the full row text and `cf_type='UNKNOWN'`, AND the row SHALL be skipped (not stored).
5. WHEN the registry is updated with a new pattern THEN no other importer code SHALL need to change.
6. WHEN the importer encounters an account whose name matches `401(K) PLAN` THEN every row from that account SHALL be skipped (regardless of action pattern), with a single summary line written to `import_log.txt` (`"Skipped N rows from <Account> — external account"`). Per Req 2.3 the account still gets an `accounts` row with `is_external=1`.
7. WHEN the importer encounters a `MERGER MER ` pattern THEN the row SHALL be skipped with a per-row entry in `import_log.txt` (`"Skipped merger/corporate-action row — not supported in V1"`). These will be handled in a future phase.

### Requirement 4: Matched-pair detection — internal transfers

**User Story:** As a user, I want transfers between my own Fidelity accounts to be identifiable as round-trips, so my future equity analysis doesn't double-count them.

#### Acceptance Criteria

1. WHEN the importer processes an `INTERNAL_TRANSFER` row THEN it SHALL attempt to find its matching partner using this algorithm:
   - Extract the counterparty account number from the `Action` text (regex `VS ([X0-9-]+)` or `Fidelity Crypto`)
   - Search other rows in the same import batch with: same date, absolute amount equal to within $0.005, and the current row's account number referenced in the partner's `Action` text (bidirectional match)
2. WHEN a matching partner is found THEN both rows SHALL be INSERTed and then UPDATEd to reference each other's `id` via `paired_flow_id`, AND `counterparty_account` SHALL be populated on both rows.
3. WHEN no matching partner is found within the same import batch THEN the row SHALL still be stored with `paired_flow_id = NULL`, AND `import_log.txt` SHALL receive a warning (`"Unpaired internal transfer: {date} {account} {amount} — check next import"`).
4. WHEN a subsequent import contains the other half of an unpaired transfer from a previous import THEN the pair SHALL be linked retroactively (query existing rows for `paired_flow_id IS NULL AND type='INTERNAL_TRANSFER'` within ±3 days of the new row, match on amount + account direction).
5. WHEN two rows match on everything except sign (both positive or both negative) THEN they SHALL NOT be paired (pair invariant: one positive, one negative).
6. WHEN the Fidelity Crypto account (`3181960233`) appears THEN its cross-account pair logic uses the textual cue `transfer to Fidelity Crypto` ↔ `Transfer in from brokerage a/c` rather than account-number matching, because the Fidelity Crypto rows don't carry a `VS X94-...` string. The matcher MUST handle both the account-number-based pair (Joint WROS ↔ Cash Management) and the text-cue-based pair (any brokerage ↔ Fidelity Crypto) cases.

### Requirement 5: Matched-pair detection — dividend reinvestments

**User Story:** As a user, I want dividend reinvestments in money-market funds (SPAXX, FDRXX) to show as a single dividend event, not as a duplicate pair of `DIVIDEND RECEIVED` + `REINVESTMENT` that confuses the Cash Flows view.

#### Acceptance Criteria

1. WHEN the importer encounters a `REINVESTMENT` row THEN it SHALL look backward in the same-file batch for a matching `DIVIDEND RECEIVED` with the same date, same account, same symbol, and opposite-sign amount of equal absolute value.
2. WHEN the match is found THEN both rows SHALL be stored AND linked via `paired_flow_id`, AND the `REINVESTMENT` row's `type` field SHALL be `'REINVESTMENT'` (not silently dropped).
3. WHEN the Cash Flows view renders a `REINVESTMENT` row that has a populated `paired_flow_id` THEN the row SHALL be hidden by default (collapsed under its dividend partner), WITH a toggle to reveal paired reinvestments.
4. WHEN a `REINVESTMENT` row has no matching `DIVIDEND RECEIVED` (e.g., the user reinvested but Fidelity didn't emit the dividend row separately) THEN `paired_flow_id` stays NULL and the row shows normally.
5. WHEN the existing Fidelity importer already handled reinvestments as trades (via the `YOU BOUGHT` path) THEN this cash-flow `REINVESTMENT` classification SHALL apply ONLY to dividend reinvestments whose `Action` starts with `REINVESTMENT ` (NOT `YOU BOUGHT REINVESTMENT` or similar). The existing trade-path behavior is untouched.

### Requirement 6: Cash Flows view (fifth top-level tab)

**User Story:** As a user, I want a dedicated view to see my cash-flow history — deposits, withdrawals, transfers, dividends — filterable by account and period, so I can answer "where did my money move last month?"

#### Acceptance Criteria

1. WHEN the dashboard loads THEN the view toggle SHALL contain five buttons in order: Table, Calendar, Analytics, What-If, Cash Flows.
2. WHEN the user clicks Cash Flows THEN `#cashflow-wrap` SHALL become visible AND all other view containers SHALL be hidden.
3. WHEN the Cash Flows view renders THEN it SHALL include:
   - A filter bar at the top: account dropdown (defaults to "All"), type checkboxes (DEPOSIT, WITHDRAWAL, INTERNAL_TRANSFER, DIVIDEND, INTEREST, FEE, TAX_WITHHOLDING, CONTRIBUTION, other), internal-transfer collapse toggle, reinvestment-collapse toggle, period filter (reuses the global `resolvePeriodBounds()`)
   - A summary bar showing: `Total In` (sum of positive amounts for visible rows), `Total Out` (sum of negative amounts), `Net`, `Count`
   - A chronological list of cash-flow rows: Date | Type badge | Account | Description | Amount (right-aligned, colored by sign)
4. WHEN the internal-transfer collapse toggle is ON (default) THEN paired INTERNAL_TRANSFER rows SHALL render as a single row styled distinctively (e.g., grey with a ⇄ icon), showing both account names, and the effective household net amount (zero).
5. WHEN the reinvestment-collapse toggle is ON (default) THEN paired `DIVIDEND` + `REINVESTMENT` rows SHALL render as a single DIVIDEND row (the REINVESTMENT row hidden).
6. WHEN the account filter is set to a specific account AND the internal-transfer collapse toggle is ON THEN internal transfers SHALL show the single-account-impact view (i.e., render the visible side, since the pair only has one side within the filter).
7. WHEN a row has a `source_file` populated THEN hovering the row SHALL show a tooltip with the source filename.
8. WHEN no cash flows exist OR the filter produces zero rows THEN a friendly empty-state message SHALL render (`"No cash flows match the current filter"` or `"No cash flows imported yet — re-import a Fidelity CSV"`).
9. WHEN the global period filter or account filter changes THEN the Cash Flows view SHALL re-render automatically (wired into `applyFilters()`).
10. WHEN the viewport is <720px wide THEN the cash-flows table SHALL become horizontally scrollable within its container.

### Requirement 7: Cash Flows — per-day Day Exploration section

**User Story:** As a user, I want to see any cash flows on a specific day when I'm in Day Exploration, so I have the full picture of what happened that day.

#### Acceptance Criteria

1. WHEN the user opens Day Exploration for a date AND the date has any `cash_flows` rows THEN a new section `#day-detail-cashflows` SHALL render between the symbols section and the Day_Note_Panel (or at the bottom if Day_Note is absent).
2. WHEN there are no cash flows on that date THEN the section SHALL be hidden (no empty placeholder).
3. WHEN the section renders THEN it SHALL show each cash flow as a compact row: Type badge | Account nickname | Amount | Description (truncated).
4. WHEN a cash flow row is clicked THEN it SHALL deep-link into the Cash Flows view with the relevant date-scoped filter (stretch goal — OK to defer to Phase 12 if tight on scope).
5. WHEN Day Exploration is closed THEN the section SHALL be removed from the DOM along with the rest of the panel.

### Requirement 8: Import integration + dedup

**User Story:** As a developer, I want cash-flow import to piggyback on the existing unified import pipeline so there's no new import command to remember and re-imports are idempotent.

#### Acceptance Criteria

1. WHEN `python import_daily.py <csv>` runs on a Fidelity CSV THEN the existing `import_fidelity_all()` / `import_fidelity()` function SHALL additionally route non-trade rows through `import_cash_flows()`.
2. WHEN the same Fidelity CSV is re-imported THEN each cash-flow row's `import_hash` (SHA-256 of `date|account|brokerage|type|amount|symbol|raw_action|source_file`) SHALL be checked against the existing `cash_flows.import_hash` unique constraint and duplicate rows SHALL be skipped silently.
3. WHEN duplicate detection encounters a genuine duplicate row (two identical cash flows on the same day with the same action pattern, e.g., two separate `$3,000 P2P deposits`) THEN an occurrence-count suffix SHALL be appended to `import_hash` (`_2`, `_3`, ...) to preserve both rows — mirrors the occurrence-counting pattern from the `trades` importer.
4. WHEN the import completes THEN the existing `import_status.json` SHALL gain a `cash_flows` key with `{total_rows, deposits, withdrawals, transfers, dividends, interest, fees, skipped}` counts alongside the existing trade counts.
5. WHEN a CSV contains both trades AND cash flows (mixed rows per Fidelity's real export format) THEN both SHALL be ingested in the same run; trade classification happens FIRST, then cash-flow classification is the fallback. Ordering invariant: a `YOU BOUGHT` row must never land in `cash_flows`.
6. WHEN the importer encounters a parse error on a single row (malformed date, non-numeric amount, etc.) THEN it SHALL log the error with the raw row text, skip that row, and continue processing the rest of the file. No import SHALL abort on a single bad row.
7. WHEN the importer is invoked in `--auto` mode THEN any unpaired internal-transfer warnings SHALL be written to `import_log.txt` but NOT prompt interactively. In non-auto mode, the warnings are logged the same way (no interactive prompt in V1).

### Requirement 9: Re-import existing historical CSVs

**User Story:** As a user, I want to re-run imports against my archived Fidelity CSVs and have them backfill cash flows without losing or duplicating my existing trade data.

#### Acceptance Criteria

1. WHEN the user re-runs an import on an already-imported CSV THEN trades SHALL not be double-inserted (existing `trades.import_hash` constraint handles this), AND cash flows SHALL be inserted for the first time (new `cash_flows.import_hash` constraint).
2. WHEN the import runs THEN the post-import pipeline SHALL skip `rebuild_positions()` if no new trades were inserted (optimization — cash-flow-only imports don't need a position rebuild). The existing `rebuild_positions()` call remains gated on the trade inserted count.
3. WHEN `generate_data_js()` runs THEN the cash-flow data SHALL NOT be bundled into `data.js` — Phase 11's Cash Flows view fetches via a new API endpoint on-demand. Rationale: `data.js` is already on the large side; cash flows are a few thousand rows per year and can be fetched lazily.

### Requirement 10: New API endpoint — `GET /api/cash-flows`

**User Story:** As a developer, I want a REST endpoint to query cash flows by account and date range so the frontend can load them on Cash Flows view entry without bloating `data.js`.

#### Acceptance Criteria

1. WHEN `GET /api/cash-flows` is requested with optional query params `from=YYYY-MM-DD`, `to=YYYY-MM-DD`, `account=<account>`, `brokerage=<brokerage>`, `types=<comma-separated>` THEN the server SHALL return `{rows: [...], total: N}` as JSON.
2. WHEN no params are supplied THEN all cash flows SHALL be returned (sorted by date DESC).
3. WHEN `types=` is populated THEN only rows whose `type` is in the list SHALL be returned.
4. WHEN any param is malformed (bad date format, unknown account) THEN HTTP 400 SHALL be returned with a descriptive error.
5. WHEN the SQL query executes THEN the existing `daily_prices` query pattern SHALL be reused for consistency — prepared statements, parameterized inputs, no string concatenation.
6. WHEN a cash-flow row has `paired_flow_id` set THEN the JSON response SHALL include the paired row's summary under a `paired_flow: {id, date, account, amount}` field for frontend convenience (collapse-rendering needs no second fetch).
7. WHEN the response is large (>1000 rows) THEN the endpoint SHALL still respond in a single payload in V1 — pagination is Phase 13 if needed.

### Requirement 11: Documentation updates

**User Story:** As a user and future developer, I want the cash-flow system documented in the standard places so behavior is traceable and architecture decisions are recorded.

#### Acceptance Criteria

1. WHEN Phase 11 ships THEN `docs/ARCHITECTURE.md` SHALL gain a "Cash Flows (Phase 11)" section covering the schema, the pattern registry, matched-pair detection, and the import pipeline integration point.
2. WHEN Phase 11 ships THEN `docs/CHANGELOG.md` SHALL gain a Phase 11 entry.
3. WHEN Phase 11 ships THEN `docs/HANDOFF.md` SHALL note that cash-flow coverage is Fidelity-only in V1, that the 401(k) account is excluded, and that Analytics/Benchmark numbers are still pre-Phase-12 (so current percent-return metrics remain caveated).
4. WHEN Phase 11 ships THEN `docs/BACKLOG.md` SHALL gain entries for:
   - **Robinhood cash-flow import** — current Robinhood CSV parsing skips non-trade rows
   - **TradesViz cash-flow import** — TradesViz exports are trade-only so this may be unnecessary
   - **401(k) plan row support** — the employer plan's different row schema
   - **Corporate actions** — merger/acquisition handling
   - **Return-of-Capital cost-basis adjustment** — tax-accurate ROC impact
   - **Proper ROTH conversion / rollover tax accounting**
   - **Deposit/withdrawal calendar indicators** (Phase 13)
   - **Manual cash-flow entry UI** (Phase 13)
5. WHEN Phase 11 ships THEN `docs/KNOWN_ISSUES.md` SHALL note under a "Cash Flows" heading: Robinhood-only trades still lack cash flows, 401(k) account is excluded, corporate actions are skipped, ROC is classified as dividend.

### Requirement 12: Cross-device + project-conventions compliance

**User Story:** As a user, I need the Cash Flows view to render correctly on both Windows Chrome and macOS Chrome at wide and narrow viewports.

#### Acceptance Criteria

1. WHEN any Cash Flows UI renders THEN no SVG presentation attribute shall contain `var(--...)` — hex literals only.
2. WHEN the Cash Flows filter bar uses flex layout THEN it SHALL have at most one `margin-left: auto` per flex container.
3. WHEN the viewport is ≥1440px wide THEN the Cash Flows table SHALL fit without horizontal scroll for up to 7 visible columns.
4. WHEN the viewport is <720px wide THEN the table wrapper SHALL scroll horizontally and the filter bar SHALL `flex-wrap: wrap`.
5. WHEN Phase 11 is committed THEN `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` SHALL return zero matches.
6. WHEN Phase 11 ships THEN zero new Python dependencies and zero new frontend dependencies SHALL be added. Everything uses stdlib (`re`, `csv`, `sqlite3`, `hashlib`, `json`).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system.*

### Property 1: Pair symmetry

*For any* row with `paired_flow_id = P` in `cash_flows`, *the row with `id = P`* SHALL *also have* `paired_flow_id` pointing back at the first row's id. Pairs are symmetric and closed.

### Property 2: Internal-transfer zero-sum at household level

*For any* INTERNAL_TRANSFER_Pair `(a, b)` *where both rows are present*, `a.amount + b.amount` SHALL *equal* `0` to within floating-point tolerance of $0.005. This is the invariant that lets Phase 12 sum across accounts without double-counting.

### Property 3: Dividend-reinvestment zero-sum

*For any* Dividend_Reinvestment_Pair `(d, r)`, `d.amount + r.amount` SHALL *equal* `0` to within $0.005. The dividend adds cash, the reinvestment removes the same cash to buy shares.

### Property 4: Hash uniqueness + occurrence counting

*For any* two distinct cash-flow rows THEN `cash_flows.import_hash` SHALL *be distinct*. If two rows would otherwise hash to the same value (true duplicates of the same event in one import batch, e.g., two identical $3,000 P2P deposits on the same day), the second occurrence SHALL get a `_2`, `_3`... suffix appended BEFORE insertion.

### Property 5: Trade-before-cash-flow classification

*For any* Fidelity CSV row matched by BOTH a trade regex AND a cash-flow regex, *the trade classification* SHALL *always win*. This is enforced by running trade detection first in the importer. Specifically, a `YOU BOUGHT REINVESTMENT` row is a trade (buys shares), a bare `REINVESTMENT` row is a cash-flow reinvestment (money-market sweep).

### Property 6: No trade is ever in `cash_flows`, no cash-flow is ever in `trades`

*For any* row in `trades`, *its action-column text* SHALL *never match* a cash-flow-only pattern (`DIVIDEND RECEIVED`, `TRANSFERRED FROM VS`, etc.). *For any* row in `cash_flows`, *its `raw_action`* SHALL *never match* `YOU BOUGHT|YOU SOLD|YOU BOUGHT ASSIGNED PUTS|YOU BOUGHT OPENING TRANSACTION|YOU SOLD OPENING TRANSACTION|YOU SOLD CLOSING TRANSACTION`.

### Property 7: Idempotent re-import

*For any* N ≥ 1, running `python import_daily.py <csv>` N times on the same Fidelity CSV *SHALL produce the same terminal state* in `trades` and `cash_flows`. Row counts after the Nth import equal row counts after the 1st import.

### Property 8: Employer 401(k) isolation

*For any* import of a CSV containing rows whose account matches `401(K) PLAN`, *zero rows from that account* SHALL *land in `cash_flows`*, AND its `accounts` row SHALL *have* `is_external = 1`.

### Property 9: Cash Flows view never shows trades

*For any* state of the database, the Cash Flows view's API fetch (`GET /api/cash-flows`) SHALL *only return rows from* `cash_flows`. Trades SHALL *never appear* in the Cash Flows view regardless of filter combination.
