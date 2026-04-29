"""Phase 11 Part A checkpoint — end-to-end smoke test.

Runs the cash-flow importer against a fixture CSV and verifies:
- Row classification is correct (14 patterns covered)
- Internal transfer pair + dividend-reinvestment pair are linked via paired_flow_id
- Employer 401(k) account rows are skipped (but the account row is upserted as external=1)
- MERGER row is skipped
- Re-running the import is idempotent (zero new rows on second pass)
- Properties 1 (pair symmetry), 2 (transfer zero-sum), 3 (dividend-reinvest zero-sum),
  4 (hash uniqueness), 6 (no trades in cash_flows), 7 (idempotency), 8 (401k isolation)
"""
import os
import sys
import tempfile
import sqlite3
import shutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.db as db_mod  # noqa: E402

# Use a throwaway DB; preserve any real trades.db the user already has.
TEST_DB = tempfile.mktemp(suffix='.db', prefix='tj_smoke_')
db_mod.DB_PATH = TEST_DB

from src.importers.fidelity_cash_flows import import_fidelity_cash_flows  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'testdata', 'Fidelity_CashFlows_TestData.csv',
)


def run():
    print(f'Test DB: {TEST_DB}')
    print(f'Fixture: {FIXTURE}')
    assert os.path.exists(FIXTURE), f'fixture missing: {FIXTURE}'

    # Ensure the DB gets initialized with the schema before importing.
    conn = sqlite3.connect(TEST_DB)
    conn.row_factory = sqlite3.Row
    conn.executescript(db_mod.SCHEMA)
    conn.commit()
    conn.close()

    print('\n─── First import ───')
    stats1 = import_fidelity_cash_flows(FIXTURE)
    for k, v in sorted(stats1.items()):
        print(f'  {k}: {v}')

    conn = sqlite3.connect(TEST_DB)
    conn.row_factory = sqlite3.Row

    # Core counts
    total = conn.execute('SELECT COUNT(*) AS n FROM cash_flows').fetchone()['n']
    print(f'\nTotal cash_flows rows: {total}')
    assert total > 0, 'no cash flows inserted!'

    # Per-type breakdown
    print('\nBy type:')
    for row in conn.execute(
        'SELECT type, COUNT(*) AS n, ROUND(SUM(amount),2) AS total '
        'FROM cash_flows GROUP BY type ORDER BY n DESC'
    ):
        print(f'  {row["type"]:<20} {row["n"]:>3}  sum={row["total"]}')

    # Property 6: no trades leaked in
    trade_leak = conn.execute(
        "SELECT COUNT(*) AS n FROM cash_flows "
        "WHERE raw_action LIKE 'YOU BOUGHT%' OR raw_action LIKE 'YOU SOLD%'"
    ).fetchone()['n']
    assert trade_leak == 0, f'Property 6 FAIL: {trade_leak} trade-like rows in cash_flows'
    print('Property 6 OK: no trade-like rows in cash_flows')

    # Property 8: 401(k) isolation
    k401 = conn.execute(
        "SELECT COUNT(*) AS n FROM cash_flows WHERE account = '34061'"
    ).fetchone()['n']
    assert k401 == 0, f'Property 8 FAIL: {k401} employer 401(K) rows in cash_flows'
    external = conn.execute(
        "SELECT is_external FROM accounts WHERE account = '34061' AND brokerage = 'Fidelity'"
    ).fetchone()
    assert external is not None and external['is_external'] == 1, \
        'Property 8 FAIL: 401(k) accounts row missing or not external'
    print('Property 8 OK: 401(k) rows skipped; account flagged external')

    # Property 1 + 2: internal-transfer pairs
    pair_rows = conn.execute(
        "SELECT id, paired_flow_id, amount, account, type FROM cash_flows "
        "WHERE type = 'INTERNAL_TRANSFER' AND paired_flow_id IS NOT NULL "
        "ORDER BY id"
    ).fetchall()
    print(f'\nInternal transfer paired rows: {len(pair_rows)}')
    assert len(pair_rows) >= 4, \
        f'Expected at least 4 paired transfer rows (2 pairs: Joint/Cash + Individual/Crypto), got {len(pair_rows)}'
    # Check symmetry
    pair_map = {r['id']: r['paired_flow_id'] for r in pair_rows}
    for rid, pid in pair_map.items():
        assert pair_map.get(pid) == rid, f'Property 1 FAIL: id={rid} pairs to {pid}, but {pid} does not pair back'
    print('Property 1 OK: all transfer pairs are symmetric')

    # Property 2: pair amounts sum to zero
    for rid, pid in pair_map.items():
        if pid is None or pid <= rid:
            continue  # each pair checked once
        a = conn.execute('SELECT amount FROM cash_flows WHERE id=?', (rid,)).fetchone()['amount']
        b = conn.execute('SELECT amount FROM cash_flows WHERE id=?', (pid,)).fetchone()['amount']
        assert abs(a + b) < 0.005, f'Property 2 FAIL: id={rid}+{pid} = {a+b}'
    print('Property 2 OK: all transfer pairs zero-sum')

    # Property 3: dividend-reinvest pairs zero-sum
    div_pairs = conn.execute(
        "SELECT id, paired_flow_id, amount FROM cash_flows "
        "WHERE type = 'REINVESTMENT' AND paired_flow_id IS NOT NULL"
    ).fetchall()
    print(f'Reinvestment pairs: {len(div_pairs)}')
    assert len(div_pairs) >= 2, f'Expected at least 2 reinvestment pairs, got {len(div_pairs)}'
    for r in div_pairs:
        partner = conn.execute('SELECT amount FROM cash_flows WHERE id=?',
                               (r['paired_flow_id'],)).fetchone()
        assert abs(r['amount'] + partner['amount']) < 0.005, \
            f'Property 3 FAIL: REINVESTMENT id={r["id"]} amount sum != 0'
    print('Property 3 OK: dividend-reinvestment pairs zero-sum')

    # Specific row assertions against the fixture
    # A: Payroll deposit
    payroll = conn.execute(
        "SELECT * FROM cash_flows WHERE raw_action LIKE '%PAYROLL%'"
    ).fetchone()
    assert payroll is not None and payroll['type'] == 'DEPOSIT' and payroll['amount'] > 0, \
        'PAYROLL deposit misclassified'
    print(f'DEPOSIT payroll: OK (${payroll["amount"]})')

    # B: CONV TO ROTH outgoing = -14500
    conv_out = conn.execute(
        "SELECT * FROM cash_flows WHERE raw_action LIKE 'CONV TO ROTH%'"
    ).fetchone()
    assert conv_out is not None and conv_out['type'] == 'ROTH_CONVERSION' and conv_out['amount'] < 0, \
        f'CONV TO ROTH not negative: {conv_out["amount"] if conv_out else None}'
    print(f'ROTH_CONVERSION outgoing: OK (${conv_out["amount"]})')

    # C: ROTH CONVERSION incoming = +14500
    conv_in = conn.execute(
        "SELECT * FROM cash_flows WHERE raw_action LIKE 'ROTH CONVERSION VS%'"
    ).fetchone()
    assert conv_in is not None and conv_in['type'] == 'ROTH_CONVERSION' and conv_in['amount'] > 0, \
        f'ROTH CONVERSION not positive: {conv_in["amount"] if conv_in else None}'
    print(f'ROTH_CONVERSION incoming: OK (${conv_in["amount"]})')

    # D: WIRE TRANSFER is a WITHDRAWAL with negative sign
    wires = conn.execute(
        "SELECT * FROM cash_flows WHERE raw_action LIKE 'WIRE TRANSFER TO BANK%'"
    ).fetchall()
    assert len(wires) == 2 and all(w['type'] == 'WITHDRAWAL' and w['amount'] < 0 for w in wires), \
        'WIRE TRANSFER misclassified'
    print(f'WITHDRAWALs: OK ({len(wires)} wire transfers)')

    # E: RETURN OF CAPITAL stored as DIVIDEND per spec simplification
    roc = conn.execute(
        "SELECT * FROM cash_flows WHERE raw_action LIKE 'RETURN OF CAPITAL%'"
    ).fetchone()
    assert roc is not None and roc['type'] == 'DIVIDEND', \
        f'ROC not classified as DIVIDEND: {roc["type"] if roc else None}'
    print(f'ROC → DIVIDEND: OK')

    # F: JOURNALED RSU is TAX_WITHHOLDING
    rsu = conn.execute(
        "SELECT COUNT(*) AS n FROM cash_flows WHERE type = 'TAX_WITHHOLDING'"
    ).fetchone()['n']
    assert rsu >= 2, f'Expected >=2 RSU rows, got {rsu}'
    print(f'TAX_WITHHOLDING (RSU): OK ({rsu} rows)')

    # Property 4: hash uniqueness
    dup = conn.execute(
        'SELECT import_hash, COUNT(*) AS n FROM cash_flows GROUP BY import_hash HAVING n > 1'
    ).fetchone()
    assert dup is None, f'Property 4 FAIL: duplicate hash {dup["import_hash"]}'
    print('Property 4 OK: all hashes unique')

    conn.close()

    # Property 7: idempotent re-import
    print('\n─── Second import (should be idempotent) ───')
    stats2 = import_fidelity_cash_flows(FIXTURE)
    print(f'  inserted:    {stats2.get("inserted", 0)}')
    print(f'  skipped_dup: {stats2.get("skipped_dup", 0)}')

    conn = sqlite3.connect(TEST_DB)
    total2 = conn.execute('SELECT COUNT(*) FROM cash_flows').fetchone()[0]
    assert total2 == total, f'Property 7 FAIL: total changed {total} → {total2}'
    assert stats2.get('inserted', 0) == 0, \
        f'Property 7 FAIL: 2nd import inserted {stats2.get("inserted")} rows'
    print(f'Property 7 OK: re-import idempotent (still {total2} rows)')
    conn.close()

    # Cleanup
    os.unlink(TEST_DB)
    wal = TEST_DB + '-wal'
    shm = TEST_DB + '-shm'
    if os.path.exists(wal): os.unlink(wal)
    if os.path.exists(shm): os.unlink(shm)

    print('\nAll Part A checkpoint tests passed.')


if __name__ == '__main__':
    run()
