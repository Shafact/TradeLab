"""
Feature: calendar-view, Property 9: Monthly summary equals sum of daily deltas
Validates: Requirements 10.1, 10.2

For any set of daily P&L deltas within a displayed month, the monthly summary
total P&L SHALL equal the sum of all individual daily delta values for trading
days in that month.

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import math
import random
import sys
from datetime import date, timedelta

SEED = 20250718
ITERATIONS = 150
FLOAT_TOL = 1e-9


# ── Helper: get trading days (weekdays) in a date range ────────────────────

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


# ── Monthly summary logic ported from dashboard.html renderCalendar() ──────

def compute_monthly_pnl(deltas: list[dict]) -> float:
    """
    Port of the monthly P&L summation from dashboard.html:
        let monthlyPnl = 0;
        for (const d of deltas) monthlyPnl += (d.delta || 0);
    """
    monthly_pnl = 0.0
    for d in deltas:
        monthly_pnl += (d.get('delta') or 0)
    return monthly_pnl


# ── Independent oracle ─────────────────────────────────────────────────────

def expected_monthly_pnl(deltas: list[dict]) -> float:
    """Independently sum all delta values from the daily delta objects."""
    return sum(d.get('delta', 0) for d in deltas if d.get('delta') is not None)


# ── Random generators ──────────────────────────────────────────────────────

def generate_delta_value(rng: random.Random) -> float:
    """Generate a random delta value from several distributions."""
    category = rng.randint(0, 5)
    if category == 0:
        return 0.0
    elif category == 1:
        return rng.uniform(0.01, 5000.0)
    elif category == 2:
        return rng.uniform(-5000.0, -0.01)
    elif category == 3:
        return rng.uniform(-0.005, 0.005)
    elif category == 4:
        # Large values that stress floating point
        return rng.uniform(-100000.0, 100000.0)
    else:
        return rng.uniform(-50.0, 50.0)


def generate_daily_deltas(rng: random.Random) -> list[dict]:
    """
    Generate a random array of daily delta objects {date, totalPnl, delta}.
    Simulates the output of computeDailyDeltas() for a random month.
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

    # Decide how many days have data (0 to all trading days)
    num_days = rng.randint(0, len(trading_days))
    selected_days = rng.sample(trading_days, num_days) if num_days > 0 else []
    selected_days.sort()

    deltas = []
    running_pnl = 0.0
    for day in selected_days:
        delta = generate_delta_value(rng)
        running_pnl += delta
        deltas.append({
            'date': day,
            'totalPnl': round(running_pnl, 2),
            'delta': delta,
        })

    return deltas


def generate_edge_case_deltas(rng: random.Random, case_type: int) -> list[dict]:
    """Generate specific edge case delta arrays."""
    if case_type == 0:
        # Empty array
        return []
    elif case_type == 1:
        # Single day
        return [{'date': '2025-06-02', 'totalPnl': 100.0, 'delta': 100.0}]
    elif case_type == 2:
        # All zeros
        return [
            {'date': f'2025-06-{d:02d}', 'totalPnl': 0.0, 'delta': 0.0}
            for d in range(2, 7) if date(2025, 6, d).weekday() < 5
        ]
    elif case_type == 3:
        # Missing delta key (should be treated as 0)
        return [
            {'date': '2025-06-02', 'totalPnl': 50.0, 'delta': 50.0},
            {'date': '2025-06-03', 'totalPnl': 50.0},
            {'date': '2025-06-04', 'totalPnl': 75.0, 'delta': 25.0},
        ]
    elif case_type == 4:
        # delta = None (should be treated as 0 per `d.delta || 0`)
        return [
            {'date': '2025-06-02', 'totalPnl': 100.0, 'delta': 100.0},
            {'date': '2025-06-03', 'totalPnl': 100.0, 'delta': None},
            {'date': '2025-06-04', 'totalPnl': 150.0, 'delta': 50.0},
        ]
    else:
        # Many days with large values
        days = [f'2025-01-{d:02d}' for d in range(2, 32) if date(2025, 1, d).weekday() < 5]
        return [
            {'date': day, 'totalPnl': 0.0, 'delta': rng.uniform(-10000.0, 10000.0)}
            for day in days
        ]


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    # ── Random iterations ──────────────────────────────────────────────────
    for i in range(ITERATIONS):
        deltas = generate_daily_deltas(rng)
        actual = compute_monthly_pnl(deltas)
        expected = expected_monthly_pnl(deltas)

        if not math.isclose(actual, expected, abs_tol=FLOAT_TOL):
            print(
                f"FAIL [iter {i}] num_deltas={len(deltas)}: "
                f"actual={actual!r} expected={expected!r} diff={abs(actual - expected)}"
            )
            failed += 1
        else:
            passed += 1

    # ── Edge cases ─────────────────────────────────────────────────────────
    edge_labels = [
        'empty array',
        'single day',
        'all zeros',
        'missing delta key',
        'delta is None',
        'many days with large values',
    ]

    for case_type in range(6):
        deltas = generate_edge_case_deltas(rng, case_type)
        actual = compute_monthly_pnl(deltas)
        expected = expected_monthly_pnl(deltas)

        if not math.isclose(actual, expected, abs_tol=FLOAT_TOL):
            print(
                f"FAIL [edge: {edge_labels[case_type]}] "
                f"actual={actual!r} expected={expected!r} diff={abs(actual - expected)}"
            )
            failed += 1
        else:
            passed += 1

    total = passed + failed
    print()
    print("=== Property 9: Monthly summary equals sum of daily deltas ===")
    print("Feature: calendar-view, Property 9: Monthly summary equals sum of daily deltas")
    print("Validates: Requirements 10.1, 10.2")
    print(f"Iterations: {ITERATIONS} random + {len(edge_labels)} edge cases (seed: {SEED})")
    print(f"Passed: {passed}, Failed: {failed}")

    if failed > 0:
        print("RESULT: FAIL")
        sys.exit(1)
    else:
        print("RESULT: PASS")
        sys.exit(0)


if __name__ == '__main__':
    main()
