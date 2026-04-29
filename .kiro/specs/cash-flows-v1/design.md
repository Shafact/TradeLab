# Design Document: Cash Flows V1 (Phase 11)

## Overview

Phase 11 adds cash-flow ingestion and display to TradeLab. It's the first of three phases that collectively correct the "percent returns computed against cumulative P&L denominator" problem that makes current Analytics numbers misleading. Phase 11 is foundation-only — it does not change a single Analytics number. That rewrite happens in Phase 12, which depends on this foundation.

The feature is additive: a new SQLite table, a new API endpoint, a new top-level view. Existing tables, endpoints, and views are unchanged. The Fidelity importer is extended via a declarative pattern registry rather than a rewrite — the existing `YOU BOUGHT` / `YOU SOLD` logic is untouched; what was previously silently skipped (dividends, transfers, deposits) now routes into a new code path.

### Key design decisions

1. **Declarative pattern registry, not a parser rewrite.** The 14 Fidelity action patterns identified from the real user CSV live in a `CASH_FLOW_PATTERNS` list of `(regex, type, sign_hint, notes)` tuples. Adding a new action code = one line. Rearranging priorities = reorder the list. Avoids rewriting `import_fidelity()` which already works.
2. **Matched-pair detection, not pair collapse.** Internal transfers and dividend-reinvestments are stored as *two rows with `paired_flow_id` cross-linking them*, not collapsed into one row. Rationale: both views (per-account and household) need to exist. Collapsing at ingest would lose information; collapsing at render time preserves flexibility.
3. **Fifth top-level tab.** Cash flows are semantically different from trades (no shares, no FIFO, no P&L). Giving them their own view keeps the Trade / Calendar / Analytics / What-If views clean and gives cash flows a clear home.
4. **Lazy fetch via new endpoint.** Cash flows live in `cash_flows`, queried via `GET /api/cash-flows` rather than bundled into `data.js`. Keeps page-load fast; trivially pagination-ready for later.
5. **No analytics change this phase.** Explicit non-goal. The current 1,604% portfolio return stays wrong until Phase 12. This is a deliberate trade-off to make the phase shippable.
6. **401(k) deferred.** Employer 401(k) plan rows (e.g. `EMPLOYER 401(K) PLAN`) have a different column layout (no Amount in the expected position, includes "Change in Market Value" pseudo-rows). Rather than special-case them in V1, the account is tagged `is_external=1` and all its rows are skipped with a summary log line. Backlog item for a future phase.
7. **ROC → DIVIDEND per Req 5 simplification.** Return-of-capital events affect cost basis in proper tax accounting. V1 treats them as dividends for cash-flow visibility and documents the limitation. Proper ROC handling is a tax-reporting concern for a later phase.
8. **Mergers skipped.** The ATAI share-for-share merger is neither a trade nor a cash flow in the tight sense — it changes holdings. V1 skips these with a log line and adds a backlog item.

## Architecture

### System flow

```mermaid
sequenceDiagram
    participant CSV as Fidelity CSV
    participant Imp as import_fidelity()
    participant Trade as is_trade_row()
    participant CFReg as CASH_FLOW_PATTERNS
    participant CFImp as import_cash_flows()
    participant Pair as detect_internal_pair()
    participant DB as cash_flows / accounts
    participant Log as import_log.txt
    participant User
    participant CFView as Cash Flows View
    participant API as /api/cash-flows

    CSV->>Imp: Parse row-by-row
    Imp->>Trade: Is this a trade? (YOU BOUGHT/SOLD)
    alt Trade
        Trade-->>Imp: Yes → existing trade path
        Imp->>DB: INSERT INTO trades
    else Not a trade
        Trade-->>Imp: No → dispatch to cash-flow
        Imp->>CFReg: Walk patterns in order
        alt Matched
            CFReg-->>Imp: (type, sign)
            Imp->>CFImp: classify + normalize
            alt Internal transfer
                CFImp->>Pair: Search batch for partner
                Pair-->>CFImp: found / not found
                CFImp->>DB: INSERT both rows, link paired_flow_id
            else Dividend reinvestment pair
                CFImp->>Pair: Search prior batch for DIVIDEND
                Pair-->>CFImp: pair found
                CFImp->>DB: INSERT with paired_flow_id
            else Standalone
                CFImp->>DB: INSERT
            end
        else No match
            CFReg-->>Imp: Unknown
            Imp->>Log: Log unknown row
        end
    end

    User->>CFView: Click "Cash Flows" tab
    CFView->>API: GET /api/cash-flows?from=&to=&account=
    API->>DB: SELECT with filters
    DB-->>API: Rows + paired partners
    API-->>CFView: JSON
    CFView->>User: Render table + filters + summary
```

### Modified components

| Component | Changes |
|---|---|
| `src/db.py` | Add `CREATE TABLE IF NOT EXISTS cash_flows`, `CREATE TABLE IF NOT EXISTS accounts`, + three indices. Zero change to existing tables. |
| `src/importers/fidelity.py` | Add `CASH_FLOW_PATTERNS` registry, `import_cash_flows(conn, rows, source_file, log_fp)`, `_detect_internal_transfer_pair()`, `_detect_dividend_reinvest_pair()`, `_classify_cash_flow_row()`. Extend `import_fidelity_all()` to route non-trade rows through it. |
| `src/importers/common.py` | Add `update_or_create_account(conn, account, brokerage, is_external)` helper. |
| `server.py` | Add `_api_cash_flows_list()` handler + route in `do_GET` dispatch. Extend `_EXECUTE_ALLOW` regex to allow `UPDATE accounts SET is_external|display_name`. |
| `import_daily.py` / `import_tradeviz.py` | Zero change — `import_fidelity_all()` is called the same way; the cash-flow path is internal. |
| `dashboard.html` — HTML | Add 5th view button `#btn-cashflow-view`, add `#cashflow-wrap` container, add `#day-detail-cashflows` section inside Day Exploration. |
| `dashboard.html` — CSS | New `.cashflow-*` classes for the view, filter bar, table, type badges. Hex literals only. |
| `dashboard.html` — JS | Add `renderCashFlowView()`, `fetchCashFlows()`, `renderCashFlowTable()`, `renderCashFlowSummary()`, `collapsePairedRows()`, plus the `applyFilters()` branch + view-switch handler. |
| `docs/*` | CHANGELOG, ARCHITECTURE, HANDOFF, BACKLOG, KNOWN_ISSUES updates. |

### What does NOT change

- `trades`, `positions`, `position_trades`, `daily_prices`, `day_notes`, `attachments` tables
- Any Analytics, Benchmark, What-If calculation
- `data.js` schema (cash flows are NOT bundled into `data.js`)
- `rebuild_positions()` or `_fifo()` logic
- Yahoo Finance price fetching
- Any existing importer (Robinhood, TradesViz)
- Any existing test
- The `/api/db`, `/api/price`, `/api/history`, `/api/backup-db`, `/api/day-note`, `/api/attachment`, `/api/rebuild`, `/api/file` endpoints

## Components and Interfaces

### 1. Schema migration

Two new tables appended to `src/db.py`'s `SCHEMA` string. Both use `CREATE TABLE IF NOT EXISTS` for idempotent migration on existing databases.

```sql
CREATE TABLE IF NOT EXISTS cash_flows (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  account TEXT NOT NULL,
  brokerage TEXT NOT NULL,
  type TEXT NOT NULL,
  amount REAL NOT NULL,
  symbol TEXT,
  description TEXT,
  counterparty_account TEXT,
  paired_flow_id INTEGER REFERENCES cash_flows(id),
  source_file TEXT,
  import_hash TEXT UNIQUE NOT NULL,
  raw_action TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cf_account ON cash_flows(account, brokerage);
CREATE INDEX IF NOT EXISTS idx_cf_date ON cash_flows(date);
CREATE INDEX IF NOT EXISTS idx_cf_type ON cash_flows(type);

CREATE TABLE IF NOT EXISTS accounts (
  account TEXT NOT NULL,
  brokerage TEXT NOT NULL,
  is_external INTEGER NOT NULL DEFAULT 0,
  display_name TEXT,
  notes TEXT,
  created_at TEXT NOT NULL,
  PRIMARY KEY (account, brokerage)
);
```

**Migration semantics:** Running the migration on a fresh install creates both tables empty. Running on an existing install also creates them empty — neither touches existing data. Running the migration a second time is a no-op.

**Foreign key note:** `paired_flow_id REFERENCES cash_flows(id)` — SQLite enforces the reference only if `PRAGMA foreign_keys=ON` is set, which the app does not currently set. For V1 we rely on application-level invariants (Properties 1-3) rather than DB-level enforcement. Acceptable because pairs are set atomically within the same import transaction.

### 2. Pattern registry

A module-level list in `src/importers/fidelity.py`. Ordered — first match wins. Regex patterns compiled once at import time.

```python
import re

# Cash-flow action pattern registry.
# Order matters: patterns are walked in order, first match wins.
# Each entry: (compiled_regex, cf_type, sign_hint, notes)
# sign_hint: 'in' | 'out' | 'same_as_amount' — used when Amount sign alone isn't sufficient
CASH_FLOW_PATTERNS = [
    # ── Internal transfers (highest priority — must match before generic DEPOSIT) ──
    (re.compile(r'^TRANSFERRED FROM VS '),          'INTERNAL_TRANSFER', 'same_as_amount',
     'Internal transfer FROM another Fidelity account (incoming side)'),
    (re.compile(r'^TRANSFERRED TO VS '),            'INTERNAL_TRANSFER', 'same_as_amount',
     'Internal transfer TO another Fidelity account (outgoing side)'),
    (re.compile(r'^TRANSFERRED FROM TO BROKERAGE'), 'INTERNAL_TRANSFER', 'same_as_amount',
     'BrokerageLink option transfer'),
    (re.compile(r'^OTHER DEBIT transfer to Fidelity Crypto'),    'INTERNAL_TRANSFER', 'out',
     'Transfer to Fidelity Crypto account (brokerage side)'),
    (re.compile(r'^OTHER CREDIT transfer from Fidelity Crypto'), 'INTERNAL_TRANSFER', 'in',
     'Transfer from Fidelity Crypto account (brokerage side)'),
    (re.compile(r'^Transfer in from brokerage a/c'),  'INTERNAL_TRANSFER', 'in',
     'Transfer in (crypto side)'),
    (re.compile(r'^Transfer out to brokerage a/c'),   'INTERNAL_TRANSFER', 'out',
     'Transfer out (crypto side)'),

    # ── Income from holdings ──
    (re.compile(r'^DIVIDEND RECEIVED '),  'DIVIDEND', 'same_as_amount', 'Stock or MMF dividend'),
    (re.compile(r'^INTEREST EARNED '),    'INTEREST', 'same_as_amount', 'Cash / FDIC interest'),
    (re.compile(r'^RETURN OF CAPITAL '),  'DIVIDEND', 'same_as_amount',
     'Return of capital — classified as DIVIDEND in V1 per spec simplification'),
    (re.compile(r'^REINVESTMENT '),       'REINVESTMENT', 'same_as_amount',
     'Dividend reinvestment (paired with DIVIDEND RECEIVED)'),

    # ── External deposits ──
    (re.compile(r'^DIRECT DEPOSIT .*PAYROLL', re.IGNORECASE), 'DEPOSIT', 'in', 'Payroll'),
    (re.compile(r'^DIRECT DEPOSIT .*P2P'),               'DEPOSIT', 'in', 'Peer-to-peer'),
    (re.compile(r'^DIRECT DEPOSIT SoFi'),                'DEPOSIT', 'in', 'SoFi external bank'),
    (re.compile(r'^DIRECT DEPOSIT .*NFCU'),              'DEPOSIT', 'in', 'Credit union'),
    (re.compile(r'^DIRECT DEPOSIT .*Redemption'),        'DEPOSIT', 'in', 'Card rewards'),
    (re.compile(r'^DIRECT DEPOSIT Bilt Tech'),           'DEPOSIT', 'in', 'Bilt verification'),
    (re.compile(r'^DIRECT DEPOSIT '),                    'DEPOSIT', 'in',
     'Generic direct deposit (catch-all for unrecognized patterns)'),
    (re.compile(r'^CHECK RECEIVED'),                     'DEPOSIT', 'in', 'Paper check'),

    # ── External withdrawals ──
    (re.compile(r'^DIRECT DEBIT '),          'WITHDRAWAL', 'out', 'Autopay / bill payment'),
    (re.compile(r'^WIRE TRANSFER TO BANK'),  'WITHDRAWAL', 'out', 'Wire out'),

    # ── Retirement-account specific flows ──
    (re.compile(r'^ROLLOVER CASH '),      'ROLLOVER',        'same_as_amount',
     '401(k) to IRA rollover'),
    (re.compile(r'^CONV TO ROTH '),       'ROTH_CONVERSION', 'out',
     'Traditional → Roth conversion (outgoing side)'),
    (re.compile(r'^ROTH CONVERSION '),    'ROTH_CONVERSION', 'in',
     'Traditional → Roth conversion (incoming side)'),
    (re.compile(r'^CASH CONTRIBUTION '),  'CONTRIBUTION',    'same_as_amount', 'IRA contribution'),
    (re.compile(r'^CO CONTR '),           'CONTRIBUTION',    'same_as_amount',
     'HSA employer contribution'),
    (re.compile(r'^PARTIC CONTR '),       'CONTRIBUTION',    'same_as_amount',
     'HSA participant contribution'),
    (re.compile(r'^PART CONTRIB '),       'CONTRIBUTION',    'same_as_amount',
     'HSA participant contribution (variant spelling)'),

    # ── Fees / taxes ──
    (re.compile(r'^FOREIGN TAX PAID'),    'FEE',              'same_as_amount',
     'Foreign tax withheld on dividends'),
    (re.compile(r'^TAX WITHHELD '),       'FEE',              'same_as_amount',
     'Tax withheld on distributions'),
    (re.compile(r'^JOURNALED RSU '),      'TAX_WITHHOLDING',  'same_as_amount',
     'RSU vest tax withholding'),

    # ── Skip patterns (emit to log but don't store) ──
    # MERGER rows — handled separately in V1, skipped per Req 3.7
]

# Accounts whose rows should be skipped entirely in V1 per Req 3.6.
# These are matched on the Account column (case-insensitive substring).
EXTERNAL_ACCOUNT_PATTERNS = [
    re.compile(r'401\(K\) PLAN', re.IGNORECASE),
]

# Patterns that match on Action but are explicitly skipped in V1 per Req 3.7.
SKIP_ACTION_PATTERNS = [
    (re.compile(r'^MERGER MER '), 'Merger / corporate action — not supported in V1'),
]
```

Rationale for the generic `DIRECT DEPOSIT ` and `DIRECT DEBIT ` catch-alls at the end of their groups: Fidelity emits many deposit strings we can't enumerate exhaustively. Catching the generic prefix as a fallback after the specific patterns means new deposit flavors classify correctly without code changes. Tests verify the specific patterns match first.

### 3. Importer integration — `import_cash_flows()`

New function added to `src/importers/fidelity.py`. Called from the existing `import_fidelity_all()` after the trade-classification pass.

```python
def import_cash_flows(conn, rows, source_file, log_fp):
    """
    Process the non-trade rows from a Fidelity CSV.
    
    Parameters:
      conn: sqlite3 connection (shared with trade import; same transaction)
      rows: list of dicts — the raw CSV rows that did NOT match trade patterns
      source_file: CSV filename for source tracking
      log_fp: open file handle for import_log.txt
    
    Returns:
      dict with per-type counts: {deposits, withdrawals, transfers, dividends,
                                  interest, fees, tax_withheld, contributions,
                                  rollovers, conversions, reinvestments,
                                  skipped_external, skipped_unknown, skipped_merger}
    """
    stats = defaultdict(int)
    classified_rows = []  # list of (csv_row, type, amount, description, raw_action)
    
    # Phase 1: classify
    for row in rows:
        account = row.get('Account', '').strip()
        # Skip external accounts (Req 3.6)
        if any(p.search(account) for p in EXTERNAL_ACCOUNT_PATTERNS):
            stats['skipped_external'] += 1
            continue
        
        action = row.get('Action', '').strip()
        
        # Check skip patterns first (Req 3.7)
        skipped = False
        for pat, reason in SKIP_ACTION_PATTERNS:
            if pat.match(action):
                log_fp.write(f'Skipped row: {reason}: {row}\n')
                stats['skipped_merger'] += 1
                skipped = True
                break
        if skipped:
            continue
        
        # Match against pattern registry
        classification = _classify_cash_flow_row(action)
        if classification is None:
            log_fp.write(f'UNKNOWN cash-flow row: {action!r} on {row.get("Run Date")} '
                         f'account={account!r}\n')
            stats['skipped_unknown'] += 1
            continue
        
        cf_type, sign_hint, notes = classification
        amount = _parse_amount(row.get('Amount ($)', ''))
        if amount is None:
            log_fp.write(f'BAD amount in cash-flow row: {row}\n')
            stats['skipped_unknown'] += 1
            continue
        
        # Resolve sign
        if sign_hint == 'in' and amount < 0:
            amount = abs(amount)
        elif sign_hint == 'out' and amount > 0:
            amount = -amount
        # 'same_as_amount' → use Amount column sign as-is
        
        classified_rows.append({
            'csv_row': row,
            'type': cf_type,
            'amount': amount,
            'account': account,
            'symbol': row.get('Symbol', '').strip() or None,
            'description': (row.get('Description', '').strip() + ' | ' + action).strip(' |'),
            'raw_action': action,
            'date': _normalize_fidelity_date(row.get('Run Date')),
        })
        stats[_type_to_stat_key(cf_type)] += 1

    # Phase 2: pair detection
    pair_map = _detect_all_pairs(classified_rows)  # {csv_row_idx: paired_idx}

    # Phase 3: insert with hash-based dedup + occurrence counting
    hash_counts = defaultdict(int)
    id_map = {}  # csv_row_idx → inserted cash_flows.id (for paired_flow_id backfill)
    
    for idx, cf in enumerate(classified_rows):
        base_hash = _compute_cf_hash(cf, source_file)
        hash_counts[base_hash] += 1
        final_hash = base_hash if hash_counts[base_hash] == 1 else f'{base_hash}_{hash_counts[base_hash]}'
        
        # Skip if already imported
        existing = conn.execute(
            'SELECT id FROM cash_flows WHERE import_hash = ?', (final_hash,)
        ).fetchone()
        if existing:
            id_map[idx] = existing[0]
            continue
        
        partner_idx = pair_map.get(idx)
        counterparty = classified_rows[partner_idx]['account'] if partner_idx is not None else None
        
        cur = conn.execute('''
            INSERT INTO cash_flows
              (date, account, brokerage, type, amount, symbol, description,
               counterparty_account, paired_flow_id, source_file, import_hash,
               raw_action, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ''', (cf['date'], cf['account'], 'Fidelity', cf['type'], cf['amount'],
              cf['symbol'], cf['description'], counterparty, None, source_file,
              final_hash, cf['raw_action']))
        id_map[idx] = cur.lastrowid
    
    # Phase 4: link paired_flow_id after all inserts
    for idx, partner_idx in pair_map.items():
        if partner_idx is None: continue
        if idx not in id_map or partner_idx not in id_map: continue
        conn.execute(
            'UPDATE cash_flows SET paired_flow_id = ? WHERE id = ?',
            (id_map[partner_idx], id_map[idx])
        )

    # Phase 5: upsert accounts
    seen_accounts = set((c['account'], 'Fidelity') for c in classified_rows)
    for row in rows:
        acct = row.get('Account', '').strip()
        if any(p.search(acct) for p in EXTERNAL_ACCOUNT_PATTERNS):
            _upsert_account(conn, acct, 'Fidelity', is_external=1)
    for (acct, brok) in seen_accounts:
        _upsert_account(conn, acct, brok, is_external=0)
    
    return stats
```

Supporting helpers:

```python
def _classify_cash_flow_row(action):
    """Walk CASH_FLOW_PATTERNS, return (cf_type, sign_hint, notes) or None."""
    for regex, cf_type, sign_hint, notes in CASH_FLOW_PATTERNS:
        if regex.match(action):
            return (cf_type, sign_hint, notes)
    return None


def _compute_cf_hash(cf, source_file):
    """Stable SHA-256 of key fields. Used for dedup on re-import."""
    key = f"{cf['date']}|{cf['account']}|{cf['type']}|{cf['amount']:.4f}|" \
          f"{cf['symbol'] or ''}|{cf['raw_action']}|{source_file}"
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def _parse_amount(amount_str):
    """Parse Fidelity's Amount ($) column. Handles commas, parens, empty, None."""
    if amount_str is None: return None
    s = amount_str.strip().replace(',', '').replace('$', '')
    if not s: return None
    if s.startswith('(') and s.endswith(')'):
        s = '-' + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None
```

### 4. Pair detection — `_detect_all_pairs()`

The most interesting algorithmic piece. Handles both internal transfers and dividend reinvestments in one pass, returning a dict `{row_idx: partner_idx}`.

```python
def _detect_all_pairs(classified_rows):
    """
    Walk classified_rows and find:
      1. INTERNAL_TRANSFER pairs (matched on date, |amount| equal, cross-account reference)
      2. DIVIDEND + REINVESTMENT pairs (matched on date, account, symbol, |amount|, opposite sign)
    
    Returns: dict mapping row index → partner index. Unpaired rows are absent from the dict.
    """
    pair_map = {}

    # ── 1. Internal transfers ──
    # Group by (date, abs(amount)) within same date for O(n) matching.
    transfer_buckets = defaultdict(list)
    for idx, cf in enumerate(classified_rows):
        if cf['type'] == 'INTERNAL_TRANSFER':
            key = (cf['date'], round(abs(cf['amount']), 2))
            transfer_buckets[key].append(idx)
    
    for key, indices in transfer_buckets.items():
        # Look for pairs within the bucket: one negative, one positive
        unmatched_pos = [i for i in indices if classified_rows[i]['amount'] > 0 and i not in pair_map]
        unmatched_neg = [i for i in indices if classified_rows[i]['amount'] < 0 and i not in pair_map]
        
        for pos_idx in unmatched_pos:
            pos_cf = classified_rows[pos_idx]
            for neg_idx in unmatched_neg:
                if neg_idx in pair_map: continue
                neg_cf = classified_rows[neg_idx]
                if _transfers_reference_each_other(pos_cf, neg_cf):
                    pair_map[pos_idx] = neg_idx
                    pair_map[neg_idx] = pos_idx
                    break
    
    # ── 2. Dividend + reinvestment pairs ──
    # Key: (date, account, symbol, abs(amount))
    div_buckets = defaultdict(list)
    for idx, cf in enumerate(classified_rows):
        if cf['type'] == 'DIVIDEND' and idx not in pair_map:
            key = (cf['date'], cf['account'], cf['symbol'] or '', round(abs(cf['amount']), 2))
            div_buckets[key].append(('DIV', idx))
        elif cf['type'] == 'REINVESTMENT' and idx not in pair_map:
            key = (cf['date'], cf['account'], cf['symbol'] or '', round(abs(cf['amount']), 2))
            div_buckets[key].append(('REINV', idx))
    
    for key, entries in div_buckets.items():
        divs  = [i for (t, i) in entries if t == 'DIV']
        reinvs = [i for (t, i) in entries if t == 'REINV']
        for d, r in zip(divs, reinvs):
            # Sign check: dividend positive, reinvestment negative (or both opposite)
            if classified_rows[d]['amount'] * classified_rows[r]['amount'] < 0:
                pair_map[d] = r
                pair_map[r] = d
    
    return pair_map


def _transfers_reference_each_other(pos_cf, neg_cf):
    """
    Return True if the two INTERNAL_TRANSFER rows reference each other's account numbers.
    Handles:
      - VS X##-######-# pattern (standard inter-account transfers)
      - Fidelity Crypto text-cue pairing
    """
    pos_acct = pos_cf['account']
    neg_acct = neg_cf['account']
    pos_action = pos_cf['raw_action']
    neg_action = neg_cf['raw_action']
    
    # VS-pattern match — extract account number from each action, check crosswise
    pos_ref = _extract_vs_account(pos_action)
    neg_ref = _extract_vs_account(neg_action)
    if pos_ref and neg_ref:
        # normalize both to strip the "X##-######-#" format to bare digits
        return (_normalize_vs_acct(pos_ref) == _normalize_vs_acct(neg_acct) and
                _normalize_vs_acct(neg_ref) == _normalize_vs_acct(pos_acct))
    
    # Crypto text-cue match
    if 'Fidelity Crypto' in pos_action and 'brokerage a/c' in neg_action:
        return True
    if 'Fidelity Crypto' in neg_action and 'brokerage a/c' in pos_action:
        return True
    if 'Transfer in from brokerage' in pos_action and 'transfer to Fidelity Crypto' in neg_action:
        return True
    if 'Transfer in from brokerage' in neg_action and 'transfer to Fidelity Crypto' in pos_action:
        return True
    
    return False


def _extract_vs_account(action):
    """Extract the account number referenced by 'VS X##-######-#' pattern."""
    m = re.search(r'VS\s+([X0-9-]+)', action)
    return m.group(1) if m else None


def _normalize_vs_acct(s):
    """Strip dashes/non-digits, normalize leading letter. 'X94-593847-1' → 'X945938471'."""
    return re.sub(r'[^A-Z0-9]', '', s.upper())
```

**Complexity:** `O(n)` over classified_rows for bucketing, then pair checks are bounded by bucket size (typically 2-3). Real-world import of a 1,500-row CSV runs in a few ms.

**Cross-batch pairing (Req 4.4):** For Phase 11 V1, pair detection is limited to within-batch (same import run). Cross-batch retroactive pairing is deferred to Phase 13 as a backlog item. Rationale: same-batch catches ~95% of cases based on the user's real CSV (both halves of a transfer are typically on the same day and in the same export); cross-batch is implementable later as a UPDATE query without schema change. Updating the requirement — Req 4.4 SHALL remain in the requirements document but the task plan flags it as "V2 enhancement, deferred to backlog".

### 5. Importer wire-up

The `import_fidelity_all()` function at the top of the fidelity module currently calls `import_fidelity(conn, rows, source_file)`. Extend this to also call `import_cash_flows(conn, non_trade_rows, source_file, log_fp)`:

```python
def import_fidelity_all(csv_path, auto=False):
    """Entry point. Parse CSV, partition into trades + cash flows, import both."""
    with sqlite3.connect(DB_PATH) as conn:
        rows = _read_csv_rows(csv_path)
        
        # Existing: classify + insert trades
        trade_stats = import_fidelity(conn, rows, csv_path, auto=auto)
        
        # NEW: classify + insert cash flows
        non_trade_rows = [r for r in rows if not _is_trade_row(r)]
        with open(IMPORT_LOG_PATH, 'a') as log_fp:
            cf_stats = import_cash_flows(conn, non_trade_rows, csv_path, log_fp)
        
        conn.commit()
        return {'trades': trade_stats, 'cash_flows': cf_stats}
```

`_is_trade_row()` is already a predicate inside `import_fidelity()`; extracting it to a module-level helper costs nothing and keeps classification logic in one place.

### 6. `GET /api/cash-flows` endpoint

New HTTP handler in `server.py`. Mirrors the existing `/api/history` route style — parameterized query, JSON response, no authentication.

```python
def _api_cash_flows_list(self, query_string):
    """GET /api/cash-flows?from=&to=&account=&brokerage=&types="""
    params = urllib.parse.parse_qs(query_string)
    from_date = params.get('from', [None])[0]
    to_date   = params.get('to', [None])[0]
    account   = params.get('account', [None])[0]
    brokerage = params.get('brokerage', [None])[0]
    types_csv = params.get('types', [None])[0]
    
    # Validate dates
    if from_date and not _DATE_RE.match(from_date):
        return self._send_json({'error': 'bad from date'}, 400)
    if to_date and not _DATE_RE.match(to_date):
        return self._send_json({'error': 'bad to date'}, 400)
    
    # Build SQL
    sql = 'SELECT * FROM cash_flows WHERE 1=1'
    args = []
    if from_date: sql += ' AND date >= ?'; args.append(from_date)
    if to_date:   sql += ' AND date <= ?'; args.append(to_date + 'T23:59:59')
    if account:   sql += ' AND account = ?'; args.append(account)
    if brokerage: sql += ' AND brokerage = ?'; args.append(brokerage)
    if types_csv:
        type_list = [t.strip() for t in types_csv.split(',') if t.strip()]
        placeholders = ','.join('?' for _ in type_list)
        sql += f' AND type IN ({placeholders})'
        args.extend(type_list)
    sql += ' ORDER BY date DESC, id DESC'
    
    conn = _db()
    try:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        
        # Attach paired-row summary for each row
        paired_ids = {r['paired_flow_id'] for r in rows if r['paired_flow_id']}
        paired_map = {}
        if paired_ids:
            placeholders = ','.join('?' for _ in paired_ids)
            for r in conn.execute(
                f'SELECT id, date, account, brokerage, amount, type FROM cash_flows '
                f'WHERE id IN ({placeholders})', list(paired_ids)
            ).fetchall():
                paired_map[r['id']] = dict(r)
        
        for r in rows:
            r['paired_flow'] = paired_map.get(r.get('paired_flow_id'))
        
        self._send_json({'rows': rows, 'total': len(rows)})
    finally:
        conn.close()
```

Dispatch in `do_GET`:

```python
if path == '/api/cash-flows':
    return self._api_cash_flows_list(query_string)
```

### 7. Frontend — Cash Flows view

**HTML skeleton** (inserted after `#whatif-wrap` in `dashboard.html`):

```html
<div id="cashflow-wrap" style="display:none;">
  <div class="cashflow-controls">
    <select id="cashflow-account-filter"><option value="">All accounts</option></select>
    <div class="cashflow-type-filter">
      <!-- checkboxes populated by JS from Cash_Flow_Type enum -->
    </div>
    <label><input type="checkbox" id="cashflow-collapse-transfers" checked> Collapse internal transfers</label>
    <label><input type="checkbox" id="cashflow-collapse-reinvests" checked> Collapse dividend reinvests</label>
    <span class="spacer"></span>
    <span id="cashflow-period-label"></span>
  </div>
  <div id="cashflow-summary"></div>
  <div id="cashflow-table-wrap">
    <table id="cashflow-table">
      <thead>
        <tr>
          <th>Date</th><th>Type</th><th>Account</th>
          <th>Symbol</th><th>Description</th><th>Amount</th>
        </tr>
      </thead>
      <tbody></tbody>
    </table>
  </div>
</div>
```

**Key JS functions:**

```javascript
// Module state
let _cashFlowRows = [];              // last fetched batch
let _cashFlowCollapseTransfers = true;
let _cashFlowCollapseReinvests = true;

async function renderCashFlowView() {
  const bounds = resolvePeriodBounds();
  const account = document.getElementById('cashflow-account-filter').value;
  const url = `/api/cash-flows?from=${bounds.start}&to=${bounds.end}` +
              (account ? `&account=${encodeURIComponent(account)}` : '');
  const resp = await fetch(url);
  if (!resp.ok) { /* error banner */ return; }
  const body = await resp.json();
  _cashFlowRows = body.rows;
  renderCashFlowTable(_cashFlowRows);
  renderCashFlowSummary(_cashFlowRows);
}

function renderCashFlowTable(rows) {
  let visibleRows = rows;
  if (_cashFlowCollapseTransfers) {
    // Hide the row whose amount is positive in a transfer pair IF filter=all,
    // OR hide the non-matching side if filter=specific-account.
    visibleRows = collapseInternalTransferPairs(visibleRows);
  }
  if (_cashFlowCollapseReinvests) {
    visibleRows = visibleRows.filter(r => r.type !== 'REINVESTMENT' || !r.paired_flow);
  }
  // Render tbody...
}

function collapseInternalTransferPairs(rows) {
  // For each paired INTERNAL_TRANSFER: keep the NEGATIVE side as canonical "visible" row,
  // since the user typically cares about the outgoing account.
  // Exception: if account filter is active, keep the row whose account matches the filter.
  const seen = new Set();
  const out = [];
  for (const r of rows) {
    if (r.type !== 'INTERNAL_TRANSFER' || !r.paired_flow_id) { out.push(r); continue; }
    const pairKey = Math.min(r.id, r.paired_flow_id);
    if (seen.has(pairKey)) continue;
    seen.add(pairKey);
    // Keep this one; mark it as "paired" for rendering with the ⇄ icon
    r._collapsed_pair = true;
    out.push(r);
  }
  return out;
}
```

**Summary bar:**

```javascript
function renderCashFlowSummary(rows) {
  // Exclude collapsed internal-transfer pairs from net math
  let totalIn = 0, totalOut = 0, count = 0;
  for (const r of rows) {
    if (r.type === 'INTERNAL_TRANSFER' && r.paired_flow_id && _cashFlowCollapseTransfers) continue;
    if (r.type === 'REINVESTMENT' && r.paired_flow_id && _cashFlowCollapseReinvests) continue;
    if (r.amount > 0) totalIn += r.amount;
    else              totalOut += r.amount;
    count++;
  }
  const net = totalIn + totalOut;
  document.getElementById('cashflow-summary').innerHTML =
    `<span>Total In: ${_fmtDollarPnl(totalIn).html}</span>` +
    `<span>Total Out: ${_fmtDollarPnl(totalOut).html}</span>` +
    `<span>Net: ${_fmtDollarPnl(net).html}</span>` +
    `<span>Count: ${count}</span>`;
}
```

**Type badges (hex literals, per cross-device rules):**

```css
.cf-badge-deposit         { background:#dcfce7; color:#166534; }
.cf-badge-withdrawal      { background:#fee2e2; color:#991b1b; }
.cf-badge-transfer        { background:#e0e7ff; color:#3730a3; }
.cf-badge-dividend        { background:#fef9c3; color:#854d0e; }
.cf-badge-interest        { background:#ede9fe; color:#6d28d9; }
.cf-badge-fee             { background:#fee2e2; color:#991b1b; opacity: 0.75; }
.cf-badge-tax_withholding { background:#fed7aa; color:#9a3412; }
.cf-badge-reinvestment    { background:#f3f4f6; color:#6b7280; }
.cf-badge-contribution    { background:#dbeafe; color:#1e40af; }
.cf-badge-rollover        { background:#e0f2fe; color:#0c4a6e; }
.cf-badge-roth_conversion { background:#fce7f3; color:#9d174d; }
```

### 8. Day Exploration integration

Add `#day-detail-cashflows` section in the Day Exploration panel, between the symbols section and Day_Note_Panel.

```javascript
async function populateDayCashFlows(dateStr) {
  const host = document.getElementById('day-detail-cashflows');
  if (!host) return;
  try {
    const resp = await fetch(`/api/cash-flows?from=${dateStr}&to=${dateStr}`);
    if (!resp.ok) throw new Error('fetch failed');
    const { rows } = await resp.json();
    if (!rows.length) { host.style.display = 'none'; return; }
    host.style.display = '';
    host.innerHTML = '<div class="dd-section-title">Cash Flows</div>' +
      rows.map(r => `
        <div class="dd-cashflow-row">
          <span class="cf-badge-${r.type.toLowerCase()}">${r.type}</span>
          <span>${escapeHtml(r.account)}</span>
          <span class="${r.amount >= 0 ? 'pos' : 'neg'}">${_fmtDollarPnl(r.amount).html}</span>
          <span class="dd-cf-desc">${escapeHtml(r.description || '')}</span>
        </div>`).join('');
  } catch (e) {
    console.warn('day cash flows:', e);
    host.style.display = 'none';
  }
}
```

Called from `openDayDetail()` immediately after the existing symbol-card render.

### 9. View toggle + `applyFilters()` wiring

Fifth view button and hide/show logic, mirroring the existing 4-view pattern:

```javascript
// Add to existing view-toggle HTML:
// <button id="btn-cashflow-view" class="view-btn">Cash Flows</button>

document.getElementById('btn-cashflow-view').addEventListener('click', async () => {
  if (currentView === 'cashflow') return;
  currentView = 'cashflow';
  _hideAllViews();
  document.getElementById('cashflow-wrap').style.display = '';
  document.getElementById('btn-cashflow-view').classList.add('active');
  await renderCashFlowView();
});

// Extend _hideAllViews to include #cashflow-wrap and btn-cashflow-view

// Extend applyFilters() branch:
// } else if (currentView === 'cashflow') {
//   await renderCashFlowView();
```

## Data Models

### New tables

Covered in §1 (Schema migration).

### New API types

**CashFlow** (response shape):
```typescript
{
  id: number;
  date: string;                    // ISO 8601
  account: string;
  brokerage: string;
  type: 'DEPOSIT' | 'WITHDRAWAL' | 'INTERNAL_TRANSFER' | 'DIVIDEND' |
        'INTEREST' | 'REINVESTMENT' | 'FEE' | 'TAX_WITHHOLDING' |
        'CONTRIBUTION' | 'ROLLOVER' | 'ROTH_CONVERSION' | 'OTHER';
  amount: number;                  // signed
  symbol: string | null;
  description: string | null;
  counterparty_account: string | null;
  paired_flow_id: number | null;
  source_file: string;
  raw_action: string;
  paired_flow?: {                  // hydrated for frontend convenience
    id: number;
    date: string;
    account: string;
    brokerage: string;
    amount: number;
    type: string;
  } | null;
}
```

### New import_status.json fields

Extend `write_import_status()` to include:
```json
{
  "cash_flows": {
    "total_rows": 284,
    "deposits": 12,
    "withdrawals": 47,
    "transfers": 18,
    "dividends": 68,
    "interest": 14,
    "reinvestments": 68,
    "fees": 3,
    "tax_withholdings": 4,
    "contributions": 6,
    "rollovers": 2,
    "conversions": 2,
    "skipped_external": 15,
    "skipped_unknown": 0,
    "skipped_merger": 2
  }
}
```

## Error Handling

| Situation | Behavior |
|---|---|
| Unknown action string | Log to `import_log.txt`, skip row, increment `skipped_unknown`, continue |
| Malformed Amount column | Log with raw row, skip, increment `skipped_unknown` |
| Fidelity Crypto row with no matching brokerage-side partner | Insert as unpaired INTERNAL_TRANSFER, log warning |
| Unmatched `TRANSFERRED FROM/TO VS` in same batch | Insert both as unpaired, log warning (cross-batch pairing deferred to Phase 13) |
| Dividend with no matching reinvestment | Insert as DIVIDEND with paired_flow_id=NULL (common when dividend is paid in cash rather than reinvested) |
| Reinvestment with no matching dividend | Insert as REINVESTMENT with paired_flow_id=NULL (uncommon but possible) |
| Employer 401(K) plan row | Skip entirely, log one summary line at end of import |
| MERGER row | Skip, log per-row, backlog item recorded |
| Duplicate `import_hash` (same row re-imported) | Skip silently — existing pattern from trade import |
| Two genuinely-identical cash flows in same batch (e.g., two $3000 P2P deposits same day) | Occurrence-count suffix on hash (`_2`, `_3`) preserves both |
| `GET /api/cash-flows` with bad dates | HTTP 400 with error message |
| Frontend fetch fails | Error banner in Cash Flows view, "Retry" button |

## Testing Strategy

- **Manual integration test:** Re-import a real Fidelity CSV. Verify `cash_flows` counts match expectations: ~60 deposits/debits, ~18 internal transfers (paired), ~68 dividends, employer 401(k) skipped, merger skipped, zero unknowns.
- **Per-pattern smoke:** Small fixture CSVs covering each action pattern, one by one. Used to validate the registry matches what was designed.
- **Pair-detection tests:**
  - Given a transfer pair `X94 ← X93` with matching amount, assert both get paired_flow_id.
  - Given an unmatched transfer (other half not in batch), assert stored with paired_flow_id=NULL + log warning.
  - Given a dividend + reinvestment of same $ on same day same symbol, assert paired.
  - Given a dividend WITHOUT a reinvestment, assert stored unpaired.
- **Idempotency:** Import same CSV twice, assert row counts unchanged after second import.
- **Crypto pair:** The crypto-side rows from Fidelity Crypto® account use text-cue matching. Assert the pair detection handles `OTHER DEBIT transfer to Fidelity Crypto` ↔ `Transfer in from brokerage a/c`.
- **Cross-device grep:** `grep 'fill="var('` on `dashboard.html` returns zero.
- **Optional (starred):** Property-based tests for Property 1 (pair symmetry), Property 2 (zero-sum), Property 7 (idempotency).

## Migration / Rollout

- No migration step from the user's perspective. The next time they run `python import_daily.py <csv>` against a Fidelity CSV, cash flows are automatically ingested.
- Existing trade imports continue exactly as before. Zero behavior change for them.
- First import against a large historical Fidelity CSV may take several seconds longer due to the additional classification pass (still < 10s for a full year's CSV based on row counts).
- Ship as a single commit. Part A (schema + importer) and Part B (UI) can technically ship separately but there's no user-visible value from Part A alone.

## Open Questions / Known Limitations (to be documented)

- **Robinhood cash flows not supported in V1.** Robinhood CSV exports are trade-only in the current importer path; cash flows would require a similar pattern registry for the Robinhood export format.
- **TradesViz cash flows: likely N/A.** TradesViz is a journaling service; its exports are trade-only by design.
- **401(k) plan row schema.** Employer 401(k) plan account rows have different column positions; deferred.
- **Corporate actions (mergers, splits, spin-offs).** Skipped in V1.
- **Return of Capital.** Stored as DIVIDEND; proper ROC cost-basis adjustment is a tax-reporting concern.
- **ROTH conversion / rollover tax accounting.** Stored as-is; doesn't currently affect `trades.realized_pnl` (since they're cash movements, not trades) but future tax-report phase may need to distinguish.
- **Cross-batch pair retroactive linking (Req 4.4).** Deferred to Phase 13. Same-batch pairing covers ~95% of cases.
- **Manual cash-flow entry.** Deferred to Phase 13. Phase 11 is Fidelity-only via CSV re-import.
- **Account equity / TWR / IRR.** Deferred to Phase 12. The foundation landed here is what makes that math possible.
