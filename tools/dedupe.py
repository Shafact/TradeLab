#!/usr/bin/env python3
"""
tools/dedupe.py — Manual cross-source duplicate remover.

Priority rules (three levels):
  1. Any real brokerage (Fidelity, Robinhood, or any future brokerage) always
     wins over Manual-entered records.
  2. Manual records always lose to a real brokerage (so re-importing a raw
     brokerage CSV after manually backfilling replaces the placeholder with
     the authoritative row).
  3. Same-brokerage cross-source dupes (e.g. the same Fidelity trade imported
     via both single-account and all-accounts CSVs) are auto-resolved: the
     tagged row is kept, and any tags/notes on the deleted row are merged
     forward into the kept row.

When a duplicate is found between two different real brokerages (should not
happen normally), the script reports it and asks the user which record to keep.

Usage:
    python3 tools/dedupe.py --dry-run          # report only, no changes
    python3 tools/dedupe.py --run              # report, auto-backup DB, then prompt y/n before deleting
    python3 tools/dedupe.py --symbol STRD      # scope to one symbol (combine with either flag)
    python3 tools/dedupe.py --run --no-backup  # skip the automatic backup (use with care)

Backups are written next to the DB as `trades.db.backup-YYYYMMDD-HHMMSS` and are
gitignored via the existing `trades.db*` rule.

Do NOT add this to update.sh or any import flow. Run manually when needed.
"""
import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

DB_PATH  = os.path.join(BASE_DIR, 'trades.db')
LOG_PATH = os.path.join(BASE_DIR, 'import_log.txt')

MANUAL_BROK = 'Manual'


def log(msg: str):
    ts   = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = f'[{ts}] {msg}'
    print(line)
    with open(LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def find_real_vs_manual(conn: sqlite3.Connection, symbol_filter=None) -> list[dict]:
    """
    Real brokerage record paired with a Manual record for the same trade.
    The Manual record is the one to delete.
    """
    symbol_clause = 'AND a.symbol = ?' if symbol_filter else ''
    symbol_params = [symbol_filter.upper()] if symbol_filter else []

    rows = conn.execute(f'''
        SELECT
            a.id         AS keep_id,
            b.id         AS del_id,
            a.symbol,
            a.side,
            a.quantity,
            a.price,
            a.date       AS keep_date,
            b.date       AS del_date,
            a.brokerage  AS keep_brok,
            b.brokerage  AS del_brok,
            a.account    AS keep_acct,
            b.account    AS del_acct,
            a.source_file AS keep_src,
            b.source_file AS del_src
        FROM trades a
        JOIN trades b
          ON  a.symbol              = b.symbol
          AND a.side                = b.side
          AND ABS(COALESCE(a.quantity,0) - COALESCE(b.quantity,0)) < 0.0001
          AND ABS(COALESCE(a.price,0)   - COALESCE(b.price,0))    < 0.0001
          AND SUBSTR(a.date,1,10)   = SUBSTR(b.date,1,10)
          AND a.brokerage != ?
          AND b.brokerage  = ?
          {symbol_clause}
    ''', [MANUAL_BROK, MANUAL_BROK, *symbol_params]).fetchall()

    return [dict(r) for r in rows]


def find_real_vs_real(conn: sqlite3.Connection, symbol_filter=None) -> list[dict]:
    """
    Two different real brokerages with what looks like the same trade.
    These are flagged for user review.
    """
    symbol_clause = 'AND a.symbol = ?' if symbol_filter else ''
    symbol_params = [symbol_filter.upper()] if symbol_filter else []

    rows = conn.execute(f'''
        SELECT
            a.id         AS id_a,
            b.id         AS id_b,
            a.symbol,
            a.side,
            a.quantity,
            a.price,
            a.date       AS date_a,
            b.date       AS date_b,
            a.brokerage  AS brok_a,
            b.brokerage  AS brok_b,
            a.account    AS acct_a,
            b.account    AS acct_b,
            a.source_file AS src_a,
            b.source_file AS src_b
        FROM trades a
        JOIN trades b
          ON  a.id                  < b.id
          AND a.symbol              = b.symbol
          AND a.side                = b.side
          AND ABS(COALESCE(a.quantity,0) - COALESCE(b.quantity,0)) < 0.0001
          AND ABS(COALESCE(a.price,0)   - COALESCE(b.price,0))    < 0.0001
          AND SUBSTR(a.date,1,10)   = SUBSTR(b.date,1,10)
          AND a.brokerage != ?
          AND b.brokerage != ?
          AND a.brokerage != b.brokerage
          {symbol_clause}
    ''', [MANUAL_BROK, MANUAL_BROK, *symbol_params]).fetchall()

    return [dict(r) for r in rows]


def find_same_brokerage(conn: sqlite3.Connection, symbol_filter=None) -> list[dict]:
    """
    Same brokerage, same logical trade (symbol/side/date/qty/price), stored
    as two separate rows. Happens when the same transaction is imported via
    two different CSV shapes (e.g. Fidelity single-account vs all-accounts),
    because the source_file differs so import_hash differs.

    Compares ABS(qty) so legacy rows with negative sell qty still match.
    Pairs are flagged with keep_id = the row with tags/notes (falling back to
    the older row) and del_id = the other.
    """
    symbol_clause = 'AND a.symbol = ?' if symbol_filter else ''
    symbol_params = [symbol_filter.upper()] if symbol_filter else []

    rows = conn.execute(f'''
        SELECT
            a.id  AS id_a,  b.id  AS id_b,
            a.symbol, a.side,
            a.quantity AS qty_a,  b.quantity AS qty_b,
            a.price,
            a.date AS date_a,  b.date AS date_b,
            a.brokerage,
            a.account AS acct_a,  b.account AS acct_b,
            a.source_file AS src_a,  b.source_file AS src_b,
            a.tags AS tags_a,  b.tags AS tags_b,
            a.notes AS notes_a,  b.notes AS notes_b
        FROM trades a
        JOIN trades b
          ON  a.id                  < b.id
          AND a.symbol              = b.symbol
          AND a.side                = b.side
          AND a.brokerage           = b.brokerage
          AND a.brokerage           != ?
          AND ABS(ABS(COALESCE(a.quantity,0)) - ABS(COALESCE(b.quantity,0))) < 0.0001
          AND ABS(COALESCE(a.price,0) - COALESCE(b.price,0)) < 0.0001
          AND SUBSTR(a.date,1,10)   = SUBSTR(b.date,1,10)
          {symbol_clause}
    ''', [MANUAL_BROK, *symbol_params]).fetchall()

    pairs = []
    for r in rows:
        d = dict(r)
        tags_a  = (d['tags_a']  or '').strip()
        tags_b  = (d['tags_b']  or '').strip()
        notes_a = (d['notes_a'] or '').strip()
        notes_b = (d['notes_b'] or '').strip()
        # Keep the row with tags; if both or neither, prefer notes; else the lower id.
        if tags_a and not tags_b:
            keep, drop = 'a', 'b'
        elif tags_b and not tags_a:
            keep, drop = 'b', 'a'
        elif notes_a and not notes_b:
            keep, drop = 'a', 'b'
        elif notes_b and not notes_a:
            keep, drop = 'b', 'a'
        else:
            keep, drop = 'a', 'b'
        d['keep_id']   = d[f'id_{keep}']
        d['del_id']    = d[f'id_{drop}']
        d['keep_acct'] = d[f'acct_{keep}']
        d['del_acct']  = d[f'acct_{drop}']
        d['keep_src']  = d[f'src_{keep}']
        d['del_src']   = d[f'src_{drop}']
        d['keep_date'] = d[f'date_{keep}']
        d['del_date']  = d[f'date_{drop}']
        d['keep_qty']  = d[f'qty_{keep}']
        d['del_qty']   = d[f'qty_{drop}']
        d['keep_tags']  = d[f'tags_{keep}']
        d['del_tags']   = d[f'tags_{drop}']
        d['keep_notes'] = d[f'notes_{keep}']
        d['del_notes']  = d[f'notes_{drop}']
        pairs.append(d)
    return pairs


def print_same_brokerage_report(pairs: list[dict]) -> None:
    if not pairs:
        return

    by_symbol: dict[str, list] = {}
    for p in pairs:
        by_symbol.setdefault(p['symbol'], []).append(p)

    print(f'\n  Same-brokerage cross-source duplicates ({len(pairs)} pair(s)):')
    print('  (Tagged row is kept; untagged row is deleted. Tags/notes from the')
    print('   deleted row are merged into the kept row if the kept row lacks them.)')
    for symbol, pp in sorted(by_symbol.items()):
        print(f'\n    {symbol}  ({len(pp)} duplicate{"s" if len(pp) > 1 else ""})')
        for p in pp:
            side = p['side'].upper()
            print(f'      {side:4}  qty={abs(p["keep_qty"] or 0):<10g}  @${p["price"]:<10g}  [{p["brokerage"]}]')
            tag_k = (p['keep_tags'] or '').strip() or '—'
            tag_d = (p['del_tags']  or '').strip() or '—'
            print(f'        KEEP   [id={p["keep_id"]:>4}] acct={str(p["keep_acct"]):15}  tags={tag_k}  {fmt_date(p["keep_date"])}  {p["keep_src"]}')
            print(f'        DELETE [id={p["del_id"]:>4}] acct={str(p["del_acct"]):15}  tags={tag_d}  {fmt_date(p["del_date"])}  {p["del_src"]}')


def resolve_same_brokerage(conn: sqlite3.Connection, pairs: list[dict]) -> int:
    """
    For each pair: merge tags/notes from del→keep (if keep lacks them),
    then delete the del row. Returns number of rows deleted.
    """
    deleted = 0
    for p in pairs:
        keep_tags  = (p['keep_tags']  or '').strip()
        keep_notes = (p['keep_notes'] or '').strip()
        del_tags   = (p['del_tags']   or '').strip()
        del_notes  = (p['del_notes']  or '').strip()

        updates, args = [], []
        if del_tags and not keep_tags:
            updates.append('tags=?');  args.append(del_tags)
        if del_notes and not keep_notes:
            updates.append('notes=?'); args.append(del_notes)
        if updates:
            args.append(p['keep_id'])
            conn.execute(f'UPDATE trades SET {", ".join(updates)} WHERE id=?', args)
            log(f'dedupe.py: MERGE id={p["keep_id"]} ← id={p["del_id"]}: '
                + ', '.join(u.split('=')[0] for u in updates))

        log(f'dedupe.py: DELETE same-brokerage id={p["del_id"]} {p["symbol"]} '
            f'{p["side"]} qty={p["del_qty"]} @${p["price"]} '
            f'date={str(p["del_date"])[:10]} src={p["del_src"]}')
        conn.execute('DELETE FROM trades WHERE id=?', (p['del_id'],))
        deleted += 1
    conn.commit()
    return deleted


def fmt_date(iso: str) -> str:
    try:
        d = datetime.strptime(iso[:19], '%Y-%m-%dT%H:%M:%S')
        return d.strftime('%Y/%m/%d %H:%M:%S')
    except ValueError:
        return iso[:19]


def print_real_vs_manual_report(dupes: list[dict]) -> None:
    if not dupes:
        return

    by_symbol: dict[str, list] = {}
    for d in dupes:
        by_symbol.setdefault(d['symbol'], []).append(d)

    print(f'\n  Real-brokerage vs Manual duplicates ({len(dupes)} pair(s)):')
    for symbol, pairs in sorted(by_symbol.items()):
        print(f'\n    {symbol}  ({len(pairs)} duplicate{"s" if len(pairs) > 1 else ""})')
        for p in pairs:
            qty  = p['quantity']
            px   = p['price']
            side = p['side'].upper()
            print(f'      {side:4}  qty={qty:<10g}  @${px:<10g}')
            print(f'        KEEP   [id={p["keep_id"]:>4}] {p["keep_brok"]:12} acct={p["keep_acct"]:15}  {fmt_date(p["keep_date"])}')
            print(f'        DELETE [id={p["del_id"]:>4}] {p["del_brok"]:12} acct={p["del_acct"]:15}  {fmt_date(p["del_date"])}')


def handle_real_vs_real(conn: sqlite3.Connection, conflicts: list[dict], dry_run: bool) -> None:
    """Print each real-vs-real conflict and, if not dry-run, ask user which to keep."""
    if not conflicts:
        return

    print(f'\n  Real-brokerage vs real-brokerage conflicts ({len(conflicts)} pair(s)):')
    print('  These should not normally occur. Review each carefully.\n')

    for c in conflicts:
        qty  = c['quantity']
        px   = c['price']
        side = c['side'].upper()
        print(f'    {c["symbol"]}  {side}  qty={qty:g}  @${px:g}')
        print(f'      A: [id={c["id_a"]:>4}] {c["brok_a"]:12} acct={c["acct_a"]:15}  {fmt_date(c["date_a"])}  {c["src_a"]}')
        print(f'      B: [id={c["id_b"]:>4}] {c["brok_b"]:12} acct={c["acct_b"]:15}  {fmt_date(c["date_b"])}  {c["src_b"]}')

        if dry_run:
            print('      [DRY RUN — no action]\n')
            continue

        while True:
            ans = input('      Keep A (a), Keep B (b), Keep both (k), Skip (s)? ').strip().lower()
            if ans == 'a':
                log(f'dedupe.py: DELETE real-brokerage id={c["id_b"]} {c["symbol"]} '
                    f'{c["side"]} qty={c["quantity"]} @${c["price"]} '
                    f'({c["brok_b"]}) — kept {c["brok_a"]} id={c["id_a"]}')
                conn.execute('DELETE FROM trades WHERE id=?', (c['id_b'],))
                conn.commit()
                break
            elif ans == 'b':
                log(f'dedupe.py: DELETE real-brokerage id={c["id_a"]} {c["symbol"]} '
                    f'{c["side"]} qty={c["quantity"]} @${c["price"]} '
                    f'({c["brok_a"]}) — kept {c["brok_b"]} id={c["id_b"]}')
                conn.execute('DELETE FROM trades WHERE id=?', (c['id_a'],))
                conn.commit()
                break
            elif ans in ('k', 's'):
                break
            print('      Please enter a, b, k, or s.')
        print()


def backup_db() -> str:
    """Copy trades.db to trades.db.backup-YYYYMMDD-HHMMSS, preserving metadata.
    Returns the backup file path. Uses shutil.copy2 so timestamps are preserved."""
    ts  = datetime.now().strftime('%Y%m%d-%H%M%S')
    dst = f'{DB_PATH}.backup-{ts}'
    shutil.copy2(DB_PATH, dst)
    return dst


def delete_manual_dupes(conn: sqlite3.Connection, dupes: list[dict]) -> int:
    ids_to_delete = list({d['del_id'] for d in dupes})
    if not ids_to_delete:
        return 0
    placeholders = ','.join('?' for _ in ids_to_delete)
    conn.execute(f'DELETE FROM trades WHERE id IN ({placeholders})', ids_to_delete)
    conn.commit()
    return len(ids_to_delete)


def rebuild(conn: sqlite3.Connection) -> None:
    from src.db import rebuild_positions, generate_data_js
    rebuild_positions(conn)
    generate_data_js(conn)


def main():
    parser = argparse.ArgumentParser(
        description='Cross-source duplicate remover for TradeLab.'
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true',
                      help='Show duplicates without making any changes.')
    mode.add_argument('--run', action='store_true',
                      help='Show duplicates then prompt before deleting.')
    parser.add_argument('--symbol', metavar='SYM',
                        help='Scope to one symbol only (e.g. STRD).')
    parser.add_argument('--no-backup', action='store_true',
                        help='Skip the automatic DB backup before deleting (use with care).')
    args = parser.parse_args()

    if not os.path.exists(DB_PATH):
        print(f'Error: database not found at {DB_PATH}')
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    sym_label = f' for {args.symbol.upper()}' if args.symbol else ''
    print(f'\nScanning for duplicates{sym_label}…')

    rv_tv  = find_real_vs_manual(conn, symbol_filter=args.symbol)
    rv_rv  = find_real_vs_real(conn, symbol_filter=args.symbol)
    sb     = find_same_brokerage(conn, symbol_filter=args.symbol)

    print(f'  Real-vs-Manual:         {len(rv_tv)} pair(s) to delete')
    print(f'  Real-vs-Real:           {len(rv_rv)} conflict(s) to review')
    print(f'  Same-brokerage cross-source: {len(sb)} pair(s) to merge+delete')

    print_real_vs_manual_report(rv_tv)
    print_same_brokerage_report(sb)

    if not rv_tv and not rv_rv and not sb:
        conn.close()
        return

    if args.dry_run:
        if rv_rv:
            handle_real_vs_real(conn, rv_rv, dry_run=True)
        print(f'\n[DRY RUN] No changes made.')
        if rv_tv:
            print(f'  Re-run with --run to delete {len(rv_tv)} Manual record(s).')
        if sb:
            print(f'  Re-run with --run to merge+delete {len(sb)} same-brokerage duplicate(s).')
        conn.close()
        return

    # ── --run mode ────────────────────────────────────────────────────────────
    # Take an automatic snapshot of trades.db before any deletion runs.
    # --no-backup skips this for people who already manage their own backups.
    if not args.no_backup:
        backup_path = backup_db()
        print(f'\n  Backed up DB → {os.path.basename(backup_path)}')
        log(f'dedupe.py: backup created at {backup_path}')

    # Handle real-vs-real first (interactive per-conflict)
    if rv_rv:
        handle_real_vs_real(conn, rv_rv, dry_run=False)

    # Same-brokerage cross-source dupes: auto-resolve (tagged row wins)
    if sb:
        print(f'\nAbout to merge tags/notes and delete {len(sb)} same-brokerage duplicate(s).')
        try:
            answer = input('Proceed? (y/n) ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print('\nAborted.')
            conn.close()
            return
        if answer != 'y':
            print('  Skipped same-brokerage dedup.')
        else:
            n = resolve_same_brokerage(conn, sb)
            print(f'  Merged + deleted {n} same-brokerage record(s).')

    # Then bulk-delete Manual duplicates
    if rv_tv:
        print(f'\nAbout to delete {len(rv_tv)} Manual record(s) and rebuild positions.')
        try:
            answer = input('Proceed? (y/n) ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print('\nAborted.')
            conn.close()
            return

        if answer != 'y':
            print('Aborted.')
            conn.close()
            return

        log(f'dedupe.py: deleting {len(rv_tv)} Manual duplicate(s){sym_label}')
        for d in rv_tv:
            log(f'  DELETE Manual id={d["del_id"]} {d["symbol"]} {d["side"]} '
                f'qty={d["quantity"]} @${d["price"]} date={d["del_date"][:10]} '
                f'src={d["del_src"]}')

        deleted = delete_manual_dupes(conn, rv_tv)
        print(f'  Deleted {deleted} record(s).')

    print('  Rebuilding positions and regenerating data.js…')
    rebuild(conn)
    conn.close()

    log(f'dedupe.py: done.')
    print('\nDone.')


if __name__ == '__main__':
    main()
