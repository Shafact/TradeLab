"""
Feature: calendar-view, Property 2: Month navigation correctness
Validates: Requirements 3.2, 3.3

For any valid starting year/month and any sequence of prev/next operations:
  - Prev SHALL change the displayed month to the prior calendar month,
    wrapping from January to December of the prior year.
  - Next SHALL change the displayed month to the next calendar month,
    wrapping from December to January of the next year, provided the
    target month does not exceed the current month.
  - After any sequence of operations, the displayed month SHALL never
    exceed the current real-world month.

Tests the month navigation logic ported from dashboard.html.
Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import random
import sys
from datetime import date

SEED = 20250718
ITERATIONS = 150
MAX_SEQ_LEN = 30


# ── Month navigation logic ported from dashboard.html ──────────────────────

class CalendarNav:
    """
    Port of the calendarDate month navigation from dashboard.html.

    State: (year, month_0) where month_0 is 0-indexed (0=Jan, 11=Dec)
    to match JS Date convention.
    """

    def __init__(self, year: int, month_0: int):
        self.year = year
        self.month_0 = month_0  # 0-indexed: 0=Jan, 11=Dec

    def prev(self):
        """
        Port of: calendarDate.setMonth(calendarDate.getMonth() - 1)
        JS Date auto-wraps: month -1 from Jan (0) → Dec (11) of prior year.
        """
        if self.month_0 == 0:
            self.month_0 = 11
            self.year -= 1
        else:
            self.month_0 -= 1

    def next(self):
        """
        Port of the cal-next click handler:
          const next = new Date(calendarDate);
          next.setMonth(next.getMonth() + 1);
          if (next.getFullYear() > now.getFullYear() ||
              (next.getFullYear() === now.getFullYear() &&
               next.getMonth() > now.getMonth())) {
            return;
          }
          calendarDate.setMonth(calendarDate.getMonth() + 1);

        Returns True if navigation happened, False if blocked.
        """
        now = date.today()
        now_year = now.year
        now_month_0 = now.month - 1  # Convert 1-indexed to 0-indexed

        # Compute what the next month would be
        if self.month_0 == 11:
            next_year = self.year + 1
            next_month_0 = 0
        else:
            next_year = self.year
            next_month_0 = self.month_0 + 1

        # Block if target exceeds current month
        if (next_year > now_year or
                (next_year == now_year and next_month_0 > now_month_0)):
            return False

        self.year = next_year
        self.month_0 = next_month_0
        return True


# ── Random generators ──────────────────────────────────────────────────────

def generate_start(rng: random.Random) -> tuple:
    """Generate a random starting year/month that doesn't exceed current month."""
    now = date.today()
    year = rng.randint(2000, now.year)
    if year == now.year:
        month_0 = rng.randint(0, now.month - 1)
    else:
        month_0 = rng.randint(0, 11)
    return (year, month_0)


def generate_sequence(rng: random.Random) -> list:
    """Generate a random sequence of 'prev' and 'next' operations."""
    length = rng.randint(1, MAX_SEQ_LEN)
    return [rng.choice(['prev', 'next']) for _ in range(length)]


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0
    now = date.today()
    now_year = now.year
    now_month_0 = now.month - 1

    for i in range(ITERATIONS):
        start_year, start_month_0 = generate_start(rng)
        seq = generate_sequence(rng)

        nav = CalendarNav(start_year, start_month_0)
        iter_failed = False

        for step_idx, op in enumerate(seq):
            old_year = nav.year
            old_month_0 = nav.month_0

            if op == 'prev':
                nav.prev()

                # ── Check: prev goes to prior month with year wrap ──
                if old_month_0 == 0:
                    exp_year = old_year - 1
                    exp_month_0 = 11
                else:
                    exp_year = old_year
                    exp_month_0 = old_month_0 - 1

                if nav.year != exp_year or nav.month_0 != exp_month_0:
                    print(
                        f"FAIL [iter {i}, step {step_idx}] prev from "
                        f"{old_year}-{old_month_0 + 1:02d}: "
                        f"expected {exp_year}-{exp_month_0 + 1:02d}, "
                        f"got {nav.year}-{nav.month_0 + 1:02d}"
                    )
                    iter_failed = True
                    break

            else:  # op == 'next'
                navigated = nav.next()

                # Compute what next month would be from old state
                if old_month_0 == 11:
                    target_year = old_year + 1
                    target_month_0 = 0
                else:
                    target_year = old_year
                    target_month_0 = old_month_0 + 1

                would_exceed = (
                    target_year > now_year or
                    (target_year == now_year and target_month_0 > now_month_0)
                )

                if would_exceed:
                    # ── Check: next is blocked, state unchanged ──
                    if navigated:
                        print(
                            f"FAIL [iter {i}, step {step_idx}] next from "
                            f"{old_year}-{old_month_0 + 1:02d} should be "
                            f"blocked (target {target_year}-{target_month_0 + 1:02d} "
                            f"exceeds now {now_year}-{now_month_0 + 1:02d}), "
                            f"but navigation occurred"
                        )
                        iter_failed = True
                        break
                    if nav.year != old_year or nav.month_0 != old_month_0:
                        print(
                            f"FAIL [iter {i}, step {step_idx}] next blocked "
                            f"but state changed from "
                            f"{old_year}-{old_month_0 + 1:02d} to "
                            f"{nav.year}-{nav.month_0 + 1:02d}"
                        )
                        iter_failed = True
                        break
                else:
                    # ── Check: next goes to next month with year wrap ──
                    if not navigated:
                        print(
                            f"FAIL [iter {i}, step {step_idx}] next from "
                            f"{old_year}-{old_month_0 + 1:02d} should have "
                            f"navigated to {target_year}-{target_month_0 + 1:02d} "
                            f"but was blocked"
                        )
                        iter_failed = True
                        break
                    if nav.year != target_year or nav.month_0 != target_month_0:
                        print(
                            f"FAIL [iter {i}, step {step_idx}] next from "
                            f"{old_year}-{old_month_0 + 1:02d}: "
                            f"expected {target_year}-{target_month_0 + 1:02d}, "
                            f"got {nav.year}-{nav.month_0 + 1:02d}"
                        )
                        iter_failed = True
                        break

            # ── Invariant: displayed month never exceeds current month ──
            if (nav.year > now_year or
                    (nav.year == now_year and nav.month_0 > now_month_0)):
                print(
                    f"FAIL [iter {i}, step {step_idx}] after {op}: "
                    f"displayed {nav.year}-{nav.month_0 + 1:02d} exceeds "
                    f"current {now_year}-{now_month_0 + 1:02d}"
                )
                iter_failed = True
                break

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property 2: Month navigation correctness ===")
    print("Feature: calendar-view, Property 2: Month navigation correctness")
    print("Validates: Requirements 3.2, 3.3")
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
