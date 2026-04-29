#!/usr/bin/env python3
"""
import_daily.py — Auto-detect CSV format and import into trades.db.

Usage:
    python import_daily.py [--auto] <csv_path>
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import src.importers.common as _common
from src.db import get_conn, rebuild_positions, generate_data_js
from src.importers.detect import sniff_format
from src.importers.fidelity import import_fidelity, import_fidelity_all
from src.importers.fidelity_cash_flows import import_fidelity_cash_flows
from src.importers.robinhood import import_robinhood
from src.importers.robinhood_cash_flows import import_robinhood_cash_flows
from src.importers.manual import import_manual_csv
from src.importers.common import apply_pending_edits, _stamp_last_imported, stamp_cash_flow_stats
from backfill_prices import backfill_all


def import_file(csv_path):
    fmt, headers = sniff_format(csv_path)
    print(f'  Format detected: {fmt}')

    if fmt == 'fidelity':
        n, s = import_fidelity(csv_path)
    elif fmt == 'fidelity_all':
        n, s = import_fidelity_all(csv_path)
    elif fmt == 'robinhood':
        n, s = import_robinhood(csv_path)
    elif fmt == 'manual':
        n, s = import_manual_csv(csv_path)
    else:
        print(f'  Unsupported CSV format (headers: {headers[:6]}).')
        print('  Supported formats: Fidelity (single-account + all-accounts), Robinhood,')
        print('  Manual template (testdata/Manual_Template.csv).')
        sys.exit(2)

    # Phase 11: ingest cash flows from Fidelity CSVs. Trade import ran above,
    # so this pass only sees rows the trade importer rejected (non-trade rows).
    # Phase 13: same treatment for Robinhood CSVs.
    cf_stats = None
    if fmt in ('fidelity', 'fidelity_all'):
        cf_stats = import_fidelity_cash_flows(csv_path)
        print(f'  Cash flows: {cf_stats.get("inserted", 0)} inserted, '
              f'{cf_stats.get("skipped_dup", 0)} skipped (dup), '
              f'{cf_stats.get("skipped_unknown", 0)} unknown')
    elif fmt == 'robinhood':
        cf_stats = import_robinhood_cash_flows(csv_path)
        print(f'  Cash flows: {cf_stats.get("inserted", 0)} inserted, '
              f'{cf_stats.get("skipped_dup", 0)} skipped (dup), '
              f'{cf_stats.get("skipped_unknown", 0)} unknown')

    conn = get_conn()
    _stamp_last_imported(conn, fmt)
    apply_pending_edits(conn)
    # Phase 11: skip the expensive rebuild when nothing new was added.
    # Cash-flow-only re-imports (re-running against an already-imported CSV)
    # don't need a position rebuild since positions depend on trades only.
    if n > 0:
        rebuild_positions(conn)
        generate_data_js(conn)
    else:
        print('  Positions: skipped rebuild (no new trades)')
    conn.close()

    # Write cash-flow stats to import_status.json (after generate_data_js so we
    # don't race the status file it wrote).
    if cf_stats is not None:
        stamp_cash_flow_stats(cf_stats)

    # Backfill historical prices for all symbols (only fetches missing dates)
    backfill_all()

    return n, s


if __name__ == '__main__':
    args = sys.argv[1:]

    if '--auto' in args:
        _common.AUTO_SKIP_DUPES = True
        args = [a for a in args if a != '--auto']

    if not args:
        print('Usage: python import_daily.py [--auto] <csv_path>')
        sys.exit(1)

    path = args[0]
    if not os.path.exists(path):
        print(f'Error: file not found: {path}')
        sys.exit(1)

    print(f'Importing: {path}')
    inserted, skipped = import_file(path)
    print(f'Done — inserted: {inserted}, skipped: {skipped}')
    print('Open http://localhost:8765 to view dashboard.')
