"""
src/importers/robinhood_cash_flows.py — Phase 13 cash-flow ingestion from Robinhood CSVs.

Routes the non-trade rows (deposits, withdrawals, dividends, interest, option
expirations with cash settlement) into the `cash_flows` table.

Runs AFTER the Robinhood trade importer — the trade importer has first claim
on every BUY / SELL / BTO / STO / BTC / STC row, and this module only sees
what the trade path left behind.

Mirror of `fidelity_cash_flows.py` with a Robinhood-shaped Trans Code registry
instead of Fidelity's freeform Action column.
"""
import csv
import hashlib
import os
from collections import defaultdict
from datetime import datetime

from src.db import get_conn, init_db, BASE_DIR
from src.importers.common import log, upsert_account

IMPORT_LOG = os.path.join(BASE_DIR, 'import_log.txt')

# Robinhood CSVs are per-account — no account column in the row data.
# Matches the hardcoded identity used by `src/importers/robinhood.py` for trades.
RH_ACCOUNT   = 'robinhood'
RH_BROKERAGE = 'Robinhood'

# ── Pattern registry ─────────────────────────────────────────────────────────
# Keyed on Trans Code. First match wins. sign_hint matches the Fidelity
# convention:
#   'in'              → force positive (abs(amount))
#   'out'             → force negative (-abs(amount))
#   'same_as_amount'  → preserve the Amount column's original sign
#
# Robinhood uses signed dollar amounts with '(...)' for negatives, so most
# codes can rely on 'same_as_amount' and let the sign come from the CSV.

CASH_FLOW_CODES = {
    # ── Income from holdings ──
    'CDIV': ('DIVIDEND', 'same_as_amount', 'Cash dividend'),
    'INT':  ('INTEREST', 'same_as_amount', 'Interest earned on cash'),
    'MINT': ('INTEREST', 'same_as_amount', 'Margin interest (positive = received)'),

    # ── External deposits ──
    # DCF = External debit card transfer (bank-to-Robinhood)
    # ACH = ACH transfer (sign determines direction)
    # RTP = Real-time / instant bank transfer
    'DCF':  ('DEPOSIT', 'in',             'External debit card deposit'),
    'ACH':  (None,      'same_as_amount', 'ACH transfer — type decided from sign'),
    'RTP':  (None,      'same_as_amount', 'Instant bank transfer — type decided from sign'),

    # ── Fees ──
    'GOLD': ('FEE',     'same_as_amount', 'Robinhood Gold subscription'),
    'AFEE': ('FEE',     'same_as_amount', 'Account / regulatory fee'),
    'DFEE': ('FEE',     'same_as_amount', 'ADR / sponsored ADR processing fee'),
    'DTAX': ('FEE',     'same_as_amount', 'ADR foreign tax withholding'),

    # ── Option settlements ──
    # OEXP with a non-zero Amount is a cash-settled expiration; OEXP with
    # Quantity='1S' and empty Amount is a worthless expiration (no cash flow).
    'OEXP': (None,      'same_as_amount', 'Option expiration — cash-settled only'),

    # ── Corporate actions (cash leg only) ──
    # CONV with empty Instrument and a non-zero Amount is the cash balance
    # transferred during the Apex → RHS clearing-firm migration (Nov 2018).
    # CONV with an Instrument is a share-transfer row handled by the trade
    # importer. Disambiguated in _classify_code().
    'CONV': (None,      'same_as_amount', 'Apex → RHS conversion (cash leg)'),
}

# Trans codes that are trades — skip silently (trade importer already handled
# them). Keeps the "unknown" bucket clean.
_TRADE_CODES = {
    'BUY', 'SELL',
    'BTO', 'STO', 'BTC', 'STC',   # options open/close
    'SPUR', 'SPU', 'SSUR',        # fractional-share rebalances (matches trade importer)
    'BCXL', 'SCXL',               # buy/sell cancellations (pre-existing: ignored by trade importer)
    'OASGN',                      # option assignment — creates a trade leg, not cash flow
    'REC', 'SPL',                 # receive / stock-split — handled by trade importer
}

# Trans codes from Robinhood Cash Management / spending-account activity.
# NOT brokerage cash flows — these are debit card purchases, payroll deposits,
# and other bank-account events from when the account had the Robinhood Cash
# Card product. Skipping them keeps the "unknown" bucket meaningful while
# preserving a clean audit trail in import_log.txt.
_SPENDING_ACCOUNT_CODES = {
    'NOA',    # "Non-originated ACH" — spending-account ACH (employer, billers)
    'CARD',   # spending-account debit-card purchase
}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _parse_amount(amount_str):
    """
    Parse Robinhood's Amount column. Handles:
      - '$1,234.56'           → 1234.56
      - '($141.94)'           → -141.94
      - '($1,680.00)'         → -1680.00
      - ''                    → None
    """
    if amount_str is None:
        return None
    s = str(amount_str).strip().replace(',', '').replace('$', '')
    if not s or s in ('-', 'N/A', 'None', 'NA'):
        return None
    negative = False
    if s.startswith('(') and s.endswith(')'):
        negative = True
        s = s[1:-1]
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if negative else v


def _apply_sign(amount, sign_hint):
    if sign_hint == 'in':
        return abs(amount)
    if sign_hint == 'out':
        return -abs(amount)
    return amount


def _normalize_date(date_raw):
    """Convert Robinhood MM/DD/YYYY to the ISO format used elsewhere."""
    try:
        dt = datetime.strptime((date_raw or '').strip(), '%m/%d/%Y')
        return dt.strftime('%Y-%m-%dT%H:%M:%S+0000')
    except ValueError:
        return (date_raw or '').strip()


def _compute_cf_hash(date, account, brokerage, cf_type, amount,
                     symbol, raw_action, description):
    """
    Stable SHA-256 dedup hash — same formula as the Fidelity importer so
    cross-broker behavior is consistent. `source_file` is intentionally NOT
    included so renamed CSVs dedupe cleanly (see commit 082949d on the
    Fidelity side).

    For Robinhood we include `description` in the hash because the Trans Code
    alone is not unique enough — two same-day DCF deposits of the same amount
    from the same card-ending are genuinely distinct events (Robinhood
    sometimes splits a large transfer into multiple rows), but two CDIV rows
    with identical amount + same date + same symbol are legitimately one
    payment we don't want to double-count.
    """
    key = (f'{date}|{account}|{brokerage}|{cf_type}|{amount:.4f}|'
           f'{symbol or ""}|{raw_action}|{description or ""}')
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def _classify_code(code, amount, quantity, symbol=None):
    """
    Return (cf_type, sign_hint, notes) or None.

    Handles sign-dependent codes (ACH, RTP), OEXP cash-settlement detection,
    and CONV symbol/no-symbol disambiguation.
    """
    entry = CASH_FLOW_CODES.get(code)
    if entry is None:
        return None
    cf_type, sign_hint, notes = entry

    # ACH and RTP: direction determined by amount sign.
    if cf_type is None and code in ('ACH', 'RTP'):
        if amount is None:
            return None
        cf_type = 'DEPOSIT' if amount > 0 else 'WITHDRAWAL'
        return (cf_type, sign_hint, notes)

    # CONV: only the symbol-less cash-balance row is a cash flow (the $62.25
    # leftover from the Apex → RHS conversion). Per-symbol CONV rows are
    # share-transfer-ins handled by the trade importer.
    if code == 'CONV':
        if symbol:
            return None
        if amount is None or abs(amount) < 0.005:
            return None
        cf_type = 'INTERNAL_TRANSFER'
        return (cf_type, sign_hint, notes)

    # OEXP: only a cash flow if Amount is non-zero AND Quantity isn't the
    # '1S' worthless-expiration marker. Worthless expirations are position-only.
    if code == 'OEXP':
        if amount is None or abs(amount) < 0.005:
            return None
        q = (quantity or '').strip().upper()
        if q.endswith('S') and not q.replace('S', '').strip():
            # Bare 'S' qualifier — worthless expiration.
            return None
        return ('OTHER', sign_hint, notes)   # cash-settled option — bucket as OTHER in V1

    return (cf_type, sign_hint, notes)


def _type_to_stat_key(cf_type):
    mapping = {
        'DEPOSIT':           'deposits',
        'WITHDRAWAL':        'withdrawals',
        'INTERNAL_TRANSFER': 'transfers',
        'DIVIDEND':          'dividends',
        'INTEREST':          'interest',
        'REINVESTMENT':      'reinvestments',
        'FEE':               'fees',
        'TAX_WITHHOLDING':   'tax_withholdings',
        'CONTRIBUTION':      'contributions',
        'ROLLOVER':          'rollovers',
        'ROTH_CONVERSION':   'conversions',
        'OTHER':             'other',
    }
    return mapping.get(cf_type, 'other')


# ── Main entry point ─────────────────────────────────────────────────────────

def import_robinhood_cash_flows(csv_path):
    """
    Parse a Robinhood CSV and insert every non-trade row into `cash_flows`.

    Idempotent: re-importing the same CSV produces zero new rows.
    The Robinhood trade importer MUST run first (already the case in
    import_daily.py).

    Returns: dict of per-type counts suitable for inclusion in import_status.json.
    """
    conn = get_conn()
    init_db(conn)
    source = os.path.basename(csv_path)
    log_fp = open(IMPORT_LOG, 'a', encoding='utf-8')

    stats = defaultdict(int)
    try:
        # Robinhood wraps the disclaimer at the end in its own quoted row — the
        # csv module handles that gracefully as long as we iterate DictReader.
        with open(csv_path, newline='', encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))

        log(f'Robinhood cash-flow ingest starting: {source}')

        classified = []
        unknown_skipped = 0
        trade_skipped   = 0
        total_rows      = 0

        for row in rows:
            # Normalize keys: strip + lowercase. Tolerates header variations.
            row = {(k or '').strip().lower(): (v or '').strip()
                   for k, v in row.items() if k is not None}

            activity_date = row.get('activity date', '')
            code          = (row.get('trans code', '') or '').upper()

            # Trailing disclaimer rows lack Activity Date and Trans Code entirely.
            if not activity_date and not code:
                continue
            total_rows += 1

            # Skip trade codes — trade importer already handled them.
            if code in _TRADE_CODES:
                trade_skipped += 1
                continue

            # Skip spending-account codes (Robinhood Cash Card / banking
            # activity — not brokerage cash flows). Logged so there's a trail
            # but not counted as unknown.
            if code in _SPENDING_ACCOUNT_CODES:
                log_fp.write(
                    f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] '
                    f'SKIP-SPENDING-ACCOUNT Robinhood row: code={code!r} '
                    f'date={activity_date!r} amount={row.get("amount", "")!r} '
                    f'source={source}\n'
                )
                stats['skipped_spending'] += 1
                continue

            amount_raw = row.get('amount', '')
            amount     = _parse_amount(amount_raw)
            quantity   = row.get('quantity', '')
            symbol_raw = (row.get('instrument') or '').strip().upper() or None

            classification = _classify_code(code, amount, quantity, symbol_raw)
            if classification is None:
                # Log + skip. Distinguish "known code but not cash-flow"
                # (e.g., OEXP worthless expiration) from truly unknown codes
                # so unknown bucket stays a real signal.
                known_non_cf = code in CASH_FLOW_CODES or code in ('OEXP',)
                tag = 'NON-CASH-FLOW' if known_non_cf else 'UNKNOWN'
                log_fp.write(
                    f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] '
                    f'{tag} Robinhood row: code={code!r} '
                    f'date={activity_date!r} amount={amount_raw!r} '
                    f'source={source}\n'
                )
                if not known_non_cf:
                    unknown_skipped += 1
                continue

            if amount is None:
                log_fp.write(
                    f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] '
                    f'BAD amount on Robinhood cash-flow row: {row}\n'
                )
                unknown_skipped += 1
                continue

            cf_type, sign_hint, _notes = classification
            amount = _apply_sign(amount, sign_hint)

            # Robinhood's Description column sometimes spans multiple CSV lines
            # (e.g. 'Bloom Energy\nCUSIP: 093712107'). Normalize to a single
            # line so hash + display are stable.
            description = ' '.join(row.get('description', '').split())
            symbol      = (row.get('instrument') or '').strip().upper() or None

            classified.append({
                'date':        _normalize_date(activity_date),
                'account':     RH_ACCOUNT,
                'brokerage':   RH_BROKERAGE,
                'type':        cf_type,
                'amount':      amount,
                'symbol':      symbol,
                'description': description or code,
                'raw_action':  code,
            })
            stats[_type_to_stat_key(cf_type)] += 1

        # ── Insert with dedup + occurrence counting ──
        hash_counts = defaultdict(int)
        for cf in classified:
            base = _compute_cf_hash(
                cf['date'], cf['account'], cf['brokerage'],
                cf['type'], cf['amount'], cf['symbol'],
                cf['raw_action'], cf['description'],
            )
            hash_counts[base] += 1
            final = base if hash_counts[base] == 1 else f'{base}_{hash_counts[base]}'

            existing = conn.execute(
                'SELECT id FROM cash_flows WHERE import_hash = ?', (final,)
            ).fetchone()
            if existing is not None:
                stats['skipped_dup'] += 1
                continue

            conn.execute("""
                INSERT INTO cash_flows
                  (date, account, brokerage, type, amount, symbol, description,
                   counterparty_account, paired_flow_id, source_file, import_hash,
                   raw_action, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, datetime('now'))
            """, (cf['date'], cf['account'], cf['brokerage'], cf['type'],
                  cf['amount'], cf['symbol'], cf['description'],
                  source, final, cf['raw_action']))
            stats['inserted'] += 1

        # Upsert the Robinhood account row (so Phase 12 equity math sees it).
        upsert_account(conn, RH_ACCOUNT, RH_BROKERAGE,
                       is_external=False, display_name='Robinhood')

        conn.commit()

        stats['skipped_unknown'] = unknown_skipped
        stats['skipped_trade']   = trade_skipped
        stats['total_rows']      = total_rows

        log(f'Robinhood cash-flow ingest done: {stats["inserted"]} inserted, '
            f'{stats.get("skipped_dup", 0)} skipped (dup), '
            f'{unknown_skipped} skipped (unknown), '
            f'{stats.get("skipped_spending", 0)} skipped (spending-account), '
            f'{trade_skipped} trade rows passed through')

    finally:
        log_fp.close()
        conn.close()

    return dict(stats)
