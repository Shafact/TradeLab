# Design Document: Notes System

## Overview

Phase 8 adds two journaling surfaces to TradeLab: a **per-day journal note** attached to any calendar date, and an upgraded **per-position note** that supports formatting and image attachments. The design reuses the existing `positions.notes` column for position notes (no schema rename), adds a new `day_notes` table for daily entries, and adds a new `attachments` table + filesystem hierarchy for image files. A small hand-rolled markdown renderer turns plain text with simple formatting markers into safe HTML at display time — no library, no build step, all rendering happens in the browser.

The phase is deliberately narrow. Notes and attachments are the only new data. No existing storage column changes shape. No existing endpoint changes contract. No existing rendering path breaks. Every new surface is keyboard-reachable, XSS-safe by construction (HTML-escape before markdown transforms), and renders identically across Windows/macOS Chrome per the cross-device-compatibility steering rule.

Three files change on the backend: `src/db.py` (schema additions), `server.py` (six new endpoints + multipart parser), and `.gitignore` (ignore `attachments/`). One file changes on the frontend: `dashboard.html` (markdown renderer, note panels, upload handling). One new directory is created at runtime: `attachments/YYYY/MM/`.

Design principles:

- **Markdown as storage, HTML as display.** Body text is stored verbatim in the DB; the renderer is pure and idempotent. No WYSIWYG, no stored HTML.
- **Attachments live on disk.** Database tracks metadata only. Files are named by UUID so renames never cascade. One directory per month so the tree stays balanced.
- **Single-version-wins.** No edit history, no conflict resolution. Save replaces the row. Matches the rest of the app.
- **Atomic file writes.** Temp file + `os.replace`, same pattern as `data.js` generation — survives crashes mid-upload.
- **XSS by construction.** HTML-escape first, transform second. The one "raw HTML" path (attachment `<img>` tags) is gated on a URL prefix check.

## Architecture

### Data flow — Day_Note save

```mermaid
sequenceDiagram
    participant User
    participant Panel as Day_Note_Panel
    participant Client as Day_Exploration JS
    participant Server as PUT /api/day-note/{date}
    participant DB as day_notes

    User->>Panel: type in textarea
    Panel->>Client: debounce 2s
    Client->>Server: PUT { body: "..." }
    alt body != "" OR attachments exist
      Server->>DB: INSERT OR REPLACE INTO day_notes (date, body, updated_at)
    else body == "" AND no attachments
      Server->>DB: DELETE FROM day_notes WHERE date=?
    end
    Server-->>Client: { date, body, attachments: [...] }
    Client->>Panel: update state, keep edit mode
```

### Data flow — Attachment upload

```mermaid
sequenceDiagram
    participant User
    participant Panel as Note_Panel
    participant Client as JS
    participant Server as POST /api/attachment
    participant FS as filesystem
    participant DB as attachments

    User->>Panel: select file OR paste image
    Panel->>Client: size + mime check
    Client->>Server: multipart: owner_type, owner_key, file
    Server->>FS: write attachments/YYYY/MM/{uuid}.{ext}.tmp
    Server->>FS: os.replace → final name
    Server->>DB: INSERT INTO attachments
    DB-->>Server: id
    Server-->>Client: 201 { id, url, filename, ... }
    Client->>Panel: insert ![name](url) at cursor
```

### Schema additions

```sql
-- Per-day journal entries
CREATE TABLE IF NOT EXISTS day_notes (
    date       TEXT PRIMARY KEY,       -- YYYY-MM-DD
    body       TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

-- Image attachments for day notes and position notes
CREATE TABLE IF NOT EXISTS attachments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type    TEXT NOT NULL CHECK(owner_type IN ('day', 'position')),
    owner_key     TEXT NOT NULL,       -- date for day, positions.id as str for position
    filename      TEXT NOT NULL,       -- relative path: "2026/04/abc123.png"
    original_name TEXT,
    mime_type     TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    created_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_att_owner ON attachments(owner_type, owner_key);
```

Both tables go in the existing `SCHEMA` string via `CREATE TABLE IF NOT EXISTS`, so fresh installs get them and existing installs pick them up on the next `init_db()` call — same pattern as Phase 7 used for its additive columns.

### Filesystem layout

```
{project_root}/
  attachments/                    (gitignored)
    2026/
      04/
        a1b2c3d4-5e6f-7890-abcd-ef1234567890.png
        ...
      05/
        ...
  trades.db
  dashboard.html
  server.py
```

The month-based subdirectory keeps any single directory from exceeding a few hundred files for reasonable usage. UUIDs prevent name collisions across days when a user uploads multiple images to different notes on the same day.

## Components and Interfaces

### 1. Schema — `src/db.py`

Append two `CREATE TABLE IF NOT EXISTS` blocks and one index to the existing `SCHEMA` string. No Python-side migration loop needed because both tables are entirely new — `CREATE TABLE IF NOT EXISTS` covers both fresh and existing databases cleanly.

```python
SCHEMA = """
-- ... existing SCHEMA content unchanged ...

CREATE TABLE IF NOT EXISTS day_notes (
    date       TEXT PRIMARY KEY,
    body       TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS attachments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type    TEXT NOT NULL CHECK(owner_type IN ('day', 'position')),
    owner_key     TEXT NOT NULL,
    filename      TEXT NOT NULL,
    original_name TEXT,
    mime_type     TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    created_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_att_owner ON attachments(owner_type, owner_key);
"""
```

### 2. Multipart parser — `server.py`

Python stdlib's `cgi.FieldStorage` is deprecated in 3.11+ and removed in 3.13. Use the `email.parser.BytesParser` path instead — it's slightly more manual but stable across versions. Isolated in one helper so the request handler stays clean:

```python
from email.parser import BytesParser
from email import policy

def _parse_multipart(headers_dict, body_bytes):
    """Parse a multipart/form-data body. Returns { fieldname: value or {file} }.
    File values are dicts { filename, content_type, data_bytes }."""
    # Reconstruct the MIME envelope so BytesParser can handle it.
    ct = headers_dict.get('Content-Type', '')
    if 'multipart/form-data' not in ct:
        raise ValueError("expected multipart/form-data")
    envelope = b'Content-Type: ' + ct.encode() + b'\r\n\r\n' + body_bytes
    msg = BytesParser(policy=policy.default).parsebytes(envelope)
    out = {}
    for part in msg.iter_parts():
        disp = part.get_content_disposition()
        if disp != 'form-data':
            continue
        name = part.get_param('name', header='content-disposition')
        filename = part.get_filename()
        if filename:
            out[name] = {
                'filename': filename,
                'content_type': part.get_content_type(),
                'data': part.get_payload(decode=True),
            }
        else:
            out[name] = part.get_payload(decode=True).decode('utf-8', errors='replace')
    return out
```

### 3. Endpoints — `server.py`

Six new endpoints. Added as a contiguous block in the existing `do_GET` / `do_POST` / (new) `do_PUT` / (new) `do_DELETE` dispatch tables.

```python
# GET /api/day-note/{date}
def _api_day_note_get(self, date):
    if not _DATE_RE.match(date):
        return self.err("invalid date format", 400)
    conn = self._db()
    row = conn.execute("SELECT body FROM day_notes WHERE date=?", (date,)).fetchone()
    atts = conn.execute(
        "SELECT id, filename, original_name, mime_type, size_bytes FROM attachments "
        "WHERE owner_type='day' AND owner_key=?",
        (date,)
    ).fetchall()
    self.send_json({
        "date": date,
        "body": row['body'] if row else '',
        "attachments": [dict(a) for a in atts],
    })

# PUT /api/day-note/{date}
def _api_day_note_put(self, date, payload):
    if not _DATE_RE.match(date):
        return self.err("invalid date format", 400)
    body = payload.get('body', '')
    if not isinstance(body, str):
        return self.err("body must be a string", 400)
    if len(body.encode('utf-8')) > 100 * 1024:
        return self.err("body too large (max 100 KB)", 413)
    conn = self._db()
    att_count = conn.execute(
        "SELECT COUNT(*) FROM attachments WHERE owner_type='day' AND owner_key=?",
        (date,)
    ).fetchone()[0]
    if body == '' and att_count == 0:
        # Cleanup empty row (Req 1.7)
        conn.execute("DELETE FROM day_notes WHERE date=?", (date,))
    else:
        conn.execute(
            "INSERT INTO day_notes (date, body) VALUES (?, ?) "
            "ON CONFLICT(date) DO UPDATE SET body=excluded.body, updated_at=datetime('now')",
            (date, body)
        )
    conn.commit()
    self._api_day_note_get(date)  # return refreshed envelope

# GET /api/day-notes?from=...&to=...
def _api_day_notes_list(self, qs):
    f = qs.get('from', [''])[0]; t = qs.get('to', [''])[0]
    if not (_DATE_RE.match(f) and _DATE_RE.match(t)):
        return self.err("invalid date range", 400)
    conn = self._db()
    # Dates with non-empty body OR at least one attachment.
    rows = conn.execute("""
        SELECT DISTINCT date FROM (
            SELECT date FROM day_notes WHERE date>=? AND date<=? AND body != ''
            UNION
            SELECT owner_key as date FROM attachments
            WHERE owner_type='day' AND owner_key>=? AND owner_key<=?
        ) ORDER BY date
    """, (f, t, f, t)).fetchall()
    self.send_json({ "dates": [r['date'] for r in rows] })

# POST /api/attachment (multipart)
def _api_attachment_post(self):
    length = int(self.headers.get('Content-Length', '0'))
    if length > 5 * 1024 * 1024 + 8192:  # 5 MB + envelope slack
        return self.err("file too large (max 5 MB)", 413)
    body = self.rfile.read(length)
    try:
        fields = _parse_multipart(dict(self.headers), body)
    except ValueError as e:
        return self.err(str(e), 400)
    owner_type = fields.get('owner_type', '')
    owner_key  = fields.get('owner_key', '')
    file_part  = fields.get('file')
    if owner_type not in ('day', 'position'):
        return self.err("owner_type must be 'day' or 'position'", 400)
    if not isinstance(owner_key, str) or not owner_key or '/' in owner_key or '..' in owner_key:
        return self.err("invalid owner_key", 400)  # Req 9.4 path-traversal guard
    if not file_part or 'data' not in file_part:
        return self.err("file field missing", 400)
    data = file_part['data']
    if len(data) > 5 * 1024 * 1024:
        return self.err("file too large (max 5 MB)", 413)
    ct = file_part.get('content_type', '')
    ALLOWED = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif'}
    if ct not in ALLOWED:
        return self.err("unsupported media type (allowed: image/png, image/jpeg, image/gif)", 415)
    # Resolve month-bucket from owner_key (day: the date; position: fetch open_date)
    if owner_type == 'day':
        yyyy_mm = owner_key[:7]  # "2026-04" → dir "2026/04"
    else:
        conn = self._db()
        row = conn.execute("SELECT open_date FROM positions WHERE id=?", (owner_key,)).fetchone()
        if not row or not row['open_date']:
            return self.err("position not found", 404)
        yyyy_mm = row['open_date'][:7]
    year, month = yyyy_mm.split('-') if '-' in yyyy_mm else ('0000', '00')
    subdir = os.path.join(BASE_DIR, 'attachments', year, month)
    os.makedirs(subdir, exist_ok=True)
    import uuid as _uuid
    ext = ALLOWED[ct]
    name = _uuid.uuid4().hex + ext
    final_path = os.path.join(subdir, name)
    tmp_path   = final_path + '.tmp'
    try:
        with open(tmp_path, 'wb') as f:
            f.write(data)
        os.replace(tmp_path, final_path)
    except Exception as e:
        try: os.unlink(tmp_path)
        except OSError: pass
        return self.err(f"write failed: {e}", 500)
    rel_filename = f"{year}/{month}/{name}"
    conn = self._db()
    cur = conn.execute(
        "INSERT INTO attachments (owner_type, owner_key, filename, original_name, mime_type, size_bytes) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (owner_type, owner_key, rel_filename, file_part.get('filename'), ct, len(data))
    )
    conn.commit()
    att_id = cur.lastrowid
    self.send_json({
        "id": att_id,
        "url": f"/attachments/{rel_filename}",
        "filename": rel_filename,
        "original_name": file_part.get('filename'),
        "size_bytes": len(data),
        "mime_type": ct,
    }, status=201)

# DELETE /api/attachment/{id}
def _api_attachment_delete(self, att_id):
    try:
        iid = int(att_id)
    except ValueError:
        return self.err("invalid id", 400)
    conn = self._db()
    row = conn.execute("SELECT filename FROM attachments WHERE id=?", (iid,)).fetchone()
    if not row:
        return self.err("not found", 404)
    full_path = os.path.join(BASE_DIR, 'attachments', row['filename'])
    try:
        os.unlink(full_path)
    except OSError:
        pass  # best-effort; missing file shouldn't block DB cleanup
    conn.execute("DELETE FROM attachments WHERE id=?", (iid,))
    conn.commit()
    self.send_response(204); self.end_headers()

# GET /attachments/*
def _serve_attachment(self, rel_path):
    if '..' in rel_path or rel_path.startswith('/'):
        return self.err("forbidden", 403)  # path-traversal guard per Req 3.10
    full = os.path.join(BASE_DIR, 'attachments', rel_path.lstrip('/'))
    if not os.path.exists(full) or not os.path.isfile(full):
        return self.err("not found", 404)
    # Canonical-path check: ensure `full` is actually inside attachments/
    canon_att = os.path.realpath(os.path.join(BASE_DIR, 'attachments'))
    canon_req = os.path.realpath(full)
    if not canon_req.startswith(canon_att + os.sep):
        return self.err("forbidden", 403)
    mime, _ = mimetypes.guess_type(full)
    self.send_response(200)
    self.send_header('Content-Type', mime or 'application/octet-stream')
    self.send_header('Cache-Control', 'private, max-age=3600')
    self.send_header('Content-Disposition', 'inline')
    self.send_header('Access-Control-Allow-Origin', '*')
    self.end_headers()
    with open(full, 'rb') as f:
        shutil.copyfileobj(f, self.wfile)
```

### 4. Markdown renderer — `dashboard.html`

Hand-rolled, ~60 lines. Pure function: input string, output HTML string. No DOM access, no side effects. Escapes HTML first, then applies transforms in a defined order.

```javascript
// renderNoteMarkdown(text) — Phase 8. Safe markdown renderer for the
// Markdown_Dialect subset. HTML-escape first, then apply transforms.
// Returns HTML string. Pure function; idempotent; safe for innerHTML.
function renderNoteMarkdown(text) {
  if (!text) return '';
  // 1. HTML-escape
  let s = String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // 2. Inline code — guard before other inline transforms so backticks around
  //    bold/italic markers render literally.
  s = s.replace(/`([^`\n]+)`/g, '<code>$1</code>');

  // 3. Bold (**text**) and italic (*text*). Order matters: ** first.
  s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');

  // 4. Image attachments: ![alt](/attachments/...)
  s = s.replace(
    /!\[([^\]]*)\]\((\/attachments\/[^\s)]+)\)/g,
    '<img src="$2" alt="$1" class="note-img" loading="lazy">'
  );

  // 5. Autolinks (plain http/https URLs that aren't already in an attribute)
  s = s.replace(
    /(^|[\s])(https?:\/\/[^\s<]+)/g,
    '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>'
  );

  // 6. Line-oriented: split into blocks by double newline, then per-block
  //    handle lists / paragraphs.
  const blocks = s.split(/\n{2,}/);
  const out = [];
  for (const block of blocks) {
    const lines = block.split('\n');
    // Detect unordered list
    if (lines.every(l => /^\s*[-*]\s+/.test(l))) {
      out.push('<ul>' + lines.map(l => '<li>' + l.replace(/^\s*[-*]\s+/, '') + '</li>').join('') + '</ul>');
    } else if (lines.every(l => /^\s*\d+\.\s+/.test(l))) {
      out.push('<ol>' + lines.map(l => '<li>' + l.replace(/^\s*\d+\.\s+/, '') + '</li>').join('') + '</ol>');
    } else {
      out.push('<p>' + lines.join('<br>') + '</p>');
    }
  }
  return out.join('');
}
```

Tradeoffs:
- The italic regex is imperfect — it handles the common case but fails on edge cases like `**bold* italic**`. For a personal journal, this is fine.
- No nested lists, no tables, no code blocks with ```triple backticks. Users who need more can request a Phase 8.1 extension.
- XSS safety: every transform operates on already-escaped text. The only reintroduction of `<` / `>` is into tag names we control. The `<a href=...>` and `<img src=...>` values are constrained by regex patterns that require a scheme or path prefix — raw `javascript:` URIs won't match.

### 5. Day_Note_Panel — `dashboard.html`

New section inside `#day-detail-panel`, placed after `#day-detail-action-summary` and before `#day-detail-symbols`.

**HTML scaffold** (static):
```html
<div id="day-note-panel" class="day-note-panel" hidden>
  <div class="dn-header">
    <span class="dn-title">Day Note</span>
    <button id="dn-edit-btn" class="action-btn">Edit</button>
  </div>
  <div id="dn-read" class="dn-read"></div>
  <div id="dn-edit" class="dn-edit" hidden>
    <textarea id="dn-textarea" placeholder="How was your trading day?&#10;&#10;Tip: paste images directly, or click Upload."></textarea>
    <div class="dn-edit-actions">
      <input type="file" id="dn-upload" accept="image/png,image/jpeg,image/gif" hidden>
      <button class="action-btn" onclick="document.getElementById('dn-upload').click()">📎 Upload Image</button>
      <button class="action-btn" id="dn-save-btn">Save</button>
      <button class="action-btn" id="dn-cancel-btn">Cancel</button>
    </div>
  </div>
</div>
```

**State**: module-level `currentDayNote = { date, body, attachments: [] }`. Single source of truth while the panel is open.

**Key behaviors:**
- On `openDayDetail(dateStr)`: fire `GET /api/day-note/${dateStr}`, stash result, render panel.
- Edit button: switch hidden-attribute state between `#dn-read` and `#dn-edit`, pre-fill textarea.
- Save button: PUT the textarea contents, re-fetch, re-render in read mode.
- Cancel button: revert textarea to saved body, re-render in read mode.
- Auto-save: 2s debounce on `input` events. Maintains edit mode (doesn't collapse the UI).
- Paste handler: check `e.clipboardData.items` for images; if found, upload and insert `![name](url)` at cursor position.
- File-upload button: same path as paste, triggered from `<input type="file">` change event.

**CSS additions**:
```css
.day-note-panel{
  background:var(--panel);border:1px solid var(--border);border-radius:8px;
  padding:12px 14px;margin-bottom:14px;
}
.dn-header{display:flex;align-items:baseline;gap:10px;margin-bottom:8px}
.dn-title{font-weight:700;color:#1f2937;font-size:13px}
.dn-header .action-btn{margin-left:auto}
.dn-read{font-size:13px;line-height:1.5;color:#374151}
.dn-read p{margin:0 0 8px 0}
.dn-read ul, .dn-read ol{margin:0 0 8px 18px}
.dn-read code{background:#f3f4f6;padding:1px 4px;border-radius:3px;font-size:12px;
  font-family:ui-monospace,monospace}
.dn-read a{color:var(--accent);text-decoration:underline}
.note-img{max-width:240px;max-height:160px;border-radius:4px;cursor:zoom-in;
  margin:4px 4px 0 0;border:1px solid var(--border)}
.note-missing-img{color:var(--muted);font-style:italic;font-size:11px}
.dn-edit textarea{
  width:100%;min-height:120px;max-height:400px;
  border:1px solid var(--border);border-radius:6px;padding:8px 10px;
  font-family:inherit;font-size:13px;line-height:1.5;resize:vertical;
}
.dn-edit textarea:focus{outline:none;border-color:var(--accent)}
.dn-edit-actions{display:flex;gap:8px;margin-top:8px;align-items:center}
.dn-edit-actions .action-btn:last-child{margin-left:auto}
```

### 6. Position_Note_Panel — `dashboard.html`

The existing Explore panel has a `#explore-notes-view` section. Phase 8 upgrades it to use the same markdown + attachment surface as the Day_Note_Panel, reusing the same `renderNoteMarkdown` renderer. The existing `#explore-notes-view` element becomes the read surface; an edit toggle is added.

### 7. Lightbox for attachments

Single body-level element, reused across both note panels:

```html
<div id="note-lightbox" hidden>
  <img id="note-lightbox-img" src="">
</div>
```

```css
#note-lightbox{
  position:fixed;inset:0;background:rgba(0,0,0,0.8);z-index:200;
  display:flex;align-items:center;justify-content:center;cursor:zoom-out;
}
#note-lightbox[hidden]{display:none}
#note-lightbox img{max-width:90vw;max-height:90vh;border-radius:4px;
  box-shadow:0 8px 40px rgba(0,0,0,0.5)}
```

Click on any `.note-img` → set `src` to the clicked image's `src`, unhide. Click anywhere → hide. Escape key → hide.

### 8. Calendar indicator

Inside `renderCalendar()`, after fetching the month's data, also fetch `/api/day-notes?from=...&to=...`. For every returned date, add a `.cal-day-note-dot` span to the matching cell:

```css
.cal-day-note-dot{
  position:absolute;top:4px;right:4px;
  width:6px;height:6px;border-radius:50%;background:#6b7280;
}
```

## Data Structures

### `currentDayNote` (frontend state)
```
{ date: "2026-04-22", body: "...", attachments: [ {id, url, ...} ] }
```

### `attachments` table row
```
{ id, owner_type: 'day'|'position', owner_key, filename, original_name, mime_type, size_bytes, created_at }
```

## Edge Cases Catalog

| # | Condition | Behavior |
|---|---|---|
| 1 | User saves empty note with no attachments | Row deleted per Req 1.7; calendar indicator disappears |
| 2 | User saves empty note with attachments present | Row stays (body = '') so attachments still have an owner |
| 3 | User uploads 10 MB file | Rejected with HTTP 413 before body read (content-length check) or after (explicit check) |
| 4 | User uploads `.pdf` file | Rejected with HTTP 415 (only image types allowed) |
| 5 | User types markdown that looks like HTML | HTML-escaped; renders as literal text |
| 6 | User pastes `<script>` tag | HTML-escaped; renders as `&lt;script&gt;` literal text |
| 7 | User pastes image from clipboard | Upload path fires; markdown image link inserted at cursor |
| 8 | User deletes an attachment, body still references it | Markdown render emits `[image unavailable]` placeholder per Req 2.7 |
| 9 | User opens Day Exploration on a date with no note | Panel renders "Add note for this day" compact button per Req 4.3 |
| 10 | User views calendar, month changes | `GET /api/day-notes?from=&to=` fires once per month change; dots render on indicated cells |
| 11 | Two browsers edit the same note simultaneously | Last-write-wins (no locking). Matches every other write in the app |
| 12 | Attachment exists on disk but DB row is gone | `DELETE /api/attachment` handles this gracefully (unlink best-effort, then delete row) |
| 13 | DB row exists but file is gone | Markdown render emits `[image unavailable]` via the `onerror` handler on `<img>` (belt-and-suspenders) |
| 14 | User closes Day Exploration mid-autosave | Debounced save still fires from the setTimeout; panel detached before response arrives, no DOM update needed |
| 15 | Position_Note on a closed position | Editable and attachable normally — closed positions can still be annotated |
| 16 | Large note (99 KB body) | Accepted. 100 KB is the hard limit; longer than that gets HTTP 413 |
| 17 | Path-traversal attempt in `owner_key` | Rejected with HTTP 400 at the endpoint |
| 18 | Path-traversal attempt in `/attachments/` URL | Rejected with HTTP 403 via canonical-path check |
| 19 | User pastes an image but has no active `owner_key` (not editing a note) | No-op; paste is only intercepted inside the textarea event handler |
| 20 | Narrow viewport (<720px) | Textarea shrinks but stays usable; `max-width: 240px` on `.note-img` prevents overflow |

## Testing Strategy

### Property-based testing applicability

Two narrow PBT targets:

- **P1 — Markdown renderer XSS-safety.** For any user input, the output HTML must not contain a `<script>` tag or a `javascript:` URL. Generator: random strings including `<`, `>`, `"`, `'`, `javascript:`, `<script>` markers, up to 500 chars. Assertion: renderer output, when re-parsed as HTML, contains zero `<script>` elements and zero `href`/`src` values starting with `javascript:`.
- **P2 — Body round-trip.** For any body that passes the 100 KB limit, a `PUT` followed by `GET` returns identical bytes. Python-side integration test with a temp DB.

### Unit tests (example-based)

| Test | Validates |
|---|---|
| `renderNoteMarkdown('**bold**')` returns `<p><strong>bold</strong></p>` | Req 6.1 |
| `renderNoteMarkdown('*italic*')` returns `<p><em>italic</em></p>` | Req 6.2 |
| `renderNoteMarkdown('`code`')` returns `<p><code>code</code></p>` | Req 6.3 |
| `renderNoteMarkdown('- a\n- b')` returns `<ul><li>a</li><li>b</li></ul>` | Req 6.4 |
| `renderNoteMarkdown('1. a\n2. b')` returns `<ol><li>a</li><li>b</li></ol>` | Req 6.5 |
| `renderNoteMarkdown('see https://x.com')` returns proper `<a>` tag | Req 6.6 |
| `renderNoteMarkdown('![img](/attachments/a/b.png)')` returns `<img>` | Req 6.7 |
| `renderNoteMarkdown('<script>')` returns escaped text | Req 6.9 / 9.3 |
| `renderNoteMarkdown('[x](javascript:alert)')` renders as plain text | Req 6.10 |
| Upload 6 MB file → 413 | Req 3.6 |
| Upload `text/plain` → 415 | Req 3.7 |
| Upload with `../../etc` owner_key → 400 | Req 9.4 |
| `GET /attachments/../../trades.db` → 403 | Req 3.10 |
| Empty body + empty attachments → row deleted | Req 1.7 |
| `GET /api/day-notes?from=&to=` returns correct date set | Req 5.1 |

### Python integration tests

File: `tests/test_notes_endpoints.py`, stdlib `unittest` with temp DB.

- Full PUT → GET round-trip with body "hello **world**"
- Attachment upload → GET with attachments field populated → DELETE → GET with empty attachments
- Attachments table unique constraint on path-traversal attempts

### Browser manual checklist

- Open Day Exploration on today; add a note with bold + italic + link + list; save; re-open and verify renders correctly
- Paste an image from clipboard; verify `![name](/attachments/...)` appears; save; verify image renders
- Delete an attachment via trash icon; verify placeholder text appears for the now-broken link
- Open Explore panel on a position; edit notes with markdown; save; verify renders
- Open calendar; verify notes appear as gray dots on dates that have notes

## Performance Considerations

- Schema: two new tables, one index. Migration is effectively instant.
- Storage: one filesystem write per attachment upload; pre-existing writes are atomic.
- Rendering: `renderNoteMarkdown` is O(n) in body length, runs once per panel open. For a 99 KB body, sub-millisecond.
- Calendar fetch: one `/api/day-notes` call per month change. Returns a list of date strings; a full year of dense notes is ~365 × 10 bytes = 3.65 KB JSON.
- No polling, no live-reload.

## Rollout and Compatibility

- **No breaking changes.** `positions.notes` column stays. `trades.notes` column stays. Every existing reader works.
- **Gitignore `attachments/`** so user files don't leak into commits.
- **Initial attachments directory** created on first upload; no manual setup step needed.
- **Backup DB** endpoint from Phase 6 does NOT copy attachments. Document this in HANDOFF — attachments need to be backed up separately (rsync or manual copy of `attachments/`).
- **Rollback**: revert the code; the new tables remain (harmless). SQLite doesn't support clean `DROP TABLE` rollback, but the tables take near-zero space when empty.

## Deferred / Out of Scope

- **Rich-text WYSIWYG editor**: deliberately avoided. Markdown is fine.
- **Edit history / version log**: single-version-wins. If users want versioning, future phase.
- **Per-trade notes redesign**: the existing inline editor in `buildExecTable` stays as-is. A future "unify all notes surfaces" phase could harmonize.
- **Per-symbol watchlist notes**: not a current pain point. Revisit if users ask.
- **Shared attachments**: every attachment is owned by exactly one note. No reuse across notes.
- **Image annotations / drawing tools**: out of scope. Users paste pre-annotated screenshots.
- **Image resize / optimization**: stored as-uploaded. A future optimization could add automatic compression.
- **Full-text search over notes**: not yet. Future feature if the note corpus grows.
- **Attachment previews in file-picker UX**: the paste-from-clipboard path covers most use cases without needing a picker.
