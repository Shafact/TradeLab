# Requirements Document

## Introduction

Phase 8 adds a full notes system to TradeLab so users can journal their trading day and annotate positions with context that doesn't fit in a CSV. Today, the `trades.notes` column holds short inline text per execution (populated automatically from Fidelity's Description field), and `positions.notes` is edited through the Explore panel as plain text. This covers per-execution annotations well but leaves two gaps: (1) there's no place for a free-form daily journal entry — "how I felt about today's setups, what I wish I'd done differently, market conditions" — and (2) the per-position note is plain text only, so you can't use formatting or attach a screenshot of the chart setup.

Phase 8 adds two surfaces: **per-day notes** attached to a calendar date, and an upgraded **per-position notes** surface that supports image attachments. Both use a lightweight markdown dialect (bold, italic, lists, links, inline code) rendered through a tiny hand-rolled parser — no library. Image attachments are stored on disk under `attachments/YYYY/MM/{uuid}.{ext}`, referenced through a new `attachments` table that tracks which day or position each file belongs to. Max file size is 5 MB per attachment; allowed types are PNG, JPEG, and GIF. No edit history — current version wins, consistent with how every other field in the app works.

The phase is additive: one new table (`day_notes`), one new table (`attachments`), four new server endpoints (`GET/PUT /api/day-note/{date}`, `POST /api/attachment`, `DELETE /api/attachment/{id}`, `GET /attachments/*` for file serving), and new UI surfaces in Day Exploration and the Explore panel. No existing column, endpoint, or render path is changed. Per-execution notes (the existing `trades.notes` inline editor) remain untouched — users who only want inline per-execution annotations keep the current workflow.

All behavior honors the project's conventions: Python stdlib only, vanilla HTML/CSS/JS, SQLite storage, zero build steps, zero new dependencies. File I/O uses atomic write patterns (temp file + `os.replace`) to survive server crashes mid-upload. The cross-device-compatibility steering rule applies — no `var()` in SVG presentation attributes, keyboard-reachable for every interactive element, renders identically on Windows Chrome and macOS Chrome at both 1440px+ and <720px viewports.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`).
- **Day_Note**: A free-form journal entry attached to a specific calendar date (`YYYY-MM-DD`). One Day_Note per date. Stored in the new `day_notes` table.
- **Position_Note**: The free-form text attached to a specific `positions.id`. Stored in the existing `positions.notes` column (unchanged at the storage layer; the UI renders it with markdown and supports attachments).
- **Note_Body**: The markdown-formatted string that is the content of a Day_Note or Position_Note. Stored verbatim in the database as plain UTF-8 text; rendered to HTML only at display time.
- **Markdown_Dialect**: The subset of markdown supported by the Dashboard's hand-rolled renderer — bold (`**text**`), italic (`*text*`), unordered lists (`- ` or `* ` line prefix), ordered lists (`1. ` line prefix), inline code (`` `text` ``), autolinks (`https://...`), and line breaks. Block quotes, tables, headings, and HTML passthrough are NOT supported.
- **Attachment**: An image file (PNG, JPEG, or GIF) up to 5 MB in size, attached to a Day_Note or a Position_Note. Stored on disk at `attachments/YYYY/MM/{uuid}.{ext}` where `YYYY/MM` is the Day_Note date's year/month or the Position_Note's `open_date` year/month, and `{uuid}` is a fresh UUID4 generated at upload time. Referenced by a row in the new `attachments` table.
- **Attachment_Row**: A row in the new `attachments` table with columns `id`, `owner_type` (`'day'` or `'position'`), `owner_key` (the date string for day notes, or the `positions.id` for position notes), `filename` (the stored filename on disk, e.g. `2026-04-22-abc123.png`), `original_name` (the original name from the client), `mime_type`, `size_bytes`, `created_at`.
- **Day_Note_Panel**: A new UI section inside the Day_Exploration_Panel that renders the Day_Note for the currently-viewed date. Contains a read view with rendered markdown and attached images, and an edit view with a plain `<textarea>` for the Note_Body and an image upload button.
- **Position_Note_Panel**: The upgraded notes section in the Explore_Panel. Replaces the existing plain-text notes view with the same markdown-rendered + attachment-enabled surface used by Day_Note_Panel.
- **Note_Edit_Mode**: The state in which a user is actively editing a Day_Note or Position_Note — the Note_Body renders as an editable `<textarea>`, a Save and Cancel button are visible, and attachments can be added or removed. On Save, the Note_Body is sent to the server and the panel returns to read mode.
- **Note_Read_Mode**: The default state — the Note_Body renders as HTML via the markdown renderer, attachments render as inline thumbnails that expand to full-size on click, and an Edit button is visible. No input controls are rendered.
- **Attachment_Upload**: The client-side interaction that reads a selected file (via `<input type="file" accept="image/*">`), validates its size and MIME type, POSTs it to the Attachment_Endpoint as `multipart/form-data`, and inserts a reference into the Note_Body at the current cursor position as a markdown image link `![original_name](/attachments/YYYY/MM/UUID.EXT)`.
- **Attachment_Endpoint**: The new `POST /api/attachment` endpoint that accepts multipart form data with fields `owner_type`, `owner_key`, and a single file. Returns JSON `{ id, url, filename, original_name, size_bytes }` on success.
- **Attachment_Delete_Endpoint**: The new `DELETE /api/attachment/{id}` endpoint that unlinks the file from disk AND removes its row from the `attachments` table. Does NOT modify the Note_Body that references it — the user is responsible for removing the now-broken markdown image link when editing.
- **Attachment_File_Server**: The GET path `/attachments/*` handled by `server.py` that serves files from the `attachments/` directory with the correct MIME type and `Cache-Control: private` header.
- **Day_Note_Endpoint**: The pair of endpoints `GET /api/day-note/{date}` (returns `{date, body, attachments: [...]}`) and `PUT /api/day-note/{date}` (accepts `{body}`, replaces the Day_Note entirely, returns the updated shape).
- **Day_Note_Indicator**: A small dot rendered on every calendar day cell that has a non-empty Day_Note. Visible in the calendar grid month view, appears alongside the existing action/hold category indicators.
- **System**: The combined TradeLab frontend (`dashboard.html`) and Python backend (`server.py` + `src/db.py`) that together serve the Dashboard.

## Requirements

### Requirement 1: Day Note Storage and Retrieval

**User Story:** As a trader journaling my day, I want to attach a free-form note to any calendar date so that I can record my mental state, market observations, and lessons learned.

#### Acceptance Criteria

1. THE System SHALL provide a new `day_notes` table with columns `date TEXT PRIMARY KEY`, `body TEXT NOT NULL`, `created_at TEXT DEFAULT (datetime('now'))`, `updated_at TEXT DEFAULT (datetime('now'))`.
2. THE System SHALL create the `day_notes` table via `CREATE TABLE IF NOT EXISTS` in the existing `SCHEMA` string in `src/db.py`, so fresh installs have it and existing installs get it on the next `init_db()` call.
3. WHEN the frontend calls `GET /api/day-note/{date}` for a date that has a Day_Note, THE System SHALL return `{ date, body, attachments: [...] }` where `attachments` is an array of Attachment_Rows whose `owner_type='day'` and `owner_key=date`.
4. WHEN the frontend calls `GET /api/day-note/{date}` for a date that has no Day_Note, THE System SHALL return `{ date, body: '', attachments: [] }` with HTTP 200 (not 404 — empty-body is a valid state).
5. WHEN the frontend calls `PUT /api/day-note/{date}` with JSON body `{ body: string }`, THE System SHALL upsert the row in `day_notes` (INSERT OR REPLACE on the `date` primary key), update `updated_at`, and return the same shape as GET.
6. WHEN the frontend calls `PUT /api/day-note/{date}` with an empty `body` and there's no existing Day_Note for the date, THE System SHALL still create the row (so subsequent attachment uploads can reference it via the `owner_key`). The row is effectively a placeholder until the user adds content.
7. WHEN the Day_Note body is saved as an empty string AND the Day_Note has zero attachments, THE System SHALL delete the `day_notes` row (cleanup — no orphan empty rows).
8. THE `PUT /api/day-note/{date}` endpoint SHALL reject `body` values larger than 100 KB (arbitrary safety limit; no real use case for longer daily journals). On reject: HTTP 413 with `{ error: "body too large (max 100 KB)" }`.

### Requirement 2: Position Note Markdown and Attachments

**User Story:** As a trader analyzing a position, I want to format my position notes with markdown and attach chart screenshots so that I can document my thesis with visual context.

#### Acceptance Criteria

1. THE Explore_Panel SHALL render the existing `positions.notes` column through the Markdown_Dialect renderer in Note_Read_Mode, matching the way Day_Notes are rendered.
2. THE Explore_Panel SHALL support image attachments on a Position_Note, referenced via rows in the new `attachments` table with `owner_type='position'` and `owner_key=positions.id` (as a string for schema uniformity).
3. WHEN the user clicks the Edit button on the Position_Note_Panel, THE Explore_Panel SHALL enter Note_Edit_Mode, showing a `<textarea>` pre-filled with the current `positions.notes` value.
4. WHEN the user clicks Save in Note_Edit_Mode, THE Explore_Panel SHALL send the new Note_Body to the existing `/api/db` endpoint via an UPDATE statement on the `positions.notes` column, with a new `UPDATE positions SET notes=?, notes_updated_at=? WHERE id=?` prefix allowlisted in `_EXECUTE_ALLOW`. The UPDATE SHALL run through the existing positions-update code path.
5. WHEN the user uploads an attachment while editing a Position_Note, THE Attachment_Endpoint SHALL be called with `owner_type='position'` and `owner_key` set to the `positions.id` as a string.
6. THE existing `positions.notes` column SHALL be preserved unchanged at the storage level; only the UI rendering and editing surface changes. Every existing position that has a pre-Phase-8 plain-text note SHALL continue to render correctly — markdown that isn't valid markdown (e.g. plain prose with no formatting characters) renders as plain text with line breaks preserved.
7. WHERE a Position_Note references an attachment that has been deleted, THE Markdown_Dialect renderer SHALL render a `<span class="note-missing-img">[image unavailable]</span>` placeholder instead of a broken `<img>`.

### Requirement 3: Attachment Storage and File Server

**User Story:** As a user attaching screenshots to my notes, I want my image files stored locally in a predictable directory structure so that I can back them up or inspect them without going through the app.

#### Acceptance Criteria

1. THE System SHALL store every attachment on disk at `attachments/YYYY/MM/{uuid}.{ext}` where `YYYY/MM` is the year and zero-padded month of the Day_Note's date or the Position_Note's position's `open_date`, and `{uuid}` is a fresh UUID4 generated at upload time.
2. THE System SHALL create the per-month subdirectory (`attachments/YYYY/MM/`) if it does not exist before writing the file.
3. THE System SHALL provide a new `attachments` table with columns `id INTEGER PRIMARY KEY AUTOINCREMENT`, `owner_type TEXT NOT NULL CHECK(owner_type IN ('day', 'position'))`, `owner_key TEXT NOT NULL`, `filename TEXT NOT NULL` (the path relative to `attachments/`, e.g. `2026/04/abc123.png`), `original_name TEXT`, `mime_type TEXT NOT NULL`, `size_bytes INTEGER NOT NULL`, `created_at TEXT DEFAULT (datetime('now'))`.
4. THE System SHALL index `(owner_type, owner_key)` so attachment-list queries are O(log n) per note.
5. THE Attachment_Endpoint SHALL accept a single image file per request as `multipart/form-data` with form fields `owner_type`, `owner_key`, and the file under the name `file`.
6. THE Attachment_Endpoint SHALL reject files larger than 5 MB with HTTP 413 `{ error: "file too large (max 5 MB)" }`.
7. THE Attachment_Endpoint SHALL reject files whose detected MIME type is not one of `image/png`, `image/jpeg`, `image/gif` with HTTP 415 `{ error: "unsupported media type (allowed: image/png, image/jpeg, image/gif)" }`.
8. THE Attachment_Endpoint SHALL write the file atomically: stream to `attachments/YYYY/MM/{uuid}.{ext}.tmp`, flush, then `os.replace` to the final name. On any write failure, the temp file is unlinked before the error is returned.
9. WHEN the Attachment_Endpoint succeeds, THE System SHALL INSERT the new Attachment_Row and return `{ id, url: "/attachments/YYYY/MM/{uuid}.{ext}", filename, original_name, size_bytes, mime_type }` with HTTP 201.
10. THE Attachment_File_Server SHALL serve files from `attachments/*` with `Content-Type` matching the file's `mime_type`, `Cache-Control: private, max-age=3600`, and `Content-Disposition: inline`. Path traversal attempts (`..`, absolute paths) SHALL be rejected with HTTP 403.
11. THE Attachment_Delete_Endpoint SHALL look up the Attachment_Row by `id`, unlink the file at `attachments/{filename}` (best-effort — missing file logs a warning and continues), delete the row, and return HTTP 204.

### Requirement 4: Day Note Panel UI

**User Story:** As a trader opening Day Exploration on a date, I want to see and edit my journal note for that date inline in the panel so that my workflow stays in one place.

#### Acceptance Criteria

1. THE Day_Exploration_Panel SHALL render a Day_Note_Panel section immediately after the action summary bar, visible before the symbol cards.
2. WHEN the currently-viewed date has a non-empty Day_Note body OR at least one attachment, THE Day_Note_Panel SHALL render in Note_Read_Mode by default, showing the Markdown_Dialect-rendered body and inline attachment thumbnails followed by an Edit button.
3. WHEN the currently-viewed date has an empty body AND zero attachments, THE Day_Note_Panel SHALL render a compact "Add note for this day" button that enters Note_Edit_Mode on click.
4. WHEN the Day_Note_Panel is in Note_Edit_Mode, it SHALL render a `<textarea>` pre-filled with the current body (possibly empty), an upload button for attachments, a Save button, and a Cancel button.
5. WHEN the user clicks Save in Note_Edit_Mode, THE Dashboard SHALL call `PUT /api/day-note/{date}` with the textarea content and, on success, re-render the panel in Note_Read_Mode.
6. WHEN the user clicks Cancel in Note_Edit_Mode, THE Dashboard SHALL discard the textarea content, re-fetch the original body, and return to Note_Read_Mode without sending a save.
7. WHEN the user clicks an inline attachment thumbnail in Note_Read_Mode, THE Dashboard SHALL open a lightbox overlay showing the full-size image; Escape or clicking outside the image closes the lightbox.
8. THE Day_Note_Panel SHALL debounce keystroke-triggered auto-save by 2 seconds while in Note_Edit_Mode, so the user can type continuously without every keystroke hitting the server. Auto-save preserves the Edit-mode state; only explicit Save or Cancel transitions to Read mode.
9. WHEN the textarea receives a paste event containing an image (from clipboard), THE Dashboard SHALL treat the paste as an upload — extract the image blob, POST to the Attachment_Endpoint, and insert the returned URL as a markdown image link at the cursor position.

### Requirement 5: Calendar Day Note Indicator

**User Story:** As a trader browsing the calendar, I want to see at a glance which days have journal notes so that I can quickly revisit past reflections.

#### Acceptance Criteria

1. THE calendar grid month view SHALL fetch the set of dates with non-empty Day_Notes within the visible month on every month change, via `GET /api/day-notes?from=YYYY-MM-DD&to=YYYY-MM-DD` (new endpoint, returns `{ dates: [...] }`).
2. FOR every calendar day cell whose date is in the returned set, THE Dashboard SHALL render a small indicator dot in the upper-right corner of the cell, visually distinct from the existing action/hold category dots.
3. THE Day_Note_Indicator SHALL use a neutral color (e.g. `#6b7280`) so it does not compete with P&L sign coloring.
4. THE Day_Note_Indicator SHALL be purely visual — it does NOT add a new click behavior. The existing day-cell click behavior (open Day Exploration) is preserved.

### Requirement 6: Markdown Rendering

**User Story:** As a user writing notes, I want basic formatting (bold, italic, lists, links) so that my notes are more than a wall of plain text.

#### Acceptance Criteria

1. THE Markdown_Dialect renderer SHALL convert `**text**` to `<strong>text</strong>`.
2. THE Markdown_Dialect renderer SHALL convert `*text*` to `<em>text</em>`.
3. THE Markdown_Dialect renderer SHALL convert `` `text` `` to `<code>text</code>`.
4. THE Markdown_Dialect renderer SHALL convert lines starting with `- ` or `* ` to `<li>` items wrapped in a single `<ul>`.
5. THE Markdown_Dialect renderer SHALL convert lines starting with `N. ` (where N is a digit) to `<li>` items wrapped in a single `<ol>`.
6. THE Markdown_Dialect renderer SHALL convert bare `https://...` and `http://...` URLs (autolinks) to `<a href="..." target="_blank" rel="noopener noreferrer">...</a>`.
7. THE Markdown_Dialect renderer SHALL convert `![alt text](/attachments/...)` to `<img src="/attachments/..." alt="alt text" class="note-img">`.
8. THE Markdown_Dialect renderer SHALL preserve line breaks by inserting `<br>` for single newlines and `<p>`-delimited paragraphs for double-newline-separated blocks.
9. THE Markdown_Dialect renderer SHALL HTML-escape all input text before applying markdown transformations, so raw HTML passed by the user (e.g. `<script>alert(1)</script>`) renders as literal text instead of executing.
10. THE Markdown_Dialect renderer SHALL reject any `<a href="...">` value that does not start with `http://`, `https://`, or `/attachments/` — mismatched URLs render as plain text.

### Requirement 7: Server Endpoints

**User Story:** As the frontend, I want a small set of clean endpoints for note CRUD and attachment management so that the client code stays simple.

#### Acceptance Criteria

1. THE System SHALL expose `GET /api/day-note/{date}` returning the Day_Note envelope per Requirement 1.3–1.4.
2. THE System SHALL expose `PUT /api/day-note/{date}` accepting JSON body `{ body: string }` per Requirement 1.5–1.8.
3. THE System SHALL expose `GET /api/day-notes?from=YYYY-MM-DD&to=YYYY-MM-DD` returning `{ dates: [...] }` listing every date in range that has a non-empty Day_Note or at least one attachment.
4. THE System SHALL expose `POST /api/attachment` per Requirement 3.5–3.9.
5. THE System SHALL expose `DELETE /api/attachment/{id}` per Requirement 3.11.
6. THE System SHALL serve static attachment files at `GET /attachments/*` per Requirement 3.10.
7. Every new endpoint SHALL set `Access-Control-Allow-Origin: *` consistent with existing endpoints.
8. Every new endpoint SHALL return JSON error responses in the shape `{ error: string }` with appropriate HTTP status codes (400, 404, 413, 415, 500).

### Requirement 8: Documentation and Compatibility

**User Story:** As a future contributor, I want every Phase 8 change documented where existing schema and endpoint details live so that I understand the data model and the file storage convention.

#### Acceptance Criteria

1. THE `docs/ARCHITECTURE.md` SHALL gain an "Notes System (Phase 8)" section covering the `day_notes` and `attachments` schemas, the attachment file layout, the Markdown_Dialect renderer, and all new endpoints.
2. THE `docs/ARCHITECTURE.md` "Database Schema" section SHALL list the `day_notes` and `attachments` tables with column descriptions.
3. THE `docs/CHANGELOG.md` SHALL gain a dated Phase 8 entry.
4. THE `docs/HANDOFF.md` SHALL gain a short section on how attachments are stored (directory layout, how to prune them manually, backup implications).
5. THE `.gitignore` SHALL be extended to ignore `attachments/` so user-uploaded files never land in version control.
6. THE Phase 8 changes SHALL be data-loss-safe, feature-safe, and API-safe per the same invariants Phase 7 upheld — no existing feature breaks, no existing data is modified or dropped.
7. THE Phase 8 changes SHALL NOT introduce any new Python package, frontend framework, npm dependency, or build step. Python stdlib (`uuid`, `email.parser` or `cgi` for multipart parsing, `mimetypes`, `shutil`, `os`) handles everything.

### Requirement 9: Correctness Properties

**User Story:** As the maintainer of the Phase 8 notes behavior, I want a set of invariants that the system upholds so that regressions are catchable.

#### Acceptance Criteria

1. FOR ALL Day_Note bodies that are entered, saved via PUT, then fetched via GET, THE fetched body SHALL equal the saved body verbatim (round-trip identity).
2. FOR ALL Attachment_Rows, the file at `attachments/{filename}` SHALL exist when the row exists (invariant checked at test time; enforced in production by atomic write on create and unlink-then-delete on remove).
3. FOR ALL Markdown_Dialect renders, raw HTML in the input SHALL NOT execute in the output — the renderer always escapes before transforming (XSS invariant).
4. THE Attachment_Endpoint SHALL reject path-traversal in `owner_key` (e.g. `../etc/passwd`) — path sanitization invariant.
5. WHEN a Day_Note is saved with an empty body and has zero attachments, THE `day_notes` row SHALL be deleted, so the calendar indicator stops rendering for that date (cleanup invariant).
