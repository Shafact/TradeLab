"""
Feature: period-performance, Property 2: Daily delta telescoping invariant
Validates: computeDailyDeltas() series consistency

For any set of positions and period [start, end], the output of
computeDailyDeltas() SHALL satisfy the telescoping invariant:

  sum(delta[i] for i in 0..N-1) == totalPnl[N-1]

That is, the cumulative sum of daily deltas equals the final day's total P&L.
This is the core correctness property of a delta series — it ensures the
calendar view's per-day deltas are consistent with the period total.

Additionally verifies:
  - delta[0] == totalPnl[0]  (first day's delta equals its total, since prev=0)
  - delta[i] == totalPnl[i] - totalPnl[i-1] for all i > 0
  - Only weekday dates appear in the output
  - Number of output rows equals the number of weekdays in [start, end]

Runs with Python 3 stdlib only. Fixed seed for reproducibility.
Minimum 100 iterations.
"""

import random
import sys
from datetime import date, timedelta

SEED = 20250821
ITERATIONS = 100


# ── Ported from dashboard.html ─────────────────────────────────────────────

def prior_trading_day(date_str):
    d = date.fromisoformat(date_str)
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def get_price(symbol, date_str, historical_prices, live_prices):
    key = f"{symbol}|{date_str}"
    if key in historical_prices:
        return historical_prices[key]
    d = date.fromisoformat(date_str)
    for _ in range(5):
        d -= timedelta(days=1)
        prev_key = f"{symbol}|{d.isoformat()}"
        if prev_key in historical_prices:
            return historical_prices[prev_key]
    return None


def get_trading_days_in_range(start, end):
    """Port of getTradingDaysInRange()."""
    result = []
    d = date.fromisoformat(start)
    end_d = date.fromisoformat(end)
    while d <= end_d:
        if d.weekday() < 5:
            result.append(d.isoformat())
        d += timedelta(days=1)
    return result


def compute_daily_deltas(positions, period_start, period_end,
                         historical_prices, live_prices):
    """Port of computeDailyDeltas()."""
    trading_days = get_trading_days_in_range(period_start, period_end)
    results = []
    prev_total = 0.0

    for day in trading_days:
        day_total = 0.0
        for pos in positions:
            od = (pos.get('open_date') or '')[:10]
            cd = (pos.get('close_date') or '')[:10]
            if od and od > day:
                continue
            if cd and cd < day:
                continue

            # Realized up to this day, within period
            realized = 0.0
            for t in pos.get('trades', []):
                td = (t.get('date') or '')[:10]
                if (t.get('side') == 'sell' and period_start <= td <= day
                        and t.get('realized_pnl') is not None):
                    realized += t['realized_pnl']

            # Unrealized: MTM at this day's close
            is_closed = cd and cd <= day
            unrealized = 0.0
            if not is_closed:
                day_price = get_price(pos['symbol'], day, historical_prices, live_prices)
                if od and od < period_start:
                    ref_price = get_price(pos['symbol'],
                                          prior_trading_day(period_start),
                                          historical_prices, live_prices)
                else:
                    ref_price = (pos.get('fifo_avg_buy_open')
                                 or pos.get('avg_buy_price') or 0)
                if day_price is not None and ref_price is not None:
                    unrealized = (day_price - ref_price) * abs(pos.get('remaining_qty') or 0)

            day_total += realized + unrealized

        delta = day_total - prev_total
        results.append({'date': day, 'totalPnl': day_total, 'delta': delta})
        prev_total = day_total

    return results


# ── Scenario generator ─────────────────────────────────────────────────────

def gen_scenario(rng):
    """Generate a random multi-position scenario over a month-long period."""
    period_start = '2025-03-03'
    period_end = '2025-03-28'

    n_positions = rng.randint(1, 5)
    positions = []
    historical_prices = {}

    for p_idx in range(n_positions):
        symbol = f"SYM{p_idx}"
        # Build price series
        d = date.fromisoformat('2025-01-01')
        end = date.fromisoformat('2025-04-30')
        price = round(rng.uniform(50.0, 500.0), 2)
        while d <= end:
            if d.weekday() < 5:
                price = max(1.0, price + round(rng.uniform(-5.0, 5.0), 2))
                historical_prices[f"{symbol}|{d.isoformat()}"] = price
            d += timedelta(days=1)

        # Random category: opened-before / opened-within / closed-within / still-closed
        cat = rng.choice(['before', 'within', 'closed'])
        avg_buy = round(rng.uniform(50.0, 500.0), 2)
        qty = rng.randint(1, 200)

        if cat == 'before':
            open_date = _rand_weekday(rng, '2025-01-15', '2025-02-28')
            close_date = None
        elif cat == 'within':
            open_date = _rand_weekday(rng, period_start, '2025-03-15')
            close_date = None
        else:
            open_date = _rand_weekday(rng, '2025-02-15', period_start)
            close_date = _rand_weekday(rng, period_start, period_end)
            qty = 0

        # Trades: sparse, some with realized_pnl
        trades = []
        n_trades = rng.randint(0, 5)
        for _ in range(n_trades):
            trade_date = _rand_weekday(rng, period_start, period_end)
            side = rng.choice(['buy', 'sell'])
            trade = {
                'date': trade_date, 'symbol': symbol, 'side': side,
                'qty': rng.randint(1, 50),
                'price': round(rng.uniform(50.0, 500.0), 2),
            }
            if side == 'sell':
                trade['realized_pnl'] = round(rng.uniform(-300.0, 300.0), 2)
            trades.append(trade)

        positions.append({
            'symbol': symbol,
            'open_date': open_date,
            'close_date': close_date,
            'remaining_qty': qty,
            'avg_buy_price': avg_buy,
            'fifo_avg_buy_open': avg_buy,
            'trades': trades,
        })

    return positions, period_start, period_end, historical_prices


def _rand_weekday(rng, start_iso, end_iso):
    start = date.fromisoformat(start_iso)
    end = date.fromisoformat(end_iso)
    for _ in range(100):
        offset = rng.randint(0, max(0, (end - start).days))
        d = start + timedelta(days=offset)
        if d.weekday() < 5:
            return d.isoformat()
    return start_iso


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0
    EPSILON = 1e-6

    for i in range(ITERATIONS):
        positions, ps, pe, prices = gen_scenario(rng)
        results = compute_daily_deltas(positions, ps, pe, prices, {})
        iter_failed = False

        # Property 1: Number of rows equals number of weekdays in range
        expected_days = get_trading_days_in_range(ps, pe)
        if len(results) != len(expected_days):
            print(f"FAIL [iter {i}]: rows={len(results)} != weekdays={len(expected_days)}")
            iter_failed = True

        # Property 2: Only weekday dates appear, in order
        if not iter_failed:
            for j, row in enumerate(results):
                d = date.fromisoformat(row['date'])
                if d.weekday() >= 5:
                    print(f"FAIL [iter {i}]: weekend date {row['date']} in output")
                    iter_failed = True
                    break
                if row['date'] != expected_days[j]:
                    print(f"FAIL [iter {i}]: order mismatch at {j}: "
                          f"expected={expected_days[j]} got={row['date']}")
                    iter_failed = True
                    break

        # Property 3: delta[0] == totalPnl[0] (prev starts at 0)
        if not iter_failed and results:
            if abs(results[0]['delta'] - results[0]['totalPnl']) > EPSILON:
                print(f"FAIL [iter {i}]: delta[0]={results[0]['delta']:.4f} "
                      f"!= totalPnl[0]={results[0]['totalPnl']:.4f}")
                iter_failed = True

        # Property 4: delta[i] == totalPnl[i] - totalPnl[i-1] (delta definition)
        if not iter_failed:
            for j in range(1, len(results)):
                expected_delta = results[j]['totalPnl'] - results[j-1]['totalPnl']
                if abs(results[j]['delta'] - expected_delta) > EPSILON:
                    print(f"FAIL [iter {i}]: delta[{j}]={results[j]['delta']:.4f} "
                          f"!= totalPnl diff={expected_delta:.4f}")
                    iter_failed = True
                    break

        # Property 5: telescoping — sum(deltas) == totalPnl[-1]
        if not iter_failed and results:
            delta_sum = sum(r['delta'] for r in results)
            final_total = results[-1]['totalPnl']
            if abs(delta_sum - final_total) > EPSILON:
                print(f"FAIL [iter {i}]: telescoping violated "
                      f"sum_deltas={delta_sum:.4f} final_totalPnl={final_total:.4f}")
                iter_failed = True

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property: Daily delta telescoping invariant ===")
    print("Feature: period-performance, Property 2: Daily delta telescoping")
    print(f"Iterations: {ITERATIONS} (seed: {SEED})")
    print(f"Passed: {passed}, Failed: {failed}")

    if failed > 0:
        print("RESULT: FAIL")
        sys.exit(1)
    print("RESULT: PASS")
    sys.exit(0)


if __name__ == '__main__':
    main()
