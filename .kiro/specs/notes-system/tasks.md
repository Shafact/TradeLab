# Implementation Plan: Notes System

## Overview

Phase 8 adds per-day and per-position notes with markdown formatting and image attachments. Work groups into four shippable parts:

- **Part A — Backend schema + endpoints** adds `day_notes` + `attachments` tables, the multipart parser, six endpoints, and the static file server for `/attachments/*`.
- **Part B — Frontend markdown renderer + lightbox** adds the pure `renderNoteMarkdown()` function and the reusable lightbox overlay.
- **Part C — Day_Note_Panel + calendar indicator** wires note editing into the Day Exploration panel and adds the gray-dot indicator on calendar cells.
- **Part D — Position_Note_Panel upgrade** replaces the plain-text notes view in the Explore panel with the markdown + attachment surface.
- **Part E — Documentation + final checkpoint** closes out.

Stdlib only: `uuid`, `email.parser`, `mimetypes`, `shutil`, `os`. Zero new dependencies.

## Tasks

### Part A — Backend schema + endpoints

- [x] 1. Add `day_notes` and `attachments` tables to `src/db.py` SCHEMA
  - Append `CREATE TABLE IF NOT EXISTS day_notes (...)` and `CREATE TABLE IF NOT EXISTS attachments (...)` to the existing `SCHEMA` string per design 1
  - Add `CREATE INDEX IF NOT EXISTS idx_att_owner ON attachments(owner_type, owner_key)` for attachment-list query performance per Req 3.4
  - No Python-side migration loop needed — both tables are entirely new, so `CREATE TABLE IF NOT EXISTS` handles fresh + upgrade cases cleanly
  - _Requirements: 1.1, 1.2, 3.3, 3.4_

- [x] 2. Implement `_parse_multipart(headers_dict, body_bytes)` helper in `server.py`
  - Use stdlib `email.parser.BytesParser` with `policy=email.policy.default` per design 2 to avoid the deprecated `cgi.FieldStorage` path
  - Reject non-multipart content types with a ValueError; propagate to the endpoint's 400 handler
  - Return a dict mapping field names to either strings (text fields) or `{filename, content_type, data}` dicts (file fields)
  - _Requirements: 3.5_

- [x] 3. Implement `GET /api/day-note/{date}` endpoint
  - Validate date format with `_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')` at module scope; 400 on mismatch per Req 1.3-1.4
  - Return `{ date, body, attachments: [...] }` — query `day_notes` for the body (empty string when no row), and `attachments WHERE owner_type='day' AND owner_key=?` for the attachments list
  - _Requirements: 1.3, 1.4_

- [x] 4. Implement `PUT /api/day-note/{date}` endpoint
  - Validate date + body size (100 KB limit, HTTP 413 on overflow) per Req 1.8
  - Check attachment count for the date; if `body == ''` AND `att_count == 0`, DELETE the row (cleanup invariant, Req 1.7); otherwise `INSERT ... ON CONFLICT(date) DO UPDATE`
  - Return the refreshed envelope by delegating to `_api_day_note_get(date)` per design 3
  - _Requirements: 1.5, 1.6, 1.7, 1.8_

- [x] 5. Implement `GET /api/day-notes?from=...&to=...` list endpoint
  - Validate from/to dates; 400 on mismatch
  - Query the UNION of dates in `day_notes` with non-empty body and dates in `attachments` with `owner_type='day'` per design 3
  - Return `{ dates: [...] }` sorted ascending
  - _Requirements: 5.1, 7.3_

- [x] 6. Implement `POST /api/attachment` multipart upload endpoint
  - Content-Length pre-check for 5 MB + 8 KB slack per Req 3.6; read body, parse via `_parse_multipart`
  - Validate `owner_type` ∈ {'day', 'position'} per Req 3.5; `owner_key` non-empty and path-safe (no `/`, `..`) per Req 9.4
  - Validate file size (≤ 5 MB post-parse, Req 3.6) and MIME type (PNG/JPEG/GIF, Req 3.7)
  - Resolve month-bucket: for `owner_type='day'`, use `owner_key[:7]`; for `'position'`, query `positions.open_date[:7]` and 404 if position missing
  - `os.makedirs(exist_ok=True)` for `attachments/YYYY/MM/`, atomic write (tmp file + `os.replace`) per Req 3.8
  - INSERT into `attachments`, return `{ id, url, filename, original_name, size_bytes, mime_type }` with HTTP 201 per Req 3.9
  - On any IOError, unlink the tmp file inside try/except and return HTTP 500
  - _Requirements: 3.1, 3.2, 3.5, 3.6, 3.7, 3.8, 3.9, 9.4_

- [x] 7. Implement `DELETE /api/attachment/{id}` endpoint
  - Validate integer id; 400 on invalid
  - Look up filename; 404 if missing
  - Unlink file best-effort (catch OSError → log warning → continue); DELETE row
  - Return HTTP 204 per Req 3.11
  - _Requirements: 3.11_

- [x] 8. Implement `GET /attachments/*` file server
  - Reject path-traversal (`..`, leading `/`) with HTTP 403 per Req 3.10
  - Canonical-path check: ensure `os.path.realpath(requested)` starts with `os.path.realpath(BASE_DIR/attachments)` per design 3
  - Serve with `Content-Type` via `mimetypes.guess_type`, `Cache-Control: private, max-age=3600`, `Content-Disposition: inline` per Req 3.10
  - Stream via `shutil.copyfileobj` for large files
  - _Requirements: 3.10_

- [x] 9. Wire new endpoints into `do_GET` / `do_POST` / `do_DELETE` / `do_PUT` dispatch tables
  - `do_PUT` is new — the existing handler class only has `do_GET` and `do_POST`. Add the method with dispatch for `/api/day-note/...`
  - `do_DELETE` is also new — add with dispatch for `/api/attachment/...`
  - `do_GET` gains dispatch for `/api/day-note/...`, `/api/day-notes`, and `/attachments/...`
  - `do_POST` gains dispatch for `/api/attachment`
  - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

- [x] 10. Extend `_EXECUTE_ALLOW` regex for `UPDATE positions SET notes=?`
  - Add `r'|UPDATE\s+positions\s+SET\s+notes'` to the allowlist per Req 2.4 so position-note saves can flow through the existing `/api/db` endpoint
  - _Requirements: 2.4_

- [x] 11. Add `attachments/` to `.gitignore`
  - Single-line addition near the existing gitignored items per Req 8.5
  - _Requirements: 8.5_

- [x] 12. Part A checkpoint — smoke test the endpoints
  - `curl -X PUT http://localhost:8765/api/day-note/2026-04-22 -d '{"body":"test"}'` → 200 with body echoed
  - `curl http://localhost:8765/api/day-note/2026-04-22` → 200 with same body
  - `curl -X PUT ... -d '{"body":""}'` → 200; row is deleted
  - `curl http://localhost:8765/api/day-notes?from=2026-04-01&to=2026-04-30` → 200 with dates list
  - `curl -X POST http://localhost:8765/api/attachment -F owner_type=day -F owner_key=2026-04-22 -F file=@test.png` → 201 with url
  - `curl http://localhost:8765/attachments/2026/04/{uuid}.png` → 200 with image bytes
  - `curl -X DELETE http://localhost:8765/api/attachment/1` → 204
  - Run `getDiagnostics` on `server.py` and `src/db.py` — zero errors
  - _Requirements: 1, 3, 7_

### Part B — Frontend markdown renderer + lightbox

- [x] 13. Implement `renderNoteMarkdown(text)` pure renderer in `dashboard.html`
  - Follow design 4 exactly — HTML-escape first, then inline code, bold, italic, image attachments, autolinks, then block-level split
  - `<ul>` for `- ` or `* ` prefixed lines; `<ol>` for `N. ` prefixed lines
  - `<p>`-wrap other lines with `<br>` for single-newlines per Req 6.8
  - `<img src="..." class="note-img" loading="lazy">` — constrained to `/attachments/` prefix per Req 6.10
  - `<a href="..." target="_blank" rel="noopener noreferrer">` for `http://` and `https://` autolinks
  - Pure function: no DOM writes, no side effects; safe for innerHTML
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10_

- [x] 14. Add lightbox HTML + CSS + click/keydown handlers
  - Body-level `<div id="note-lightbox" hidden><img id="note-lightbox-img" src=""></div>`
  - CSS per design 7: fixed overlay, z-index 200, click-to-close
  - Delegated click handler on `document`: when target matches `.note-img`, show lightbox with that image's src
  - Escape keydown handler: hide lightbox
  - Click anywhere inside lightbox: hide lightbox
  - _Requirements: 4.7_

- [x] 15. Part B checkpoint — smoke test the renderer
  - Open DevTools console on dashboard; type `renderNoteMarkdown('**bold** *italic* `code`')` — verify correct HTML
  - Paste a `<script>` tag input — verify output contains escaped text, no actual script element
  - _Requirements: 6, 9.3_

### Part C — Day_Note_Panel + calendar indicator

- [x] 16. Add Day_Note_Panel HTML scaffold inside `#day-detail-panel`
  - Insert the full scaffold per design 5 between `#day-detail-action-summary` and `#day-detail-symbols`
  - All inner elements start with `hidden` attribute; the edit-mode flip uses the attribute for consistency with Row_3 / Tools dropdown pattern
  - _Requirements: 4.1_

- [x] 17. Add Day_Note_Panel CSS per design 5
  - `.day-note-panel`, `.dn-header`, `.dn-title`, `.dn-read`, `.dn-read p/ul/ol/code/a`, `.note-img`, `.note-missing-img`, `.dn-edit textarea`, `.dn-edit-actions`
  - Hex literals only per cross-device rule; no `var()` in SVG attrs
  - _Requirements: 4.1_

- [x] 18. Implement `renderDayNotePanel(envelope)` — paint the panel from a fetch response
  - Read mode when `body !== ''` OR `attachments.length > 0`; "add note" button mode otherwise (Req 4.2, 4.3)
  - Read mode: render `body` through `renderNoteMarkdown`, inline attachments as `<img>` thumbs via the attachments list for any images not already referenced via markdown
  - Populate `#dn-read` or show the compact "Add note for this day" button
  - _Requirements: 4.2, 4.3_

- [x] 19. Wire Edit / Save / Cancel / Upload buttons
  - Edit: flip hidden attribute on `#dn-read` / `#dn-edit`; populate `#dn-textarea` from current body
  - Save: `PUT /api/day-note/{date}` with `{ body: textarea.value }`, re-fetch, re-render
  - Cancel: revert textarea to saved body, flip back to read mode
  - Upload button: trigger hidden `<input type="file">`; on change, upload via `/api/attachment`, insert `![name](url)` at cursor per design 5 and Req 4.5, 4.6
  - _Requirements: 4.4, 4.5, 4.6_

- [x] 20. Implement 2-second debounced auto-save while in edit mode
  - `input` event on textarea schedules `setTimeout(saveNote, 2000)`; each new event clears the previous timeout
  - Auto-save keeps the panel in edit mode — only explicit Save/Cancel flips the hidden attribute per Req 4.8
  - _Requirements: 4.8_

- [x] 21. Implement image paste handler on the textarea
  - Listen for `paste` event; walk `e.clipboardData.items`, if any has `kind === 'file'` and `type.startsWith('image/')`:
    - Extract blob via `item.getAsFile()`, build FormData with `owner_type='day'`, `owner_key=currentDayNote.date`, `file=blob`
    - POST to `/api/attachment`; on 201, insert `![pasted.png](url)` at the textarea's current cursor position
  - Fall through to default paste behavior for non-image clipboard content per Req 4.9
  - _Requirements: 4.9_

- [x] 22. Wire `openDayDetail(dateStr)` to fetch and render Day_Note
  - After the existing `symbolsEl.innerHTML = ...` write and populateOHLCVHeaders call, fire `fetch('/api/day-note/' + dateStr)` and call `renderDayNotePanel(envelope)` on the result
  - Handle fetch errors silently (panel stays in "Add note" empty state)
  - Unhide `#day-note-panel` when rendering; hide when the Day Exploration panel closes
  - _Requirements: 4.1_

- [x] 23. Add `.cal-day-note-dot` calendar indicator
  - Inside `renderCalendar()`, after the existing trade-count + category-dot loop, fire `fetch('/api/day-notes?from=...&to=...')` for the visible month
  - For each returned date, find the matching `.cal-day` element and append a `<span class="cal-day-note-dot"></span>` per Req 5.1-5.4
  - CSS: `.cal-day-note-dot { position:absolute; top:4px; right:4px; width:6px; height:6px; border-radius:50%; background:#6b7280; }`
  - Memoize by month to avoid duplicate fetches on re-render
  - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 24. Part C checkpoint — browser smoke test
  - Open Day Exploration for today; add a note with bold + italic + list; save; verify renders correctly
  - Re-open — verify auto-save picked up mid-typing edits
  - Add an attachment via upload button; save; verify image appears; click for lightbox
  - Paste an image from clipboard; verify it uploads and inserts markdown
  - Delete the note (empty body + delete attachment); verify calendar dot disappears
  - _Requirements: 4, 5_

### Part D — Position_Note_Panel upgrade

- [x] 25. Refactor `#explore-notes-view` in the Explore panel to use the same Note_Panel pattern
  - Split into `#explore-notes-read` and `#explore-notes-edit` analogous to Day_Note_Panel
  - Reuse the same CSS classes where possible (`.dn-read`, `.dn-edit`, `.note-img` etc.)
  - Edit button toggles modes; Save posts UPDATE via `/api/db` per Req 2.4
  - Attachments upload via `/api/attachment` with `owner_type='position'`, `owner_key=String(pos.id)`
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

- [x] 26. Part D checkpoint — Explore panel smoke test
  - Open an existing position via the 🔍 icon; verify existing plain-text notes still render
  - Add **bold** markdown and save; verify renders as `<strong>`
  - Upload an attachment; save; verify renders
  - Close and reopen; verify persistence
  - _Requirements: 2_

### Part E — Documentation + final checkpoint

- [x] 27. Update `docs/ARCHITECTURE.md` with "Notes System (Phase 8)" section
  - Document `day_notes` + `attachments` schemas per Req 8.2
  - Document all six new endpoints + file server per Req 8.1
  - Document the Markdown_Dialect + attachment file layout
  - _Requirements: 8.1, 8.2_

- [x] 28. Update `docs/CHANGELOG.md` with Phase 8 entry
  - _Requirements: 8.3_

- [x] 29. Update `docs/HANDOFF.md` — attachments directory + backup implications
  - Note that `Backup DB` does not include attachments; users should back up `attachments/` separately per Req 8.4
  - _Requirements: 8.4_

- [x] 30. Final checkpoint — full diagnostics + end-to-end smoke
  - `getDiagnostics` clean on all modified files
  - Manual: create day note, position note, upload image, delete attachment, navigate calendar, verify indicator dots
  - Cross-device grep: `grep 'fill="var(' dashboard.html` returns zero
  - _Requirements: 9_

## Notes

- Tasks are NOT marked with `*` — all are required. Phase 8's test coverage should be manual + integration because the surface is UX-heavy.
- Parts A-D ship independently:
  - Part A alone = backend ready, no UI yet.
  - Part B alone = markdown renderer usable elsewhere (e.g. via DevTools).
  - Part C requires A + B.
  - Part D requires A + B.
  - Part E closes docs.
- No npm, no bundlers, no new Python deps. `uuid`, `email.parser`, `mimetypes`, `shutil`, `os` all stdlib.
