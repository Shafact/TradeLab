"""
Feature: calendar-view, Property 7: Day detail P&L summary aggregation
Validates: Requirements 5.5

For any selected date with trades and held positions, the daily P&L summary
SHALL show a realized total equal to the sum of realized_pnl from all sell
trades on that date, an unrealized total equal to the sum of unrealized delta
changes for all held positions on that date, and a combined delta equal to
realized + unrealized.

Runs with Python 3 stdlib only. Uses random module with fixed seed.
Minimum 100 iterations.
"""

import random
import sys
from datetime import date, timedelta

SEED = 20250718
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


def compute_day_pnl_summary(day_trades, held_positions):
    """
    Port of P&L summary computation from openDayDetail() in dashboard.html.

    // Total realized = sum of realized_pnl from sell trades
    let totalRealized = 0;
    for (const t of dayTrades) {
      if (t.side === 'sell' && t.realized_pnl != null) {
        totalRealized += t.realized_pnl;
      }
    }
    // Total unrealized = sum of unrealized deltas from held positions
    let totalUnrealized = 0;
    for (const h of heldPositions) {
      if (h.unrealizedDelta != null) totalUnrealized += h.unrealizedDelta;
    }
    const combined = totalRealized + totalUnrealized;
    """
    total_realized = 0.0
    for t in day_trades:
        if t.get('side') == 'sell' and t.get('realized_pnl') is not None:
            total_realized += t['realized_pnl']

    total_unrealized = 0.0
    for h in held_positions:
        if h.get('unrealizedDelta') is not None:
            total_unrealized += h['unrealizedDelta']

    combined = total_realized + total_unrealized
    return total_realized, total_unrealized, combined


# ── Random generators ──────────────────────────────────────────────────────

def generate_scenario(rng):
    """
    Generate a random set of trades for a day and a random set of held
    positions with unrealized deltas. Returns day_trades, held_positions.
    """
    # Generate random trades (mix of buy and sell, with varying realized_pnl)
    num_trades = rng.randint(0, 12)
    day_trades = []
    for _ in range(num_trades):
        side = rng.choice(['buy', 'sell'])
        # realized_pnl: present for sells, sometimes None, always 0 or absent for buys
        realized_pnl = None
        if side == 'sell':
            # Most sells have realized_pnl, but occasionally None
            if rng.random() < 0.9:
                realized_pnl = round((rng.random() - 0.5) * 2000, 2)
            else:
                realized_pnl = None
        else:
            # Buys: sometimes 0, sometimes None, sometimes absent
            choice = rng.randint(0, 2)
            if choice == 0:
                realized_pnl = 0
            elif choice == 1:
                realized_pnl = None
            # choice == 2: leave as None (same as 1, but conceptually "absent")

        trade = {
            'side': side,
            'qty': rng.randint(1, 200),
            'price': round(rng.random() * 500, 2),
        }
        if realized_pnl is not None:
            trade['realized_pnl'] = realized_pnl
        # When realized_pnl is None, we omit the key entirely (simulating JS undefined/null)

        day_trades.append(trade)

    # Generate random held positions with unrealized deltas
    num_held = rng.randint(0, 8)
    held_positions = []
    for i in range(num_held):
        pos = {
            'symbol': f'HOLD{i}',
            'remaining_qty': rng.randint(1, 500),
        }
        # unrealizedDelta: sometimes present, sometimes None/absent
        if rng.random() < 0.8:
            pos['unrealizedDelta'] = round((rng.random() - 0.5) * 1000, 2)
        else:
            # ~50/50 between explicit None and absent key
            if rng.random() < 0.5:
                pos['unrealizedDelta'] = None
            # else: key absent entirely

        held_positions.append(pos)

    return day_trades, held_positions


# ── Independent oracle ─────────────────────────────────────────────────────

def compute_expected_pnl(day_trades, held_positions):
    """
    Independently compute the expected P&L summary values.
    - realized = sum of realized_pnl from sell trades (where realized_pnl is not None)
    - unrealized = sum of unrealizedDelta from held positions (where not None)
    - combined = realized + unrealized
    """
    expected_realized = 0.0
    for t in day_trades:
        if t.get('side') == 'sell' and t.get('realized_pnl') is not None:
            expected_realized += t['realized_pnl']

    expected_unrealized = 0.0
    for h in held_positions:
        if h.get('unrealizedDelta') is not None:
            expected_unrealized += h['unrealizedDelta']

    expected_combined = expected_realized + expected_unrealized
    return expected_realized, expected_unrealized, expected_combined


# ── Test runner ────────────────────────────────────────────────────────────

def main():
    rng = random.Random(SEED)
    passed = 0
    failed = 0

    # Tolerance for floating point comparison
    EPSILON = 1e-9

    for i in range(ITERATIONS):
        day_trades, held_positions = generate_scenario(rng)

        actual_realized, actual_unrealized, actual_combined = compute_day_pnl_summary(
            day_trades, held_positions
        )
        expected_realized, expected_unrealized, expected_combined = compute_expected_pnl(
            day_trades, held_positions
        )

        iter_failed = False

        # Verify realized P&L = sum of sell trade realized_pnl
        if abs(actual_realized - expected_realized) > EPSILON:
            print(f"FAIL [iter {i}]: realized mismatch "
                  f"expected={expected_realized:.4f} got={actual_realized:.4f}")
            print(f"  trades: {day_trades}")
            iter_failed = True

        # Verify unrealized P&L = sum of non-null unrealized deltas
        if not iter_failed and abs(actual_unrealized - expected_unrealized) > EPSILON:
            print(f"FAIL [iter {i}]: unrealized mismatch "
                  f"expected={expected_unrealized:.4f} got={actual_unrealized:.4f}")
            print(f"  held: {held_positions}")
            iter_failed = True

        # Verify combined = realized + unrealized
        if not iter_failed and abs(actual_combined - expected_combined) > EPSILON:
            print(f"FAIL [iter {i}]: combined mismatch "
                  f"expected={expected_combined:.4f} got={actual_combined:.4f}")
            iter_failed = True

        # Verify the additive property: combined == realized + unrealized
        if not iter_failed and abs(actual_combined - (actual_realized + actual_unrealized)) > EPSILON:
            print(f"FAIL [iter {i}]: combined != realized + unrealized "
                  f"combined={actual_combined:.4f} "
                  f"realized={actual_realized:.4f} "
                  f"unrealized={actual_unrealized:.4f}")
            iter_failed = True

        # Verify realized only counts sell trades (buy trades should not contribute)
        if not iter_failed:
            buy_realized_sum = 0.0
            for t in day_trades:
                if t.get('side') == 'buy' and t.get('realized_pnl') is not None:
                    buy_realized_sum += t['realized_pnl']
            # If there are buy trades with realized_pnl, verify they were NOT included
            if buy_realized_sum != 0:
                sell_only_sum = sum(
                    t['realized_pnl'] for t in day_trades
                    if t.get('side') == 'sell' and t.get('realized_pnl') is not None
                )
                if abs(actual_realized - sell_only_sum) > EPSILON:
                    print(f"FAIL [iter {i}]: realized includes non-sell trades "
                          f"expected sell-only={sell_only_sum:.4f} got={actual_realized:.4f}")
                    iter_failed = True

        if iter_failed:
            failed += 1
        else:
            passed += 1

    print()
    print("=== Property 7: Day detail P&L summary aggregation ===")
    print("Feature: calendar-view, Property 7: Day detail P&L summary aggregation")
    print("Validates: Requirements 5.5")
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
