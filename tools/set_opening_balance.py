"""
Phase 12 CLI helper — set opening_balance + opening_date for an account.

Why this exists
---------------
Your equity curve is anchored by each account's opening balance. Accounts
whose history predates the earliest imported CSV need this set manually
(default is 0, which works when the CSV captures from account inception).

Usage
-----
    python tools/set_opening_balance.py
        -> list all accounts with current values

    python tools/set_opening_balance.py <account_number> <balance> [YYYY-MM-DD]
        -> set balance (+ optional date; defaults to today). Prompts to confirm.

Examples
--------
    python tools/set_opening_balance.py X94593847 25000
        -> sets Joint WROS-TOD opening to $25,000 as of today

    python tools/set_opening_balance.py X94593847 25000 2023-03-15
        -> sets opening to $25,000 as of 2023-03-15

Notes
-----
- Updates go through the existing accounts table. Idempotent.
- Does NOT touch cash_flows or positions; the equity curve recomputes in
  the frontend the next time the Analytics view renders.
- To edit programmatically instead, POST to /api/db with action=execute
  and sql='UPDATE accounts SET opening_balance=? WHERE ...'.
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.db import get_conn, init_db


def list_accounts(conn):
    rows = list(conn.execute(
        'SELECT account, brokerage, is_external, '
        'COALESCE(display_name, "") AS display_name, '
        'COALESCE(opening_balance, 0) AS opening_balance, '
        'opening_date '
        'FROM accounts ORDER BY is_external, brokerage, account'
    ))
    if not rows:
        print('No accounts in the database yet. Run an import first.')
        return
    print(f'{"Account":<12} {"Brokerage":<11} {"Opening":>12} {"Date":<12} {"Ext":<4} {"Display"}')
    print('-' * 78)
    for r in rows:
        ext = 'yes' if r['is_external'] else 'no'
        date_str = r['opening_date'] or '-'
        print(f'{r["account"]:<12} {r["brokerage"]:<11} '
              f'${r["opening_balance"]:>10.2f} '
              f'{date_str:<12} {ext:<4} {r["display_name"]}')
    print()
    print('To set an opening balance:')
    print('  python tools/set_opening_balance.py <account> <balance> [YYYY-MM-DD]')


def set_balance(conn, acct_query, balance, date):
    rows = list(conn.execute(
        'SELECT account, brokerage, is_external, '
        'COALESCE(display_name, "") AS display_name, '
        'COALESCE(opening_balance, 0) AS opening_balance, '
        'opening_date '
        'FROM accounts WHERE account = ? ORDER BY brokerage',
        (acct_query,)
    ))
    if not rows:
        print(f'No account {acct_query!r} found. Run this script with no args to list accounts.')
        sys.exit(1)

    if len(rows) > 1:
        print(f'Multiple accounts match {acct_query!r}:')
        for i, r in enumerate(rows):
            print(f'  [{i}] {r["brokerage"]} — {r["display_name"] or r["account"]}')
        try:
            choice = int(input('Which one? [0..{}]: '.format(len(rows) - 1)).strip())
            row = rows[choice]
        except (ValueError, IndexError):
            print('Invalid selection, aborted.')
            sys.exit(1)
    else:
        row = rows[0]

    label = row['display_name'] or row['account']
    print()
    print(f'Account: {row["brokerage"]} | {label} ({row["account"]})')
    print(f'  Current: opening_balance=${row["opening_balance"]:.2f}  opening_date={row["opening_date"] or "(none)"}')
    print(f'  New:     opening_balance=${balance:.2f}  opening_date={date}')

    answer = input('Apply? [y/N]: ').strip().lower()
    if answer != 'y':
        print('Cancelled.')
        return

    conn.execute(
        'UPDATE accounts SET opening_balance = ?, opening_date = ? '
        'WHERE account = ? AND brokerage = ?',
        (balance, date, row['account'], row['brokerage'])
    )
    conn.commit()
    print('Updated.')


def main():
    conn = get_conn()
    init_db(conn)
    try:
        args = sys.argv[1:]
        if len(args) == 0:
            list_accounts(conn)
        elif len(args) in (2, 3):
            acct = args[0]
            try:
                balance = float(args[1])
            except ValueError:
                print(f'Invalid balance {args[1]!r} — must be a number.')
                sys.exit(1)
            date = args[2] if len(args) >= 3 else datetime.now().strftime('%Y-%m-%d')
            # Validate date format
            try:
                datetime.strptime(date, '%Y-%m-%d')
            except ValueError:
                print(f'Invalid date {date!r} — use YYYY-MM-DD.')
                sys.exit(1)
            set_balance(conn, acct, balance, date)
        else:
            print(__doc__)
            sys.exit(1)
    finally:
        conn.close()


if __name__ == '__main__':
    main()
