#!/usr/bin/env python3
"""
tools/migrate_tradesviz_to_manual.py — One-shot migration.

Updates every brokerage='TradesViz' row in `trades`, `positions`, and
`accounts` to brokerage='Manual'. Idempotent — safe to run more than
once (second run is a no-op).

Usage:
    python3 tools/migrate_tradesviz_to_manual.py            # shows counts, prompts y/n
    python3 tools/migrate_tradesviz_to_manual.py --dry-run  # report only
"""
import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH  = os.path.join(BASE_DIR, 'trades.db')
LOG_PATH = os.path.join(BASE_DIR, 'import_log.txt')


def log(msg: str):
    ts   = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = f'[{ts}] migrate_tradesviz_to_manual.py: {msg}'
    print(line)
    with open(LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def count_rows(conn, table):
    return conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE brokerage = 'TradesViz'"
    ).fetchone()[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true',
                        help="Report counts without making changes.")
    parser.add_argument('--no-backup', action='store_true',
                        help="Skip the automatic DB backup.")
    args = parser.parse_args()

    if not os.path.exists(DB_PATH):
        print(f"Error: database not found at {DB_PATH}")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    t_cnt = count_rows(conn, 'trades')
    p_cnt = count_rows(conn, 'positions')
    try:
        a_cnt = count_rows(conn, 'accounts')
    except sqlite3.OperationalError:
        a_cnt = 0  # table may not exist on pre-Phase-11 databases

    print()
    print(f"  Rows with brokerage='TradesViz' — will be migrated to 'Manual':")
    print(f"    trades:    {t_cnt}")
    print(f"    positions: {p_cnt}")
    print(f"    accounts:  {a_cnt}")

    if t_cnt == 0 and p_cnt == 0 and a_cnt == 0:
        print("\n  Nothing to migrate. Database already uses 'Manual' (or has no TradesViz rows).")
        conn.close()
        return

    if args.dry_run:
        print("\n[DRY RUN] No changes made.")
        conn.close()
        return

    try:
        ans = input("\n  Proceed with migration? (y/n) ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.")
        conn.close()
        return
    if ans != 'y':
        print("Aborted.")
        conn.close()
        return

    # Automatic backup before changing anything.
    if not args.no_backup:
        ts  = datetime.now().strftime('%Y%m%d-%H%M%S')
        dst = f'{DB_PATH}.backup-{ts}'
        shutil.copy2(DB_PATH, dst)
        print(f"  Backed up DB -> {os.path.basename(dst)}")
        log(f'backup created at {dst}')

    # Update all three tables.
    conn.execute("UPDATE trades    SET brokerage='Manual' WHERE brokerage='TradesViz'")
    conn.execute("UPDATE positions SET brokerage='Manual' WHERE brokerage='TradesViz'")
    try:
        conn.execute("UPDATE accounts SET brokerage='Manual' WHERE brokerage='TradesViz'")
    except sqlite3.OperationalError:
        pass
    conn.commit()

    log(f'migrated {t_cnt} trades, {p_cnt} positions, {a_cnt} accounts '
        f"from brokerage='TradesViz' to 'Manual'")
    print(f"\n  Migration complete.")
    print(f"    trades:    {t_cnt} row(s) updated")
    print(f"    positions: {p_cnt} row(s) updated")
    print(f"    accounts:  {a_cnt} row(s) updated")
    conn.close()


if __name__ == '__main__':
    main()
