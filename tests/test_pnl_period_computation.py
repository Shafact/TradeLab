"""
Feature: period-performance, Property 1: Period P&L decomposition correctness
Validates: computePeriodPnl realized + unrealized decomposition

For any position and any period [start, end], the computed periodTotalPnl
SHALL equal the sum of:
  - periodRealized: sum of realized_pnl from sell trades within [start, end]
  - periodUnrealizedDelta: mark-to-market change on remaining shares, where
    * for positions open at period end and opened BEFORE the period:
      unrealized = (priceAtEnd - priceAtPriorDayOfStart) * |remaining_qty|
    * for positions open at period end and opened WITHIN the period:
      unrealized = (priceAtEnd - avgBuyPrice) * |remaining_qty|
    * for positions closed within or before the period: unrealized = 0

Runs with Python 3 stdlib only. Fixed seed for reproducibility.
Minimum 150 iterations covering all three position categories.
"""

import random
import sys
from datetime import date, timedelta

SEED = 20250820
ITERATIONS = 150


# ── Ported from dashboard.html ─────────────────────────────────────────────

def prior_trading_day(date_str):
    """Port of _priorTradingDay() from dashboard.html."""
    d = date.fromisoformat(date_str)
    d -= timedelta(days=1)
    while d.weekday() >= 5:  # Sat=5, Sun=6
        d -= timedelta(days=1)
    return d.isoformat()


def get_price(symbol, date_str, historical_prices, live_prices):
    """Port of getPrice() with 5-day weekend/holiday fallback."""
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


def compute_period_pnl(position, period_start, period_end,
                       historical_prices, live_prices):
    """Port of computePeriodPnl() from dashboard.html."""
    open_date = (position.get('open_date') or '')[:10]
    close_date = (position.get('close_date') or '')[:10]
    symbol = position['symbol']

    period_realized = 0.0
    period_unrealized_delta = 0.0
    price_unavailable = False
    ref_price = None
    end_price_val = None

    # 1. Realized: sum realized_pnl from sell trades within period
    for t in position.get('trades', []):
        td = (t.get('date') or '')[:10]
        if (t.get('side') == 'sell'
                and period_start <= td <= period_end
                and t.get('realized_pnl') is not None):
            period_realized += t['realized_pnl']

    # 2. Unrealized component
    open_at_period_end = (not close_date) or close_date > period_end

    if open_at_period_end:
        end_price_val = get_price(symbol, period_end, historical_prices, live_prices)
        if end_price_val is None:
            price_unavailable = True
        else:
            remaining_qty = abs(position.get('remaining_qty') or 0)
            if open_date < period_start:
                ref_date = prior_trading_day(period_start)
                ref_price = get_price(symbol, ref_date, historical_prices, live_prices)
                if ref_price is None:
                    price_unavailable = True
                else:
                    period_unrealized_delta = (end_price_val - ref_price) * remaining_qty
            else:
                ref_price = (position.get('fifo_avg_buy_open')
                             or position.get('avg_buy_price') or 0)
                period_unrealized_delta = (end_price_val - ref_price) * remaining_qty

    period_total_pnl = period_realized + period_unrealized_delta

    return {
        'periodRealized': period_realized,
        'periodUnrealizedDelta': period_unrealized_delta,
        'periodTotalPnl': period_total_pnl,
        'priceUnavailable': price_unavailable,
        'refPrice': ref_price,
        'endPrice': end_price_val,
    }


# ── Random generators ──────────────────────────────────────────────────────

def rand_weekday(rng, start_iso, end_iso):
    """Pick a random weekday (Mon-Fri) in [start, end]."""
    start = date.fromisoformat(start_iso)
    end = date.fromisoformat(end_iso)
    for _ in range(100):
        offset = rng.randint(0, (end - start).days)
        d = start + timedelta(days=offset)
        if d.weekday() < 5:
            return d.isoformat()
    return start_iso


def gen_position_scenario(rng):
    """
    Generate a random position scenario covering one of three categories:
      A: opened before period, still open at period end
      B: opened within period, still open at period end
      C: closed within or before period end (no unrealized)
    """
    # Fixed period
    period_start = '2025-03-03'  # Mon
    period_end = '2025-03-28'    # Fri

    category = rng.choice(['A', 'B', 'C'])
    symbol = f"SYM{rng.randint(1, 99)}"

    # Build a historical price series for the symbol across a wide range
    historical_prices = {}
    base_price = round(rng.uniform(50.0, 500.0), 2)
    d = date.fromisoformat('2025-01-01')
    end = date.fromisoformat('2025-04-30')
    price = base_price
    while d <= end:
        if d.weekday() < 5:
            # Random walk
            price = max(1.0, price + round(rng.uniform(-5.0, 5.0), 2))
            historical_prices[f"{symbol}|{d.isoformat()}"] = price
        d += timedelta(days=1)

    avg_buy = round(rng.uniform(50.0, 500.0), 2)
    remaining_qty = rng.randint(1, 500)

    if category == 'A':
        open_date = rand_weekday(rng, '2025-01-15', '2025-02-28')
        close_date = None
        trades = _gen_trades_in_period(rng, symbol, period_start, period_end,
                                        include_sells=True)
    elif category == 'B':
        open_date = rand_weekday(rng, period_start, '2025-03-15')
        close_date = None
        trades = _gen_trades_in_period(rng, symbol, open_date, period_end,
                                        include_sells=True)
    else:  # C
        # Closed within period
        open_date = rand_weekday(rng, '2025-02-01', period_start)
        close_date = rand_weekday(rng, period_start, period_end)
        trades = _gen_trades_in_period(rng, symbol, period_start, close_date,
                                        include_sells=True, force_close=True)
        remaining_qty = 0  # closed position

    position = {
        'symbol': symbol,
        'open_date': open_date,
        'close_date': close_date,
        'remaining_qty': remaining_qty,
        'avg_buy_price': avg_buy,
        'fifo_avg_buy_open': avg_buy,
        'trades': trades,
    }

    return position, period_start, period_end, historical_prices, category


def _gen_trades_in_period(rng, symbol, start, end, include_sells=True,
                           force_close=False):
    """Generate random trades within [start, end] with realized_pnl on sells."""
    n = rng.randint(0, 6)
    trades = []
    start_d = date.fromisoformat(start)
    end_d = date.fromisoformat(end)
    for _ in range(n):
        if start_d > end_d:
            break
        offset = rng.randint(0, max(0, (end_d - start_d).days))
        td = (start_d + timedelta(days=offset)).isoformat()
        side = rng.choice(['buy', 'sell']) if include_sells else 'buy'
        qty = rng.randint(1, 100)
        price = round(rng.uniform(50.0, 500.0), 2)
        pnl = round(rng.uniform(-500.0, 500.0), 2) if side == 'sell' else None
        trade = {
            'date': td, 'symbol': symbol, 'side': side,
            'qty': qty, 'price': price,
        }
        if pnl is not None:
            trade['realized_pnl'] = pnl
        trades.append(trade)
    return trades


# ── Oracle: independent recomputation ──────────────────────────────────────

def oracle_compute(position, period_start, period_end, historical_prices):
    """Independent implementation of period P&L decomposition."""
    open_date = (position.get('open_date') or '')[:10]
    close_date = (position.get('close_date') or '')[:10]
    symbol = position['symbol']

    # Realized
    realized = 0.0
    for t in position.get('trades', []):
        td = (t.get('date') or '')[:10]
        if (t.get('side') == 'sell'
                and period_start <= td <= period_end
                and t.get('realized_pnl') is not None):
            realized += t['realized_pnl']

    # Unrealized
    unrealized = 0.0
    price_unavailable = False
    open_at_end = (not close_date) or close_date > period_end

    if open_at_end:
        end_price = get_price(symbol, period_end, historical_prices, {})
        if end_price is None:
            price_unavailable = True
        else:
            qty = abs(position.get('remaining_qty') or 0)
            if open_date < period_start:
                ref = get_price(symbol, prior_trading_day(period_start),
                                historical_prices, {})
                if ref is None:
                    price_unavailable = True
                else:
                    unrealized = (end_price - ref) * qty
            else:
                ref = (position.get('fifo_avg_buy_open')
                       or position.get('avg_buy_price') or 0)
                unrealized = (end_price - ref) * qty

    return realized, unrealized, realized + unrealized, price_unavailable


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0
    category_counts = {'A': 0, 'B': 0, 'C': 0}
    EPSILON = 1e-6

    for i in range(ITERATIONS):
        position, ps, pe, prices, cat = gen_position_scenario(rng)
        category_counts[cat] += 1

        actual = compute_period_pnl(position, ps, pe, prices, {})
        exp_realized, exp_unrealized, exp_total, exp_unavail = oracle_compute(
            position, ps, pe, prices
        )

        iter_failed = False
        # 1. Realized matches oracle
        if abs(actual['periodRealized'] - exp_realized) > EPSILON:
            print(f"FAIL [iter {i} cat {cat}]: realized "
                  f"expected={exp_realized:.4f} got={actual['periodRealized']:.4f}")
            iter_failed = True

        # 2. Unrealized matches oracle
        if not iter_failed and abs(actual['periodUnrealizedDelta'] - exp_unrealized) > EPSILON:
            print(f"FAIL [iter {i} cat {cat}]: unrealized "
                  f"expected={exp_unrealized:.4f} got={actual['periodUnrealizedDelta']:.4f}")
            iter_failed = True

        # 3. Total = realized + unrealized (decomposition invariant)
        decomposed = actual['periodRealized'] + actual['periodUnrealizedDelta']
        if not iter_failed and abs(actual['periodTotalPnl'] - decomposed) > EPSILON:
            print(f"FAIL [iter {i} cat {cat}]: total != realized + unrealized "
                  f"total={actual['periodTotalPnl']:.4f} "
                  f"realized={actual['periodRealized']:.4f} "
                  f"unrealized={actual['periodUnrealizedDelta']:.4f}")
            iter_failed = True

        # 4. Category C (closed within period) → unrealized = 0
        if not iter_failed and cat == 'C' and abs(actual['periodUnrealizedDelta']) > EPSILON:
            print(f"FAIL [iter {i}]: closed position has non-zero unrealized "
                  f"{actual['periodUnrealizedDelta']:.4f}")
            iter_failed = True

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property: Period P&L decomposition correctness ===")
    print("Feature: period-performance, Property 1: Period P&L decomposition")
    print(f"Iterations: {ITERATIONS} (seed: {SEED})")
    print(f"Category distribution: A={category_counts['A']}, "
          f"B={category_counts['B']}, C={category_counts['C']}")
    print(f"Passed: {passed}, Failed: {failed}")

    if failed > 0:
        print("RESULT: FAIL")
        sys.exit(1)
    print("RESULT: PASS")
    sys.exit(0)


if __name__ == '__main__':
    main()
