"""
Feature: calendar-view, Property 6: Day detail data filtering
Validates: Requirements 5.3, 5.4

For any set of positions and any selected date, the Day Detail panel SHALL
list exactly those trades whose trade.date (truncated to YYYY-MM-DD) equals
the selected date, and SHALL list as "held positions" exactly those positions
where open_date <= selectedDate AND (close_date IS NULL OR close_date >= selectedDate)
that have zero trades on the selected date.

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import random
import sys
from datetime import date, timedelta

SEED = 20250717
ITERATIONS = 150

# ── Functions faithfully ported from dashboard.html openDayDetail() ────────

def get_trading_days_in_range(start: str, end: str) -> list[str]:
    """Returns list of YYYY-MM-DD strings for weekdays (Mon-Fri) in [start, end]."""
    result = []
    d = date.fromisoformat(start)
    end_d = date.fromisoformat(end)
    while d <= end_d:
        if d.weekday() < 5:
            result.append(d.isoformat())
        d += timedelta(days=1)
    return result


def get_day_detail_trades(positions, date_str):
    """
    Port of trade filtering from openDayDetail() in dashboard.html.
    Returns list of trades whose date (truncated to YYYY-MM-DD) matches date_str.
    """
    trades = []
    for pos in positions:
        for t in pos.get('trades', []):
            td = (t.get('date', '') or '')[:10]
            if td == date_str:
                trades.append({**t, 'symbol': pos.get('symbol', '')})
    return trades


def get_day_detail_held_positions(positions, date_str):
    """
    Port of held-position filtering from openDayDetail() in dashboard.html.
    Returns positions where:
      - open_date <= date_str
      - (close_date is NULL or close_date >= date_str)
      - No trades on date_str for that position
    """
    held = []
    for pos in positions:
        od = (pos.get('open_date', '') or '')[:10]
        cd = (pos.get('close_date', '') or '')[:10]
        if od <= date_str and (not cd or cd >= date_str):
            # Check no trades on this date for this position
            has_trade = False
            for t in pos.get('trades', []):
                td = (t.get('date', '') or '')[:10]
                if td == date_str:
                    has_trade = True
                    break
            if not has_trade:
                held.append(pos)
    return held


# ── Random generators ──────────────────────────────────────────────────────

def generate_scenario(rng):
    """
    Generate a random month period and a set of positions with trades
    spanning multiple days. Returns positions, period bounds, trading days,
    and a randomly selected date to query.
    """
    year = rng.randint(2020, 2025)
    month = rng.randint(1, 12)
    if month == 12:
        last_day = 31
    else:
        last_day = (date(year, month + 1, 1) - timedelta(days=1)).day
    period_start = date(year, month, 1).isoformat()
    period_end = date(year, month, last_day).isoformat()
    trading_days = get_trading_days_in_range(period_start, period_end)

    if not trading_days:
        return [], period_start, period_end, trading_days, None

    num_positions = rng.randint(0, 6)
    positions = []

    for i in range(num_positions):
        # open_date: before or within the period
        open_offset = rng.randint(-30, len(trading_days) - 1)
        if open_offset < 0:
            open_date = (date.fromisoformat(period_start) + timedelta(days=open_offset)).isoformat()
        else:
            idx = min(open_offset, len(trading_days) - 1)
            open_date = trading_days[idx]

        # close_date: within period, after period, or None (still open)
        close_choice = rng.randint(0, 2)
        close_date = None
        if close_choice == 0:
            close_idx = rng.randint(0, len(trading_days) - 1)
            candidate = trading_days[close_idx]
            if candidate >= open_date:
                close_date = candidate
            else:
                close_date = (date.fromisoformat(period_end) + timedelta(days=rng.randint(1, 30))).isoformat()
        elif close_choice == 1:
            close_date = (date.fromisoformat(period_end) + timedelta(days=rng.randint(1, 60))).isoformat()
        # close_choice == 2 → None (still open)

        # Generate trades spanning multiple days
        num_trades = rng.randint(0, 8)
        trades = []
        for _ in range(num_trades):
            trade_date = rng.choice(trading_days)
            side = rng.choice(['buy', 'sell'])
            trades.append({
                'date': trade_date,
                'side': side,
                'qty': rng.randint(1, 100),
                'price': round(rng.random() * 500, 2),
                'realized_pnl': round((rng.random() - 0.5) * 1000, 2) if side == 'sell' else 0,
            })

        positions.append({
            'symbol': f'SYM{i}',
            'open_date': open_date,
            'close_date': close_date,
            'remaining_qty': rng.randint(1, 500),
            'trades': trades,
        })

    # Pick a random date to query — sometimes a trading day, sometimes not
    if rng.random() < 0.85:
        selected_date = rng.choice(trading_days)
    else:
        # Pick any date in the month (could be weekend)
        day_num = rng.randint(1, last_day)
        selected_date = date(year, month, day_num).isoformat()

    return positions, period_start, period_end, trading_days, selected_date


# ── Independent oracle ─────────────────────────────────────────────────────

def compute_expected_trades(positions, date_str):
    """
    Independently compute which trades should appear for a given date.
    A trade appears iff its date (truncated to 10 chars) equals date_str.
    """
    expected = []
    for pos in positions:
        for t in pos.get('trades', []):
            td = (t.get('date', '') or '')[:10]
            if td == date_str:
                expected.append({**t, 'symbol': pos.get('symbol', '')})
    return expected


def compute_expected_held(positions, date_str):
    """
    Independently compute which positions should appear as "held" for a date.
    A position is held iff:
      - open_date <= date_str
      - close_date is None/empty OR close_date >= date_str
      - The position has NO trades on date_str
    """
    held = []
    for pos in positions:
        od = (pos.get('open_date', '') or '')[:10]
        cd = (pos.get('close_date', '') or '')[:10]

        # Check date range
        if not (od <= date_str and (not cd or cd >= date_str)):
            continue

        # Check no trades on this date
        has_trade_on_date = any(
            (t.get('date', '') or '')[:10] == date_str
            for t in pos.get('trades', [])
        )
        if has_trade_on_date:
            continue

        held.append(pos)
    return held


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    for i in range(ITERATIONS):
        positions, period_start, period_end, trading_days, selected_date = generate_scenario(rng)

        if selected_date is None:
            # No trading days in this month — skip
            passed += 1
            continue

        # ── Trades filtering ──
        actual_trades = get_day_detail_trades(positions, selected_date)
        expected_trades = compute_expected_trades(positions, selected_date)

        iter_failed = False

        # Verify trade count matches
        if len(actual_trades) != len(expected_trades):
            print(f"FAIL [iter {i}] date {selected_date}: "
                  f"trade count expected={len(expected_trades)} got={len(actual_trades)}")
            iter_failed = True

        # Verify each expected trade is present (order-independent comparison)
        if not iter_failed:
            # Compare as sorted lists of (symbol, date, side, qty, price)
            def trade_key(t):
                return (t.get('symbol', ''), (t.get('date', '') or '')[:10],
                        t.get('side', ''), t.get('qty', 0), t.get('price', 0))

            actual_sorted = sorted(trade_key(t) for t in actual_trades)
            expected_sorted = sorted(trade_key(t) for t in expected_trades)

            if actual_sorted != expected_sorted:
                print(f"FAIL [iter {i}] date {selected_date}: "
                      f"trade details mismatch\n"
                      f"  expected: {expected_sorted}\n"
                      f"  actual:   {actual_sorted}")
                iter_failed = True

        # Verify all trades have the correct date
        if not iter_failed:
            for t in actual_trades:
                td = (t.get('date', '') or '')[:10]
                if td != selected_date:
                    print(f"FAIL [iter {i}] date {selected_date}: "
                          f"trade has wrong date {td}")
                    iter_failed = True
                    break

        # ── Held positions filtering ──
        actual_held = get_day_detail_held_positions(positions, selected_date)
        expected_held = compute_expected_held(positions, selected_date)

        if not iter_failed:
            # Compare by symbol (unique per position in our generator)
            actual_symbols = sorted(p.get('symbol', '') for p in actual_held)
            expected_symbols = sorted(p.get('symbol', '') for p in expected_held)

            if actual_symbols != expected_symbols:
                print(f"FAIL [iter {i}] date {selected_date}: "
                      f"held positions mismatch\n"
                      f"  expected symbols: {expected_symbols}\n"
                      f"  actual symbols:   {actual_symbols}")
                iter_failed = True

        # Verify held positions satisfy the constraints
        if not iter_failed:
            for pos in actual_held:
                od = (pos.get('open_date', '') or '')[:10]
                cd = (pos.get('close_date', '') or '')[:10]
                sym = pos.get('symbol', '')

                # Must be open on selected_date
                if not (od <= selected_date):
                    print(f"FAIL [iter {i}] date {selected_date}: "
                          f"held {sym} open_date={od} is after selected date")
                    iter_failed = True
                    break

                if cd and cd < selected_date:
                    print(f"FAIL [iter {i}] date {selected_date}: "
                          f"held {sym} close_date={cd} is before selected date")
                    iter_failed = True
                    break

                # Must have no trades on selected_date
                for t in pos.get('trades', []):
                    td = (t.get('date', '') or '')[:10]
                    if td == selected_date:
                        print(f"FAIL [iter {i}] date {selected_date}: "
                              f"held {sym} has a trade on the selected date")
                        iter_failed = True
                        break
                if iter_failed:
                    break

        # ── Mutual exclusion: a position with trades should NOT be in held ──
        if not iter_failed:
            traded_symbols = set(t.get('symbol', '') for t in actual_trades)
            held_symbols = set(p.get('symbol', '') for p in actual_held)
            overlap = traded_symbols & held_symbols
            if overlap:
                print(f"FAIL [iter {i}] date {selected_date}: "
                      f"symbols in both trades and held: {overlap}")
                iter_failed = True

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property 6: Day detail data filtering ===")
    print("Feature: calendar-view, Property 6: Day detail data filtering")
    print("Validates: Requirements 5.3, 5.4")
    print(f"Iterations: {ITERATIONS} (seed: {SEED})")
    print(f"Passed: {passed}, Failed: {failed}")

    if failed > 0:
        print("RESULT: FAIL")
        sys.exit(1)
    else:
        print("RESULT: PASS")
        sys.exit(0)


if __name__ == '__main__':
    main()
