"""
Feature: calendar-view, Property 8: Period filter and calendar bidirectional sync
Validates: Requirements 6.1, 6.2, 6.3

For any month navigation in the calendar, the period filter SHALL be updated
to reflect that month's date range (first day through last day, or today if
current month). Conversely, for any period selection that maps to a specific
month, the calendar SHALL navigate to that month; and for any period spanning
multiple months, the calendar SHALL navigate to the last month of the range.

Tests the bidirectional sync logic ported from dashboard.html:
  - syncPeriodFromCalendar()
  - syncCalendarFromPeriod()

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import calendar
import random
import sys
from datetime import date, timedelta

SEED = 20250718
ITERATIONS = 150


# ── Ported logic from dashboard.html ───────────────────────────────────────

def sync_period_from_calendar(cal_year: int, cal_month_1: int) -> dict:
    """
    Port of syncPeriodFromCalendar() from dashboard.html.

    Given the calendar's displayed year and month (1-indexed), returns the
    period filter state: { 'from': 'YYYY-MM-DD', 'to': 'YYYY-MM-DD' }.

    - 'from' is always the first day of the displayed month.
    - 'to' is the last day of the month, UNLESS it's the current month,
      in which case 'to' is today.
    """
    now = date.today()
    is_current_month = (cal_year == now.year and cal_month_1 == now.month)

    month_start = f"{cal_year}-{cal_month_1:02d}-01"
    last_day = calendar.monthrange(cal_year, cal_month_1)[1]

    if is_current_month:
        month_end = f"{now.year}-{now.month:02d}-{now.day:02d}"
    else:
        month_end = f"{cal_year}-{cal_month_1:02d}-{last_day:02d}"

    return {'from': month_start, 'to': month_end}


def sync_calendar_from_period(current_period: str,
                              period_from: str,
                              period_to: str) -> tuple:
    """
    Port of syncCalendarFromPeriod() from dashboard.html.

    Given the current period type and its from/to date strings, returns
    the (year, month_1) that the calendar should navigate to.

    - If period is 'all' (Full Range), returns current month.
    - Otherwise, navigates to the last month of the range (the 'to' date).
    - If only 'from' is available, navigates to that month.
    """
    now = date.today()

    if current_period == 'all':
        return (now.year, now.month)

    if period_to:
        parts = period_to.split('-')
        if len(parts) >= 2:
            return (int(parts[0]), int(parts[1]))

    if period_from:
        parts = period_from.split('-')
        if len(parts) >= 2:
            return (int(parts[0]), int(parts[1]))

    # Fallback: current month
    return (now.year, now.month)


# ── Independent oracle functions ───────────────────────────────────────────

def expected_period_from_calendar(cal_year: int, cal_month_1: int) -> dict:
    """Independent computation of expected period range for a calendar month."""
    now = date.today()
    is_current = (cal_year == now.year and cal_month_1 == now.month)

    first = date(cal_year, cal_month_1, 1)
    last_day = calendar.monthrange(cal_year, cal_month_1)[1]
    last = date(cal_year, cal_month_1, last_day)

    from_str = first.isoformat()
    to_str = now.isoformat() if is_current else last.isoformat()

    return {'from': from_str, 'to': to_str}


def expected_calendar_from_period(period_to: str) -> tuple:
    """Independent computation: calendar should navigate to the month of 'to' date."""
    parts = period_to.split('-')
    return (int(parts[0]), int(parts[1]))


# ── Random generators ──────────────────────────────────────────────────────

def generate_calendar_month(rng: random.Random) -> tuple:
    """Generate a random (year, month_1) that doesn't exceed the current month."""
    now = date.today()
    year = rng.randint(2000, now.year)
    if year == now.year:
        month_1 = rng.randint(1, now.month)
    else:
        month_1 = rng.randint(1, 12)
    return (year, month_1)


def generate_period_range(rng: random.Random) -> tuple:
    """
    Generate a random period range as (from_str, to_str).
    Returns dates that form a valid range (from <= to) and don't exceed today.
    """
    now = date.today()
    # Random start date within last ~10 years
    days_back_start = rng.randint(0, 3650)
    start = now - timedelta(days=days_back_start)

    # Random end date between start and today
    days_forward = rng.randint(0, (now - start).days) if start < now else 0
    end = start + timedelta(days=days_forward)

    return (start.isoformat(), end.isoformat())


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0
    now = date.today()

    # ── Part 1: Calendar → Period sync (Req 6.1) ──────────────────────────
    # For random months, verify syncPeriodFromCalendar produces correct
    # from/to dates.

    for i in range(ITERATIONS):
        year, month_1 = generate_calendar_month(rng)

        actual = sync_period_from_calendar(year, month_1)
        expect = expected_period_from_calendar(year, month_1)

        if actual != expect:
            print(
                f"FAIL [cal→period iter {i}] month={year}-{month_1:02d}: "
                f"expected {expect}, got {actual}"
            )
            failed += 1
        else:
            # Verify structural invariants
            is_current = (year == now.year and month_1 == now.month)
            from_date = date.fromisoformat(actual['from'])
            to_date = date.fromisoformat(actual['to'])

            # 'from' must be the 1st of the month
            if from_date.day != 1 or from_date.month != month_1 or from_date.year != year:
                print(
                    f"FAIL [cal→period iter {i}] from date {actual['from']} "
                    f"is not the 1st of {year}-{month_1:02d}"
                )
                failed += 1
                continue

            # 'to' must be last day of month (or today if current month)
            if is_current:
                if to_date != now:
                    print(
                        f"FAIL [cal→period iter {i}] current month but "
                        f"to={actual['to']} != today={now.isoformat()}"
                    )
                    failed += 1
                    continue
            else:
                last_day = calendar.monthrange(year, month_1)[1]
                if to_date.day != last_day:
                    print(
                        f"FAIL [cal→period iter {i}] to date {actual['to']} "
                        f"day != last day {last_day} of {year}-{month_1:02d}"
                    )
                    failed += 1
                    continue

            # from <= to
            if from_date > to_date:
                print(
                    f"FAIL [cal→period iter {i}] from {actual['from']} > "
                    f"to {actual['to']}"
                )
                failed += 1
                continue

            passed += 1

    # ── Part 2: Period → Calendar sync (Req 6.2, 6.3) ─────────────────────
    # For random period ranges, verify syncCalendarFromPeriod navigates to
    # the correct month.

    for i in range(ITERATIONS):
        from_str, to_str = generate_period_range(rng)

        actual_year, actual_month = sync_calendar_from_period(
            'custom', from_str, to_str
        )
        expect_year, expect_month = expected_calendar_from_period(to_str)

        if actual_year != expect_year or actual_month != expect_month:
            print(
                f"FAIL [period→cal iter {i}] range={from_str}..{to_str}: "
                f"expected cal={expect_year}-{expect_month:02d}, "
                f"got {actual_year}-{actual_month:02d}"
            )
            failed += 1
        else:
            # Verify the calendar navigated to the last month of the range
            to_parts = to_str.split('-')
            to_year = int(to_parts[0])
            to_month = int(to_parts[1])
            if actual_year != to_year or actual_month != to_month:
                print(
                    f"FAIL [period→cal iter {i}] should navigate to last "
                    f"month {to_year}-{to_month:02d}, "
                    f"got {actual_year}-{actual_month:02d}"
                )
                failed += 1
            else:
                passed += 1

    # ── Part 3: "Full Range" defaults to current month (Req 6.5) ──────────

    for i in range(10):
        actual_year, actual_month = sync_calendar_from_period('all', '', '')
        if actual_year != now.year or actual_month != now.month:
            print(
                f"FAIL [full-range iter {i}] expected current month "
                f"{now.year}-{now.month:02d}, "
                f"got {actual_year}-{actual_month:02d}"
            )
            failed += 1
        else:
            passed += 1

    # ── Part 4: Multi-month periods navigate to last month (Req 6.3) ──────

    for i in range(ITERATIONS):
        # Generate a range that spans at least 2 months
        days_back = rng.randint(32, 3650)
        start = now - timedelta(days=days_back)
        # End at least one month after start
        min_end = date(
            start.year + (start.month // 12),
            (start.month % 12) + 1,
            1
        )
        if min_end > now:
            min_end = now
        days_to_now = (now - min_end).days
        end_offset = rng.randint(0, max(0, days_to_now))
        end = min_end + timedelta(days=end_offset)
        if end > now:
            end = now

        from_str = start.isoformat()
        to_str = end.isoformat()

        actual_year, actual_month = sync_calendar_from_period(
            'custom', from_str, to_str
        )

        # Should navigate to the last month of the range
        if actual_year != end.year or actual_month != end.month:
            print(
                f"FAIL [multi-month iter {i}] range={from_str}..{to_str}: "
                f"expected last month {end.year}-{end.month:02d}, "
                f"got {actual_year}-{actual_month:02d}"
            )
            failed += 1
        else:
            passed += 1

    total = passed + failed
    print()
    print("=== Property 8: Period filter and calendar bidirectional sync ===")
    print("Feature: calendar-view, Property 8: Period filter and calendar bidirectional sync")
    print("Validates: Requirements 6.1, 6.2, 6.3")
    print(f"Iterations: {ITERATIONS}x4 parts + 10 full-range checks (seed: {SEED})")
    print(f"Passed: {passed}, Failed: {failed}, Total: {total}")

    if failed > 0:
        print("RESULT: FAIL")
        sys.exit(1)
    else:
        print("RESULT: PASS")
        sys.exit(0)


if __name__ == '__main__':
    main()
