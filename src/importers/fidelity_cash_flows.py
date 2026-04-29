"""
src/importers/fidelity_cash_flows.py — Phase 11 cash-flow ingestion from Fidelity CSVs.

Routes the non-trade rows (deposits, withdrawals, transfers, dividends,
interest, fees, tax withholdings, contributions, rollovers, conversions)
into the new `cash_flows` table.

Runs AFTER the trade importer — the trade importer has first claim on every
row, and this module only sees rows that the trade path rejected.

See .kiro/specs/cash-flows-v1/ for the full spec.
"""
import csv
import hashlib
import os
import re
from collections import defaultdict
from datetime import datetime

from src.db import get_conn, init_db, BASE_DIR
from src.importers.common import log, upsert_account

IMPORT_LOG = os.path.join(BASE_DIR, 'import_log.txt')

# ── Pattern registry ─────────────────────────────────────────────────────────
# Order matters: first match wins. Internal transfers are matched before
# deposits/withdrawals so we don't misclassify 'TRANSFERRED FROM VS X##' as
# a generic deposit.
#
# Each entry: (compiled_regex, cf_type, sign_hint, notes)
# sign_hint: 'in'  → force positive (amount.abs())
#            'out' → force negative (-amount.abs())
#            'same_as_amount' → preserve the Amount column's original sign

CASH_FLOW_PATTERNS = [
    # ── Internal transfers ──
    (re.compile(r'^TRANSFERRED FROM VS '),                           'INTERNAL_TRANSFER', 'same_as_amount', 'Incoming from another Fidelity account'),
    (re.compile(r'^TRANSFERRED TO VS '),                             'INTERNAL_TRANSFER', 'same_as_amount', 'Outgoing to another Fidelity account'),
    (re.compile(r'^TRANSFERRED FROM TO BROKERAGE'),                  'INTERNAL_TRANSFER', 'same_as_amount', 'BrokerageLink option transfer'),
    (re.compile(r'^OTHER DEBIT transfer to Fidelity Crypto'),        'INTERNAL_TRANSFER', 'out',            'Transfer to Fidelity Crypto (brokerage side)'),
    (re.compile(r'^OTHER CREDIT transfer from Fidelity Crypto'),     'INTERNAL_TRANSFER', 'in',             'Transfer from Fidelity Crypto (brokerage side)'),
    (re.compile(r'^Transfer in from brokerage a/c'),                 'INTERNAL_TRANSFER', 'in',             'Transfer in (crypto side)'),
    (re.compile(r'^Transfer out to brokerage a/c'),                  'INTERNAL_TRANSFER', 'out',            'Transfer out (crypto side)'),

    # ── Income from holdings ──
    (re.compile(r'^DIVIDEND RECEIVED '),                             'DIVIDEND',      'same_as_amount', 'Stock or MMF dividend'),
    (re.compile(r'^INTEREST EARNED '),                               'INTEREST',      'same_as_amount', 'Cash / FDIC interest'),
    (re.compile(r'^RETURN OF CAPITAL '),                             'DIVIDEND',      'same_as_amount', 'ROC — classified as DIVIDEND in V1'),
    (re.compile(r'^REINVESTMENT '),                                  'REINVESTMENT',  'same_as_amount', 'Dividend reinvestment'),

    # ── External deposits ──
    # Order matters within this group: specific patterns first, generic catch-all last.
    (re.compile(r'^DIRECT DEPOSIT .*PAYROLL', re.IGNORECASE),        'DEPOSIT', 'in', 'Payroll'),
    (re.compile(r'^DIRECT DEPOSIT .*P2P'),                           'DEPOSIT', 'in', 'Peer-to-peer'),
    (re.compile(r'^DIRECT DEPOSIT SoFi'),                            'DEPOSIT', 'in', 'SoFi external bank'),
    (re.compile(r'^DIRECT DEPOSIT .*NFCU'),                          'DEPOSIT', 'in', 'Credit union'),
    (re.compile(r'^DIRECT DEPOSIT .*Redemption'),                    'DEPOSIT', 'in', 'Card rewards'),
    (re.compile(r'^DIRECT DEPOSIT Bilt Tech'),                       'DEPOSIT', 'in', 'Bilt verification'),
    (re.compile(r'^DIRECT DEPOSIT '),                                'DEPOSIT', 'in', 'Generic direct deposit'),
    (re.compile(r'^CHECK RECEIVED'),                                 'DEPOSIT', 'in', 'Paper check'),

    # ── External withdrawals ──
    (re.compile(r'^DIRECT DEBIT '),                                  'WITHDRAWAL', 'out', 'Autopay / bill payment'),
    (re.compile(r'^WIRE TRANSFER TO BANK'),                          'WITHDRAWAL', 'out', 'Wire out'),

    # ── Retirement-account specific flows ──
    (re.compile(r'^ROLLOVER CASH '),                                 'ROLLOVER',        'same_as_amount', '401(k) to IRA rollover'),
    (re.compile(r'^CONV TO ROTH '),                                  'ROTH_CONVERSION', 'out',            'Traditional→Roth (outgoing)'),
    (re.compile(r'^ROTH CONVERSION '),                               'ROTH_CONVERSION', 'in',             'Traditional→Roth (incoming)'),
    (re.compile(r'^CASH CONTRIBUTION '),                             'CONTRIBUTION',    'same_as_amount', 'IRA contribution'),
    (re.compile(r'^CO CONTR(IB)? '),                                 'CONTRIBUTION',    'same_as_amount', 'HSA employer contribution'),
    (re.compile(r'^PARTIC CONTR '),                                  'CONTRIBUTION',    'same_as_amount', 'HSA participant contribution'),
    (re.compile(r'^PART CONTRIB '),                                  'CONTRIBUTION',    'same_as_amount', 'HSA participant contribution (variant)'),

    # ── Fees / taxes ──
    (re.compile(r'^FOREIGN TAX PAID'),                               'FEE',             'same_as_amount', 'Foreign tax on dividends'),
    (re.compile(r'^TAX WITHHELD '),                                  'FEE',             'same_as_amount', 'Tax withheld on distributions'),
    (re.compile(r'^JOURNALED RSU '),                                 'TAX_WITHHOLDING', 'same_as_amount', 'RSU vest tax withholding'),
]

# Accounts whose rows are skipped entirely in V1 (different row schema etc.)
# V1 scope choice: employer 401(k) plans typically come through with a different
# row layout (Contributions / Withdrawals / Change in Market Value as separate
# rows without a standard Amount column) and aren't a meaningful investment
# account for P&L tracking in this tool. Add your plan's account-name pattern
# here to skip it cleanly instead of having it flagged as UNKNOWN.
EXTERNAL_ACCOUNT_PATTERNS = [
    # Match "<Employer> 401(K) PLAN" — case-insensitive. Replace with your
    # own pattern(s) if your CSV uses a different label.
    re.compile(r'401\(K\) PLAN', re.IGNORECASE),
]

# Action patterns that are explicitly skipped (with a log line) in V1.
SKIP_ACTION_PATTERNS = [
    (re.compile(r'^MERGER MER '),        'Merger / corporate action — not supported in V1'),
    (re.compile(r'^FOREIGN TAX PAID '),  None),   # handled above; placeholder if we later add detection nuance
]
# Note: SKIP_ACTION_PATTERNS' FOREIGN TAX entry is vestigial — the pattern
# registry above takes precedence. Keeping only MERGER as effective-skip.
SKIP_ACTION_PATTERNS = [
    (re.compile(r'^MERGER MER '), 'Merger / corporate action — not supported in V1'),
]

# Trade-action patterns — if any of these match, the row is a trade and NOT
# a cash flow. The trade importer already ran first; this check is a final
# invariant guard against misclassification (Property 5, 6).
_TRADE_ACTION_PREFIXES = (
    'YOU BOUGHT',
    'YOU SOLD',
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _norm_row(row):
    """Strip whitespace and trailing ' ($)' from header keys (same logic as fidelity.py)."""
    return {re.sub(r'\s*\(\$\)\s*$', '', k).strip().lower(): (v or '').strip()
            for k, v in row.items() if k is not None}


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


def _parse_amount(amount_str):
    """Parse Fidelity's Amount ($) column. Handles commas, parens-for-negative, empty."""
    if amount_str is None:
        return None
    s = str(amount_str).strip().replace(',', '').replace('$', '')
    if not s or s in ('-', 'N/A', 'None', 'NA'):
        return None
    if s.startswith('(') and s.endswith(')'):
        s = '-' + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def _classify_cash_flow_row(action):
    """Walk CASH_FLOW_PATTERNS in order, return (cf_type, sign_hint, notes) or None."""
    if not action:
        return None
    for regex, cf_type, sign_hint, notes in CASH_FLOW_PATTERNS:
        if regex.match(action):
            return (cf_type, sign_hint, notes)
    return None


def _compute_cf_hash(date, account, brokerage, cf_type, amount, symbol, raw_action, source_file):
    """
    Stable SHA-256 of key fields used for dedup on re-import.

    Note: source_file is intentionally NOT part of the hash. The same CSV
    renamed (e.g., 'Accounts_History.csv' vs 'Accounts_History 2.csv') must
    produce identical hashes so the re-import path skips duplicates rather
    than re-inserting the same logical cash flows. source_file is retained
    as a separate column for audit.
    """
    key = f'{date}|{account}|{brokerage}|{cf_type}|{amount:.4f}|{symbol or ""}|{raw_action}'
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def _apply_sign(amount, sign_hint):
    """Normalize the amount sign per sign_hint."""
    if sign_hint == 'in':
        return abs(amount)
    if sign_hint == 'out':
        return -abs(amount)
    return amount  # same_as_amount


def _is_external_account(account_name):
    return any(p.search(account_name or '') for p in EXTERNAL_ACCOUNT_PATTERNS)


def _is_trade_action(action):
    """True if the Action column belongs to a trade row (handled by the trade importer)."""
    a = (action or '').upper()
    return any(a.startswith(p) for p in _TRADE_ACTION_PREFIXES)


def _normalize_date(date_raw):
    """Convert Fidelity MM/DD/YYYY to the ISO format used in trades.date."""
    try:
        dt = datetime.strptime((date_raw or '').strip(), '%m/%d/%Y')
        return dt.strftime('%Y-%m-%dT%H:%M:%S+0000')
    except ValueError:
        return (date_raw or '').strip()


# ── Pair detection ───────────────────────────────────────────────────────────

def _extract_vs_account(action):
    """Extract account reference from 'VS X##-######-#' pattern."""
    m = re.search(r'VS\s+([A-Z0-9\-]+)', action or '')
    return m.group(1) if m else None


def _normalize_vs_acct(s):
    """Strip dashes/non-alphanumerics: 'X94-593847-1' → 'X945938471'."""
    return re.sub(r'[^A-Z0-9]', '', (s or '').upper())


def _transfers_reference_each_other(a, b):
    """
    True when two INTERNAL_TRANSFER rows reference each other via either:
      - VS-pattern account numbers (standard inter-account)
      - Fidelity Crypto text cues

    VS-pattern note: Fidelity's 'VS X##-######-#' references include a
    trailing sub-account suffix ('-1' = cash, '-2' = margin, etc.) that does
    NOT appear in the Account Number column. We match on prefix: the
    normalized account column is a prefix of the normalized VS reference.
    """
    a_act, b_act = a['raw_action'], b['raw_action']

    # VS-pattern: each row's 'VS X##-######-#' should reference the other's account.
    a_ref = _extract_vs_account(a_act)
    b_ref = _extract_vs_account(b_act)
    if a_ref and b_ref:
        a_acct_norm = _normalize_vs_acct(a['account'])
        b_acct_norm = _normalize_vs_acct(b['account'])
        a_ref_norm  = _normalize_vs_acct(a_ref)
        b_ref_norm  = _normalize_vs_acct(b_ref)
        # a's VS reference should cover b's account (or vice versa); allow
        # either direction since which side is "main" vs "sub" varies.
        a_refs_b = a_ref_norm.startswith(b_acct_norm) or b_acct_norm.startswith(a_ref_norm)
        b_refs_a = b_ref_norm.startswith(a_acct_norm) or a_acct_norm.startswith(b_ref_norm)
        return a_refs_b and b_refs_a

    # Fidelity Crypto text-cue pairing: brokerage-side rows say 'Fidelity Crypto'
    # or 'transfer to Fidelity Crypto', crypto-side rows say 'brokerage a/c'.
    def has_crypto_cue(act):
        return 'Fidelity Crypto' in act or 'transfer to Fidelity Crypto' in act
    def has_brokerage_cue(act):
        return 'brokerage a/c' in act

    if has_crypto_cue(a_act) and has_brokerage_cue(b_act):
        return True
    if has_crypto_cue(b_act) and has_brokerage_cue(a_act):
        return True

    return False


def _detect_all_pairs(classified_rows):
    """
    Walk classified_rows and find:
      1. INTERNAL_TRANSFER pairs (matched on date, |amount|, cross-account reference)
      2. DIVIDEND + REINVESTMENT pairs (matched on date, account, symbol, |amount|)

    Returns: dict mapping row index → partner index. Symmetric: both sides linked.
    """
    pair_map = {}

    # ── Internal transfers: bucket by (date[:10], abs(amount)) ──
    transfer_buckets = defaultdict(list)
    for idx, cf in enumerate(classified_rows):
        if cf['type'] != 'INTERNAL_TRANSFER':
            continue
        key = (cf['date'][:10], round(abs(cf['amount']), 2))
        transfer_buckets[key].append(idx)

    for indices in transfer_buckets.values():
        # Find a positive and a negative side that reference each other
        positives = [i for i in indices if classified_rows[i]['amount'] > 0]
        negatives = [i for i in indices if classified_rows[i]['amount'] < 0]
        for p_idx in positives:
            if p_idx in pair_map:
                continue
            for n_idx in negatives:
                if n_idx in pair_map:
                    continue
                if _transfers_reference_each_other(classified_rows[p_idx], classified_rows[n_idx]):
                    pair_map[p_idx] = n_idx
                    pair_map[n_idx] = p_idx
                    break

    # ── Dividend + reinvestment: bucket by (date[:10], account, symbol, abs(amount)) ──
    div_buckets = defaultdict(lambda: {'div': [], 'reinv': []})
    for idx, cf in enumerate(classified_rows):
        if idx in pair_map:
            continue
        if cf['type'] not in ('DIVIDEND', 'REINVESTMENT'):
            continue
        key = (cf['date'][:10], cf['account'], cf['symbol'] or '', round(abs(cf['amount']), 2))
        bucket = div_buckets[key]
        if cf['type'] == 'DIVIDEND':
            bucket['div'].append(idx)
        else:
            bucket['reinv'].append(idx)

    for bucket in div_buckets.values():
        for d_idx, r_idx in zip(bucket['div'], bucket['reinv']):
            d = classified_rows[d_idx]
            r = classified_rows[r_idx]
            # Require opposite signs (dividend positive, reinvestment negative)
            if d['amount'] * r['amount'] < 0:
                pair_map[d_idx] = r_idx
                pair_map[r_idx] = d_idx

    return pair_map


# ── Main entry point ─────────────────────────────────────────────────────────

def import_fidelity_cash_flows(csv_path):
    """
    Parse a Fidelity CSV and insert every non-trade row into `cash_flows`.

    Idempotent: re-importing the same CSV produces zero new rows.
    The trade importer MUST run before this (already the case in import_daily.py).

    Returns: dict of per-type counts suitable for inclusion in import_status.json.
    """
    conn = get_conn()
    init_db(conn)
    source = os.path.basename(csv_path)
    log_fp = open(IMPORT_LOG, 'a', encoding='utf-8')

    stats = defaultdict(int)
    try:
        raw_lines = _read_fidelity_lines(csv_path)
        if not raw_lines:
            return dict(stats)

        rows = [_norm_row(r) for r in csv.DictReader(raw_lines)]
        log(f'Fidelity cash-flow ingest starting: {source}')

        classified = []   # list of dicts ready to insert
        external_skipped = 0
        merger_skipped = 0
        unknown_skipped = 0
        trade_skipped = 0

        for row in rows:
            account_name = row.get('account', '').strip()
            acct_num     = row.get('account number', '').strip()
            action       = row.get('action', '').strip()

            # Skip trade rows — handled by the trade importer (Property 6).
            if _is_trade_action(action):
                trade_skipped += 1
                continue

            # Skip external accounts (employer 401(k) etc.) — but still upsert
            # the accounts row so Phase 12 knows about it.
            if _is_external_account(account_name):
                external_skipped += 1
                if acct_num:
                    upsert_account(conn, acct_num, 'Fidelity',
                                   is_external=True, display_name=account_name)
                continue

            # Explicit skip patterns (MERGER).
            skip_match = None
            for pat, reason in SKIP_ACTION_PATTERNS:
                if pat.match(action):
                    skip_match = reason
                    break
            if skip_match is not None:
                log_fp.write(
                    f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] '
                    f'Skipped row: {skip_match}: {row.get("run date", "")} '
                    f'{account_name} {action!r}\n'
                )
                merger_skipped += 1
                continue

            # Classify via pattern registry.
            classification = _classify_cash_flow_row(action)
            if classification is None:
                log_fp.write(
                    f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] '
                    f'UNKNOWN cash-flow row: action={action!r} '
                    f'date={row.get("run date", "")} account={account_name!r} '
                    f'source={source}\n'
                )
                unknown_skipped += 1
                continue

            cf_type, sign_hint, _notes = classification

            # Parse amount.
            amount = _parse_amount(row.get('amount', ''))
            if amount is None:
                log_fp.write(
                    f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] '
                    f'BAD amount in cash-flow row: {row}\n'
                )
                unknown_skipped += 1
                continue

            amount = _apply_sign(amount, sign_hint)

            # Build the record.
            description = row.get('description', '').strip()
            full_desc = (f'{description} | {action}'.strip(' |')
                         if description else action)

            classified.append({
                'date':        _normalize_date(row.get('run date', '')),
                'account':     acct_num or account_name,
                'brokerage':   'Fidelity',
                'type':        cf_type,
                'amount':      amount,
                'symbol':      (row.get('symbol') or '').strip() or None,
                'description': full_desc,
                'raw_action':  action,
                '_account_name': account_name,
            })
            stats[_type_to_stat_key(cf_type)] += 1

        # Pair detection (internal transfers + dividend-reinvestment).
        pair_map = _detect_all_pairs(classified)

        # Insert with dedup + occurrence counting.
        hash_counts = defaultdict(int)
        id_map = {}   # classified-list index → inserted cash_flows.id
        for idx, cf in enumerate(classified):
            base = _compute_cf_hash(
                cf['date'], cf['account'], cf['brokerage'],
                cf['type'], cf['amount'], cf['symbol'],
                cf['raw_action'], source,
            )
            hash_counts[base] += 1
            final = base if hash_counts[base] == 1 else f'{base}_{hash_counts[base]}'

            # Re-import dedup: if the hash already exists, reuse that row's id
            # so any new pairs can still link to it.
            existing = conn.execute(
                'SELECT id FROM cash_flows WHERE import_hash = ?', (final,)
            ).fetchone()
            if existing is not None:
                id_map[idx] = existing[0]
                stats['skipped_dup'] += 1
                continue

            partner_idx = pair_map.get(idx)
            counterparty = (classified[partner_idx]['account']
                            if partner_idx is not None else None)

            cur = conn.execute("""
                INSERT INTO cash_flows
                  (date, account, brokerage, type, amount, symbol, description,
                   counterparty_account, paired_flow_id, source_file, import_hash,
                   raw_action, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, datetime('now'))
            """, (cf['date'], cf['account'], cf['brokerage'], cf['type'],
                  cf['amount'], cf['symbol'], cf['description'],
                  counterparty, source, final, cf['raw_action']))
            id_map[idx] = cur.lastrowid
            stats['inserted'] += 1

        # Phase 4: link paired_flow_id now that all rows have ids.
        for idx, partner_idx in pair_map.items():
            if idx not in id_map or partner_idx not in id_map:
                continue
            conn.execute(
                'UPDATE cash_flows SET paired_flow_id = ? WHERE id = ?',
                (id_map[partner_idx], id_map[idx])
            )

        # Phase 5: upsert accounts table for every account we touched.
        for cf in classified:
            upsert_account(conn, cf['account'], cf['brokerage'],
                           is_external=False, display_name=cf['_account_name'])

        conn.commit()

        # Summary logging.
        stats['skipped_external'] = external_skipped
        stats['skipped_merger']   = merger_skipped
        stats['skipped_unknown']  = unknown_skipped
        stats['skipped_trade']    = trade_skipped
        stats['total_rows']       = len(rows)

        log(f'Fidelity cash-flow ingest done: {stats["inserted"]} inserted, '
            f'{stats.get("skipped_dup", 0)} skipped (dup), '
            f'{external_skipped} skipped (external account), '
            f'{merger_skipped} skipped (merger), '
            f'{unknown_skipped} skipped (unknown), '
            f'{trade_skipped} trade rows passed through')

    finally:
        log_fp.close()
        conn.close()

    return dict(stats)


def _type_to_stat_key(cf_type):
    """Map Cash_Flow_Type to a stats-dict key (lower-case, plural-ish)."""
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
