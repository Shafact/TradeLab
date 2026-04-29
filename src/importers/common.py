"""
src/importers/common.py — Shared import utilities: logging, duplicate resolution,
pending edits, and import-status stamping.
"""
import os
import json
from datetime import datetime, timezone

from src.db import BASE_DIR, STATUS_JS

PENDING_EDITS = os.path.join(BASE_DIR, 'pending_edits.json')
IMPORT_LOG    = os.path.join(BASE_DIR, 'import_log.txt')
MANUAL_BROK   = 'Manual'

# Set to True when called with --auto; skips interactive duplicate prompts
AUTO_SKIP_DUPES = False


def log(msg):
    """Append a timestamped line to import_log.txt."""
    ts   = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = f'[{ts}] {msg}'
    print(line)
    with open(IMPORT_LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def _merge_tags_notes_into_existing(conn, existing, new_row):
    """
    When skipping a new duplicate row, carry forward any tags/notes the new row
    has that the existing row doesn't. This preserves user-entered metadata
    when the same trade is re-imported from a different source (e.g. Fidelity
    single-account vs all-accounts CSV) and the previously-tagged row would
    otherwise be the "kept" record with no tags.

    existing must be a sqlite3.Row or dict-like with 'id' and 'tags'/'notes'
    (caller guarantees 'id'; tags/notes may be missing in old SELECTs).
    """
    new_tags  = (new_row.get('tags')  or '').strip() if isinstance(new_row, dict) else ''
    new_notes = (new_row.get('notes') or '').strip() if isinstance(new_row, dict) else ''
    if not new_tags and not new_notes:
        return

    # Re-read the existing row so we have both fields regardless of SELECT shape
    cur = conn.execute(
        'SELECT tags, notes FROM trades WHERE id=?', (existing['id'],)
    ).fetchone()
    if cur is None:
        return
    existing_tags  = (cur['tags']  if cur['tags']  is not None else '').strip()
    existing_notes = (cur['notes'] if cur['notes'] is not None else '').strip()

    updates = []
    args: list = []
    if new_tags and not existing_tags:
        updates.append('tags=?');  args.append(new_tags)
    if new_notes and not existing_notes:
        updates.append('notes=?'); args.append(new_notes)
    if not updates:
        return
    args.append(existing['id'])
    conn.execute(f'UPDATE trades SET {", ".join(updates)} WHERE id=?', args)
    log(f'DEDUP MERGE id={existing["id"]}: carried forward '
        + ', '.join(u.split('=')[0] for u in updates))


def _resolve_duplicate(conn, existing, new_row, new_brokerage: str) -> str:
    """
    Decide what to do when a fuzzy duplicate is found.

    Priority rules:
      1. Any real brokerage always wins over a Manual-entered record.
      2. Manual records always lose to a real brokerage (so re-importing a
         raw brokerage CSV after manually backfilling replaces the manual
         placeholder with the authoritative brokerage row).
      3. When skipping a same-brokerage dupe, carry forward new-row tags/notes
         into the existing row if the existing row is missing them.

    Returns: 'skip' | 'insert' | 'abort'
    When returning 'insert' after a replace, the old Manual row is already
    deleted so the caller just inserts the new row normally.
    """
    existing_brok = existing['brokerage'] or ''
    existing_real = existing_brok != MANUAL_BROK
    new_real      = new_brokerage != MANUAL_BROK
    desc = (f'{new_row["symbol"]} {new_row["date_raw"]} {new_row["side"]} '
            f'qty={new_row["qty"]} px={new_row["price"]}')

    if existing_real and not new_real:
        log(f'AUTO-SKIP Manual ({existing_brok} record exists): {desc}')
        return 'skip'

    if not existing_real and new_real:
        log(f'REPLACE Manual id={existing["id"]} with {new_brokerage}: {desc}')
        conn.execute('DELETE FROM trades WHERE id=?', (existing['id'],))
        return 'insert'

    if not existing_real and not new_real:
        _merge_tags_notes_into_existing(conn, existing, new_row)
        return 'skip'

    if existing_brok == new_brokerage:
        _merge_tags_notes_into_existing(conn, existing, new_row)
        return 'skip'

    # Both are different real brokerages — should not normally happen
    if AUTO_SKIP_DUPES:
        log(f'AUTO-SKIP (two real brokerages, {existing_brok} vs {new_brokerage}): {desc}')
        return 'skip'

    print()
    print('  ┌─ DUPLICATE: TWO REAL BROKERAGES ───────────────────────────┐')
    print(f'  │ Symbol  : {new_row["symbol"]}')
    print(f'  │ Date    : {new_row["date_raw"]}   Side: {new_row["side"]}')
    print(f'  │ Qty     : {new_row["qty"]}   Price: {new_row["price"]}')
    print(f'  │ Existing: {existing_brok} id={existing["id"]}  from: {existing["source_file"]}')
    print(f'  │ Incoming: {new_brokerage}')
    print('  └────────────────────────────────────────────────────────────┘')
    while True:
        ans = input('  Keep existing/skip new (s), Replace with new (r), Abort (a)? ').strip().lower()
        if ans == 's':
            return 'skip'
        if ans == 'r':
            log(f'REPLACE {existing_brok} id={existing["id"]} with {new_brokerage}: {desc}')
            conn.execute('DELETE FROM trades WHERE id=?', (existing['id'],))
            return 'insert'
        if ans == 'a':
            return 'abort'
        print('  Please enter s, r, or a.')


def apply_pending_edits(conn):
    if not os.path.exists(PENDING_EDITS):
        return

    print(f'  Applying pending edits from {PENDING_EDITS}…')
    with open(PENDING_EDITS) as f:
        edits = json.load(f)

    applied = 0
    for stable_key, fields in edits.items():
        parts = stable_key.split('|', 2)
        if len(parts) != 3:
            continue
        symbol, account, open_date = parts

        pos = conn.execute(
            "SELECT id FROM positions WHERE symbol=? AND account=? AND open_date=?",
            (symbol, account, open_date)
        ).fetchone()
        if not pos:
            continue

        allowed = {'stop_loss', 'profit_target', 'tags', 'notes', 'direction'}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            continue

        set_clause = ', '.join(f'{k}=?' for k in updates)
        conn.execute(
            f'UPDATE positions SET {set_clause}, updated_at=datetime("now") WHERE id=?',
            (*updates.values(), pos['id'])
        )
        applied += 1

    conn.commit()
    print(f'  Applied {applied} edits from pending_edits.json')
    done_path = PENDING_EDITS.replace('.json', '.applied.json')
    os.rename(PENDING_EDITS, done_path)
    print(f'  Renamed to {os.path.basename(done_path)}')


def _stamp_last_imported(conn, fmt):
    """Pre-update last_imported in import_status.json for the given format."""
    now_iso   = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    brokerage = {'fidelity': 'Fidelity', 'fidelity_all': 'Fidelity',
                 'robinhood': 'Robinhood'}.get(fmt, fmt)
    status = {}
    if os.path.exists(STATUS_JS):
        try:
            with open(STATUS_JS, encoding='utf-8') as f:
                status = json.load(f)
        except Exception:
            pass
    for acct in status.get('accounts', []):
        if acct.get('brokerage', '').lower() == brokerage.lower():
            acct['last_imported'] = now_iso
    with open(STATUS_JS, 'w', encoding='utf-8') as f:
        json.dump(status, f, indent=2)


# ── Phase 11: accounts table upsert ──────────────────────────────────────────

def upsert_account(conn, account, brokerage, is_external=None, display_name=None):
    """
    Insert or update an `accounts` row for (account, brokerage).

    Respects existing `is_external` when is_external is None — never clobbers
    a user-set external flag. When explicitly passed True/False/0/1, it wins.

    Called from every importer pass so new accounts show up in the table the
    first time they're seen.
    """
    account   = (account or '').strip()
    brokerage = (brokerage or '').strip()
    if not account or not brokerage:
        return

    existing = conn.execute(
        'SELECT is_external, display_name FROM accounts '
        'WHERE account = ? AND brokerage = ?',
        (account, brokerage)
    ).fetchone()

    if existing is None:
        conn.execute(
            'INSERT INTO accounts (account, brokerage, is_external, display_name) '
            'VALUES (?, ?, ?, ?)',
            (account, brokerage, 1 if is_external else 0, display_name)
        )
        return

    # Only update fields that were explicitly passed in (non-None)
    updates = []
    args = []
    if is_external is not None:
        updates.append('is_external = ?')
        args.append(1 if is_external else 0)
    if display_name is not None:
        updates.append('display_name = ?')
        args.append(display_name)
    if not updates:
        return
    args.extend([account, brokerage])
    conn.execute(
        f'UPDATE accounts SET {", ".join(updates)} WHERE account = ? AND brokerage = ?',
        args
    )



def stamp_cash_flow_stats(stats):
    """
    Write Phase 11 cash-flow import stats to the top-level `cash_flows` key in
    import_status.json. Called from import_daily.py after every Fidelity import.
    Idempotent — overwrites the previous cash_flows block each time.
    """
    if not stats:
        return
    status = {}
    if os.path.exists(STATUS_JS):
        try:
            with open(STATUS_JS, encoding='utf-8') as f:
                status = json.load(f)
        except Exception:
            pass
    status['cash_flows'] = {
        'last_ingest_time': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'),
        **{k: v for k, v in stats.items() if not k.startswith('_')},
    }
    with open(STATUS_JS, 'w', encoding='utf-8') as f:
        json.dump(status, f, indent=2)
