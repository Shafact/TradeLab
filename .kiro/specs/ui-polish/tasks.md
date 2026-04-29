# Implementation Plan: UI Polish

## Overview

Phase 6 is a UI polish pass that bundles five small improvements into a single phase because they all touch the same file (`dashboard.html`) and each one is too small to justify a dedicated phase. The five changes are: (1) a three-row header that splits the single overcrowded filter row into Row_1 (brand + status + Tools), Row_2 (filters), and a contextual Row_3 that only appears when it has something to say; (2) a one-click `Today` button next to the period picker; (3) clickable dates across every surface that renders a date row — Analytics rollups, the Position table, expanded execution sub-rows, and the Explore panel's executions — all routed to the existing `openDayDetail(dateStr)` entry point; (4) a drag-to-resize bottom edge on every TradingView chart host with per-scope height persistence in `localStorage`; and (5) a brighter calendar heatmap so cells are no longer muddy.

Work is grouped into five parts that ship independently so risk is contained:

- **Part A — Header restructure + Tools dropdown + Today button + Reset + Row_3** is the largest chunk and the only part that needs the new `POST /api/backup-db` endpoint. It is self-contained: shipping Part A alone is a complete header redesign with no dependency on the other parts.
- **Part B — Clickable dates** wires `buildClickableDate()` into every designated call site. Independently shippable after Part A (or before, technically — there is no runtime dependency on the header rework).
- **Part C — Resizable TradingView chart host** adds `resize:vertical` + a persisted height per scope. Independent of A and B.
- **Part D — Calendar heatmap brightness** is a one-line formula change plus two CSS color changes. Independent of A, B, and C.
- **Part E — Final checkpoint + documentation** closes out the phase.

Property tests use **fast-check** loaded via CDN in a standalone `tests/ui_polish_pbt.html` harness, matching the Phase 5 and Phase 10 conventions. Python integration tests use stdlib `unittest` with a temp directory to avoid touching the real `trades.db`. Implementation language is JavaScript (dashboard.html) and Python 3 stdlib (server.py) — no new dependencies, no npm, no bundlers, no build step.

Convert the feature design into a series of prompts for a code-generation LLM that will implement each step with incremental progress. Make sure that each prompt builds on the previous prompts, and ends with wiring things together. There should be no hanging or orphaned code that isn't integrated into a previous step. Focus ONLY on tasks that involve writing, modifying, or testing code.

## Tasks

### Part A — Header restructure, Tools dropdown, Today button, Reset, Row_3

- [x] 1. Restructure `#header` + `#filter-bar` into the three-row layout in `dashboard.html`
  - Add the `.hdr-row` class to `#header` (Row_1) and `#filter-bar` (Row_2); replace the inline `<div style="flex:1"></div>` spacer in Row_1 with `<div class="hdr-spacer"></div>` per design 3.1
  - Remove `#btn-bulk-tag`, `#btn-export-edits`, `#btn-accounts`, `#btn-import-log`, and `#btn-clear-filters` from Row_2's DOM (they move into the Tools dropdown or Row_3 col-filters bar)
  - Add `<button id="btn-reset" class="hdr-right">Reset</button>` as Row_2's rightmost child, preserving its existing click handler binding
  - Add a new `<div id="header-row-3" class="hdr-row-3" hidden></div>` wrapper immediately after `#filter-bar`
  - Add the `.hdr-row`, `.hdr-spacer`, `.hdr-right`, and `#header-row-3` CSS rules per design 3.1 (single `flex:1 1 auto` spacer in Row_1, single `margin-left:auto` in Row_2, `flex-wrap:wrap` on `.hdr-row` for narrow viewports)
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.7, 1.8, 4.1, 4.2, 4.3_

- [x] 2. Add the Tools button and popover HTML scaffold inside Row_1
  - Insert `<div id="tools-wrap"><button id="tools-btn" type="button" aria-haspopup="menu" aria-expanded="false">⚙️ Tools ▾</button><div id="tools-popover" role="menu" aria-labelledby="tools-btn"></div></div>` between `#price-mode-badge` and the Help icon per design 3.2
  - Inside `#tools-popover`, render the five `.tools-opt` items in order with `role="menuitem"` and `tabindex="0"`: Bulk Tag (`data-action="bulk-tag"`), Export Edits (`data-action="export-edits"`), Accounts (`data-action="accounts"`), Import Log (`data-action="import-log"`), Backup DB (`data-action="backup-db"`)
  - Add the `#tools-btn`, `#tools-wrap`, `#tools-popover`, and `.tools-opt` CSS rules per design 3.2 (max-width ~84px on the button, `display:none` default with `.open` toggle, `position:absolute top:calc(100% + 4px) right:0` on the popover)
  - _Requirements: 2.1, 2.3_

- [x] 3. Implement `openToolsDropdown`, `closeToolsDropdown`, `toggleToolsDropdown` and wire the trigger click
  - Add the three functions below the existing period-popover helpers; `openToolsDropdown` calls `closeAllPopovers()` first (see task 4), adds `.open` to `#tools-popover`, and sets `#tools-btn aria-expanded="true"` per design 3.2
  - `closeToolsDropdown` removes `.open` and sets `aria-expanded="false"`; `toggleToolsDropdown` reads the current `.open` state and dispatches to the matching helper
  - Attach `document.getElementById('tools-btn').addEventListener('click', e => { e.stopPropagation(); toggleToolsDropdown(); })` inside the existing `boot()` function
  - _Requirements: 2.2_

- [x] 4. Implement the shared `closeAllPopovers()` helper and call it from every member's open path
  - Add `closeAllPopovers()` that invokes `closeToolsDropdown()`, `closePeriodPopover()`, `closeImportLog()`, `closeColFilter()`, `closeSymFilterPopover()`, `closeTagFilterPopover()`, and `closeBulkTagDropdown()` in that order per design 3.2
  - Insert a `closeAllPopovers()` call as the first line of every open site in the Open_Popover_Set: `openToolsDropdown`, the `#period-btn` click handler that opens the period popover, the `#btn-import-log` click handler, the column filter popup opener, the symbol filter popover opener, the tag filter popover opener, and the bulk-tag dropdown opener
  - Each open site calls `closeAllPopovers()` before mutating its own DOM so the Open_Popover_Set invariant (property P3) is upheld
  - _Requirements: 12.3_

- [x] 5. Wire the delegated `.tools-opt` click handler on `#tools-popover` to close-first-then-dispatch via `runToolsAction(action)`
  - Attach one `click` listener on `#tools-popover` that resolves the clicked `.tools-opt` via `e.target.closest('.tools-opt')`, reads its `data-action`, calls `closeToolsDropdown()` first, then calls `runToolsAction(action)` per design 3.2
  - Implement `runToolsAction(action)` as a `switch` over `'bulk-tag'` → `toggleBulkMode()`, `'export-edits'` → `exportEdits()` (see task 6), `'accounts'` → `openAcctPanel()`, `'import-log'` → `toggleImportLog()`, `'backup-db'` → `doBackupDb()` (see task 8)
  - Attach a `keydown` listener on `#tools-popover` that treats Enter and Space the same as a click on the focused `.tools-opt` (with `e.preventDefault()` on Space to suppress scroll) so keyboard activation works for every menu item
  - _Requirements: 2.4, 2.5, 2.6, 2.7, 2.8, 12.1_

- [x] 6. Extract the existing Export Edits inline click handler into a named function `exportEdits()`
  - Find the existing `#btn-export-edits` click handler and promote its body into a top-level named function `exportEdits()` per design 3.2
  - Rebind the original `#btn-export-edits` click handler (if the button is kept for back-compat) to call `exportEdits()`; `runToolsAction('export-edits')` also calls `exportEdits()` directly
  - Do not change any behavior inside the handler — only relocate it; this preserves the existing code path per Req 10.1
  - _Requirements: 10.1_

- [x] 7. Extend the existing outside-click and Escape handlers in `boot()` to also close `#tools-popover`
  - Inside the existing document-level outside-click listener, add `if (!e.target.closest('#tools-wrap')) closeToolsDropdown();` so any click outside the Tools button or popover closes it per design 3.2
  - Inside the existing Escape `keydown` handler, add `closeToolsDropdown();` alongside the other popover closers so Escape dismisses the dropdown
  - _Requirements: 2.9, 2.10, 12.2_

- [x] 8. Implement the `doBackupDb()` client helper
  - Add `async function doBackupDb()` that issues `fetch('/api/backup-db', { method: 'POST' })`, parses the JSON body (with a `.catch(() => ({}))` safety net), calls `showToast('Backup created: ' + body.backup)` on success, and calls `alert('Backup failed: ' + e.message)` on failure per design 3.2
  - On a non-ok response, throw `new Error(body.error || ('HTTP ' + resp.status))` so the catch branch reports the server's error message
  - Re-use the existing `showToast` helper at `dashboard.html:7576`; do not invent a new confirmation surface
  - _Requirements: 2.15_

- [x] 9. Implement the `POST /api/backup-db` endpoint in `server.py`
  - Add a new dispatch branch in `do_POST` for `path == "/api/backup-db"` that calls `self._api_backup_db()` per design 3.9
  - Implement `_api_backup_db(self)` that resolves `db_path = os.path.join(BASE_DIR, "trades.db")`, returns `self.err("trades.db not found", 500)` when the source is missing, computes `stamp = datetime.now().strftime("%Y%m%d-%H%M%S")`, and builds `backup_name = f"trades.db.backup-{stamp}"`
  - Call `shutil.copy2(db_path, backup_path)` (import `shutil` inside the method or at the top of the file), then `self.send_json({"backup": backup_name, "size": os.path.getsize(backup_path)})` on success
  - On `(shutil.Error, OSError, PermissionError)`, unlink any partial `backup_path` inside a nested `try/except OSError: pass` block, then `self.err(f"backup failed: {e}", 500)` so no partial file is left behind
  - _Requirements: 2.11, 2.12, 2.13, 2.14_

- [x] 10. Add the Today button in Row_2 and wire `selectPeriod('today')`
  - Insert `<button id="today-btn" type="button" title="Jump to today's data">Today</button>` immediately after `#period-wrap` in Row_2 per design 3.3
  - Add the `#today-btn` CSS rules (11px font, 3px×10px padding, border + border-radius, `.active` / `:hover` / `:focus-visible` accent state) per design 3.3
  - Attach `document.getElementById('today-btn').addEventListener('click', () => selectPeriod('today'));` inside `boot()` so exactly one `applyFilters()` runs per click (via the existing `selectPeriod` chain)
  - Extend `selectPeriod(value)` with one extra line right after the existing `#period-btn` `.active` toggle: `document.getElementById('today-btn').classList.toggle('active', value === 'today');`
  - Native `<button>` gives Tab-focus and Enter/Space activation for free per Req 3.6
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [x] 11. Implement `updateRow3Visibility()` and call it from every write site
  - Add `function updateRow3Visibility()` that reads `hasActiveFilters()` and `bulkMode`, then sets `#col-filters-bar.hidden = !colsActive`, `#bulk-bar.hidden = !bulkActive`, and `#header-row-3.hidden = !colsActive && !bulkActive` per design 3.5
  - Call `updateRow3Visibility()` at the end of `updateClearFiltersBtn()`, inside `toggleBulkMode()` and `exitBulkMode()`, and at the end of `applyFilters()` as a belt-and-suspenders final sync
  - `#header-row-3[hidden]` must resolve to `display:none` via the CSS rule added in task 1 so no vertical space is reserved per Req 5.7
  - _Requirements: 5.1, 5.3, 5.6, 5.7_

- [x] 12. Implement `refreshColFiltersCount()` and call it from `updateClearFiltersBtn`
  - Add `function refreshColFiltersCount()` that counts `Object.values(colFilters).filter(f => f != null).length`, then writes the pluralized label ("N column filter active" / "N column filters active") into `#col-filters-count` per design 3.5
  - Call `refreshColFiltersCount()` from inside `updateClearFiltersBtn()` so the count label updates every time the filter set changes
  - _Requirements: 5.1_

- [x] 13. Move `#btn-clear-filters` into `#col-filters-bar` and `#bulk-bar` into `#header-row-3`
  - Create the new `#col-filters-bar` wrapper inside `#header-row-3` with children `<span id="col-filters-count" class="cfb-count"></span>` and the existing `#btn-clear-filters` element (with `class="hdr-right"` added) per design 3.5
  - Move the existing `#bulk-bar` element into `#header-row-3` preserving its id, every child (`#bulk-sel-count`, `#bulk-tag-input`, `#bulk-tag-dropdown`, `#btn-bulk-add`, `#btn-bulk-replace`, `#btn-bulk-remove`, `#btn-bulk-cancel`) and every existing click handler binding
  - Swap the existing visibility contract from the `.visible` class to the `hidden` attribute so `updateRow3Visibility()` (task 11) drives display
  - Do NOT modify any existing click handler on `#btn-clear-filters` or the bulk-bar buttons — the move is DOM-only per Req 10.1
  - _Requirements: 5.2, 5.5, 10.1_

- [x] 14. Checkpoint — Part A complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ]* 15. Write unit tests for `updateRow3Visibility`, `closeAllPopovers`, `doBackupDb`, and `refreshColFiltersCount`
  - Cover `updateRow3Visibility` in three states: no col filters + no bulk (row hidden), col filters only (only `#col-filters-bar` visible), both active (both bars stacked) per Req 5.1, 5.6, 5.7
  - Cover `closeAllPopovers` by opening a random member of the Open_Popover_Set, calling `closeAllPopovers()`, and asserting every member's open class is cleared per Req 12.3
  - Cover `doBackupDb` success (mocked fetch → ok + `{backup}` body → `showToast` called with the filename) and failure (mocked fetch → 500 + `{error}` body → `alert` called with the error) per Req 2.15
  - Cover `refreshColFiltersCount` with 0 / 1 / 2+ filters to verify pluralization
  - _Requirements: 5.1, 5.6, 5.7, 12.3, 2.15_

- [ ]* 16. Write `tests/test_backup_db_endpoint.py` integration test for `/api/backup-db`
  - Use stdlib `unittest` and a temp directory; write a small `trades.db` fixture (any binary bytes), monkey-patch the handler module's `BASE_DIR`, and issue a POST via `http.client` or the handler's request machinery per design 3.9
  - Assert success case: 200, JSON `{backup, size}` with `backup` matching the `trades.db.backup-YYYYMMDD-HHMMSS` pattern, destination file exists with the expected size per Req 2.11, 2.12, 2.13
  - Assert failure case (no `trades.db` in `BASE_DIR`): 500, JSON `{error}`, no backup file created per Req 2.14
  - Assert cleanup case (read-only destination directory on a platform where that is testable, else skip): 500 response and no partial file left on disk per Req 2.14
  - _Requirements: 2.11, 2.12, 2.13, 2.14_

- [ ]* 17. Write PBT for P3 (Open_Popover_Set invariant) in `tests/ui_polish_pbt.html`
  - **Property 3: Open_Popover_Set invariant — at most one member open at any moment**
  - **Validates: Requirements 12.3**
  - Generator: random sequences of `open{Tools,Period,ImportLog,ColFilter,SymFilter,TagFilter,BulkTagDropdown}` calls of length 1–20; invariant: after each call the count of members with their open class is ≤ 1
  - Minimum 200 iterations per the project PBT convention; load `fast-check` via CDN — no npm
  - _Requirements: 12.3_

### Part B — Clickable dates

- [x] 18. Implement `buildClickableDate(dateStr, opts)` helper in `dashboard.html`
  - Add the helper that returns a plain `<span>{escaped label}</span>` when `dateStr` is empty or `opts.clickable === false`, otherwise returns `<span class="tj-date-link" role="button" tabindex="0" data-jump-date="{dateStr}" aria-label="Open day detail for {dateStr}">{escaped label}</span>` per design 3.6
  - `opts.label` overrides the visible text (used for weekly rollup labels like "Mar 3–7"); default is `dateStr`
  - Reuse the existing HTML-escape helper (e.g. `_benchEscape`) for both the visible label and the dateStr attribute; never inject raw user text into attributes
  - _Requirements: 6.10, 6.11, 7.5_

- [x] 19. Implement `handleClickableDateActivation(dateStr)` for the no-op predicate
  - Add the dispatcher that returns early when `!dateStr`, returns early when `dateStr > new Date().toISOString().slice(0, 10)` (strictly future), otherwise calls `openDayDetail(dateStr)` per design 3.6
  - Do NOT mutate any filter state; the function only routes to Day Exploration per Req 7.6
  - _Requirements: 7.1, 7.3, 7.4_

- [x] 20. Register the delegated document-level `click` and `keydown` listeners
  - Inside `boot()`, attach `document.addEventListener('click', e => { const el = e.target.closest('[data-jump-date]'); if (!el) return; handleClickableDateActivation(el.dataset.jumpDate); })` per design 3.6
  - Attach `document.addEventListener('keydown', e => { if (e.key !== 'Enter' && e.key !== ' ') return; const el = e.target.closest('[data-jump-date]'); if (!el) return; e.preventDefault(); handleClickableDateActivation(el.dataset.jumpDate); })` so Space does not scroll the page
  - _Requirements: 7.1, 7.2_

- [x] 21. Implement `resolveFirstDay(bucketKey, grouping, tradingDates)` for Analytics rollup buckets
  - Add the resolver that returns the Monday of the ISO-week for `grouping === 'week'` using the existing ISO math from `formatBucketLabel` (jan4 + dow + 7 × (week − 1)), returned as `YYYY-MM-DD` per design 3.6
  - For `grouping === 'month'` or `'quarter'`, walk the ascending `tradingDates` array and return the first date whose `bucketKey(date, grouping)` equals the target key; return `null` when no match
  - `tradingDates` is the sorted list of dates that actually have trading activity (derived from `computeDailyDeltas` or `filtered.positions`), so future/empty buckets resolve to `null` per Req 6.1–6.3
  - _Requirements: 6.1, 6.2, 6.3_

- [x] 22. Wire `buildClickableDate` + `resolveFirstDay` into `renderRollupTable`
  - Modify `renderRollupTable()` at `dashboard.html:3308` to also accept (or compute) a `tradingDates` array and the active `grouping` value per design 3.6
  - Replace the existing Period-column render `'<td>' + r.label + '</td>'` with `'<td>' + buildClickableDate(resolveFirstDay(r.key, grouping, tradingDates), { label: r.label }) + '</td>'` so weekly / monthly / quarterly rows become clickable (or plain for future-bucket `null`) per Req 6.1, 6.2, 6.3
  - _Requirements: 6.1, 6.2, 6.3_

- [x] 23. Wire `buildClickableDate` into the Position table `open_date` column
  - Modify the `COLUMNS[]` entry for `open_date` (around `dashboard.html:5582-5585`) so the cell renders `buildClickableDate((p.open_date || '').slice(0, 10))` instead of the bare date string per design 3.6
  - Keep every other attribute of the cell (sort, filter, width) unchanged per Req 10.2
  - _Requirements: 6.4_

- [x] 24. Wire `buildClickableDate` into the Position table `close_date` column
  - Modify the `COLUMNS[]` entry for `close_date` (around `dashboard.html:5586-5589`) so a closed position renders `buildClickableDate(p.close_date.slice(0, 10))` and an open position keeps the existing `dash()` fallback (plain text, not clickable) per design 3.6
  - _Requirements: 6.5_

- [x] 25. Wire `buildClickableDate` into the Date column of `buildExecTable`
  - Modify the Date column render inside `buildExecTable()` at `dashboard.html:7290` so `fmtDateTime(t.date)` is wrapped as `buildClickableDate(t.date.slice(0, 10), { label: fmtDateTime(t.date) })` per design 3.6
  - This single change covers both the Position table's expanded sub-rows (Req 6.6) and the Explore panel's Executions section (Req 6.7) because both render via the same `buildExecTable` helper
  - _Requirements: 6.6, 6.7_

- [x] 26. Add the `.tj-date-link` CSS rules
  - Add `.tj-date-link { cursor: pointer; text-decoration: none; color: inherit; border-radius: 2px; }` per design 3.6
  - Add `.tj-date-link:hover, .tj-date-link:focus-visible { text-decoration: underline; outline: none; }` and `.tj-date-link:focus-visible { box-shadow: 0 0 0 2px rgba(79,70,229,0.35); }` so keyboard focus is visible per Req 6.10
  - Use hex / rgba literals only; no `var()` inside any SVG presentation attribute per Req 11.1
  - _Requirements: 6.10, 6.11_

- [x] 27. Verify existing calendar day cell click behavior is preserved
  - Confirm `renderCalendar()` at `dashboard.html:6705` still routes day-cell clicks to `openDayDetail(dateStr)` unchanged per Req 6.8
  - This task is a code-inspection pass: no code change is expected; if a change is required, the task becomes "preserve the existing handler with a one-line adjustment and document why"
  - _Requirements: 6.8_

- [x] 28. Checkpoint — Part B complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ]* 29. Write PBT for P5 (clickable-date no-op on empty / future) in `tests/ui_polish_pbt.html`
  - **Property 5: Clickable_Date no-op predicate — `openDayDetail` called iff `dateStr !== '' && dateStr <= today`**
  - **Validates: Requirements 12.5, 7.3, 7.4**
  - Generator: `fc.oneof(fc.constant(''), arbitraryIsoDate())` spanning `[1970-01-01, today + 1 year]`; spy `openDayDetail`; for each input assert `openDayDetailSpy.called === (dateStr !== '' && dateStr <= todayStr)`
  - Minimum 500 iterations per design 3.6 testing strategy
  - _Requirements: 12.5_

- [ ]* 30. Write unit tests for `buildClickableDate` and `resolveFirstDay`
  - `buildClickableDate('', {})` returns a plain `<span></span>` with no `role` and no `data-jump-date` per Req 7.3
  - `buildClickableDate('2025-01-05', { label: 'Jan 5' })` contains `role="button"`, `tabindex="0"`, `data-jump-date="2025-01-05"`, `aria-label="Open day detail for 2025-01-05"`, and visible text "Jan 5" per Req 6.10, 6.11, 7.5
  - `resolveFirstDay('2025-W10', 'week', [])` returns `'2025-03-03'` (Monday of ISO week 10 2025) per Req 6.1
  - `resolveFirstDay('2025-03', 'month', ['2025-03-04', '2025-03-05'])` returns `'2025-03-04'`; `resolveFirstDay('2025-03', 'month', [])` returns `null` per Req 6.2
  - `resolveFirstDay('2025-Q2', 'quarter', ['2025-04-01', '2025-05-02'])` returns `'2025-04-01'`; `resolveFirstDay('2099-Q4', 'quarter', tradingDates)` returns `null` per Req 6.3, 7.4
  - _Requirements: 6.10, 7.3, 7.4, 6.1, 6.2, 6.3_

### Part C — Resizable TradingView chart host

- [x] 31. Add `TV_HOST_DEFAULTS` and `TV_HOST_STORAGE_KEYS` module-level constants
  - Add `const TV_HOST_DEFAULTS = { explore: 540, daydetail: 500 };` and `const TV_HOST_STORAGE_KEYS = { explore: 'tj_tv_explore_height', daydetail: 'tj_tv_daydetail_height' };` below the existing widget state per design 3.7
  - Both constants are module-level so `applyPersistedChartHostHeight` and `persistChartHostHeight` share them
  - _Requirements: 8.6, 8.7, 8.8, 8.9_

- [x] 32. Add shared resize CSS to `.tv-chart-host` and `.dd-sym-chart-host`
  - Extend the existing shared rule with `resize: vertical; overflow: auto; max-height: 90vh;` per design 3.7
  - Per-element `min-height` is applied at mount time from `data-default-height` (task 34) because the two scopes have different defaults
  - _Requirements: 8.1, 8.2_

- [x] 33. Add `data-scope` and `data-default-height` attributes to every chart host
  - Set `data-scope="explore"` and `data-default-height="540"` on `#explore-chart-host` at `dashboard.html:1478` per design 3.7
  - Set `data-scope="daydetail"` and `data-default-height="500"` on every `.dd-sym-chart-host` rendered by `renderActionSymbolSection` and `renderHoldSymbolSection` (around `dashboard.html:4373, 4424`)
  - _Requirements: 8.3, 8.8, 8.9_

- [x] 34. Implement `applyPersistedChartHostHeight(host)`
  - Read `scope = host.dataset.scope`, `defaultH = parseInt(host.dataset.defaultHeight, 10) || TV_HOST_DEFAULTS[scope] || 500`; set `host.style.minHeight = defaultH + 'px'` per design 3.7
  - Read `stored = localStorage.getItem(TV_HOST_STORAGE_KEYS[scope])`, `parsed = parseInt(stored, 10)`, `maxPx = Math.round(window.innerHeight * 0.9)`; apply `parsed` only when `Number.isFinite(parsed) && parsed >= defaultH && parsed <= maxPx`, otherwise fall back to `defaultH` per Req 8.5, 8.6, 8.7
  - Wrap the localStorage access in `try/catch` so a disabled storage does not throw; set `host.style.height = h + 'px'` at the end
  - _Requirements: 8.5, 8.6, 8.7_

- [x] 35. Implement `persistChartHostHeight(host)` with clamp and safe write
  - Read `scope`, `defaultH`, and `maxPx` the same way as task 34; compute `clamped = Math.max(defaultH, Math.min(maxPx, host.offsetHeight))` per design 3.7
  - `localStorage.setItem(TV_HOST_STORAGE_KEYS[scope], String(clamped))` wrapped in `try/catch`; emit `console.warn('chart host height persistence failed (localStorage disabled)')` on failure
  - _Requirements: 8.4_

- [x] 36. Implement `wireChartHostResizeObserver()` with a debounced writer
  - Guard on `if (!window.ResizeObserver) return;` so old browsers degrade gracefully per design 3.7
  - Construct a `ResizeObserver` whose callback walks entries, clears the per-host timer from a `WeakMap<HTMLElement, timerId>`, and schedules `persistChartHostHeight(host)` via `setTimeout(..., 200)` so rapid drag events collapse to a single write per Req 8.4
  - Expose the observer as `window._tvResizeObserver` so `mountTradingViewWidget` can observe each host; call `wireChartHostResizeObserver()` exactly once from `boot()`
  - _Requirements: 8.4_

- [x] 37. Integrate the pre-mount hook into `mountTradingViewWidget`
  - At the top of `mountTradingViewWidget(host, symbol, pos)` (around `dashboard.html:2653`), after the existing `disposeActiveWidget()` call, add `applyPersistedChartHostHeight(host);` then `if (window._tvResizeObserver) window._tvResizeObserver.observe(host);` per design 3.7
  - These two lines run before `host.style.display = 'block'` and before the TradingView widget construction so the widget picks up the correct initial height per Req 8.5, 8.10, 8.11
  - _Requirements: 8.5, 8.10, 8.11_

- [x] 38. Checkpoint — Part C complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ]* 39. Write PBT for P6 (chart-host height persistence round-trip) in `tests/ui_polish_pbt.html`
  - **Property 6: Chart_Host height persistence survives round-trip with correct clamp**
  - **Validates: Requirements 12.6, 8.4, 8.5, 8.6, 8.7, 8.10, 8.11**
  - Generator: random `scope ∈ {'explore', 'daydetail'}`, random `height ∈ [100, 3000]` px; write via `persistChartHostHeight(makeFakeHost(scope, height))`; read via `applyPersistedChartHostHeight(makeFakeHost(scope))`
  - Invariant: applied height equals `height` iff `height ∈ [default[scope], 0.9 × innerHeight]`, else equals `default[scope]`
  - Minimum 200 iterations per design 3.7 testing strategy
  - _Requirements: 12.6_

### Part D — Calendar heatmap brightness

- [x] 40. Update the alpha formula in `computeHeatmapIntensity`
  - Replace the existing `const alpha = 0.08 + (0.45 - 0.08) * intensity;` line with `const alpha = 0.15 + 0.60 * intensity;` at `dashboard.html:2830` per design 3.8
  - Leave the flat-day branch untouched — `maxAbs === 0` or `|delta| < 0.005` still returns `alpha: 0` per Req 9.3
  - _Requirements: 9.1, 9.3_

- [x] 41. Update `.cal-day.green .cal-day-pnl` and `.cal-day.red .cal-day-pnl` text colors
  - Replace the existing `.cal-day.green .cal-day-pnl { color: var(--green) }` with `.cal-day.green .cal-day-pnl { color: #15803d; }` at `dashboard.html:936` per design 3.8
  - Replace the existing `.cal-day.red .cal-day-pnl { color: var(--red) }` with `.cal-day.red .cal-day-pnl { color: #b91c1c; }` at `dashboard.html:937`
  - Hex literals only — no `var()` inside any SVG presentation attribute (the rules are plain CSS but the project-wide rule still applies) per Req 9.8, 11.1
  - _Requirements: 9.4, 9.5_

- [x] 42. Verify the today-cell outline remains visible against the brightest cells
  - Inspect the computed composite color of `rgba(22, 163, 74, 0.75)` over `#ffffff` (≈ `rgb(80, 186, 119)`) and `rgba(220, 38, 38, 0.75)` over `#ffffff` (≈ `rgb(229, 92, 92)`), confirm `.cal-day.today { box-shadow: inset 0 0 0 2px var(--accent) }` remains perceptually distinct per design 3.8
  - This is a code-inspection + local visual verification pass; no code change is expected per Req 9.7
  - _Requirements: 9.7_

- [x] 43. Checkpoint — Part D complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ]* 44. Write PBT for P7 (heatmap alpha in `{0} ∪ [0.15, 0.75]`) in `tests/ui_polish_pbt.html`
  - **Property 7: Heatmap alpha lies in `{0} ∪ [0.15, 0.75]`**
  - **Validates: Requirements 12.7, 9.1**
  - Generator: random `Map<dateStr, delta>` of size 0–100 with `delta ∈ ℝ` (no NaN, no Infinity); call `computeHeatmapIntensity(map)` and iterate `out.values()`; every `alpha` is either exactly 0 or in the closed interval `[0.15, 0.75]` (with 1e-9 tolerance)
  - Minimum 300 iterations per design 3.8 testing strategy
  - _Requirements: 12.7_

- [ ]* 45. Run the cross-device browser checklist pass
  - Verify Row_1 / Row_2 / Row_3 render identically on Windows Chrome and macOS Chrome at 1440px and <720px viewports per Req 11.4, 11.5, 11.6
  - Verify the today-cell outline is visible on the brightest green and brightest red cells on both platforms
  - Verify every new interactive element (Tools_Button, Today_Button, every `.tj-date-link`, every resizable host handle) is reachable via Tab and activates on Enter / Space per Req 12.8
  - _Requirements: 11.4, 11.5, 11.6_

### Part E — Final checkpoint and documentation

- [x] 46. Final checkpoint — ensure all tests pass and manual smoke test completed
  - Run `getDiagnostics` on `dashboard.html` and `server.py` until clean
  - Run any implemented PBT / unit tests; run `python -m unittest tests.test_backup_db_endpoint` if task 16 was implemented
  - Walk through the design 3.8 manual checklist on the local instance — Tools dropdown opens/closes/dispatches, Today toggles active, Row_3 shows the right bars, every clickable date routes to Day Exploration, chart hosts resize + persist, heatmap is brighter
  - Ensure all tests pass, ask the user if questions arise.

- [x] 47. Update `docs/CHANGELOG.md` with the Phase 6 entry
  - Add one concise dated entry summarizing the five improvements (header restructure + Tools dropdown, Today button, Clickable dates, Resizable chart hosts, Heatmap brightness) plus the new `POST /api/backup-db` endpoint
  - Document the new localStorage keys `tj_tv_explore_height` and `tj_tv_daydetail_height` so contributors know they exist
  - List affected files: `dashboard.html`, `server.py`, optional `tests/ui_polish_pbt.html`, optional `tests/test_backup_db_endpoint.py`
  - _Requirements: 1.1, 2.11, 3.1, 6.1, 8.4, 9.1_

- [x] 48. Update `docs/ARCHITECTURE.md` with a "UI Polish (Phase 6)" section
  - Document the three-row header structure, the Tools dropdown dispatch pattern (`closeAllPopovers` + `runToolsAction`), the Clickable dates delegation pattern (`[data-jump-date]` + `handleClickableDateActivation`), the chart host resize persistence via `ResizeObserver` + the two scope keys, and the heatmap alpha / text color changes per design 3.1–3.9
  - Reference Req 10.7 and 10.8: zero new dependencies, zero schema change, single new backend endpoint
  - _Requirements: 1.1, 2.11, 6.1, 8.4, 9.1, 10.7, 10.8_

- [x] 49. Update `docs/HANDOFF.md` with a blurb on Backup DB and the new localStorage keys
  - Add a short section on the new Backup DB action (what it does, where backups land, that the user should avoid clicking during an active import)
  - Note the new localStorage keys `tj_tv_explore_height` and `tj_tv_daydetail_height` and that a corrupted / missing value falls back to the default height
  - Skip this task if the handoff is already complete from prior phases and this information is redundant
  - _Requirements: 2.11, 8.4, 8.6, 8.7_

- [x] 50. Update `docs/KNOWN_ISSUES.md` only if a caveat surfaced during implementation
  - Skip this task when implementation revealed no user-visible limitation per the project convention
  - Otherwise document the caveat along with a workaround
  - _Requirements: 10.1_

## Notes

- Tasks marked with `*` (for example `- [ ]* 15.`, `- [ ]* 17.`, `- [ ]* 29.`, `- [ ]* 39.`, `- [ ]* 44.`, `- [ ]* 45.`) are optional PBT or unit-test work and can be skipped for a faster MVP per the project's PBT convention. No implementation task is ever marked optional.
- Parts A, B, C, D, and E ship independently:
  - **Part A alone** is a complete header redesign: the three-row layout, Tools dropdown, Today button, Reset placement, and Row_3 contextual bars all work end-to-end without any of the other parts. The new `POST /api/backup-db` endpoint ships with Part A because the Tools dropdown dispatches to it.
  - **Part B alone** turns every designated date cell into a Clickable_Date and relies only on the pre-existing `openDayDetail`. Ships independently of Part A.
  - **Part C alone** adds drag-to-resize + per-scope height persistence to both chart host classes. Ships independently of A and B.
  - **Part D alone** is a one-line JS change and a two-rule CSS change — the minimum-risk ship of the five.
  - **Part E** closes out the docs after the code ships.
- Each leaf task references specific sub-requirements (Requirement.SubRequirement format) for traceability, and cross-references design sections 3.1 through 3.9 for the mapping between requirement and implementation.
- Property tests are placed immediately after the primitives they validate (P3 at end of Part A, P5 at end of Part B, P6 at end of Part C, P7 at end of Part D) so regressions surface during implementation rather than after integration.
- No npm, no bundlers, no build step, no new Python dependencies — `fast-check` loads via CDN, `tests/test_backup_db_endpoint.py` uses stdlib `unittest`, `shutil` is stdlib, and all other code lives in `dashboard.html` and `server.py`.
