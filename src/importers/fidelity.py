"""
src/importers/fidelity.py — Fidelity single-account and all-accounts CSV importers.
"""
import csv
import re
import os
import json
from collections import defaultdict
from datetime import datetime

from src.db import get_conn, init_db, parse_float, make_hash, BASE_DIR
from src.importers.common import log, _resolve_duplicate

NICKNAMES_PATH = os.path.join(BASE_DIR, 'account_nicknames.json')

_BUY_PATTERNS  = ('you bought', 'reinvestment')
_SELL_PATTERNS = ('you sold',)


def _fidelity_side(action: str):
    """Return 'buy', 'sell', or None (skip)."""
    a = action.lower()
    if any(p in a for p in _BUY_PATTERNS):
        return 'buy'
    if any(p in a for p in _SELL_PATTERNS):
        return 'sell'
    return None


def _extract_account(filename: str) -> str:
    """Pull account number from filename like 'History_for_Account_653290079 2024Q4.csv'."""
    m = re.search(r'Account_(\w+)', filename, re.IGNORECASE)
    return m.group(1) if m else 'fidelity'


def _is_mutual_fund(symbol: str) -> bool:
    """Fidelity mutual fund tickers end in X (e.g. FTQGX, FDRXX)."""
    return bool(symbol) and symbol.endswith('X') and len(symbol) == 5


def _load_nicknames() -> dict:
    try:
        with open(NICKNAMES_PATH, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_nicknames(nicknames: dict):
    with open(NICKNAMES_PATH, 'w', encoding='utf-8') as f:
        json.dump(nicknames, f, indent=2)


def _register_account_nicknames(accounts: dict):
    """accounts: {account_number: account_name} — adds missing entries."""
    nicknames = _load_nicknames()
    added = 0
    for acct_num, acct_name in accounts.items():
        key = f'Fidelity|{acct_num}'
        if key not in nicknames and acct_name:
            nicknames[key] = acct_name
            added += 1
    if added:
        _save_nicknames(nicknames)
        print(f'  Nicknames: added {added} new account(s) to account_nicknames.json')


def _norm_row(row):
    """Strip whitespace and trailing ' ($)' from header keys."""
    return {re.sub(r'\s*\(\$\)\s*$', '', k).strip().lower(): (v or '').strip()
            for k, v in row.items() if k is not None}


def _row_date_key(r):
    try:
        return datetime.strptime(r.get('run date', ''), '%m/%d/%Y')
    except ValueError:
        return datetime.min


def _read_fidelity_lines(csv_path):
    """Read CSV lines, stopping at the blank line that precedes the disclaimer."""
    raw_lines = []
    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        seen_data = False
        for line in f:
            if seen_data and not line.strip():
                break
            if line.strip():
                seen_data = True
                raw_lines.append(line)
    return raw_lines


def import_fidelity(csv_path):
    """Import a Fidelity single-account history CSV. Returns (inserted, skipped)."""
    conn    = get_conn()
    init_db(conn)
    source  = os.path.basename(csv_path)
    account = _extract_account(source)
    inserted = skipped_dup = skipped_nontrade = 0

    raw_lines = _read_fidelity_lines(csv_path)
    if not raw_lines:
        print('  No usable rows found.')
        return 0, 0

    rows = [_norm_row(r) for r in csv.DictReader(raw_lines)]
    rows.sort(key=_row_date_key)

    hash_count: dict = defaultdict(int)
    log(f'Fidelity import starting: {source}  account={account}')

    for row in rows:
        action = row.get('action', '')
        symbol = row.get('symbol', '').strip().upper()

        if not symbol or not action:
            skipped_nontrade += 1
            continue

        side = _fidelity_side(action)
        if side is None:
            skipped_nontrade += 1
            continue

        date_raw = row.get('run date', '').strip()
        try:
            dt       = datetime.strptime(date_raw, '%m/%d/%Y')
            date_iso = dt.strftime('%Y-%m-%dT%H:%M:%S+0000')
            date_day = dt.strftime('%Y-%m-%d')
        except ValueError:
            date_iso = date_raw
            date_day = date_raw[:10]

        qty_s  = row.get('quantity',   '').replace(',', '')
        px_s   = row.get('price',      '').replace(',', '').replace('$', '')
        comm_s = row.get('commission', '').replace(',', '').replace('$', '')
        fees_s = row.get('fees',       '').replace(',', '').replace('$', '')
        atype  = 'mutual fund' if _is_mutual_fund(symbol) else 'stock'

        qty_f  = parse_float(qty_s)
        px_f   = parse_float(px_s)
        comm_f = parse_float(comm_s) or 0.0
        fees_f = parse_float(fees_s) or 0.0

        # Normalize qty to positive so single-account and all-accounts paths
        # store the same value and cross-path dedup works.
        if qty_f is not None:
            qty_f = abs(qty_f)
            qty_s = str(qty_f)

        base_h = make_hash(date_raw, symbol, side, px_s, qty_s, source)
        hash_count[base_h] += 1
        h = base_h if hash_count[base_h] == 1 else f'{base_h}_{hash_count[base_h]}'

        if conn.execute('SELECT 1 FROM trades WHERE import_hash=?', (h,)).fetchone():
            skipped_dup += 1
            continue

        # Fuzzy dupe check. Compare ABS(quantity) so legacy rows that stored
        # negative sell qtys still match. No account filter — the same trade
        # may have been previously imported via import_fidelity_all with a
        # different account identifier.
        existing = conn.execute("""
            SELECT id, date, symbol, side, quantity, price, brokerage, source_file, tags, notes
            FROM trades
            WHERE symbol=? AND side=?
              AND ABS(ABS(COALESCE(quantity,0)) - ?) < 0.0001
              AND ABS(COALESCE(price,0)    - ?) < 0.0001
              AND SUBSTR(date,1,10) = ?
        """, (symbol, side,
              qty_f if qty_f is not None else 0,
              px_f  if px_f  is not None else 0,
              date_day)).fetchone()

        if existing:
            new_row = dict(symbol=symbol, date_raw=date_raw, side=side,
                           qty=qty_s, price=px_s,
                           tags=row.get('tags'), notes=row.get('notes'))
            answer  = _resolve_duplicate(conn, existing, new_row, 'Fidelity')
            decision = f'{symbol} {date_raw} {side} qty={qty_s} px={px_s}'
            if answer == 'abort':
                log(f'ABORT by user at: {decision}')
                print('  Import aborted.')
                conn.close()
                return inserted, skipped_dup
            elif answer == 'skip':
                skipped_dup += 1
                continue

        conn.execute("""
            INSERT INTO trades
              (date,symbol,side,asset_type,currency,price,quantity,
               commission,fees,notes,account,brokerage,source_file,import_hash)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            date_iso, symbol, side, atype, 'USD',
            px_f, qty_f, comm_f, fees_f,
            None, account, 'Fidelity', source, h,
        ))
        inserted += 1

    conn.commit()
    log(f'Fidelity import done: {inserted} inserted, '
        f'{skipped_dup} skipped (duplicates), '
        f'{skipped_nontrade} skipped (non-trade actions)')
    return inserted, skipped_dup


def import_fidelity_all(csv_path):
    """Import a Fidelity 'All Accounts' history CSV. Returns (inserted, skipped)."""
    conn   = get_conn()
    init_db(conn)
    source = os.path.basename(csv_path)

    raw_lines = _read_fidelity_lines(csv_path)
    if not raw_lines:
        print('  No usable rows found.')
        return 0, 0

    rows = [_norm_row(r) for r in csv.DictReader(raw_lines)]
    rows.sort(key=_row_date_key)

    discovered_accounts = {}
    for r in rows:
        num  = r.get('account number', '').strip()
        name = r.get('account', '').strip()
        if num and num not in discovered_accounts:
            discovered_accounts[num] = name

    _register_account_nicknames(discovered_accounts)

    hash_count: dict         = defaultdict(int)
    inserted_by_acct: dict   = defaultdict(int)
    skipped_dup_by_acct: dict = defaultdict(int)
    skipped_nontrade = 0
    total_inserted = total_skipped_dup = 0

    log(f'Fidelity all-accounts import starting: {source}  accounts={len(discovered_accounts)}')

    for row in rows:
        action     = row.get('action', '')
        raw_symbol = row.get('symbol', '')
        symbol     = raw_symbol.strip().upper()
        acct_num   = row.get('account number', '').strip()
        acct_name  = row.get('account', '').strip()

        if not symbol or not action:
            skipped_nontrade += 1
            continue

        side = _fidelity_side(action)
        if side is None:
            skipped_nontrade += 1
            continue

        if symbol.startswith('-'):
            atype = 'stock_option'
        elif _is_mutual_fund(symbol):
            atype = 'mutual fund'
        else:
            atype = 'stock'

        date_raw = row.get('run date', '').strip()
        try:
            dt       = datetime.strptime(date_raw, '%m/%d/%Y')
            date_iso = dt.strftime('%Y-%m-%dT%H:%M:%S+0000')
            date_day = dt.strftime('%Y-%m-%d')
        except ValueError:
            date_iso = date_raw
            date_day = date_raw[:10]

        qty_s  = row.get('quantity',   '').replace(',', '')
        px_s   = row.get('price',      '').replace(',', '').replace('$', '')
        comm_s = row.get('commission', '').replace(',', '').replace('$', '')
        fees_s = row.get('fees',       '').replace(',', '').replace('$', '')

        qty_f  = parse_float(qty_s)
        px_f   = parse_float(px_s)
        comm_f = parse_float(comm_s) or 0.0
        fees_f = parse_float(fees_s) or 0.0

        if qty_f is not None:
            qty_f = abs(qty_f)
            qty_s = str(qty_f)

        base_h = make_hash(date_raw, symbol, side, px_s, qty_s, acct_num + source)
        hash_count[base_h] += 1
        h = base_h if hash_count[base_h] == 1 else f'{base_h}_{hash_count[base_h]}'

        if conn.execute('SELECT 1 FROM trades WHERE import_hash=?', (h,)).fetchone():
            skipped_dup_by_acct[acct_name] += 1
            total_skipped_dup += 1
            continue

        existing = conn.execute("""
            SELECT id, date, symbol, side, quantity, price, brokerage, source_file, tags, notes
            FROM trades
            WHERE symbol=? AND side=?
              AND ABS(ABS(COALESCE(quantity,0)) - ?) < 0.0001
              AND ABS(COALESCE(price,0)    - ?) < 0.0001
              AND SUBSTR(date,1,10) = ?
        """, (symbol, side,
              qty_f if qty_f is not None else 0,
              px_f  if px_f  is not None else 0,
              date_day)).fetchone()

        if existing:
            new_row = dict(symbol=symbol, date_raw=date_raw, side=side,
                           qty=qty_s, price=px_s,
                           tags=row.get('tags'), notes=row.get('notes'))
            answer  = _resolve_duplicate(conn, existing, new_row, 'Fidelity')
            decision = f'{symbol} {date_raw} {side} qty={qty_s} px={px_s} acct={acct_num}'
            if answer == 'abort':
                log(f'ABORT by user at: {decision}')
                print('  Import aborted.')
                conn.close()
                return total_inserted, total_skipped_dup
            elif answer == 'skip':
                skipped_dup_by_acct[acct_name] += 1
                total_skipped_dup += 1
                continue

        conn.execute("""
            INSERT INTO trades
              (date,symbol,side,asset_type,currency,price,quantity,
               commission,fees,notes,account,brokerage,source_file,import_hash)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            date_iso, symbol, side, atype, 'USD',
            px_f, qty_f, comm_f, fees_f,
            None, acct_num, 'Fidelity', source, h,
        ))
        inserted_by_acct[acct_name] += 1
        total_inserted += 1

    conn.commit()

    all_acct_names = sorted(set(list(inserted_by_acct.keys()) + list(skipped_dup_by_acct.keys())))
    for name in all_acct_names:
        ins  = inserted_by_acct.get(name, 0)
        skip = skipped_dup_by_acct.get(name, 0)
        log(f'  {name}: {ins} inserted, {skip} skipped (duplicates)')

    log(f'Fidelity all-accounts import done: {total_inserted} inserted, '
        f'{total_skipped_dup} skipped (duplicates), '
        f'{skipped_nontrade} skipped (non-trade actions)')

    return total_inserted, total_skipped_dup
