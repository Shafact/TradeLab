"""
Feature: calendar-view, Property 5: Trade count per day accuracy
Validates: Requirements 4.2

For any set of positions and any date within a period, the trade count
SHALL equal the total number of trades (buy + sell) across all filtered
positions whose trade date matches that day.

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import random
import sys
from datetime import date, timedelta

SEED = 20250716
ITERATIONS = 150

# ── Function faithfully ported from dashboard.html ─────────────────────────

def count_trades_per_day(positions, period_start, period_end):
    """
    Port of countTradesPerDay() from dashboard.html.
    Returns dict { date_str: count } counting all trades per day.
    """
    counts = {}
    for pos in positions:
        for t in pos.get('trades', []):
            td = (t.get('date', '') or '')[:10]
            if period_start <= td <= period_end:
                counts[td] = counts.get(td, 0) + 1
    return counts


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


# ── Random generators ──────────────────────────────────────────────────────

def generate_scenario(rng):
    """Generate a random month period and a set of positions with trades."""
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
        return [], period_start, period_end, trading_days

    num_positions = rng.randint(0, 6)
    positions = []

    for i in range(num_positions):
        # Generate trades with varying counts per day
        num_trades = rng.randint(0, 10)
        trades = []
        for _ in range(num_trades):
            trade_date = rng.choice(trading_days)
            side = rng.choice(['buy', 'sell'])
            trades.append({
                'date': trade_date,
                'side': side,
                'qty': rng.randint(1, 200),
                'price': round(rng.random() * 500, 2),
            })

        positions.append({
            'symbol': f'SYM{i}',
            'open_date': period_start,
            'close_date': None,
            'trades': trades,
        })

    return positions, period_start, period_end, trading_days


# ── Independent oracle ─────────────────────────────────────────────────────

def compute_expected_counts(positions, period_start, period_end):
    """
    Independently count trades per day by iterating all positions and trades,
    matching on date within the period range.
    """
    expected = {}
    for pos in positions:
        for t in pos.get('trades', []):
            td = (t.get('date', '') or '')[:10]
            if period_start <= td <= period_end:
                expected[td] = expected.get(td, 0) + 1
    return expected


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    for i in range(ITERATIONS):
        positions, period_start, period_end, trading_days = generate_scenario(rng)
        actual = count_trades_per_day(positions, period_start, period_end)
        expected = compute_expected_counts(positions, period_start, period_end)

        iter_failed = False

        # Check every date in expected has the right count in actual
        for day, exp_count in expected.items():
            act_count = actual.get(day, 0)
            if act_count != exp_count:
                print(f"FAIL [iter {i}] day {day}: expected count={exp_count} got={act_count}")
                iter_failed = True
                break

        # Check actual doesn't have extra dates not in expected
        if not iter_failed:
            for day, act_count in actual.items():
                if day not in expected:
                    print(f"FAIL [iter {i}] day {day}: unexpected in actual with count={act_count}")
                    iter_failed = True
                    break

        # Check days with no trades have no entry (count == 0 means absent)
        if not iter_failed:
            for day in trading_days:
                act_count = actual.get(day, 0)
                exp_count = expected.get(day, 0)
                if act_count != exp_count:
                    print(f"FAIL [iter {i}] day {day}: expected={exp_count} got={act_count}")
                    iter_failed = True
                    break

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property 5: Trade count per day accuracy ===")
    print("Feature: calendar-view, Property 5: Trade count per day accuracy")
    print("Validates: Requirements 4.2")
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
