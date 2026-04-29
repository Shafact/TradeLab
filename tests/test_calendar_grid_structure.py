"""
Feature: calendar-view, Property 1: Month grid structure correctness
Validates: Requirements 2.1, 2.3, 2.5

For any valid year (2000-2099) and month (0-11), the rendered month grid SHALL:
  - Have exactly 7 columns
  - Place the first day of the month in the column matching its day of the week (0=Sun..6=Sat)
  - Have leading empty cells equal to the weekday index of the 1st
  - Have total cells (leading empties + day cells + trailing empties) be a multiple of 7

Tests the grid structure algorithm ported from renderCalendar() in dashboard.html.
Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import calendar
import random
import sys
from datetime import date

SEED = 20250716
ITERATIONS = 150
COLUMNS = 7


# ── Grid structure logic ported from dashboard.html renderCalendar() ───────

def compute_grid_structure(year: int, month_0: int) -> dict:
    """
    Port of the grid structure logic from renderCalendar() in dashboard.html.

    month_0 is 0-indexed (0=Jan, 11=Dec) to match JS Date convention.
    Returns dict with:
      - first_dow: weekday index of the 1st (0=Sun, 6=Sat)
      - last_day: number of days in the month
      - leading_empties: number of empty cells before day 1
      - trailing_empties: number of empty cells after the last day
      - total_cells: leading + days + trailing
    """
    # Convert 0-indexed month to 1-indexed for Python
    month_1 = month_0 + 1

    # JS: new Date(year, month, 1).getDay() returns 0=Sun..6=Sat
    # Python: date.weekday() returns 0=Mon..6=Sun
    # Convert Python weekday to JS getDay():
    #   Python Mon=0 -> JS 1, Tue=1 -> JS 2, ... Sun=6 -> JS 0
    first_of_month = date(year, month_1, 1)
    py_weekday = first_of_month.weekday()  # 0=Mon..6=Sun
    first_dow = (py_weekday + 1) % 7       # 0=Sun..6=Sat (JS convention)

    # Number of days in the month
    last_day = calendar.monthrange(year, month_1)[1]

    # Leading empty cells = firstDow (from JS logic)
    leading_empties = first_dow

    # Trailing empty cells = (7 - (firstDow + lastDay) % 7) % 7
    trailing_empties = (7 - (first_dow + last_day) % 7) % 7

    total_cells = leading_empties + last_day + trailing_empties

    return {
        'first_dow': first_dow,
        'last_day': last_day,
        'leading_empties': leading_empties,
        'trailing_empties': trailing_empties,
        'total_cells': total_cells,
    }


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    for i in range(ITERATIONS):
        year = rng.randint(2000, 2099)
        month_0 = rng.randint(0, 11)  # 0-indexed like JS
        month_1 = month_0 + 1

        grid = compute_grid_structure(year, month_0)

        # ── Independently verify using Python's calendar/datetime ──────

        first_of_month = date(year, month_1, 1)
        py_weekday = first_of_month.weekday()  # 0=Mon..6=Sun
        expected_first_dow = (py_weekday + 1) % 7  # 0=Sun..6=Sat

        expected_last_day = calendar.monthrange(year, month_1)[1]

        iter_failed = False
        fail_msg = ""

        # Check 1: first day in correct column (Req 2.3)
        if grid['first_dow'] != expected_first_dow:
            fail_msg = (
                f"FAIL [iter {i}] {year}-{month_1:02d}: "
                f"first_dow expected={expected_first_dow} got={grid['first_dow']}"
            )
            iter_failed = True

        # Check 2: leading empties equal weekday index of the 1st (Req 2.5)
        if not iter_failed and grid['leading_empties'] != expected_first_dow:
            fail_msg = (
                f"FAIL [iter {i}] {year}-{month_1:02d}: "
                f"leading_empties expected={expected_first_dow} got={grid['leading_empties']}"
            )
            iter_failed = True

        # Check 3: total cells is a multiple of 7 (Req 2.1 — 7 columns)
        if not iter_failed and grid['total_cells'] % COLUMNS != 0:
            fail_msg = (
                f"FAIL [iter {i}] {year}-{month_1:02d}: "
                f"total_cells={grid['total_cells']} is not a multiple of {COLUMNS}"
            )
            iter_failed = True

        # Check 4: total cells = leading + days + trailing
        expected_total = grid['leading_empties'] + grid['last_day'] + grid['trailing_empties']
        if not iter_failed and grid['total_cells'] != expected_total:
            fail_msg = (
                f"FAIL [iter {i}] {year}-{month_1:02d}: "
                f"total_cells={grid['total_cells']} != "
                f"leading({grid['leading_empties']}) + days({grid['last_day']}) + "
                f"trailing({grid['trailing_empties']}) = {expected_total}"
            )
            iter_failed = True

        # Check 5: days in month is correct
        if not iter_failed and grid['last_day'] != expected_last_day:
            fail_msg = (
                f"FAIL [iter {i}] {year}-{month_1:02d}: "
                f"last_day expected={expected_last_day} got={grid['last_day']}"
            )
            iter_failed = True

        # Check 6: trailing empties are non-negative and < 7
        if not iter_failed and not (0 <= grid['trailing_empties'] < COLUMNS):
            fail_msg = (
                f"FAIL [iter {i}] {year}-{month_1:02d}: "
                f"trailing_empties={grid['trailing_empties']} out of range [0, {COLUMNS})"
            )
            iter_failed = True

        if iter_failed:
            print(fail_msg)
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property 1: Month grid structure correctness ===")
    print("Feature: calendar-view, Property 1: Month grid structure correctness")
    print("Validates: Requirements 2.1, 2.3, 2.5")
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
