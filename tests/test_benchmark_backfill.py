"""
Feature: benchmark-comparison, Task 4: Backfill integration tests
Validates: Requirements 2.1, 2.6, 2.7, 10.4, 10.5

Covers:
  T1. backfill_all() adds the benchmark symbol (SPY) to daily_prices for every
      weekday in [earliest_open, today], with no other symbols in the DB.
  T2. A second invocation of backfill_all() is idempotent — no additional rows
      and no additional Yahoo calls for the benchmark.
  T3. A Yahoo fetch error on SPY does NOT abort the rest of the import — the
      backfill routine logs "ERROR backfilling SPY" and still persists prices
      for the other symbols.
  T4. TJ_BENCHMARK_SYMBOL override (set by patching module attribute) causes
      backfill_all() to cache the alternate benchmark alongside any existing
      history.
  T5. The default module-level BENCHMARK_SYMBOL is 'SPY' and normalized to
      uppercase with whitespace stripped.

Uses stdlib unittest only (no pytest, no external deps). The real trades.db
is never touched — each test creates a fresh temp-file SQLite DB, points
backfill_prices.DB_PATH at it, and cleans up in tearDown. fetch_prices_from_yahoo
is monkey-patched with a deterministic weekday series; tearDown restores it.

Run:
    python tests/test_benchmark_backfill.py
or
    python -m unittest tests.test_benchmark_backfill
"""

import io
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta

# Put project root on sys.path so we can import backfill_prices without a
# package wrapper. Matches the pattern used by other tests in this suite.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import backfill_prices  # noqa: E402


# Schema mirrors `src/db.py` — reproduced verbatim so importing `src.db` (which
# touches the real trades.db) isn't needed just to seed a temp fixture.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS positions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol          TEXT NOT NULL,
    account         TEXT DEFAULT 'default',
    brokerage       TEXT DEFAULT 'Manual',
    asset_type      TEXT DEFAULT 'stock',
    underlying      TEXT,
    spread_id       TEXT,
    open_date       TEXT,
    close_date      TEXT,
    status          TEXT DEFAULT 'open',
    direction       TEXT DEFAULT 'long',
    total_buy_qty   REAL DEFAULT 0,
    total_sell_qty  REAL DEFAULT 0,
    remaining_qty   REAL DEFAULT 0,
    avg_buy_price   REAL,
    avg_sell_price  REAL,
    buy_cost_basis  REAL DEFAULT 0,
    sell_cost_basis REAL DEFAULT 0,
    realized_pnl    REAL DEFAULT 0,
    total_commission REAL DEFAULT 0,
    total_fees      REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS daily_prices (
    symbol      TEXT NOT NULL,
    date        TEXT NOT NULL,
    close_price REAL NOT NULL,
    fetched_at  TEXT DEFAULT (datetime('now')),
    UNIQUE(symbol, date)
);
"""


def weekdays_in_range(from_date, to_date):
    """Local helper — same logic as backfill_prices.weekdays_in_range."""
    result = []
    dt = datetime.strptime(from_date, '%Y-%m-%d')
    end = datetime.strptime(to_date, '%Y-%m-%d')
    while dt <= end:
        if dt.weekday() < 5:
            result.append(dt.strftime('%Y-%m-%d'))
        dt += timedelta(days=1)
    return result


def _seed_position(conn, symbol, open_date, close_date=None):
    """Insert a minimal positions row — only columns the backfill reads."""
    status = 'closed' if close_date else 'open'
    conn.execute(
        "INSERT INTO positions (symbol, open_date, close_date, status) "
        "VALUES (?, ?, ?, ?)",
        (symbol, open_date, close_date, status),
    )
    conn.commit()


class BackfillBenchmarkTest(unittest.TestCase):
    """Integration tests for `_ensure_benchmark_in_ranges` + `backfill_all`."""

    def setUp(self):
        # Fresh temp sqlite file per test — avoids any interaction with the
        # real `trades.db`. `delete=False` is required so backfill_prices can
        # reopen it via its own sqlite3.connect(DB_PATH) call.
        fd, self._db_path = tempfile.mkstemp(suffix='.db', prefix='test_benchmark_')
        os.close(fd)
        conn = sqlite3.connect(self._db_path)
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        conn.close()

        # Point backfill_prices at the temp DB for the duration of this test.
        self._orig_db_path = backfill_prices.DB_PATH
        backfill_prices.DB_PATH = self._db_path

        # Deterministic offline stand-in for the Yahoo fetcher. Generates a
        # weekday close series 100.0, 100.1, 100.2, … so assertions on counts
        # and values are trivial.
        self._fetch_call_count = 0
        self._orig_fetch = backfill_prices.fetch_prices_from_yahoo

        def fake_fetch(symbol, from_date, to_date):
            self._fetch_call_count += 1
            dates = weekdays_in_range(from_date, to_date)
            return [(d, 100.0 + i * 0.1) for i, d in enumerate(dates)]

        backfill_prices.fetch_prices_from_yahoo = fake_fetch

        # Remember the benchmark symbol so tearDown can restore after T4.
        self._orig_benchmark_symbol = backfill_prices.BENCHMARK_SYMBOL

    def tearDown(self):
        backfill_prices.fetch_prices_from_yahoo = self._orig_fetch
        backfill_prices.DB_PATH = self._orig_db_path
        backfill_prices.BENCHMARK_SYMBOL = self._orig_benchmark_symbol
        try:
            os.unlink(self._db_path)
        except OSError:
            pass

    # ── Helpers ─────────────────────────────────────────────────────────

    def _count_rows(self, symbol):
        conn = sqlite3.connect(self._db_path)
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM daily_prices WHERE symbol=?",
                (symbol,),
            ).fetchone()
            return row[0] if row else 0
        finally:
            conn.close()

    def _dates_for(self, symbol):
        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                "SELECT date FROM daily_prices WHERE symbol=? ORDER BY date",
                (symbol,),
            ).fetchall()
            return [r[0] for r in rows]
        finally:
            conn.close()

    # ── T1 ──────────────────────────────────────────────────────────────

    def test_backfill_adds_benchmark(self):
        """Requirement 2.1, 2.6 — benchmark is populated on first run."""
        conn = sqlite3.connect(self._db_path)
        _seed_position(conn, 'AAPL', '2024-01-15', '2024-02-15')
        _seed_position(conn, 'MSFT', '2024-01-20', None)
        conn.close()

        earliest = '2024-01-15'
        today = datetime.now().strftime('%Y-%m-%d')

        buf = io.StringIO()
        with redirect_stdout(buf):
            backfill_prices.backfill_all(quiet=True)

        spy_dates = self._dates_for('SPY')
        expected = weekdays_in_range(earliest, today)
        # The benchmark range backfilled covers [earliest, today]. The test
        # asserts every weekday in that window is present — the fetcher also
        # returns rows for the 7-day "reference" pre-window so total rows may
        # be larger than expected; we only require superset behavior here
        # (matches Property 8 of the design doc).
        self.assertTrue(
            set(expected).issubset(set(spy_dates)),
            f"SPY missing {set(expected) - set(spy_dates)} expected weekdays",
        )
        # Sanity: AAPL and MSFT were also backfilled.
        self.assertGreater(self._count_rows('AAPL'), 0)
        self.assertGreater(self._count_rows('MSFT'), 0)

    # ── T2 ──────────────────────────────────────────────────────────────

    def test_backfill_is_idempotent(self):
        """Requirement 2.7 — a second run does not refetch cached rows."""
        conn = sqlite3.connect(self._db_path)
        _seed_position(conn, 'AAPL', '2024-06-03', '2024-06-28')
        conn.close()

        buf = io.StringIO()
        with redirect_stdout(buf):
            backfill_prices.backfill_all(quiet=True)

        first_spy = self._count_rows('SPY')
        first_calls = self._fetch_call_count
        self.assertGreater(first_spy, 0)

        # Second run — every cached date is a noop. `backfill_symbol` skips
        # the fetch entirely when the `missing` list is empty, so the fetcher
        # should not be called at all on the second pass.
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            backfill_prices.backfill_all(quiet=True)

        second_spy = self._count_rows('SPY')
        self.assertEqual(first_spy, second_spy, "SPY row count changed on re-run")
        self.assertEqual(
            self._fetch_call_count, first_calls,
            "fetch_prices_from_yahoo was called on the idempotent second run",
        )

    # ── T3 ──────────────────────────────────────────────────────────────

    def test_benchmark_fetch_error_does_not_abort_import(self):
        """Requirement 2.5, 10.5 — SPY fetch error is logged and swallowed."""
        conn = sqlite3.connect(self._db_path)
        _seed_position(conn, 'AAPL', '2024-06-03', '2024-06-28')
        _seed_position(conn, 'MSFT', '2024-06-03', '2024-06-28')
        conn.close()

        # Replace the fetcher with a symbol-aware version that raises on SPY.
        def erroring_fetch(symbol, from_date, to_date):
            if symbol == 'SPY':
                raise RuntimeError('Yahoo down')
            dates = weekdays_in_range(from_date, to_date)
            return [(d, 200.0 + i * 0.1) for i, d in enumerate(dates)]

        backfill_prices.fetch_prices_from_yahoo = erroring_fetch

        buf = io.StringIO()
        with redirect_stdout(buf):
            backfill_prices.backfill_all(quiet=True)
        log = buf.getvalue()

        self.assertIn(
            'ERROR', log,
            'expected an ERROR log line when SPY fetch raises',
        )
        self.assertIn('SPY', log, 'expected the error log line to mention SPY')

        # The other two symbols must have been persisted regardless.
        self.assertGreater(self._count_rows('AAPL'), 0,
                           "AAPL backfill aborted after SPY failure")
        self.assertGreater(self._count_rows('MSFT'), 0,
                           "MSFT backfill aborted after SPY failure")
        # SPY row count stays at zero since every chunk fetch raised.
        self.assertEqual(self._count_rows('SPY'), 0)

    # ── T4 ──────────────────────────────────────────────────────────────

    def test_benchmark_symbol_env_override(self):
        """Requirement 10.4 — overriding the module constant to QQQ caches QQQ."""
        backfill_prices.BENCHMARK_SYMBOL = 'QQQ'

        conn = sqlite3.connect(self._db_path)
        _seed_position(conn, 'AAPL', '2024-08-05', '2024-08-20')
        conn.close()

        buf = io.StringIO()
        with redirect_stdout(buf):
            backfill_prices.backfill_all(quiet=True)

        self.assertGreater(self._count_rows('QQQ'), 0,
                           'QQQ benchmark was not backfilled after override')
        # SPY was not part of the traded set and the override removes it from
        # the benchmark slot, so daily_prices should not contain any SPY rows.
        self.assertEqual(self._count_rows('SPY'), 0,
                         'SPY rows appeared despite QQQ override')

    # ── T5 ──────────────────────────────────────────────────────────────

    def test_benchmark_symbol_default_is_spy_normalized(self):
        """Requirement 1.1, 1.3 — default symbol is 'SPY', uppercase, trimmed."""
        # `backfill_prices.BENCHMARK_SYMBOL` is resolved at import time with
        # `.strip().upper() or 'SPY'`. When no env override is set, the value
        # must be exactly the string 'SPY'.
        sym = self._orig_benchmark_symbol
        self.assertEqual(sym, sym.strip().upper(),
                         'BENCHMARK_SYMBOL should be pre-trimmed and upper-cased')
        # In the normal test environment no TJ_BENCHMARK_SYMBOL is set, so the
        # default falls through to SPY.
        if not os.environ.get('TJ_BENCHMARK_SYMBOL'):
            self.assertEqual(sym, 'SPY')


if __name__ == '__main__':
    unittest.main(verbosity=2)
