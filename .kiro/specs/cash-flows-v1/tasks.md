# Implementation Plan: Cash Flows V1 (Phase 11)

## Overview

Phase 11 adds cash-flow ingestion and display without changing a single Analytics number. Four parts:

- **Part A — Schema + backend parsing** adds `cash_flows` and `accounts` tables, the pattern registry, pair detection, importer integration, and the new `GET /api/cash-flows` endpoint.
- **Part B — Cash Flows view** adds the fifth top-level tab, filter bar, table, summary, and pair collapsing UX.
- **Part C — Day Exploration integration** adds the per-day cash-flow section inside the Day Exploration panel.
- **Part D — Documentation + final checkpoint** updates all the docs and runs the final cross-device validation.

Zero new dependencies. Zero Analytics change. Python stdlib only (`re`, `csv`, `sqlite3`, `hashlib`, `json`, `datetime`, `collections`, `urllib.parse`).

## Tasks

### Part A — Schema + backend parsing

- [x] 1. Add `cash_flows` + `accounts` tables to `src/db.py` SCHEMA
  - Append both `CREATE TABLE IF NOT EXISTS` statements per design §1
  - Add the three indices: `idx_cf_account`, `idx_cf_date`, `idx_cf_type`
  - Verify `PRAGMA table_info(cash_flows)` returns the expected columns after `init_db()` runs
  - Zero change to existing table DDL
  - _Requirements: 1.1, 1.2, 1.3, 1.5, 2.1_

- [x] 2. Add `_upsert_account()` helper to `src/importers/common.py`
  - Signature: `update_or_create_account(conn, account, brokerage, is_external=0, display_name=None)`
  - Uses `INSERT ... ON CONFLICT(account, brokerage) DO UPDATE` to respect existing `is_external` flag if already set
  - When `is_external` is explicitly passed, it overrides
  - _Requirements: 2.1, 2.2, 2.3, 2.4_

- [x] 3. Add `CASH_FLOW_PATTERNS` registry + skip patterns to `src/importers/fidelity.py`
  - Module-level list of `(compiled_regex, cf_type, sign_hint, notes)` tuples per design §2
  - Add `EXTERNAL_ACCOUNT_PATTERNS` list with `401(K) PLAN` pattern (matches any employer 401(k) plan)
  - Add `SKIP_ACTION_PATTERNS` list with the `MERGER MER ` pattern
  - Compile regexes once at module load
  - _Requirements: 3.1, 3.3, 3.6, 3.7_

- [x] 4. Add `_classify_cash_flow_row(action)` helper in `src/importers/fidelity.py`
  - Walk `CASH_FLOW_PATTERNS` in order, return `(cf_type, sign_hint, notes)` on first match, else `None`
  - _Requirements: 3.2, 3.5_

- [x] 5. Add `_parse_amount()` and `_compute_cf_hash()` helpers in `src/importers/fidelity.py`
  - `_parse_amount`: handles commas, parens-for-negative, empty strings, returns `float` or `None`
  - `_compute_cf_hash`: stable SHA-256 of `date|account|type|amount|symbol|raw_action|source_file`
  - _Requirements: 8.2, 8.3_

- [x] 6. Implement `_detect_all_pairs(classified_rows)` per design §4
  - Build buckets keyed by `(date, abs(amount))` for INTERNAL_TRANSFER pairs
  - Walk buckets, match positive-negative pairs via `_transfers_reference_each_other()`
  - Build separate buckets keyed by `(date, account, symbol, abs(amount))` for dividend-reinvestment pairs
  - Return `{row_idx: partner_idx}` dict with symmetric entries
  - _Requirements: 4.1, 4.2, 4.5, 4.6, 5.1, 5.2_

- [x] 7. Implement `_transfers_reference_each_other(pos_cf, neg_cf)` + helpers
  - `_extract_vs_account(action)`: regex to pull `X##-######-#` from `Action` text
  - `_normalize_vs_acct(s)`: strip dashes/non-digits, return normalized key
  - Handle VS-pattern match + Fidelity Crypto text-cue match
  - _Requirements: 4.1, 4.6_

- [x] 8. Implement `import_cash_flows(conn, rows, source_file, log_fp)` orchestrator
  - Phase 1: classify each row via pattern registry (skip external, skip merger)
  - Phase 2: detect pairs via `_detect_all_pairs()`
  - Phase 3: insert with hash-based dedup + occurrence counting (`_2`, `_3` suffixes on hash collision)
  - Phase 4: UPDATE paired_flow_id and counterparty_account for paired rows
  - Phase 5: upsert accounts table rows for every seen account (external=1 for any matching 401(K) PLAN)
  - Return stats dict with all per-type counts
  - _Requirements: 3.4, 4.2, 4.3, 4.5, 5.3, 8.1, 8.2, 8.3_

- [x] 9. Wire `import_cash_flows()` into `import_fidelity_all()`
  - After existing `import_fidelity()` call, filter `rows` to non-trade rows (extract `_is_trade_row()` helper if needed)
  - Open `import_log.txt` in append mode for cash-flow logging
  - Call `import_cash_flows(conn, non_trade_rows, source_file, log_fp)` before `conn.commit()`
  - Return `{'trades': trade_stats, 'cash_flows': cf_stats}`
  - _Requirements: 8.1, 8.5_

- [x] 10. Extend `write_import_status()` to include cash_flows counts
  - Stats dict from `import_cash_flows()` gets written to `import_status.json` under a `cash_flows` key
  - Preserves existing `trades` key and structure
  - Format per design §Data Models
  - _Requirements: 8.4_

- [x] 11. Handle edge case: import skips `rebuild_positions()` when no new trades inserted
  - Check `trade_stats['inserted'] > 0` before calling `rebuild_positions()` + `generate_data_js()`
  - Cash-flow-only imports (re-import of already-imported CSVs) skip the expensive rebuild
  - Re-imports that insert new cash flows but zero new trades still get the import_status.json update
  - _Requirements: 9.1, 9.2_

- [x] 12. Implement `_api_cash_flows_list()` in `server.py`
  - Parse query string params: from, to, account, brokerage, types
  - Validate date format with existing `_DATE_RE` regex
  - Build SQL with parameterized inputs (no string concat)
  - Hydrate paired_flow summary in one extra query for all paired_flow_ids in the result
  - Return `{rows: [...], total: N}` JSON
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7_

- [x] 13. Wire `/api/cash-flows` route in `server.py` do_GET dispatch
  - Add dispatch alongside existing `/api/history`, `/api/day-note`, etc.
  - CORS headers + JSON content-type (existing `_send_json` helper covers both)
  - _Requirements: 10.1_

- [x] 14. Extend `_EXECUTE_ALLOW` regex in `server.py`
  - Allow `UPDATE accounts SET is_external|display_name|notes` for future UI (Phase 13)
  - No immediate frontend use; ready for when we need it
  - _Requirements: 2.5_

- [x] 15. Part A checkpoint — manual smoke test
  - Copy `account_nicknames.json` aside; delete `trades.db` (or use a fresh test DB)
  - Run `python import_daily.py <path-to-fidelity-csv>`
  - `sqlite3 trades.db 'SELECT COUNT(*) FROM cash_flows'` — expect ~280 rows for the user's sample CSV
  - `sqlite3 trades.db 'SELECT type, COUNT(*) FROM cash_flows GROUP BY type ORDER BY 2 DESC'`
  - `sqlite3 trades.db 'SELECT COUNT(*) FROM cash_flows WHERE paired_flow_id IS NOT NULL'` — expect ~2x the transfer + reinvestment pair counts (both rows of each pair counted)
  - `sqlite3 trades.db "SELECT * FROM accounts WHERE is_external = 1"` — expect 1 row for the employer 401(k) plan
  - `tail -50 import_log.txt` — expect skipped-external line + per-row merger skips, zero UNKNOWN entries for the user's real CSV
  - Re-run the same import — expect zero new rows (idempotency per Property 7)
  - `curl http://localhost:8765/api/cash-flows?from=2026-03-01&to=2026-03-31 | head -c 500` — expect JSON with `rows` array
  - Run `getDiagnostics` on `src/db.py`, `src/importers/fidelity.py`, `src/importers/common.py`, `server.py` — zero errors
  - _Requirements: 1, 2, 3, 4, 5, 7, 8, 9, 10; Properties 1, 2, 3, 4, 5, 6, 7, 8_

### Part B — Cash Flows view

- [x] 16. Add 5th view-toggle button `#btn-cashflow-view` to dashboard HTML
  - Insert after `#btn-whatif-view` per design §9
  - Match existing `.view-btn` styling; no new CSS required
  - _Requirements: 6.1_

- [x] 17. Add `#cashflow-wrap` scaffold HTML per design §7
  - Filter bar: account select, type checkboxes, two collapse toggles, period label
  - Summary bar: Total In / Total Out / Net / Count
  - Table: Date | Type | Account | Symbol | Description | Amount (right-aligned)
  - Horizontal-scroll wrapper for narrow viewports
  - _Requirements: 6.2, 6.3, 12.4_

- [x] 18. Add Cash Flows CSS per design §7
  - `.cashflow-wrap`, `.cashflow-controls`, `.cashflow-type-filter`, `#cashflow-table`, `#cashflow-summary`, `.cf-badge-*` type classes
  - Hex literals only; no `var()` in any SVG or color attribute
  - `@media (max-width: 720px)` breakpoint for table scroll + filter wrap
  - _Requirements: 6.3, 6.10, 12.1, 12.3, 12.4_

- [x] 19. Implement `fetchCashFlows(bounds, account)` helper
  - Build URL with period bounds + optional account filter
  - Fetch + parse JSON, store in module-scope `_cashFlowRows`
  - Error handling: banner with Retry button on fetch failure
  - _Requirements: 6.9, 10.1_

- [x] 20. Implement `renderCashFlowView()` orchestrator
  - Resolve period via `resolvePeriodBounds()`
  - Read account filter select
  - Call `fetchCashFlows()`, then `renderCashFlowTable()` + `renderCashFlowSummary()`
  - Populate account dropdown from distinct accounts in the result (first render only)
  - _Requirements: 6.2, 6.3, 6.9_

- [x] 21. Implement `collapseInternalTransferPairs(rows)` + `renderCashFlowTable(rows)`
  - For paired INTERNAL_TRANSFER rows, keep only one per pair (dedup by `min(id, paired_flow_id)`)
  - When account filter is active, keep the row matching the filter
  - Style paired rows with `⇄` icon + both account names shown
  - Render each row: Date | Type badge | Account | Symbol | Description | Amount (pos/neg colored)
  - Also handle reinvestment collapse: hide REINVESTMENT rows with paired_flow_id when toggle is ON
  - _Requirements: 5.3, 6.4, 6.5, 6.6, 6.7_

- [x] 22. Implement `renderCashFlowSummary(rows)` per design §7
  - Exclude collapsed internal-transfer pairs from net math
  - Exclude collapsed reinvestments
  - Show Total In (positive sum), Total Out (negative sum), Net, Count
  - Use existing `_fmtDollarPnl()` helper for formatting
  - _Requirements: 6.3_

- [x] 23. Wire filter controls
  - Account select `change` → `renderCashFlowView()`
  - Type checkbox change → re-filter local `_cashFlowRows` and re-render (no re-fetch needed — client-side filter)
  - Collapse toggles → re-render (flip module state flag, call `renderCashFlowTable`)
  - _Requirements: 6.3, 6.4, 6.5_

- [x] 24. Wire view-toggle button + `applyFilters()` branch
  - Click handler: `currentView = 'cashflow'`, `_hideAllViews()`, show `#cashflow-wrap`, call `renderCashFlowView()`
  - Extend `_hideAllViews()` to include `#cashflow-wrap` + `btn-cashflow-view.active` removal
  - Extend `applyFilters()` branch: `else if (currentView === 'cashflow') await renderCashFlowView();`
  - _Requirements: 6.1, 6.2, 6.9_

- [x] 25. Part B checkpoint — browser smoke test
  - Open dashboard; click Cash Flows tab
  - Verify table renders with rows from current period
  - Change period filter — rows update
  - Change account filter — rows filter down to that account
  - Toggle "Collapse internal transfers" off — both halves of transfer pairs appear
  - Toggle "Collapse dividend reinvests" off — paired REINVESTMENT rows appear
  - Check type filter checkboxes (e.g., uncheck WITHDRAWAL) — withdrawal rows hide
  - Verify summary bar numbers update to match visible rows
  - Resize to <720px — table scrolls horizontally, filter bar wraps
  - Verify empty state renders when filter produces zero rows
  - Grep: `grep 'fill="var('` returns zero
  - _Requirements: 6, 12_

### Part C — Day Exploration integration

- [x] 26. Add `#day-detail-cashflows` section to Day Exploration panel HTML
  - Insert between `#day-detail-symbols` and `#day-note-panel`
  - `display:none` by default; unhidden only when rows exist
  - _Requirements: 7.1, 7.2, 7.5_

- [x] 27. Add CSS for `#day-detail-cashflows` rows
  - `.dd-cashflow-row` — compact flex layout: badge | account | amount | description
  - Reuse existing `.cf-badge-*` classes from Part B
  - Hex literals only
  - _Requirements: 7.3, 12.1_

- [x] 28. Implement `populateDayCashFlows(dateStr)` per design §8
  - Fetch `/api/cash-flows?from=<date>&to=<date>` 
  - On empty result: hide section
  - On non-empty: render each row compactly
  - Handle fetch errors silently (hide section, console.warn)
  - _Requirements: 7.1, 7.2, 7.3_

- [x] 29. Wire `populateDayCashFlows()` into `openDayDetail()` flow
  - Call after existing `populateOHLCVHeaders()` call
  - Runs async; doesn't block the panel render
  - _Requirements: 7.1, 7.5_

- [x] 30. Part C checkpoint — smoke test
  - Open Day Exploration for a date known to have cash flows (e.g., 03/31/2026 from the user's CSV — lots of dividends)
  - Verify Cash Flows section renders with ~15 rows
  - Open Day Exploration for a date with no cash flows — section hidden
  - Close panel, open different date — previous section removed from DOM
  - _Requirements: 7_

### Part D — Documentation + final checkpoint

- [x] 31. Update `docs/CHANGELOG.md` with Phase 11 entry
  - Detail the `cash_flows` + `accounts` schema additions
  - List the 14 Fidelity action patterns supported
  - Call out the explicit non-goal: Analytics numbers unchanged
  - Flag the employer 401(k) exclusion as known limitation
  - _Requirements: 11.2_

- [x] 32. Update `docs/ARCHITECTURE.md` with "Cash Flows (Phase 11)" section
  - Cover the `cash_flows` + `accounts` schema
  - Document the pattern registry model
  - Document pair detection for transfers + reinvestments
  - Document the `/api/cash-flows` endpoint contract
  - Note Phase 11 adds NO analytics change; that's Phase 12
  - _Requirements: 11.1_

- [x] 33. Update `docs/HANDOFF.md` with cash-flow operational notes
  - Fidelity-only in V1
  - 401(k) account excluded via `accounts.is_external=1`
  - Analytics + Benchmark numbers still suffer the cumulative-P&L denominator issue (Phase 12)
  - How to re-import historical CSVs to backfill cash flows
  - How to manually flip `accounts.is_external` via `/api/db` endpoint
  - _Requirements: 11.3_

- [x] 34. Update `docs/BACKLOG.md` with follow-on items
  - Robinhood cash-flow import
  - TradesViz cash-flow import (likely unnecessary)
  - 401(k) plan row support
  - Corporate action handling (mergers, splits, spin-offs)
  - ROC cost-basis adjustment
  - Proper ROTH conversion / rollover tax accounting
  - Deposit/withdrawal calendar indicators (Phase 13)
  - Manual cash-flow entry UI (Phase 13)
  - Cross-batch pair retroactive linking (was Req 4.4; deferred)
  - _Requirements: 11.4_

- [x] 35. Update `docs/KNOWN_ISSUES.md` with "Cash Flows" heading
  - List the V1 limitations under an OPEN section
  - _Requirements: 11.5_

- [x] 36. Final checkpoint — full diagnostics + end-to-end
  - `getDiagnostics` clean on all modified files (`src/db.py`, `src/importers/fidelity.py`, `src/importers/common.py`, `server.py`, `dashboard.html`)
  - Cross-device grep: `grep 'fill="var('` and `grep 'stroke="var('` on `dashboard.html` return zero
  - Full smoke: delete test db, run `python import_daily.py <fidelity-csv>`, verify trades + cash_flows both populated
  - Open dashboard, cycle through all 5 views (Table, Calendar, Analytics, What-If, Cash Flows) — each renders correctly
  - Resize to <720px, verify Cash Flows view still usable
  - Commit Phase 11 as `feat: cash flow ingestion + Cash Flows view (Phase 11)`
  - _Requirements: 11, 12_

## Optional / Deferred (starred — skipped per MVP convention)

- [ ]* 37. Property-based test: pair symmetry (Property 1)
  - Generate random pairs via fixture, assert for every row with paired_flow_id=P, the row with id=P points back.
  - _Requirements: Property 1_

- [ ]* 38. Property-based test: internal-transfer zero-sum (Property 2)
  - Generate random paired transfers, assert `a.amount + b.amount == 0` to within $0.005.
  - _Requirements: Property 2_

- [ ]* 39. Property-based test: idempotent re-import (Property 7)
  - Import a fixture CSV twice, assert identical row counts in `cash_flows`.
  - _Requirements: Property 7_

- [ ]* 40. Property-based test: classification correctness
  - For each of the 14 supported action patterns, generate a synthetic row, run classifier, assert expected type.
  - _Requirements: 3.3_

## Notes

- Tasks 1–36 are REQUIRED. Starred tasks 37–40 are OPTIONAL and skipped per project MVP convention; test debt documented as acceptable.
- Part A can technically ship without Part B (database populated, no UI); doing so adds no user value but does unblock Phase 12 development. Preferred: ship A + B + C + D together as one commit.
- Part C depends on Part B (reuses `.cf-badge-*` CSS). Safe to ship separately but not useful alone.
- No npm, no bundlers, no new Python deps.
- The user's provided CSV is the real regression test — running Part A's checkpoint (task 15) against it is the definitive correctness check for the pattern registry + pair detection.
