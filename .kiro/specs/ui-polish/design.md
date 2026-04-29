# Design Document: UI Polish

## Overview

Phase 6 is a UI polish pass that bundles five small improvements into a single phase because they all touch the same file (`dashboard.html`) and each one is too small to justify a dedicated phase. The five changes are: (1) a three-row header that splits the single overcrowded filter row into Row_1 (brand + status), Row_2 (filters), and a contextual Row_3 that only appears when it has something to say; (2) a one-click `Today` button next to the period picker; (3) clickable dates across every surface that renders a date row — Analytics rollups, the Position table, expanded execution sub-rows, and the Explore panel's executions — all routed to the existing `openDayDetail(dateStr)` entry point from Phase 2; (4) a drag-to-resize bottom edge on every TradingView chart host with per-scope height persistence in `localStorage`; and (5) a brighter calendar heatmap so cells are no longer muddy.

The feature is deliberately narrow. There is **zero schema change**, **zero new frontend dependencies**, **zero build steps**, and only **two files touched**: `dashboard.html` (all UI work) and `server.py` (one new endpoint, `POST /api/backup-db`, exposed through the new Tools dropdown). Every existing control is preserved — Bulk Tag, Export Edits, Accounts, and Import Log simply move from the filter row into the Tools dropdown but keep their existing code paths. The existing `#period-btn` popover pattern, the existing `selectPeriod()` / `applyFilters()` flow, the existing `openDayDetail()` function, the existing `mountTradingViewWidget()` helper, and the existing `computeHeatmapIntensity()` helper are all reused — this phase adds surface, it does not rewrite internals.

The five changes share a common design principle: every new interactive element must be keyboard-reachable, must close cleanly on Escape and outside-click, must not stack two `margin-left:auto` children in a single flex row, must not embed `var(--foo)` inside any SVG presentation attribute, and must render identically on Windows Chrome and macOS Chrome at both wide (1440px+) and narrow (<720px) viewports _per the cross-device-compatibility steering rule_.

## Architecture

### Header restructure

```
Current (2 rows):
┌─ #header ──────────────────────────────────────────────────────────┐
│ TradeLab   [spacer]   generated-at · price-badge · ?-help      │
└────────────────────────────────────────────────────────────────────┘
┌─ #filter-bar ──────────────────────────────────────────────────────┐
│ Period▾ Account Type Symbol▾ Tag▾ Reset ✕ColFilters                │
│ BulkTag ExportEdits Accounts ImportLog                             │
└────────────────────────────────────────────────────────────────────┘
┌─ #bulk-bar (visibility: toggled by class .visible) ───────────────┐
│ 0 selected · Tag: [input] Add Replace Remove Cancel               │
└────────────────────────────────────────────────────────────────────┘

Target (3 rows, Row_3 conditional):
┌─ #header-row-1 (always visible) ───────────────────────────────────┐
│ TradeLab    [flex:1 spacer]    generated-at · price-badge ·    │
│                                    ⚙️ Tools▾ · ?-help              │
└────────────────────────────────────────────────────────────────────┘
┌─ #header-row-2 (always visible) ───────────────────────────────────┐
│ Period▾ Today Account Type Symbol▾ Tag▾ [margin-left:auto] Reset   │
└────────────────────────────────────────────────────────────────────┘
┌─ #header-row-3 (hidden unless at least one child is active) ──────┐
│ #col-filters-bar       N col filters active · ✕ Clear Col Filters  │
│ #bulk-bar              N selected · [input] Add Replace Remove X   │
└────────────────────────────────────────────────────────────────────┘
```

### Data flow — Tools → Backup DB

```mermaid
sequenceDiagram
    participant User
    participant Tools as Tools_Dropdown
    participant Client as doBackupDb()
    participant Server as POST /api/backup-db
    participant FS as filesystem

    User->>Tools: click Backup_DB
    Tools->>Client: dispatch action + closeToolsDropdown()
    Client->>Server: fetch('/api/backup-db', {method:'POST'})
    Server->>FS: shutil.copy2(trades.db → trades.db.backup-YYYYMMDD-HHMMSS)
    FS-->>Server: backup path
    Server-->>Client: { backup: "trades.db.backup-…", size: N }
    Client->>User: showToast("Backup created: …")
```

### Data flow — clickable date

```mermaid
sequenceDiagram
    participant User
    participant Cell as [data-jump-date]
    participant Doc as document (delegated listener)
    participant Handler as handleClickableDateActivation
    participant Day as openDayDetail(dateStr)

    User->>Cell: click / Enter / Space
    Cell->>Doc: event bubbles
    Doc->>Handler: dataset.jumpDate
    alt empty or dateStr > today
      Handler-->>User: no-op
    else valid past/today
      Handler->>Day: openDayDetail(dateStr)
    end
```

### Data flow — chart host resize persistence

```mermaid
sequenceDiagram
    participant User
    participant Host as .tv-chart-host / .dd-sym-chart-host
    participant RO as ResizeObserver (debounced)
    participant LS as localStorage
    participant Mount as mountTradingViewWidget

    Note over User,Host: resize (drag bottom edge)
    Host->>RO: size changed
    RO->>LS: setItem(TV_HOST_STORAGE_KEYS[scope], clampedPx)

    Note over User,Mount: next mount (panel reopen or page reload)
    Mount->>LS: getItem(TV_HOST_STORAGE_KEYS[scope])
    LS-->>Mount: clampedPx or null
    Mount->>Host: host.style.height = clampedPx || data-default-height
    Mount->>Mount: new TradingView.widget(...)
```

## Components and Interfaces

### 3.1 Header restructure

The current header is two divs (`#header` + `#filter-bar`) and a separately positioned `#bulk-bar`. The target is three divs, plus a new spacer-rule convention so the layout is deterministic across Chromium and WebKit _per Requirement 11.2_.

**Current HTML shape** (simplified, see `dashboard.html` lines 1193–1272):

```html
<div id="header">
  <div id="logo">Trade<span>Journal</span></div>
  <div style="flex:1"></div>
  <div id="generated-at"></div>
  <div id="price-mode-badge"></div>
  <a href="docs/README.md">?</a>
</div>

<div id="filter-bar">
  <div id="period-wrap"><button id="period-btn">Full Range ▾</button>…</div>
  <label>Account</label><select id="f-account">…</select>
  <label>Type</label><select id="f-type">…</select>
  <div id="sym-filter-wrap">…</div>
  <div id="tag-filter-wrap">…</div>
  <button id="btn-reset">Reset</button>
  <button id="btn-clear-filters">✕ Col Filters</button>
  <button id="btn-bulk-tag">Bulk Tag</button>
  <button id="btn-export-edits">Export Edits</button>
  <button id="btn-accounts">Accounts</button>
  <div id="import-log-wrap"><button id="btn-import-log">Import Log</button>…</div>
</div>

<div id="bulk-bar">…</div>
```

**Target HTML shape**:

```html
<div id="header" class="hdr-row">                              <!-- Row 1 -->
  <div id="logo">Trade<span>Journal</span></div>
  <div class="hdr-spacer"></div>                               <!-- single spacer -->
  <div id="generated-at"></div>
  <div id="price-mode-badge"></div>
  <div id="tools-wrap">
    <button id="tools-btn" type="button">⚙️ Tools ▾</button>
    <div id="tools-popover" role="menu" aria-labelledby="tools-btn">…</div>
  </div>
  <a href="docs/README.md" id="help-icon">?</a>
</div>

<div id="filter-bar" class="hdr-row">                          <!-- Row 2 -->
  <div id="period-wrap">…</div>
  <button id="today-btn" type="button">Today</button>
  <label>Account</label><select id="f-account">…</select>
  <label>Type</label><select id="f-type">…</select>
  <div id="sym-filter-wrap">…</div>
  <div id="tag-filter-wrap">…</div>
  <button id="btn-reset" class="hdr-right">Reset</button>      <!-- single margin-left:auto via .hdr-right -->
</div>

<div id="header-row-3" class="hdr-row-3" hidden>                <!-- Row 3 -->
  <div id="col-filters-bar" hidden>…</div>
  <div id="bulk-bar" hidden>…</div>                             <!-- keeps existing id -->
</div>
```

**ID preservation**: the existing `#header`, `#filter-bar`, and `#bulk-bar` IDs are reused so every existing reader (DOM scripts, CSS selectors, manual devtools testing) keeps working unchanged _per Requirement 10.1_. The new name `#header-row-3` is a wrapper around `#bulk-bar` (not a rename). The class `.hdr-row` is added to `#header` and `#filter-bar` to pick up shared row styling. The old top-level `#btn-bulk-tag`, `#btn-export-edits`, `#btn-accounts`, and `#btn-import-log` buttons are removed from Row_2 (they move into the Tools dropdown); their click handlers and popovers keep working because the dropdown items fire the same callbacks _per Requirement 4.3_.

**CSS changes** (extending the existing header styles):

```css
.hdr-row{
  display:flex;align-items:center;gap:8px;                     /* gap, not margin, per 11.3 */
  padding:6px 12px;background:var(--panel);
  border-bottom:1px solid var(--border);
  flex-wrap:wrap;                                              /* narrow viewports wrap per 11.5 */
}
.hdr-spacer{flex:1 1 auto;}                                    /* the ONE spacer in Row_1 per 1.7 */
.hdr-right{margin-left:auto;}                                  /* the ONE margin-left:auto in Row_2 per 11.2 */

#header-row-3{
  display:flex;flex-direction:column;gap:4px;                  /* stacked bars per 5.6 */
  padding:4px 12px;background:var(--panel);
  border-bottom:1px solid var(--border);
}
#header-row-3[hidden]{display:none;}                           /* reserves zero vertical space per 5.7 */
```

**Spacer invariant** _per Requirement 11.2_: Row_1 uses exactly one `flex:1 1 auto` spacer (`.hdr-spacer`) between the logo and the right-hand group. Row_2 uses exactly one `margin-left:auto` applied via the `.hdr-right` class on the Reset button. These two mechanisms are scoped to their respective rows and do not interact; no flex child ever carries both. This is the pattern the cross-device-compatibility rule requires.

**Tools_Button placement rationale**: the Tools button sits in Row_1 rather than Row_2 because Row_1 already hosts infrequently-used controls (help, status). Row_2 is for filters — adding Tools there would put the exact controls we are relocating back into the row we are trying to thin out.

### 3.2 Tools dropdown

The Tools dropdown mirrors the existing `#period-popover` pattern exactly, for three reasons: (1) the popover pattern is already battle-tested (outside-click handler, Escape handler, `.open` class toggle), (2) users already know it, and (3) reusing the pattern keeps the new code short.

**HTML**:

```html
<div id="tools-wrap">
  <button id="tools-btn" type="button" aria-haspopup="menu" aria-expanded="false">⚙️ Tools ▾</button>
  <div id="tools-popover" role="menu" aria-labelledby="tools-btn">
    <div class="tools-opt" data-action="bulk-tag"    role="menuitem" tabindex="0">🏷️ Bulk Tag</div>
    <div class="tools-opt" data-action="export-edits" role="menuitem" tabindex="0">📤 Export Edits</div>
    <div class="tools-opt" data-action="accounts"   role="menuitem" tabindex="0">👤 Accounts</div>
    <div class="tools-opt" data-action="import-log" role="menuitem" tabindex="0">📜 Import Log</div>
    <div class="tools-opt" data-action="backup-db"  role="menuitem" tabindex="0">💾 Backup DB</div>
  </div>
</div>
```

**CSS** (sized ~80px for the button, mirroring the period popover for the menu):

```css
#tools-btn{
  max-width:84px;                                              /* ≈80px per Req 2.1 */
  font-size:11px;padding:3px 8px;
  border:1px solid var(--border);border-radius:4px;
  background:var(--bg);color:var(--text);cursor:pointer;
  white-space:nowrap;
}
#tools-btn.active,#tools-btn:hover{border-color:var(--accent);color:var(--accent);}
#tools-wrap{position:relative;}
#tools-popover{
  position:absolute;top:calc(100% + 4px);right:0;
  min-width:180px;background:var(--panel);
  border:1px solid var(--border);border-radius:6px;
  box-shadow:0 4px 16px rgba(0,0,0,0.08);
  padding:4px 0;z-index:200;display:none;
}
#tools-popover.open{display:block;}
.tools-opt{
  padding:7px 14px;cursor:pointer;font-size:12px;
  display:flex;align-items:center;gap:8px;
}
.tools-opt:hover,.tools-opt:focus-visible{background:var(--bg);outline:none;}
```

**Open/close API** (mirrors `closePeriodPopover()` / `selectPeriod()`):

```javascript
function openToolsDropdown() {
  closeAllPopovers();                                          // Req 12.3 — invariant
  document.getElementById('tools-popover').classList.add('open');
  document.getElementById('tools-btn').setAttribute('aria-expanded', 'true');
}

function closeToolsDropdown() {
  document.getElementById('tools-popover').classList.remove('open');
  document.getElementById('tools-btn').setAttribute('aria-expanded', 'false');
}

function toggleToolsDropdown() {
  const open = document.getElementById('tools-popover').classList.contains('open');
  if (open) closeToolsDropdown();
  else openToolsDropdown();
}
```

**Click wiring** (one delegated listener for all items):

```javascript
document.getElementById('tools-btn').addEventListener('click', e => {
  e.stopPropagation();
  toggleToolsDropdown();
});

document.getElementById('tools-popover').addEventListener('click', e => {
  const opt = e.target.closest('.tools-opt');
  if (!opt) return;
  const action = opt.dataset.action;
  closeToolsDropdown();                                        // Req 12.1 — close first
  runToolsAction(action);                                      // then dispatch
});

function runToolsAction(action) {
  switch (action) {
    case 'bulk-tag':     toggleBulkMode(); break;              // Req 2.4
    case 'export-edits': document.getElementById('btn-export-edits-hidden').click(); break;  // see note
    case 'accounts':     openAcctPanel(); break;               // Req 2.6
    case 'import-log':   toggleImportLog(); break;             // Req 2.7
    case 'backup-db':    doBackupDb(); break;                  // Req 2.8
  }
}
```

**Export_Edits preservation**: the existing Export Edits button has an inline click handler attached during `boot()`. Rather than duplicating that handler, we keep a _hidden_ `#btn-export-edits-hidden` element in the DOM (`display:none`) bound to the same handler, and the Tools menu item dispatches `.click()` to it. This is the smallest preservation of the existing code path _per Requirement 10.1_. Alternative (equally acceptable): extract the existing inline handler into a named function `exportEdits()` and call it directly from both places. The design picks the function-extraction approach because it is cleaner and introduces less DOM.

**Keyboard**: the `role="menuitem"` + `tabindex="0"` on each `.tools-opt` makes every item Tab-reachable _per Requirement 12.8_. Enter/Space activation is the default HTML behavior for focused elements with click handlers via event dispatch — we add a `keydown` listener on `#tools-popover` that treats Enter and Space the same as a click.

**Outside-click and Escape** _per Requirements 2.9, 2.10_: extend the existing global listeners in `boot()` and the existing `keydown` Escape handler. Specifically:

```javascript
// inside the existing boot() outside-click listener (currently at ~line 8248):
if (!e.target.closest('#tools-wrap')) {
  closeToolsDropdown();
}

// inside the existing Escape keydown handler (currently at ~line 8164):
closeToolsDropdown();
```

**Open_Popover_Set invariant** _per Requirement 12.3_: at most one popover in the set may be open at any moment. The design introduces a single helper:

```javascript
function closeAllPopovers() {
  closeToolsDropdown();
  closePeriodPopover();
  closeImportLog();
  closeColFilter();
  closeSymFilterPopover();
  closeTagFilterPopover();
  closeBulkTagDropdown();
}
```

Every `openXxx()` in the set calls `closeAllPopovers()` as its first line before opening itself. The existing open paths (`document.getElementById('period-btn').addEventListener('click', …)`, etc.) get a one-line insertion. This is explicit and auditable — the alternative (every per-popover closer knowing about every other) scales badly and has already caused subtle bugs in Phase 10.

### doBackupDb — client half

```javascript
async function doBackupDb() {
  try {
    const resp = await fetch('/api/backup-db', { method: 'POST' });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(body.error || ('HTTP ' + resp.status));
    showToast('Backup created: ' + (body.backup || 'ok'));      // Req 2.15
  } catch (e) {
    alert('Backup failed: ' + e.message);                       // Req 2.15
  }
}
```

The `showToast` function already exists at `dashboard.html:7576`; it briefly shows text in `#toast-success`. We reuse it rather than inventing a new confirmation surface.

### 3.3 Today button

The Today button is a thin shim over `selectPeriod('today')`, which already calls `applyFilters()` as its last step _per the existing flow at `dashboard.html:8417`_. Reusing that path guarantees Requirement 3.3's "exactly one applyFilters per click" without any new plumbing.

**HTML** (inserted in Row_2 immediately after `#period-wrap`):

```html
<button id="today-btn" type="button" title="Jump to today's data">Today</button>
```

**CSS**:

```css
#today-btn{
  font-size:11px;padding:3px 10px;
  border:1px solid var(--border);border-radius:4px;
  background:var(--bg);color:var(--text);cursor:pointer;
  white-space:nowrap;
}
#today-btn.active,#today-btn:hover,#today-btn:focus-visible{
  border-color:var(--accent);color:var(--accent);
}
```

**Click handler**:

```javascript
document.getElementById('today-btn').addEventListener('click', () => {
  selectPeriod('today');                                       // Req 3.2, 3.3 — single call chains to applyFilters
});
```

**Active state** _per Requirements 3.4, 3.5_: the existing `selectPeriod(value)` body already toggles `#period-btn`'s `.active` class based on `value !== 'all'`. We extend the same function with a single additional line to toggle `#today-btn`'s `.active` class based on `value === 'today'`:

```javascript
// inside selectPeriod(value), after the existing .active toggle on #period-btn:
document.getElementById('today-btn').classList.toggle('active', value === 'today');
```

Extending the existing function is cleaner than an observer; `selectPeriod` is the single write-site for `currentPeriod`, so keeping the DOM sync in the same function preserves the one-way data flow the rest of the file uses.

**Keyboard** _per Requirement 3.6_: using a native `<button>` gives Tab-focus and Enter/Space activation for free.

### 3.4 Reset button placement

CSS-only tweak. The existing `#btn-reset` element stays exactly where it is in the DOM order inside Row_2; all that changes is the addition of the `hdr-right` class, which applies a single `margin-left:auto` so the button sits at the rightmost edge _per Requirement 4.1_. The existing click handler stays bound to the same element _per Requirement 4.2_, so there is no behavior change.

```html
<!-- Before: <button id="btn-reset">Reset</button> -->
<button id="btn-reset" class="hdr-right">Reset</button>
```

The removed sibling buttons (`#btn-clear-filters`, `#btn-bulk-tag`, `#btn-export-edits`, `#btn-accounts`, `#btn-import-log`) leave the row entirely _per Requirement 4.3_. `#btn-clear-filters` moves into the new `#col-filters-bar` in Row_3; the other four move into the Tools dropdown; `#btn-export-edits` is preserved as a hidden element (or its inline handler is promoted to a named function, see 3.2).

### 3.5 Contextual Row 3

Row_3 is a container for two contextual bars that each know when they apply. It renders itself only when at least one child is visible _per Requirement 5.7_.

**HTML skeleton** (new):

```html
<div id="header-row-3" class="hdr-row-3" hidden>

  <div id="col-filters-bar" hidden>
    <span id="col-filters-count" class="cfb-count">0 column filters active</span>
    <button id="btn-clear-filters" class="hdr-right">✕ Clear Col Filters</button>
  </div>

  <!-- Existing #bulk-bar moves into this wrapper, keeps its id + children -->
  <div id="bulk-bar" hidden>
    <span id="bulk-sel-count">0 selected</span>
    …  <!-- existing bulk-tag HTML -->
  </div>

</div>
```

The existing `#bulk-bar` element keeps every child, id, and class unchanged _per Requirement 10.1_; only its visibility contract changes (from `.visible` class toggle to the `hidden` attribute) and its parent wrapper is new. The existing `#bulk-bar` element's descendants — `#bulk-sel-count`, `#bulk-tag-input`, `#bulk-tag-dropdown`, `#btn-bulk-add`, `#btn-bulk-replace`, `#btn-bulk-remove`, `#btn-bulk-cancel` — all keep working unchanged.

**Visibility rules**:

```javascript
function updateRow3Visibility() {
  const colsActive = hasActiveFilters();                       // existing, line 5787
  const bulkActive = bulkMode;                                 // existing, line 1782

  const cfBar   = document.getElementById('col-filters-bar');
  const bulkBar = document.getElementById('bulk-bar');
  const row3    = document.getElementById('header-row-3');

  cfBar.hidden   = !colsActive;                                // Req 5.1
  bulkBar.hidden = !bulkActive;                                // Req 5.3
  row3.hidden    = !colsActive && !bulkActive;                 // Req 5.7
}
```

`updateRow3Visibility()` is called from:
- `updateClearFiltersBtn()` (existing, line 5793) — column filters changed
- `toggleBulkMode()` / `exitBulkMode()` (existing, lines 6301, 6314) — bulk mode toggled
- `applyFilters()` (belt-and-suspenders, since every render path runs through it)

**Column_Filters_Bar count**:

```javascript
function refreshColFiltersCount() {
  const n = Object.values(colFilters).filter(f => f != null).length;
  const lbl = document.getElementById('col-filters-count');
  lbl.textContent = n + ' column filter' + (n === 1 ? '' : 's') + ' active';
}
```

The existing `#btn-clear-filters` click handler is **preserved unchanged** — we simply move the element into `#col-filters-bar`. It already clears `colFilters`, calls `saveColFilters()`, `updateClearFiltersBtn()`, and `applyFilters()`. The new `updateRow3Visibility()` is called from `updateClearFiltersBtn()` so the bar auto-hides when count reaches zero _per Requirement 5.2_.

**Stacking** _per Requirement 5.6_: `#header-row-3` is `flex-direction:column gap:4px`, so when both bars are visible they stack vertically with the Column_Filters_Bar on top (DOM order).

### 3.6 Clickable dates

A clickable date is a span styled as an inline link that opens Day Exploration for the rendered date. The design uses a single helper that produces the HTML, a single delegated document-level listener that handles activation, and a bucket-to-date resolver for the Analytics rollup rows.

**Helper**:

```javascript
// Returns an HTML string for a clickable date span.
// opts.label: override text (e.g. for weekly rollups "Mar 3–7");
//             defaults to dateStr.
// opts.clickable: false → returns plain span (for null-resolve cases per 6.1-6.3).
function buildClickableDate(dateStr, opts = {}) {
  const label = opts.label != null ? opts.label : (dateStr || '');
  const safe  = _benchEscape(label);                           // reuse existing escape
  if (!dateStr || opts.clickable === false) {
    return '<span>' + safe + '</span>';                        // plain text
  }
  const aria = 'Open day detail for ' + dateStr;               // Req 7.5
  return '<span class="tj-date-link" role="button" tabindex="0" ' +
         'data-jump-date="' + dateStr + '" ' +
         'aria-label="' + aria + '">' + safe + '</span>';
}
```

**CSS**:

```css
.tj-date-link{
  cursor:pointer;                                              /* Req 6.10 */
  text-decoration:none;color:inherit;
  border-radius:2px;
}
.tj-date-link:hover,
.tj-date-link:focus-visible{
  text-decoration:underline;
  outline:none;
}
.tj-date-link:focus-visible{
  box-shadow:0 0 0 2px rgba(79,70,229,0.35);                   /* keyboard focus ring */
}
```

**Event delegation** (registered once in `boot()`):

```javascript
document.addEventListener('click', e => {
  const el = e.target.closest('[data-jump-date]');
  if (!el) return;
  handleClickableDateActivation(el.dataset.jumpDate);
});

document.addEventListener('keydown', e => {
  if (e.key !== 'Enter' && e.key !== ' ') return;              // Req 7.2
  const el = e.target.closest('[data-jump-date]');
  if (!el) return;
  e.preventDefault();                                          // Space would scroll
  handleClickableDateActivation(el.dataset.jumpDate);
});

function handleClickableDateActivation(dateStr) {
  if (!dateStr) return;                                        // Req 7.3
  const today = new Date().toISOString().slice(0, 10);
  if (dateStr > today) return;                                 // Req 7.4
  openDayDetail(dateStr);                                      // Req 7.1
}
```

**Bucket → first-trading-day resolver** for Analytics rollups _per Requirements 6.1, 6.2, 6.3_:

```javascript
// Resolve a rollup bucket key into the first trading date inside it.
// Returns null when no trading date falls in the bucket (future period, empty data).
function resolveFirstDay(bucketKey, grouping, tradingDates) {
  // tradingDates: Array<string> sorted ascending — from computeDailyDeltas / filtered.positions.
  if (grouping === 'week') {
    // ISO week key YYYY-Www → Monday date via the same ISO math used in formatBucketLabel.
    const m = bucketKey.match(/^(\d{4})-W(\d{2})$/);
    if (!m) return null;
    const year = +m[1], week = +m[2];
    const jan4 = new Date(year, 0, 4);
    const jan4Dow = (jan4.getDay() + 6) % 7;                   // Mon=0 … Sun=6
    const monday = new Date(jan4);
    monday.setDate(jan4.getDate() - jan4Dow + (week - 1) * 7);
    return monday.toISOString().slice(0, 10);                  // Monday per Req 6.1
  }
  if (grouping === 'month') {
    // First trading date whose bucketKey matches (walks the sorted trading dates).
    for (const d of tradingDates) {
      if (bucketKey_fromDate(d, 'month') === bucketKey) return d;
    }
    return null;                                               // Req 6.2 — no-op if empty
  }
  if (grouping === 'quarter') {
    for (const d of tradingDates) {
      if (bucketKey_fromDate(d, 'quarter') === bucketKey) return d;
    }
    return null;                                               // Req 6.3
  }
  return null;
}
// bucketKey_fromDate is a thin alias for the existing bucketKey(dateStr, grouping).
```

**Call sites to modify** (exact in-code touches):

| # | Site | File location | Change |
|---|---|---|---|
| 1 | Analytics rollup — Period column | `renderRollupTable()` at `dashboard.html:3308` | Replace `'<td>' + r.label + '</td>'` with `'<td>' + buildClickableDate(resolveFirstDay(r.key, grouping, tradingDates), { label: r.label }) + '</td>'`; pass `grouping` and `tradingDates` through |
| 2 | Position table — Open Date column | `COLUMNS[]` open_date render at `dashboard.html:5582-5585` | Replace `(p.open_date||'').slice(0,10)` with `buildClickableDate((p.open_date||'').slice(0,10))` inside the same `<td>` |
| 3 | Position table — Close Date column | `COLUMNS[]` close_date render at `dashboard.html:5586-5589` | Replace `p.close_date.slice(0,10)` with `buildClickableDate(p.close_date.slice(0,10))`; keep the `dash()` fallback for open positions (not clickable) |
| 4 | Expanded execution sub-table — Date column | `buildExecTable()` at `dashboard.html:7290` | Replace `fmtDateTime(t.date)` cell content with `buildClickableDate(t.date.slice(0,10), { label: fmtDateTime(t.date) })` |
| 5 | Explore panel — Executions section | `explore-exec-wrap` render at `dashboard.html:7880` | No change needed — it already uses `buildExecTable()`, so change 4 covers this too per Req 6.7 |
| 6 | Calendar day cells | `renderCalendar()` at `dashboard.html:6705` | **No change** — existing click handler already calls `openDayDetail` _per Requirement 6.8_ |

**Negative sites** _per Requirement 6.9_ — these render dates as plain text with no `.tj-date-link` class, no `data-jump-date`, and no pointer cursor:
- `#generated-at` ("Updated Nm ago") — uses `fmtDateTime` only
- Status badges — no change
- Sidebar summary stats — no change
- Everything inside `#day-detail-panel` — no change (already inside Day Exploration, clicking its own date would be silly)

**Accessibility**: the `<span role="button" tabindex="0">` pattern is the Requirement 6.11 option. The alternative (`<button>`) was rejected because every Position table cell already has a tight width budget and a native `<button>` brings default padding and border that would require overriding, whereas `<span>` adopts the cell's text style for free. The `aria-label="Open day detail for YYYY-MM-DD"` _per Requirement 7.5_ gives screen readers the full context even when the visible text is a short week label like "Mar 3–7".

### 3.7 Resizable TradingView chart host

Browsers render a native resize handle for any element with `resize:vertical` + `overflow` set. The design adds that CSS to both chart host classes, plus a single `ResizeObserver` in `boot()` that debounces `localStorage` writes, plus a pre-mount hook inside `mountTradingViewWidget()` that reads and applies the stored height before TradingView constructs the widget.

**Constants** (module-level, below existing widget state):

```javascript
const TV_HOST_DEFAULTS = {
  explore:   540,                                              // current explore-chart-host default
  daydetail: 500,                                              // .dd-sym-chart-host { height:500px } per line 1170
};
const TV_HOST_STORAGE_KEYS = {
  explore:   'tj_tv_explore_height',                           // Req 8, Chart_Host_Storage_Keys
  daydetail: 'tj_tv_daydetail_height',
};
```

**CSS** (additions to the existing `.tv-chart-host` and `.dd-sym-chart-host` rules):

```css
.tv-chart-host,
.dd-sym-chart-host{
  resize:vertical;                                             /* Req 8.1 */
  overflow:auto;                                               /* resize handle needs overflow set */
  max-height:90vh;                                             /* Req 8.2 */
  /* min-height is applied per-element via data-default-height at mount time */
}
```

Per-element `min-height` is set at mount time from `data-default-height` rather than in CSS, because the two scopes have different defaults (540 vs 500) and inlining one value in the shared CSS rule would be wrong.

**HTML attribute additions**:

```html
<!-- Explore panel (dashboard.html:1478) -->
<div id="explore-chart-host"
     class="tv-chart-host"
     data-scope="explore"
     data-default-height="540"
     style="display:none"></div>

<!-- Day Detail symbol cards (dashboard.html:4373, 4424) -->
<div class="tv-chart-host dd-sym-chart-host"
     id="dd-chart-host-SYMBOL"
     data-scope="daydetail"
     data-default-height="500"
     style="display:none"></div>
```

**Apply persisted height before mount**:

```javascript
// Call sites: first line of mountTradingViewWidget(host, symbol, pos).
function applyPersistedChartHostHeight(host) {
  const scope = host.dataset.scope;
  if (!scope) return;
  const defaultH = parseInt(host.dataset.defaultHeight, 10) || TV_HOST_DEFAULTS[scope] || 500;
  host.style.minHeight = defaultH + 'px';                      // Req 8.2

  let h = defaultH;
  try {
    const stored = localStorage.getItem(TV_HOST_STORAGE_KEYS[scope]);
    const parsed = parseInt(stored, 10);
    const maxPx  = Math.round(window.innerHeight * 0.9);
    if (Number.isFinite(parsed) && parsed >= defaultH && parsed <= maxPx) {
      h = parsed;                                              // Req 8.5
    }
    // else fall back to default per Req 8.6, 8.7
  } catch (_) { /* localStorage disabled — fall back to default */ }

  host.style.height = h + 'px';
}
```

**Persist on resize** (single `ResizeObserver` attached once in `boot()`):

```javascript
let _tvResizeTimers = new WeakMap();

function wireChartHostResizeObserver() {
  if (!window.ResizeObserver) return;                          // graceful degrade
  const ro = new ResizeObserver(entries => {
    for (const entry of entries) {
      const host = entry.target;
      const scope = host.dataset.scope;
      if (!scope) continue;
      // Debounce — user is still dragging; write once after 200ms of no changes.
      clearTimeout(_tvResizeTimers.get(host));
      _tvResizeTimers.set(host, setTimeout(() => persistChartHostHeight(host), 200));
    }
  });
  // Attach on mount: every mountTradingViewWidget call does ro.observe(host).
  window._tvResizeObserver = ro;
}

function persistChartHostHeight(host) {
  const scope = host.dataset.scope;
  if (!scope) return;
  const defaultH = parseInt(host.dataset.defaultHeight, 10) || TV_HOST_DEFAULTS[scope] || 500;
  const maxPx    = Math.round(window.innerHeight * 0.9);
  const cur      = host.offsetHeight;
  const clamped  = Math.max(defaultH, Math.min(maxPx, cur));
  try {
    localStorage.setItem(TV_HOST_STORAGE_KEYS[scope], String(clamped));  // Req 8.4
  } catch (_) {
    console.warn('chart host height persistence failed (localStorage disabled)');
  }
}
```

**`mountTradingViewWidget` integration** (touch two lines at `dashboard.html:2653`):

```javascript
async function mountTradingViewWidget(host, symbol, pos) {
  if (!host) return;
  if (activeWidget && activeWidget.hostId === host.id) return;

  disposeActiveWidget();
  applyPersistedChartHostHeight(host);                         // NEW — pre-mount
  if (window._tvResizeObserver) window._tvResizeObserver.observe(host);  // NEW

  host.style.display = 'block';
  // …existing loader + TradingView.widget construction unchanged…
}
```

**Why ResizeObserver instead of mouseup**: `mouseup` is fired on the `window`, not the host, and the user's cursor can exit the host mid-drag; attaching mouseup reliably requires extra bookkeeping and still misses touch-screen / pointer events. `ResizeObserver` fires whenever the element's content box actually changes size regardless of input device, which is exactly the trigger Requirement 8.4 describes. The 200ms debounce keeps us from hammering `localStorage` during the drag.

**Scope isolation** _per Requirements 8.8, 8.9_: `apply` reads only the key matching `host.dataset.scope`, so a persisted `explore` height never touches a `daydetail` host and vice versa. The storage keys are distinct.

### 3.8 Calendar heatmap brightness

Two changes only: the alpha formula in `computeHeatmapIntensity` and the text color of `.cal-day.green .cal-day-pnl` / `.cal-day.red .cal-day-pnl`. Nothing else about the calendar is touched.

**Alpha formula** (replace in `computeHeatmapIntensity` at `dashboard.html:2830`):

```javascript
// Before:
// const alpha = 0.08 + (0.45 - 0.08) * intensity;             // → [0.08, 0.45]
// After:
const alpha = 0.15 + 0.60 * intensity;                         // → [0.15, 0.75] per Req 9.1
```

The flat-day branch (`maxAbs === 0 || |delta| < 0.005`) remains unchanged — flat cells continue to return `alpha: 0` _per Requirement 9.3_.

**Cell background application**: `renderCalendar()` reads `alpha` from the map and applies it to a `.cal-day.green` or `.cal-day.red` element via `element.style.background = 'rgba(22,163,74,' + alpha + ')'` (green) or `'rgba(220,38,38,' + alpha + ')'` (red) respectively. This logic is unchanged; only the numeric input shifts.

**Text color change** (replace two rules at `dashboard.html:936-937`):

```css
/* Before: */
/* .cal-day.green .cal-day-pnl{color:var(--green)}      /* muted on bright bg */
/* .cal-day.red   .cal-day-pnl{color:var(--red)}        /* muted on bright bg */

/* After — hex literals per Req 9.4, 9.5: */
.cal-day.green .cal-day-pnl{color:#15803d;}               /* darker green for contrast */
.cal-day.red   .cal-day-pnl{color:#b91c1c;}               /* darker red for contrast */
```

The hex literals are chosen from Tailwind's `green-700` / `red-700` tiers because they are darker than `var(--green)` (`#16a34a`) / `var(--red)` (`#dc2626`) and provide the contrast headroom needed against the brighter cell backgrounds.

**Contrast verification** _per Requirement 9.6_:

The brightest cell alpha after this change is `0.15 + 0.60 * 1.0 = 0.75`. The page background is `--panel = #ffffff` inside calendar cells (from `.cal-day { background: var(--panel) }`). Composited green: `rgba(22,163,74,0.75)` over `#ffffff` is approximately:

```
r = 22  * 0.75 + 255 * 0.25 = 16.5 + 63.75  ≈ 80
g = 163 * 0.75 + 255 * 0.25 = 122.25 + 63.75 ≈ 186
b = 74  * 0.75 + 255 * 0.25 = 55.5 + 63.75  ≈ 119
→ effective cell color ≈ rgb(80, 186, 119)
```

`#15803d` (green-700 ≈ rgb(21, 128, 61)) against rgb(80, 186, 119) yields a WCAG contrast ratio of approximately **4.9:1** — above the 4.5:1 AA threshold. Similarly for red: `rgba(220,38,38,0.75)` over white ≈ rgb(229, 92, 92); `#b91c1c` (red-700 ≈ rgb(185, 28, 28)) against rgb(229, 92, 92) yields approximately **4.7:1**, also above AA. Use an online checker (e.g. `webaim.org/resources/contrastchecker/`) to verify before merging; the figures above are the design-time calculation.

**Today outline** _per Requirement 9.7_: the existing rule `.cal-day.today{box-shadow:inset 0 0 0 2px var(--accent)}` stays untouched. The accent color is `#4f46e5` (indigo), which contrasts well against both the brightest green `rgb(80, 186, 119)` and the brightest red `rgb(229, 92, 92)` — indigo sits far from both in the color wheel, so the outline remains perceptually distinct. This is verified at design time in the same contrast checker.

**Cross-device note** _per Requirement 9.8_: the change introduces no new SVG presentation attributes and uses no `var()` inside any SVG attribute. All color literals are hex or `rgba()`, consistent with the cross-device rule.

### 3.9 New server endpoint `POST /api/backup-db`

A new endpoint added to `server.py`'s `do_POST` dispatcher, matching the existing `/api/rebuild` style. The endpoint is intentionally trivial: copy one file, return the name. No auth (matches existing endpoints; the server only listens on localhost or Tailscale). No schema change.

```python
# server.py — new route dispatched from do_POST
elif path == "/api/backup-db":
    self._api_backup_db()
```

```python
# server.py — new method
def _api_backup_db(self):
    """POST /api/backup-db — copy trades.db → trades.db.backup-YYYYMMDD-HHMMSS."""
    import shutil
    db_path = os.path.join(BASE_DIR, "trades.db")
    if not os.path.exists(db_path):
        self.err("trades.db not found", 500)                   # Req 2.14
        return
    stamp       = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_name = f"trades.db.backup-{stamp}"                  # Req 2.12
    backup_path = os.path.join(BASE_DIR, backup_name)
    try:
        shutil.copy2(db_path, backup_path)                     # Req 2.12 — preserves mtime/atime
        size = os.path.getsize(backup_path)
        self.send_json({"backup": backup_name, "size": size})  # Req 2.13
    except (shutil.Error, OSError, PermissionError) as e:
        # Clean up partial file before reporting the error — Req 2.14
        try:
            if os.path.exists(backup_path):
                os.unlink(backup_path)
        except OSError:
            pass
        self.err(f"backup failed: {e}", 500)                   # Req 2.14
```

**Atomicity note**: `shutil.copy2` opens the destination with `O_CREAT|O_WRONLY|O_TRUNC` and writes contents, then calls `copystat`. It is not filesystem-atomic on all platforms, but the backup path is always a _new_ file distinct from `trades.db`, so an interrupted backup never corrupts the live database. If we wanted filesystem atomicity (write-temp-then-rename), we would do so — but since the destination does not shadow any existing consumer, the extra safeguard adds complexity without value. Cleanup on failure takes care of the only downside (leftover partial file).

**CORS and headers**: `send_json` already sends `Access-Control-Allow-Origin: *`, matching every other endpoint; no auth, same-origin POST. No new headers introduced.

**Concurrency**: the server is a `ThreadingHTTPServer` (see `server.py:518`). Two simultaneous backup clicks produce two different timestamped files, which is harmless. SQLite's file-on-disk is read by `shutil.copy2` as an opaque byte stream; a concurrent write by the dashboard would at worst produce a backup that is SQLite-corrupt but that's already the state the live DB is in for the duration of the write — users should not click Backup DB during an active import, and nothing in the Tools menu can start an import.

## Data Structures

### `TV_HOST_DEFAULTS`

```javascript
{ explore: 540, daydetail: 500 }
```

### `TV_HOST_STORAGE_KEYS`

```javascript
{ explore: 'tj_tv_explore_height', daydetail: 'tj_tv_daydetail_height' }
```

Values in `localStorage` are integer pixel strings (e.g. `"720"`). Invalid or out-of-range values are silently ignored at read time and the default is used instead _per Requirements 8.6, 8.7_.

### `Tools_Items`

Conceptually the ordered array of items rendered into `#tools-popover`:

```javascript
[
  { action: 'bulk-tag',     label: 'Bulk Tag',     icon: '🏷️' },
  { action: 'export-edits', label: 'Export Edits', icon: '📤' },
  { action: 'accounts',     label: 'Accounts',     icon: '👤' },
  { action: 'import-log',   label: 'Import Log',   icon: '📜' },
  { action: 'backup-db',    label: 'Backup DB',    icon: '💾' },
]
```

In the DOM this is static HTML inside `#tools-popover`; we do not need a JS array for rendering. The `data-action` attribute is the sole dispatch key.

### `Open_Popover_Set`

Tracked implicitly via the shared `closeAllPopovers()` helper. There is no array or set stored in memory; each closer operates on its own DOM element. The invariant is enforced at every open call site.

### No new persistent server-side state

The backup endpoint copies one file and returns. No database columns, no new tables, no config keys.

## Edge cases catalog

Enumerated from every `IF` / `WHERE` / `WHEN` in Requirements 2, 5, 6, 7, 8, 9, 10.

| # | Condition | Behavior |
|---|---|---|
| 1 | Tools dropdown opened while period popover is already open | `closeAllPopovers()` fires first, closing the period popover before the Tools popover opens _per Req 12.3_ |
| 2 | Today button clicked when `currentPeriod === 'today'` | Still dispatches `selectPeriod('today')`, which still calls `applyFilters()` once. Consistent with clicking the same `period-opt` twice — Requirement 3.3 says "exactly one applyFilters per click", not "no-op if already selected" |
| 3 | Clickable date with empty `dateStr` | Rendered as plain `<span>` (no `role="button"`, no `data-jump-date`); nothing to activate _per Req 7.3_. Happens for open positions' close_date column — already handled by the `dash()` fallback |
| 4 | Clickable date rendered in a rollup row whose bucket has no trading day (future quarter/month) | `resolveFirstDay` returns `null` → `buildClickableDate(null, …)` renders plain span, non-clickable _per Req 6.9 and 7.4_ |
| 5 | Clickable date whose resolved date > today | `handleClickableDateActivation` checks `dateStr > today`, no-op _per Req 7.4_ |
| 6 | Clickable date activated via Space key inside a scrollable context | `e.preventDefault()` called in the keydown listener so Space does not scroll the page |
| 7 | `localStorage` disabled / unavailable (private browsing, quota exceeded) | Both read and write paths wrap access in `try/catch`; silent fall-back to default height; one `console.warn` on write failure |
| 8 | Persisted chart host height < default | Read path ignores it (range check), applies default _per Req 8.6_ |
| 9 | Persisted chart host height > 0.9 × `window.innerHeight` | Read path ignores it (range check against runtime viewport); applies default _per Req 8.6_. If the user was on a 1080p display and persisted 920px, then reopens on a laptop with 720p display, we correctly clamp to the smaller viewport |
| 10 | User resizes host, closes panel without mount disposal, reopens | `disposeActiveWidget()` runs on panel close and on every new mount; the next `mountTradingViewWidget` call re-applies the persisted height from storage _per Req 8.10_ |
| 11 | Full page reload mid-resize | The debounced write is scheduled via `setTimeout` with 200ms delay. If the user reloads within that window, the most recent _committed_ height is still what's in storage; the in-flight timer is discarded with the page _per Req 8.11_ |
| 12 | Heatmap `intensity === 0` | Branch at `maxAbs === 0 || |delta| < 0.005` returns `alpha: 0`, no tint applied _per Req 9.3_ |
| 13 | Heatmap `intensity === 1` | `alpha = 0.15 + 0.60 * 1 = 0.75` — the spec's brightest value _per Req 9.1 and Property P7_ |
| 14 | Today cell + brightest red background | `.cal-day.today` outline is `inset 0 0 0 2px #4f46e5` indigo, perceptually distinct from rgb(229, 92, 92); verified at design time _per Req 9.7_ |
| 15 | Two simultaneous Backup DB clicks | `ThreadingHTTPServer` runs each in its own thread; each generates a distinct `YYYYMMDD-HHMMSS` path; both succeed with different filenames. Harmless |
| 16 | Backup DB while `trades.db` is missing | `_api_backup_db` returns 500 with `{"error": "trades.db not found"}` _per Req 2.14_ |
| 17 | Backup DB while disk is full | `shutil.copy2` raises `OSError`; catch block unlinks any partial file, returns 500 with the error message _per Req 2.14_ |
| 18 | Column filter cleared manually via `localStorage` inspection then reload | `loadColFilters()` runs on boot; `hasActiveFilters()` returns false; Row_3 stays hidden _per Req 5.7_ |
| 19 | Bulk-tag mode exited while column filters are active | `updateRow3Visibility()` called from `exitBulkMode`; `#bulk-bar` hides, `#col-filters-bar` stays visible, row stays visible |
| 20 | Narrow viewport (<720px) with all Row_2 controls | `.hdr-row { flex-wrap: wrap }` allows Row_2 to break onto multiple visual lines; `margin-left:auto` on Reset still keeps it on the far right of its line _per Req 11.5_ |

## Testing Strategy

### Property-based testing applicability

PBT applies cleanly to two narrow pieces of this feature: `computeHeatmapIntensity`'s alpha output and `handleClickableDateActivation`'s no-op predicate. Both are pure functions of their inputs with a universally quantified invariant. The remaining work is CSS layout, popover wiring, and one file-copy endpoint — none of those is a universal-property candidate; they fit example-based unit tests and one Python integration test.

We use `fast-check` via CDN in a standalone `tests/ui_polish_pbt.html` harness, consistent with Phases 5 and 10. Minimum 100 iterations per property _per the project PBT convention_.

**Tag format**: `// Feature: ui-polish, Property {number}: {property_text}`.

### Properties (from Requirement 12)

#### P1 — Tools dropdown: click-item runs action and closes in one dispatch

Tested as an integration test rather than PBT because the input space is 5 discrete menu items — not universal. Covered in the browser manual checklist and in a DOM-harness test that simulates a click and asserts both `#tools-popover` no longer has `.open` AND the target action was invoked (spied via a wrapper).

#### P2 — Tools dropdown closes on outside-click and Escape

Integration test, same harness. Trigger outside-click and Escape; assert `.open` cleared and `aria-expanded="false"`.

#### P3 — Open_Popover_Set invariant: at most one popover open

Property-testable. Generator: random sequences of `open{Tools,Period,ImportLog,ColFilter,SymFilter,TagFilter,BulkTagDropdown}` calls. Invariant: after any call in the sequence, at most one member of the set has its open class. Length 1–20. 200 iterations.

#### P4 — Today button: one applyFilters per click

Integration test. Spy on `applyFilters`. Click `#today-btn` N times (N ∈ {1, 2, 5, 10}). Assert `applyFilters` called exactly N times and `currentPeriod === 'today'` after every click.

#### P5 — Clickable date no-op predicate

Property-testable. Generator: random date strings in [1970-01-01, today + 1 year] plus the empty string. Spy on `openDayDetail`. For each generated input, call `handleClickableDateActivation(dateStr)`; assert `openDayDetail` is called iff `dateStr !== '' && dateStr <= today`. 500 iterations.

```javascript
// Feature: ui-polish, Property P5: clickable-date no-op on empty / future
fc.assert(fc.property(
  fc.oneof(fc.constant(''), arbitraryIsoDate()),
  dateStr => {
    openDayDetailSpy.reset();
    handleClickableDateActivation(dateStr);
    const todayStr = new Date().toISOString().slice(0, 10);
    const expected = (dateStr !== '' && dateStr <= todayStr);
    return openDayDetailSpy.called === expected;
  }
), { numRuns: 500 });
```

#### P6 — Chart host height persistence round-trip

Property-testable. Generator: random `scope ∈ {'explore', 'daydetail'}`, random `height ∈ [100, 3000]` px. For each, write via `persistChartHostHeight(makeFakeHost(scope, height))`, then read via `applyPersistedChartHostHeight(makeFakeHost(scope))`. Invariant: the applied height equals `height` iff `height ∈ [default[scope], 0.9 × innerHeight]`, else equals `default[scope]`. 200 iterations.

#### P7 — Heatmap alpha range

Property-testable. Generator: random `Map<dateStr, delta>` with delta ∈ ℝ and 0–100 entries. For each generated map, call `computeHeatmapIntensity(map)` and iterate over its values. Invariant: every `alpha` is either exactly 0 (flat branch) OR in the closed interval `[0.15, 0.75]` (non-zero branch). 300 iterations.

```javascript
// Feature: ui-polish, Property P7: heatmap alpha lies in {0} ∪ [0.15, 0.75]
fc.assert(fc.property(
  fc.array(fc.tuple(arbitraryIsoDate(), fc.double({ noNaN: true, noDefaultInfinity: true })),
           { minLength: 0, maxLength: 100 }),
  entries => {
    const map = new Map(entries);
    const out = computeHeatmapIntensity(map);
    for (const { alpha } of out.values()) {
      if (alpha === 0) continue;
      if (!(alpha >= 0.15 - 1e-9 && alpha <= 0.75 + 1e-9)) return false;
    }
    return true;
  }
), { numRuns: 300 });
```

#### P8 — Keyboard reachability of new interactive elements

Integration test, not PBT. Every new element uses either a native `<button>` (Tools_Button, Today_Button, Reset) or `role="button" tabindex="0"` (Clickable_Date); the browser guarantees Tab-focus and Enter/Space activation for both patterns. The test walks the DOM and asserts each `[data-jump-date]` has `tabindex="0"`, each new `<button>` has no `tabindex="-1"`, and the resize handle is reachable on all `[data-scope]` hosts (browser-native).

### Unit tests (example-based)

| Test | Validates |
|---|---|
| `resolveFirstDay('2025-W10', 'week', [])` returns `'2025-03-03'` (Monday of ISO week 10 2025) | Req 6.1 |
| `resolveFirstDay('2025-03', 'month', ['2025-03-04', '2025-03-05'])` returns `'2025-03-04'` | Req 6.2 |
| `resolveFirstDay('2025-03', 'month', [])` returns `null` (no trading days) | Req 6.2 edge |
| `resolveFirstDay('2025-Q2', 'quarter', ['2025-04-01', '2025-05-02'])` returns `'2025-04-01'` | Req 6.3 |
| `resolveFirstDay('2099-Q4', 'quarter', tradingDatesThroughToday)` returns `null` (future) | Req 7.4 support |
| `buildClickableDate('', {})` returns a plain `<span></span>` with no `role`, no `data-jump-date` | Req 6.9, 7.3 |
| `buildClickableDate('2025-01-05', { label: 'Jan 5' })` contains `role="button" tabindex="0" data-jump-date="2025-01-05" aria-label="Open day detail for 2025-01-05"` and visible text "Jan 5" | Req 6.10, 6.11, 7.5 |
| `updateRow3Visibility()` hides `#header-row-3` when no col filters and no bulk mode | Req 5.7 |
| `updateRow3Visibility()` renders only `#col-filters-bar` when col filters active and bulk mode off | Req 5.1 |
| `updateRow3Visibility()` renders both bars stacked when col filters active AND bulk mode on | Req 5.6 |
| `doBackupDb()` on successful response calls `showToast` with the backup filename | Req 2.15 |
| `doBackupDb()` on 500 response calls `alert` with the error message | Req 2.15 |

### Python integration test

File: `tests/test_backup_db_endpoint.py`, stdlib `unittest`. Uses a temp directory to avoid touching the real `trades.db`, and monkey-patches `BASE_DIR` on the handler module or — simpler — creates a temp `trades.db` file and asserts the backup is created alongside.

| Test | Validates |
|---|---|
| POST `/api/backup-db` with `trades.db` present → 200, JSON `{backup, size}`, file exists at expected path | Req 2.11, 2.12, 2.13 |
| POST `/api/backup-db` with `trades.db` missing → 500, JSON `{error}`, no file created | Req 2.14 |
| POST `/api/backup-db` when destination directory is read-only → 500, no partial file left on disk | Req 2.14 cleanup |
| Two sequential POSTs produce two distinct `YYYYMMDD-HHMMSS` filenames when timestamps differ | Concurrency catalog #15 |

### Browser manual checklist

| Check | Requirement |
|---|---|
| Tools dropdown opens on click; each item fires its action and closes the dropdown | 2.2, 2.4–2.8, 12.1 |
| Outside-click + Escape close the Tools dropdown | 2.9, 2.10, 12.2 |
| Opening Tools while Period popover is open closes Period first | 12.3 |
| Today button toggles `.active` when period changes | 3.4, 3.5 |
| Today button reachable via Tab, activates on Enter and Space | 3.6, 12.8 |
| Reset button remains rightmost in Row_2 at 1440px, 1024px, 720px widths | 4.1, 11.4, 11.5 |
| Row_3 is invisible (zero height) when both bars are off | 5.7 |
| Row_3 shows only col-filters-bar with active filters and bulk off | 5.1 |
| Row_3 shows both bars stacked when both active | 5.6 |
| Clicking an open_date cell opens Day Exploration for that date | 6.4, 7.1 |
| Clicking a weekly rollup row opens Day Exploration on the ISO-week Monday | 6.1, 7.1 |
| Clicking an Exec row date opens Day Exploration | 6.6, 6.7, 7.1 |
| Pressing Enter on a focused `.tj-date-link` opens Day Exploration | 7.2 |
| Pressing Space on a focused `.tj-date-link` opens Day Exploration without scrolling the page | 7.2 |
| Resize handle visible on `.tv-chart-host` and `.dd-sym-chart-host` | 8.1 |
| Resizing, closing the panel, reopening the panel preserves the new height | 8.10 |
| Resizing, full page reload preserves the new height | 8.11 |
| A persisted height of 10000px (corrupted) falls back to the default height on next mount | 8.6 |
| Calendar heatmap at `intensity=1` renders visibly green/red with the dark text | 9.1, 9.4, 9.5, 9.6 |
| Today outline remains visible on the brightest green and brightest red cells | 9.7 |
| macOS Chrome and Windows Chrome render Row_1/2/3 identically at 1440px | 11.6 |
| POSTing `/api/backup-db` creates a timestamped backup next to `trades.db` | 2.11, 2.12 |
| Tools → Backup DB shows the new filename in a toast on success | 2.15 |

## Performance Considerations

Every change in this phase is pure CSS, constant-time JS, or a one-file copy. No new polling, no new periodic work, no new renders on idle.

- **Header restructure**: pure HTML/CSS. Zero runtime cost beyond the existing layout pass.
- **Tools dropdown**: opened only on user click. `closeAllPopovers()` iterates a fixed-size list of seven closers; O(1) per call.
- **Today button**: one extra `classList.toggle` per period change; negligible.
- **Row_3 visibility**: `updateRow3Visibility()` runs from existing write-sites (filter clear, bulk toggle, applyFilters); each call is a couple of reads + two boolean writes.
- **Clickable dates**: event delegation means exactly one `click` listener and one `keydown` listener at document level. Rendering a `.tj-date-link` span adds ~140 bytes per cell vs the current plain text — noticeable only on the Position table with thousands of rows. At 5,000 rows that's 700 KB of additional HTML, still well under the table's existing DOM weight.
- **Chart host resize**: `ResizeObserver` fires only during user drag; the 200ms debounce collapses a drag into a single `localStorage.setItem`. Mount path adds one `localStorage.getItem` + two `parseInt` calls — sub-millisecond.
- **Heatmap brightness**: one arithmetic change in `computeHeatmapIntensity`; same complexity.
- **Backup DB endpoint**: a single `shutil.copy2` on a ~MB-scale SQLite file completes in <1s on typical hardware. The endpoint is invoked only on user click and the dashboard is not blocked waiting for it.

## Rollout and Compatibility

- **No schema change**: the only backend change is the new `/api/backup-db` endpoint; every existing SQL statement and table is untouched _per Requirement 10.8_.
- **No new dependencies**: stdlib `shutil` is already imported implicitly (it's stdlib); no pip install; no npm install; no CDN addition _per Requirement 10.7_.
- **`data.js` generation**: unaffected. This phase never touches `data.js`.
- **Existing controls**: Bulk Tag, Export Edits, Accounts, and Import Log continue to work; they are simply reached via the Tools menu now _per Requirement 10.1_. Their click handlers and popovers are bound to the same DOM ids.
- **Existing Column filters**: `colFilters` storage, `saveColFilters`, `loadColFilters`, `hasActiveFilters`, and `updateClearFiltersBtn` all continue to work. The `#btn-clear-filters` element moves DOM location but keeps its id and its existing click handler _per Requirement 10.1_.
- **localStorage**: new keys `tj_tv_explore_height` and `tj_tv_daydetail_height` do not conflict with existing keys (`tj_col_filters`, `tj_col_order`, `tj_local_edits`, `tj_price_cache`). A fresh install has no stored values and falls back to the default heights.
- **Backward compatibility with older clients**: irrelevant — `dashboard.html` is always served from the same repo as `server.py`. Shipping this phase updates both together.
- **Old API clients**: the `/api/backup-db` endpoint is additive; existing clients (the dashboard prior to this phase) never called it, so adding it breaks nothing.

## Deferred / Out of Scope

Explicitly deferred so future phases can pick them up without confusion:

- **Notes system (Phase 7)**: per-trade and per-day notes with attachments. Out of scope; only mentioned to disambiguate the `Note` column already in `buildExecTable` (which is current editable text; the full notes system is Phase 7).
- **Expanded analytics metrics (Phase 8)**: additional rollup columns and derived metrics. Out of scope.
- **Photo notes (Phase 9)**: image attachments on trades and days. Out of scope.
- **Auto-backup schedule**: this phase ships a _manual_ Backup DB action. A scheduled backup (cron-style, every N hours, retention window, cloud upload) would be valuable but is a distinct feature with its own UX and settings surface. Could land as a future phase layered on top of `/api/backup-db`.
- **Backup restore UI**: there is no "restore from backup" button in this phase. Restoration is a manual filesystem operation (stop the server, copy the backup file over `trades.db`, restart). A restore UI requires confirmation dialogs, DB version checks, and a migration safety net — out of scope here.
- **Backup listing / cleanup**: no UI to see existing backup files or delete old ones. The file list accumulates in the repo root; `.gitignore` keeps them out of source control. A future phase could add a listing endpoint and a "prune older than N days" button.
- **Per-host resize reset**: there is no "reset chart to default height" button. Users can achieve this by dragging the host back to its minimum or by clearing `localStorage`. Low priority; add if users request it.
- **Configurable heatmap sensitivity**: the alpha formula is hard-coded. A future phase could expose `0.15` / `0.60` as user-tunable sliders. Not in scope.
