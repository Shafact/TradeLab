# Implementation Plan: OHLCV Price History

## Overview

Phase 7 extends TradeLab's price cache from close-only to full OHLCV. Yahoo's v8 endpoint already returns all five fields (open / high / low / close / volume) in the same response the backend makes today — the backend simply discards four of them before inserting. Phase 7 is therefore three small edits in the Python backend (capture what Yahoo already gives us, persist it, expose it), one new opt-in CLI for eager migration of existing rows, and one new rendering layer in the frontend (read it, display a TradingView-style header on each Day Exploration symbol card).

Work is grouped into three shippable parts so risk is contained:

- **Part A — Backend (schema + parse + API)** is the self-contained data-layer upgrade. The schema migration lands, the Backfill_Script captures full OHLCV on every new fetch, and the `/api/history` endpoint exposes the extended shape. Shipping Part A alone makes the data available to future consumers but changes nothing visually.
- **Part B — Optional eager rebuild** adds `tools/backfill_ohlc.py` for users who want complete historical OHLCV without waiting for organic refetches. Self-contained CLI; independent of Parts A and C in the sense that it's opt-in.
- **Part C — Frontend OHLCV header** wires `fetchSymbolOHLC` + `buildOHLCVHeaderRow` into the Day Exploration Symbol_Card renderers. Depends only on Part A (the extended API). When Part C ships, pre-Phase-7 rows render with `—` placeholders until refetched; this is intended, and Part B is the explicit migration path.
- **Part D — Documentation + final checkpoint** closes out the phase.

Property tests use **fast-check** loaded via CDN in a standalone `tests/ohlcv_pbt.html` harness matching prior phase conventions. Python integration tests use stdlib `unittest` with a temp-directory SQLite database. Implementation language is Python 3 stdlib only (backend) and vanilla HTML/CSS/JS (frontend) — no new dependencies, no npm, no bundlers, no build step.

Each task below references specific sub-requirements (Requirement.SubRequirement format) and cross-references design sections for traceability.

## Tasks

### Part A — Backend: schema + parse + API

- [x] 1. Implement idempotent schema migration in `src/db.py`
  - In `init_db()`, immediately after the existing `conn.executescript(SCHEMA)` call, read `PRAGMA table_info(daily_prices)` into a set of column names per design 1.
  - For each of `('open', 'REAL')`, `('high', 'REAL')`, `('low', 'REAL')`, `('volume', 'INTEGER')`, if the column is not present, execute `ALTER TABLE daily_prices ADD COLUMN <name> <decl>` per design 1 and Req 1.1.
  - Also update the `SCHEMA` string's `CREATE TABLE daily_prices` block to list the four new columns so brand-new databases get them at creation time; the migration loop then becomes a no-op on fresh installs (Req 1.1, 1.6 catalog #1).
  - `conn.commit()` at the end; no schema-version table introduced.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7_

- [x] 2. Extract the shared Yahoo OHLCV parse helper into `server.py`
  - Add `_parse_yahoo_ohlcv(result_obj)` at module scope in `server.py` matching the implementation in design section 4, "New shared helper"
  - Defensive against missing sub-arrays (`open / high / low / volume`) via `quote.get(key, [])` and length checks per Req 2.2 edge + catalog #4
  - Skips dates whose `close` is None per Req 2.3
  - Returns a list of `(date_str, open, high, low, close, volume)` tuples, matching the shape backfill_prices.py now yields
  - _Requirements: 2.1, 2.2, 2.3_

- [x] 3. Extend `backfill_prices.py` — `fetch_prices_from_yahoo` yields five-tuples
  - Replace the existing parse loop (`for ts, close in zip(timestamps, closes)`) with the design edit 1 body per design section 2
  - Use the same defensive pattern (`quote.get(key, [])` + length checks) so the two parses never diverge
  - The function signature stays the same — only the returned tuple shape changes per Req 2.2
  - _Requirements: 2.1, 2.2, 2.3_

- [x] 4. Extend `backfill_prices.py` — `backfill_symbol` INSERT writes all five OHLCV fields
  - Replace the existing `INSERT OR IGNORE INTO daily_prices (symbol, date, close_price, fetched_at) VALUES (?, ?, ?, ?)` with the design edit 2 body (7-value insert) per Req 2.4
  - Update the unpacking loop: `for date_str, close_price in prices:` → `for date_str, o, h, lo, close_price, v in prices:`
  - Preserve the `INSERT OR IGNORE` semantics — incremental backfill does NOT update existing rows with NULL OHLV per Req 2.5
  - Leave every other aspect of `backfill_all()`, `get_symbol_ranges()`, `get_cached_dates()`, rate limiting, CLI flags, and logging unchanged per Req 2.6
  - _Requirements: 2.4, 2.5, 2.6_

- [x] 5. Extend `server.py` cache SELECT statements to return all OHLCV columns
  - In `_proxy_history`, every `SELECT close_price FROM daily_prices WHERE symbol=? AND date=?` becomes `SELECT close_price, open, high, low, volume FROM daily_prices WHERE symbol=? AND date=?` (three occurrences at approx lines 339, 374, 385) per design section 4 edit 1 and Req 4.5
  - The nearest-prior-price fallback at line 385 SELECTs the same five columns so single-day responses retain full OHLCV even on market holidays per Req 4.5
  - The range SELECTs at approx lines 406 and 463 also return the five columns per Req 4.2
  - _Requirements: 4.1, 4.2, 4.5_

- [x] 6. Extend `server.py` Yahoo-fetch INSERTs to write all five OHLCV fields
  - Replace the two `INSERT OR IGNORE INTO daily_prices (symbol, date, close_price) VALUES (?, ?, ?)` calls in `_proxy_history` (approx lines 367 and 453) with the design section 4 edit 2 body (7-column insert)
  - Use `_parse_yahoo_ohlcv(result_obj)` (from task 2) to unpack the Yahoo response, replacing the inline close-only extraction currently at those sites per design section 4 and Req 4.3
  - _Requirements: 4.3, 4.6_

- [x] 7. Extend the History_Endpoint single-date JSON response shape
  - When `_proxy_history` is called with `?date=...` mode, include four new top-level keys in the JSON body — `open`, `high`, `low`, `volume` — each reading from the row or resolving to `null` per Req 4.1
  - Existing keys (`symbol`, `date`, `close_price`, `cached`) are unchanged per Req 4.4
  - _Requirements: 4.1, 4.4_

- [x] 8. Extend the History_Endpoint range JSON response shape
  - When `_proxy_history` is called with `?from=&to=` mode, every element in the returned `prices` array gains `open`, `high`, `low`, `volume` keys per Req 4.2
  - Existing keys (`date`, `close_price`) are unchanged; array element order is unchanged (ASC by date) per Req 4.4
  - _Requirements: 4.2, 4.4_

- [x] 9. Extend the `_EXECUTE_ALLOW` regex for `UPDATE daily_prices`
  - Add `r'|UPDATE\s+daily_prices\b'` to the existing allowlist prefix regex per design section 4 and Req 4.6
  - The new `INSERT OR IGNORE INTO daily_prices (...)` with seven columns is already matched by the existing prefix regex (the regex only inspects the statement head); no change needed for the INSERT path
  - Future frontend-driven OHLC corrections via `/api/db` can now issue `UPDATE daily_prices SET ...` without being rejected
  - _Requirements: 4.6_

- [x] 10. Part A checkpoint — run diagnostics + smoke test
  - `getDiagnostics` on `src/db.py`, `server.py`, `backfill_prices.py` — zero errors
  - Restart `python server.py`; verify `/api/history/SPY?date=2024-03-15` returns a JSON body with all four new keys present (or null)
  - Run `python backfill_prices.py` on a small symbol and confirm newly inserted rows have all five OHLCV fields populated
  - _Requirements: 1.1, 2.4, 4.1, 4.2_

- [ ]* 11. Write unit tests for the schema migration in `tests/test_schema_migration.py`
  - Use stdlib `unittest` with a temp-dir SQLite database; test fresh-install case (all 8 columns present after first `init_db()`) per Req 1.1
  - Test upgrade case — create a Phase-6-era `daily_prices` schema manually, call `init_db()`, confirm all four new columns are added per Req 1.2, 1.3
  - Test idempotent case — call `init_db()` twice on an already-migrated DB, confirm no errors and no duplicate columns per Req 1.6
  - Test interrupted-migration case — manually add only `open`, call `init_db()`, confirm the remaining three are added per Req 1.6
  - _Requirements: 1.1, 1.2, 1.3, 1.6_

- [ ]* 12. Write unit tests for `_parse_yahoo_ohlcv` in `tests/test_yahoo_parse.py`
  - Test a well-formed Yahoo response with all five sub-arrays populated; assert the output tuples match per Req 2.1
  - Test a response missing the `volume` sub-array; assert volume fields are None per Req 2.2 edge
  - Test a response with `close: null` at one index; assert that date is skipped per Req 2.3
  - Test a response with misaligned array lengths (timestamps longer than closes); assert the output length is bounded correctly per catalog #4
  - _Requirements: 2.1, 2.2, 2.3_

- [ ]* 13. Write PBT for P1 (parse robustness) in `tests/ohlcv_pbt.html` or as a Python script
  - **Property 1: `_parse_yahoo_ohlcv` handles partial / misaligned arrays without raising**
  - **Validates: Req 2.2 edge + catalog #4**
  - Generator: random `timestamp[]` length in `[0, 50]`, plus random-length `open`/`high`/`low`/`close`/`volume` sub-arrays each independently in `[0, timestamp_length+5]` with random nulls interspersed
  - Invariant: no IndexError; every tuple in the output has non-null close; output length ≤ min(len(timestamps), len(closes))
  - Minimum 200 iterations
  - _Requirements: 2.2_

### Part B — Optional eager rebuild

- [x] 14. Create `tools/backfill_ohlc.py` — structure + `incomplete_rows()` query
  - Create the file with the module docstring and the imports per design section 3
  - Implement `incomplete_rows(conn, symbol=None)` that returns `{symbol: [sorted dates]}` for rows with at least one NULL OHLCV field, optionally filtered by symbol per Req 3.2, 3.6
  - Use `sys.path.insert` to borrow `fetch_prices_from_yahoo` and `yahoo_symbol` from `backfill_prices` so the parse logic stays single-sourced
  - _Requirements: 3.1, 3.2, 3.6_

- [x] 15. Implement `rebuild_symbol(conn, symbol, dates, dry_run)` in `tools/backfill_ohlc.py`
  - Chunks `dates` into ≤180-day windows (reusing the same pattern as `backfill_prices.py::backfill_symbol`) per design section 3
  - For each chunk, call `fetch_prices_from_yahoo(symbol, start, end)` (now yields five-tuples after task 3) and iterate through returned tuples
  - For every tuple whose date is in the target `date_set`, execute `UPDATE daily_prices SET open=?, high=?, low=?, volume=? WHERE symbol=? AND date=? AND (open IS NULL OR high IS NULL OR low IS NULL OR volume IS NULL)` per Req 3.3 and design section 3 (note the WHERE guard — preserves close_price and protects against concurrent writes)
  - Count `cur.rowcount` as updates; return `(updated, errors)` per Req 3.4
  - Rate limit via `time.sleep(0.5)` between chunks, matching `backfill_prices.py`
  - _Requirements: 3.3, 3.4_

- [x] 16. Implement the CLI entrypoint and `--dry-run` / `--symbol` flags
  - `argparse` for `--dry-run` (boolean) and `--symbol SYM` (optional string) per Req 3.5, 3.6
  - Open `DB_PATH`, call `incomplete_rows`, short-circuit with `"No rows need OHLCV rebuild."` and return when empty per catalog #8
  - Loop through each symbol, call `rebuild_symbol`, `conn.commit()` after each symbol (so Ctrl-C mid-run preserves partial progress per catalog #9)
  - Print the completion summary — `"Rebuilt OHLCV for N symbols, M dates (E errors)"` or `"Would rebuild …"` in dry-run mode — per Req 3.4
  - `conn.close()` at the end
  - _Requirements: 3.4, 3.5, 3.6_

- [x] 17. Part B checkpoint — verify eager rebuild against a sample database
  - Create a test DB with a few pre-Phase-7 rows (close_price populated, OHLV NULL); run `python tools/backfill_ohlc.py --dry-run` and confirm the planned rewrite count matches the NULL row count
  - Run `python tools/backfill_ohlc.py --symbol SPY --dry-run`; confirm only SPY rows are listed
  - Run without `--dry-run` and confirm OHLV columns are populated
  - `getDiagnostics` on `tools/backfill_ohlc.py` — zero errors
  - _Requirements: 3.1, 3.2, 3.3, 3.5, 3.6, 3.7_

- [ ]* 18. Write integration tests for `tools/backfill_ohlc.py`
  - Use stdlib `unittest` with a temp-dir DB; seed with a row that has close_price but NULL OHLV; monkey-patch `fetch_prices_from_yahoo` to return a fixed five-tuple; assert the UPDATE landed correctly per Req 3.3
  - Test the WHERE guard — pre-populate OHLV, run rebuild, assert the row is not UPDATEd (rowcount=0) per design section 3 race-guard note
  - Test the `--dry-run` path — assert no rows change
  - _Requirements: 3.3, 3.5_

### Part C — Frontend: fetch helper + OHLCV header

- [x] 19. Add `fetchSymbolOHLC(symbol, date)` helper + `_shiftIsoDate` in `dashboard.html`
  - Place the two functions near the existing historical-price cache region for discoverability per design section 5
  - `_ohlcMemo` module-level `Map<key, Promise>`; key is `${symbol}|${date}` per Req 5.2
  - Invalid input → `Promise.resolve(null)` per Req 5.6 (regex guard for `^\d{4}-\d{2}-\d{2}$`)
  - Fetch URL uses 10-day lookback so priorClose survives 3-day weekends per Req 5.3
  - Walk the sorted `prices[]` backward from the target date to find the most recent strictly-prior non-null close per Req 5.3
  - Catches and returns null on fetch errors per Req 5.4, 5.5
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_

- [x] 20. Add `buildOHLCVHeaderRow(ohlc)` pure HTML-helper in `dashboard.html`
  - Return empty string when `ohlc` is null or `ohlc.close == null` per Req 6.7
  - Emit four `.ohlc-pair` spans with the `O / H / L / C` letter prefixes in `.ohlc-lbl` and numeric values in primary text color per Req 6.2
  - Missing individual fields render as `—` via `fmt(v)` helper per Req 6.5
  - Change_Display: `sign + absAbs + ' (' + sign + absPct + '%)'` using Unicode minus `\u2212` per Req 6.3; `neu` class + literal `+0.00 (+0.00%)` on flat days per Req 6.4; `—` when priorClose is null per Req 6.6
  - Pure function — no DOM writes, no fetch, no side effects
  - _Requirements: 6.2, 6.3, 6.4, 6.5, 6.6, 6.7_

- [x] 21. Add `.ohlcv-header` + `.ohlc-*` CSS rules
  - Follow the CSS block in design section 6 "Piece 2" exactly
  - Hex literals only (`#1f2937`, `#15803d`, `#b91c1c`, `#6b7280`, `#9ca3af`) — no `var()` in any SVG presentation attribute per Req 6.8, 9.5
  - Single `margin-left:auto` on `.ohlc-change` per cross-device-compatibility steering rule
  - `.ohlcv-header.loading::before { content: 'Loading…'; }` + hide `.ohlc-pair` / `.ohlc-change` while loading per Req 7.1
  - _Requirements: 6.2, 6.8, 7.1, 9.5_

- [x] 22. Plumb `dateStr` into `symData` and wire placeholder OHLCV header in `renderActionSymbolSection`
  - Ensure `symData.dateStr` is set at every call site (the Day Exploration render loop) — read from `currentDayDetailDate`
  - Before the existing `<div class="dd-sym-header">` opening, emit `<div class="ohlcv-header loading" data-ohlc-sym="SYM" data-ohlc-date="YYYY-MM-DD"></div>` per design section 6 "Piece 3" and Req 7.1
  - Leave every other aspect of `renderActionSymbolSection` unchanged per Req 9.4
  - _Requirements: 6.1, 7.1, 9.4_

- [x] 23. Wire placeholder OHLCV header in `renderHoldSymbolSection`
  - Same insertion pattern as task 22 — placeholder div at the top of the card, before the existing `.dd-hold-row` opens
  - Use the same `data-ohlc-sym` / `data-ohlc-date` dataset attributes so a single `populateOHLCVHeaders` can target both card types
  - _Requirements: 6.1, 7.1, 9.4_

- [x] 24. Implement `populateOHLCVHeaders(root)` async populator and wire it into `openDayDetail`
  - `populateOHLCVHeaders` queries `root.querySelectorAll('.ohlcv-header.loading')` and `Promise.allSettled`s over them, calling `fetchSymbolOHLC` + `buildOHLCVHeaderRow` per placeholder, then `el.outerHTML = html` in place (or `el.remove()` when the fetch resolved null) per design section 6 "Piece 4" and Req 7.2, 7.3
  - Guard against the panel closing mid-fetch via `if (!el.isConnected) return` per Req 7.5
  - Call `populateOHLCVHeaders(document.getElementById('day-detail-symbols'))` right after the Day Exploration DOM is painted, matching the existing sparkline post-render pattern
  - _Requirements: 7.2, 7.3, 7.4, 7.5_

- [x] 25. Part C checkpoint — diagnostics + browser smoke test
  - `getDiagnostics` on `dashboard.html` — zero errors
  - Open Day Exploration on a date with trades; verify the Loading placeholder appears then is replaced with the OHLCV row
  - Reopen the same day; verify the header appears instantly from memo (no network flicker — check DevTools Network tab)
  - Open Day Exploration on a date whose `daily_prices` rows are pre-Phase-7 (OHLV NULL); verify `O — H — L — C N.NN  ±N.NN (±N.NN%)` renders correctly
  - Cross-device grep: `grep -n 'fill="var(' dashboard.html` and `grep -n 'stroke="var(' dashboard.html` return zero matches
  - Verify the narrow viewport (<720px) wraps the OHLCV row cleanly with change staying rightmost
  - _Requirements: 6.1, 6.2, 6.3, 6.5, 7.1, 7.2, 9.5_

- [ ]* 26. Write unit tests for `buildOHLCVHeaderRow` + `fetchSymbolOHLC` memoization
  - `buildOHLCVHeaderRow(null)` → empty string per Req 6.7
  - `buildOHLCVHeaderRow({close: 100, priorClose: null, open: null, high: null, low: null, volume: null})` → contains `O —`, `H —`, `L —`, `C 100.00`, `—` for change per Req 6.5, 6.6
  - `buildOHLCVHeaderRow({close: 101.52, priorClose: 100, open: 100.50, high: 102, low: 99.80, volume: 1000000})` → contains `.pos` class, `+1.52 (+1.52%)` per Req 6.3
  - `buildOHLCVHeaderRow({close: 99.5, priorClose: 100, open: 100, high: 100.5, low: 99.4, volume: 1000000})` → contains `.neg` class, `\u22120.50` (Unicode minus) per Req 6.3
  - `buildOHLCVHeaderRow({close: 100.002, priorClose: 100, open: 100, high: 100.1, low: 99.9, volume: 1000000})` → contains `.neu` class, `+0.00 (+0.00%)` per Req 6.4
  - `fetchSymbolOHLC('AAPL', '2024-03-15')` called twice returns the same Promise instance per Req 5.2 + P2
  - `fetchSymbolOHLC('', 'invalid')` resolves to null per Req 5.6
  - _Requirements: 5.2, 5.6, 6.3, 6.4, 6.5, 6.6, 6.7_

- [ ]* 27. Write PBT for P2 (memo stability) in `tests/ohlcv_pbt.html`
  - **Property 2: `fetchSymbolOHLC` memoization returns identical Promise instances**
  - **Validates: Req 5.2**
  - Generator: random sequences of `(symbol, date)` pairs of length 10-50; call `fetchSymbolOHLC` twice for each pair; assert referential equality of the returned Promise instances
  - Minimum 200 iterations
  - Mock `fetch` to resolve with a fixed empty response so the test is offline
  - _Requirements: 5.2_

### Part D — Documentation + final checkpoint

- [x] 28. Update `docs/ARCHITECTURE.md`
  - Update the "Database Schema" section's `daily_prices` description to list all eight columns with types and semantics per Req 8.1
  - Add a new "OHLCV Price History (Phase 7)" section covering: Lazy_Migration vs Eager_Migration, the extended History_Endpoint response shape, the `fetchSymbolOHLC` memo pattern, the new `_parse_yahoo_ohlcv` shared helper, the scope of the new backfill_ohlc.py tool per Req 8.2
  - Reference Req 9.2 (every existing close_price reader keeps working) and Req 9.6 (zero new deps)
  - _Requirements: 8.1, 8.2, 9.2, 9.6_

- [x] 29. Update `docs/CHANGELOG.md`
  - Add a dated Phase 7 entry summarizing the five sub-changes (schema migration, backfill OHLCV capture, `tools/backfill_ohlc.py`, `/api/history` additive response, `fetchSymbolOHLC` + OHLCV_Header_Row) per Req 8.3
  - List affected files: `src/db.py`, `server.py`, `backfill_prices.py`, `tools/backfill_ohlc.py` (new), `dashboard.html`, `docs/*`, optional `tests/test_schema_migration.py`, `tests/test_yahoo_parse.py`, `tests/ohlcv_pbt.html`
  - _Requirements: 8.3_

- [x] 30. Update `docs/HANDOFF.md`
  - Add a short "OHLCV Price History (Phase 7)" section explaining Lazy_Migration default and when to run `python tools/backfill_ohlc.py` per Req 8.4
  - Note that pre-Phase-7 cached dates render with `—` placeholders in Day Exploration until refetched; if that bugs the user, run the eager rebuild script
  - _Requirements: 8.4_

- [x] 31. Update `docs/BACKLOG.md`
  - Remove the "Full OHLCV price history" entry (or mark it completed on 2026-XX-XX — whichever matches the convention of prior phase closures) per Req 8.5
  - _Requirements: 8.5_

- [x] 32. Final checkpoint — ensure all tests pass and end-to-end smoke test
  - Run `getDiagnostics` on `dashboard.html`, `server.py`, `src/db.py`, `backfill_prices.py`, `tools/backfill_ohlc.py` until clean
  - Run any implemented PBT / unit tests
  - End-to-end manual test: run `python backfill_prices.py` → confirm new rows have full OHLCV; restart server; open Day Exploration on a date with trades; verify the OHLCV_Header_Row renders correctly on every Symbol_Card; reopen to verify memo hit
  - Run the cross-device grep rule: `grep -n 'fill="var(' dashboard.html` + `grep -n 'stroke="var(' dashboard.html` return zero matches
  - _Requirements: 1.1, 4.1, 6.1, 6.2, 9.5_

## Notes

- Tasks marked with `*` (for example `- [ ]* 11.`, `- [ ]* 12.`, `- [ ]* 13.`, `- [ ]* 18.`, `- [ ]* 26.`, `- [ ]* 27.`) are optional PBT or unit-test work and can be skipped for a faster MVP per the project's PBT convention. No implementation task is ever marked optional.
- Parts A, B, C, D ship independently:
  - **Part A alone** is the backend data-layer upgrade. After Part A ships, all new price fetches capture full OHLCV and the `/api/history` endpoint exposes it — but the UI displays nothing new until Part C lands.
  - **Part B alone** is an optional CLI tool for users who want eager migration of existing rows. Shipping it without Part C is harmless — the data lands in the cache for future readers.
  - **Part C alone** depends on Part A's API shape. Shipping Part C without Part B means pre-Phase-7 rows render with `—` placeholders; this is the lazy-migration default.
  - **Part D** closes out the docs after the code ships.
- Each leaf task references specific sub-requirements (Requirement.SubRequirement format) for traceability, and cross-references design sections for the mapping between requirement and implementation.
- Property tests are placed immediately after the primitives they validate (P1 at end of Part A, P2 at end of Part C) so regressions surface during implementation rather than after integration.
- No npm, no bundlers, no build step, no new Python dependencies — `shutil`, `sqlite3`, `urllib`, `json`, `datetime`, `argparse` are all stdlib.
