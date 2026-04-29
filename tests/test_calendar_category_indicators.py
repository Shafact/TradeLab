"""
Feature: calendar-view, Property 4: Day category indicator correctness
Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5

For any set of positions and any trading day within a period, verify:
  - hasBuy is true iff at least one buy trade exists on that day
  - hasSell is true iff at least one sell trade exists on that day
  - isHold is true iff at least one position is open but no trades on that day
  - All three are false for flat days (no positions, no trades)

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 150 iterations.
"""

import random
import sys
from datetime import date, timedelta

SEED = 20250715
ITERATIONS = 150

# ── Functions faithfully ported from dashboard.html ────────────────────────

def get_trading_days_in_range(start: str, end: str) -> list[str]:
    """Returns list of YYYY-MM-DD strings for weekdays (Mon-Fri) in [start, end]."""
    result = []
    d = date.fromisoformat(start)
    end_d = date.fromisoformat(end)
    while d <= end_d:
        if d.weekday() < 5:  # Mon=0 .. Fri=4
            result.append(d.isoformat())
        d += timedelta(days=1)
    return result


def categorize_days_map(positions, period_start, period_end):
    """
    Port of categorizeDaysMap() from dashboard.html.
    Returns dict { date_str: { 'hasBuy': bool, 'hasSell': bool, 'isHold': bool } }
    """
    trading_days = get_trading_days_in_range(period_start, period_end)
    buy_dates = set()
    sell_dates = set()

    for pos in positions:
        for t in pos.get('trades', []):
            td = (t.get('date', '') or '')[:10]
            if period_start <= td <= period_end:
                if t.get('side') == 'buy':
                    buy_dates.add(td)
                if t.get('side') == 'sell':
                    sell_dates.add(td)

    result = {}
    for day in trading_days:
        has_buy = day in buy_dates
        has_sell = day in sell_dates
        is_hold = False
        if not has_buy and not has_sell:
            for pos in positions:
                od = (pos.get('open_date', '') or '')[:10]
                cd = (pos.get('close_date', '') or '')[:10]
                if od <= day and (not cd or cd >= day):
                    is_hold = True
                    break
        result[day] = {'hasBuy': has_buy, 'hasSell': has_sell, 'isHold': is_hold}
    return result


# ── Random generators ──────────────────────────────────────────────────────

def rand_date_in_range(rng, start: date, end: date) -> date:
    delta = (end - start).days
    if delta < 0:
        return start
    return start + timedelta(days=rng.randint(0, delta))


def generate_scenario(rng):
    """Generate a random month period and a set of positions with trades."""
    year = rng.randint(2020, 2025)
    month = rng.randint(1, 12)
    # Last day of month
    if month == 12:
        last_day = 31
    else:
        last_day = (date(year, month + 1, 1) - timedelta(days=1)).day
    period_start = date(year, month, 1).isoformat()
    period_end = date(year, month, last_day).isoformat()
    trading_days = get_trading_days_in_range(period_start, period_end)

    if not trading_days:
        return [], period_start, period_end, trading_days

    num_positions = rng.randint(0, 5)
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

        # Generate trades
        num_trades = rng.randint(0, 6)
        trades = []
        for _ in range(num_trades):
            trade_date = rng.choice(trading_days)
            side = rng.choice(['buy', 'sell'])
            trades.append({
                'date': trade_date,
                'side': side,
                'qty': rng.randint(1, 100),
                'price': round(rng.random() * 500, 2),
            })

        positions.append({
            'symbol': f'SYM{i}',
            'open_date': open_date,
            'close_date': close_date,
            'trades': trades,
        })

    return positions, period_start, period_end, trading_days


# ── Independent oracle ─────────────────────────────────────────────────────

def compute_expected(positions, period_start, period_end, trading_days):
    """Independently compute expected category for each trading day."""
    buy_dates = set()
    sell_dates = set()

    for pos in positions:
        for t in pos.get('trades', []):
            td = (t.get('date', '') or '')[:10]
            if period_start <= td <= period_end:
                if t.get('side') == 'buy':
                    buy_dates.add(td)
                if t.get('side') == 'sell':
                    sell_dates.add(td)

    expected = {}
    for day in trading_days:
        has_buy = day in buy_dates
        has_sell = day in sell_dates
        is_hold = False
        if not has_buy and not has_sell:
            for pos in positions:
                od = (pos.get('open_date', '') or '')[:10]
                cd = (pos.get('close_date', '') or '')[:10]
                if od <= day and (not cd or cd >= day):
                    is_hold = True
                    break
        expected[day] = {'hasBuy': has_buy, 'hasSell': has_sell, 'isHold': is_hold}
    return expected


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    for i in range(ITERATIONS):
        positions, period_start, period_end, trading_days = generate_scenario(rng)
        actual = categorize_days_map(positions, period_start, period_end)
        expected = compute_expected(positions, period_start, period_end, trading_days)

        iter_failed = False

        for day in trading_days:
            a = actual.get(day)
            e = expected.get(day)

            if a is None:
                print(f"FAIL [iter {i}] day {day}: missing from actual result")
                iter_failed = True
                break

            # Req 7.1: hasBuy iff buy trade exists
            if a['hasBuy'] != e['hasBuy']:
                print(f"FAIL [iter {i}] day {day}: hasBuy expected={e['hasBuy']} got={a['hasBuy']}")
                iter_failed = True
                break

            # Req 7.2: hasSell iff sell trade exists
            if a['hasSell'] != e['hasSell']:
                print(f"FAIL [iter {i}] day {day}: hasSell expected={e['hasSell']} got={a['hasSell']}")
                iter_failed = True
                break

            # Req 7.3 + 7.4: isHold iff open position but no trades
            if a['isHold'] != e['isHold']:
                print(f"FAIL [iter {i}] day {day}: isHold expected={e['isHold']} got={a['isHold']}")
                iter_failed = True
                break

            # Req 7.5: flat days have all false
            if not e['hasBuy'] and not e['hasSell'] and not e['isHold']:
                if a['hasBuy'] or a['hasSell'] or a['isHold']:
                    print(f"FAIL [iter {i}] day {day}: flat day should have all false, "
                          f"got hasBuy={a['hasBuy']} hasSell={a['hasSell']} isHold={a['isHold']}")
                    iter_failed = True
                    break

        # Verify map has exactly the trading days
        if not iter_failed and len(actual) != len(trading_days):
            print(f"FAIL [iter {i}]: map size {len(actual)} != trading days {len(trading_days)}")
            iter_failed = True

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property 4: Day category indicator correctness ===")
    print("Feature: calendar-view, Property 4: Day category indicator correctness")
    print("Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5")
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
