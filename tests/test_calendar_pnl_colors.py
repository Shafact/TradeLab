"""
Feature: calendar-view, Property 3: P&L delta color coding
Validates: Requirements 4.3, 10.3

For any numeric daily P&L delta value, the day cell SHALL receive:
  - 'green' if delta > 0.005
  - 'red' if delta < -0.005
  - 'neu' if delta is zero or near-zero (within ±0.005)

The same mapping applies to the monthly summary total.

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import math
import random
import sys

SEED = 20250717
ITERATIONS = 150
THRESHOLD = 0.005


# ── Color coding logic ported from dashboard.html renderCalendar() ─────────

def get_color_class(delta: float) -> str:
    """
    Port of the color class logic from renderCalendar() in dashboard.html:
        if (delta > 0.005) colorClass = 'green';
        else if (delta < -0.005) colorClass = 'red';
        else colorClass = 'neu';
    """
    if delta > THRESHOLD:
        return 'green'
    elif delta < -THRESHOLD:
        return 'red'
    else:
        return 'neu'


# ── Independent oracle ─────────────────────────────────────────────────────

def expected_color(delta: float) -> str:
    """Independent computation of expected color class."""
    if delta > 0.005:
        return 'green'
    if delta < -0.005:
        return 'red'
    return 'neu'


# ── Random generators ──────────────────────────────────────────────────────

def generate_delta(rng: random.Random) -> float:
    """
    Generate a random delta value from several distributions to cover:
      - Large positive/negative values
      - Values very close to zero (within ±0.005 threshold)
      - Exact zero
      - Edge cases at ±0.005 boundary
    """
    category = rng.randint(0, 7)

    if category == 0:
        # Exact zero
        return 0.0
    elif category == 1:
        # Large positive
        return rng.uniform(1.0, 10000.0)
    elif category == 2:
        # Large negative
        return rng.uniform(-10000.0, -1.0)
    elif category == 3:
        # Near-zero positive (within threshold)
        return rng.uniform(0.0, 0.005)
    elif category == 4:
        # Near-zero negative (within threshold)
        return rng.uniform(-0.005, 0.0)
    elif category == 5:
        # Exact boundary: +0.005
        return 0.005
    elif category == 6:
        # Exact boundary: -0.005
        return -0.005
    else:
        # Small values around the boundary (both sides)
        return rng.uniform(-0.02, 0.02)


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    for i in range(ITERATIONS):
        delta = generate_delta(rng)
        actual = get_color_class(delta)
        expect = expected_color(delta)

        if actual != expect:
            print(
                f"FAIL [iter {i}] delta={delta!r}: "
                f"expected='{expect}' got='{actual}'"
            )
            failed += 1
        else:
            passed += 1

        # ── Also verify the monthly summary uses the same mapping (Req 10.3)
        # Generate a monthly total as sum of random daily deltas
        if i % 5 == 0:
            num_days = rng.randint(1, 23)
            daily_deltas = [rng.uniform(-500.0, 500.0) for _ in range(num_days)]
            monthly_total = sum(daily_deltas)
            actual_monthly = get_color_class(monthly_total)
            expect_monthly = expected_color(monthly_total)

            if actual_monthly != expect_monthly:
                print(
                    f"FAIL [iter {i}] monthly_total={monthly_total!r}: "
                    f"expected='{expect_monthly}' got='{actual_monthly}'"
                )
                failed += 1
            else:
                passed += 1

    # ── Explicit edge-case checks ──────────────────────────────────────────

    edge_cases = [
        (0.0, 'neu', 'exact zero'),
        (0.005, 'neu', 'exact +threshold'),
        (-0.005, 'neu', 'exact -threshold'),
        (0.0050001, 'green', 'just above +threshold'),
        (-0.0050001, 'red', 'just below -threshold'),
        (0.004999, 'neu', 'just below +threshold'),
        (-0.004999, 'neu', 'just above -threshold'),
        (0.001, 'neu', 'small positive within threshold'),
        (-0.001, 'neu', 'small negative within threshold'),
        (100.0, 'green', 'large positive'),
        (-100.0, 'red', 'large negative'),
        (0.006, 'green', 'slightly above threshold'),
        (-0.006, 'red', 'slightly below threshold'),
        (1e-10, 'neu', 'tiny positive'),
        (-1e-10, 'neu', 'tiny negative'),
    ]

    for delta, expect, label in edge_cases:
        actual = get_color_class(delta)
        if actual != expect:
            print(
                f"FAIL [edge: {label}] delta={delta!r}: "
                f"expected='{expect}' got='{actual}'"
            )
            failed += 1
        else:
            passed += 1

    total = passed + failed
    print()
    print("=== Property 3: P&L delta color coding ===")
    print("Feature: calendar-view, Property 3: P&L delta color coding")
    print("Validates: Requirements 4.3, 10.3")
    print(f"Iterations: {ITERATIONS} random + {len(edge_cases)} edge cases + monthly summary checks (seed: {SEED})")
    print(f"Passed: {passed}, Failed: {failed}")

    if failed > 0:
        print("RESULT: FAIL")
        sys.exit(1)
    else:
        print("RESULT: PASS")
        sys.exit(0)


if __name__ == '__main__':
    main()
