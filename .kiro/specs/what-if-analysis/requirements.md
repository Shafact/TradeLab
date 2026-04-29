# Requirements Document: What-If Strategy Analysis

## Introduction

Phase 9 adds a retrospective strategy-simulation layer to TradeLab. The central question is: *"What would my P&L have looked like if I'd applied a different exit rule to my actual trades?"* The first supported rule is a **Trailing Stop-Loss (TSL)** that trails the daily closing peak by a user-specified percentage or dollar amount.

The feature ships as a fourth top-level view — **What-If** — alongside Table, Calendar, and Analytics. Users configure one or more strategy columns and compare them side-by-side against the Actual (unmodified) baseline. Each column contributes a full metrics row (Total P&L, Win Rate, Max Drawdown, etc.) and an optional line on a shared equity-curve chart. Columns are stackable (TSL 8%, TSL 10%, HODL, etc.) and individually removable.

Entry points:
- Top-level **What-If** tab in the main view toggle
- 🎯 "What-If this symbol" button in the Explore Panel
- 🎯 "What-If this symbol" button on Day Exploration symbol cards

The simulation reuses the existing `daily_prices` OHLCV cache populated in Phase 7; it does not fetch new network data. Architecturally the strategy layer uses a **registry pattern** so additional strategies (HODL, Take-Profit, Bracket, Time-Exit) can be added later without rewriting the engine.

As a **prerequisite side-fix**, the Analytics Benchmark chart (`#an-equity-canvas`) currently renders at an unbounded height that makes it unusable. This phase ships a standalone commit first that caps its height, then the What-If work builds on the fixed chart component.

## Definitions

- **Actual_Baseline** — the user's real, unmodified trade history used as the reference column.
- **Simulated_Strategy** — a (strategy_id, params) pair that rewrites historical exits to produce a hypothetical P&L series.
- **Strategy_Registry** — a frontend object mapping `strategy_id` → `{label, paramSchema, simulate()}`; exactly one entry in V1: `trailing_stop_loss`.
- **Trailing_Stop_Loss (TSL)** — an exit rule parameterized by `{mode: '%' | '$', value: Number}` that sells a long position once the price falls below `(running_peak − offset)`, where offset is `peak × value/100` for `%` mode and the literal dollar `value` for `$` mode.
- **Running_Peak** — the highest **daily close** observed between the position's open date and the current day, inclusive. V1 uses daily close (not daily high) for peak tracking.
- **Trigger_Day** — the first trading day on which `daily_low ≤ (running_peak − offset)`. Using `low` (not close) is necessary because a gap-down can drive the price through the stop intraday even if the close recovers.
- **Trigger_Price** — `running_peak − offset` (the nominal stop level).
- **Fill_Price** — the simulated execution price on Trigger_Day, equal to `min(open, trigger_price)`. Honors gap-down opens.
- **Atomic_Position** — a single `positions` row identified by `position.id`. V1 simulates each position independently; averaging-down across multiple entries is a known limitation (see Correctness Property 6).
- **Simulation_Scope** — V1 simulates both **closed** positions (using their actual entry and existing OHLC window) and **currently-open** positions (marked to the latest cached close). Short positions are excluded from V1 (longs only).
- **Comparison_Column** — one visible column in the What-If results table: either the Actual_Baseline or one Simulated_Strategy instance. Columns are stackable and individually removable except the Actual_Baseline, which is always present.
- **Period_Filter_Scope** — the What-If view honors the active period filter by default and offers a "Full Range" override button inside the page.
- **Benchmark_Chart_Fix** — a prerequisite bugfix on `#an-equity-canvas` in Analytics: cap its height to a bounded value and set `maintainAspectRatio` so it renders at a usable size.

## Requirements

### Requirement 1: Benchmark chart sizing fix (prerequisite)

**User Story:** As a user, I want the Analytics Benchmark equity chart to render at a reasonable size, so that I can actually read it.

#### Acceptance Criteria

1. WHEN the Analytics view is active AND the Benchmark section is expanded THEN the `#an-equity-canvas` SHALL render at a capped height between **200px and 360px** regardless of viewport height.
2. WHEN the viewport is narrowed to <720px wide THEN the Benchmark chart SHALL still be fully visible within the section and SHALL NOT exceed its container's width.
3. WHEN Chart.js renders the Benchmark chart THEN `options.maintainAspectRatio` SHALL be `false` AND the canvas's CSS height SHALL be bounded by its wrapping `.bench-chart-wrap` (or equivalent) element.
4. WHEN this fix ships THEN it SHALL be committed as a **standalone commit** before any What-If code, so that the benchmark fix can be validated independently.
5. WHEN the fix is applied THEN existing Benchmark metrics, overlay toggle, and legend SHALL continue to function unchanged.

### Requirement 2: Top-level What-If view

**User Story:** As a user, I want a dedicated What-If tab, so that I can run strategy simulations without cluttering Analytics.

#### Acceptance Criteria

1. WHEN the page loads THEN the main view toggle SHALL contain exactly four buttons in order: Table View, Calendar View, Analytics, What-If.
2. WHEN the user clicks the What-If button THEN the What-If view container (`#whatif-wrap`) SHALL become visible AND Table / Calendar / Analytics containers SHALL be hidden.
3. WHEN the active view is What-If AND the user changes any global filter (period, account, symbol) THEN the What-If simulation SHALL re-run and re-render.
4. WHEN the active view is What-If AND the page reloads THEN the view toggle state SHALL reset to the default (Table View) — no persistence is required.
5. WHEN the What-If view is active THEN the Table-View-only action bar (Import / Backup / etc.) SHALL remain visible in the header unchanged.

### Requirement 3: Strategy registry pattern

**User Story:** As a developer, I want strategies registered via a plug-in pattern, so that adding HODL, Take-Profit, or Bracket later is a one-line change to the registry.

#### Acceptance Criteria

1. WHEN the What-If module initializes THEN it SHALL expose a `STRATEGIES` object keyed by `strategy_id` where each value conforms to the schema `{label: String, paramSchema: Array<{name, label, type, default, min?, max?}>, simulate: Function}`.
2. WHEN V1 ships THEN `STRATEGIES` SHALL contain exactly one entry: `trailing_stop_loss`.
3. WHEN a new strategy is added THEN it SHALL be addable by inserting a new `STRATEGIES[new_id] = {...}` entry without modifying the simulation engine core, the results table renderer, or the equity-chart code.
4. WHEN the user opens the "Add strategy" control in the What-If view THEN the dropdown options SHALL be derived from `Object.keys(STRATEGIES)` and `STRATEGIES[id].label`.
5. WHEN a strategy is selected THEN its parameter form SHALL be built from `paramSchema` — each entry renders as an appropriate `<input>` (number with min/max, or `<select>` for enum).

### Requirement 4: Trailing Stop-Loss simulator correctness

**User Story:** As a user, I want the TSL simulation to walk historical OHLC accurately, so that the simulated P&L is trustworthy.

#### Acceptance Criteria

1. WHEN simulating a long position under TSL with parameters `{mode, value}` THEN the simulator SHALL walk trading days in ascending order from `open_date` inclusive, tracking `Running_Peak = max(Running_Peak, daily_close)` on each day.
2. WHEN `mode === '%'` THEN the offset on any given day SHALL be `Running_Peak × value / 100`.
3. WHEN `mode === '$'` THEN the offset on any given day SHALL be the literal dollar `value`.
4. WHEN the simulator checks a day's low price AND `daily_low ≤ (Running_Peak − offset)` THEN that day SHALL be declared the Trigger_Day AND the simulation SHALL terminate on that day.
5. WHEN a Trigger_Day is reached THEN the Fill_Price SHALL be computed as `min(daily_open, Running_Peak − offset)` to honor gap-down opens.
6. WHEN no Trigger_Day is found during the position's existing close window (for a historically closed position) THEN the simulated exit SHALL fall back to the actual historical close date and close price, so the column still reports a concrete P&L.
7. WHEN the position is currently open AND no Trigger_Day is found THEN the simulated exit SHALL fall back to the latest cached close, mirroring the Actual_Baseline's mark-to-market treatment.
8. WHEN OHLC data is missing on any day in the walk (e.g., `daily_low IS NULL` due to Phase 7's lazy-migration default) THEN that day SHALL be skipped for trigger detection BUT still used for peak updates if `daily_close` is present; the simulation SHALL NOT raise an error.
9. WHEN a position has `quantity ≤ 0` OR is a short position (derived from sign of quantity or asset direction) THEN it SHALL be excluded from V1 simulation AND its contribution to the simulated column SHALL equal its Actual_Baseline contribution (pass-through).
10. WHEN the simulator encounters a position with an `open_date` newer than the latest `daily_prices` row for its symbol THEN the position SHALL be pass-through (no simulation possible; use Actual_Baseline P&L).

### Requirement 5: Multi-column comparison table

**User Story:** As a user, I want to stack multiple strategy columns next to Actual, so that I can compare them against each other and the baseline.

#### Acceptance Criteria

1. WHEN the What-If view loads THEN the results table SHALL have at least one column: Actual_Baseline, always present, never removable.
2. WHEN the user clicks "Add strategy" AND configures a Simulated_Strategy THEN a new column SHALL be appended to the results table AND the equity-curve chart SHALL gain a new overlay line.
3. WHEN each column is rendered THEN it SHALL include these rows: `Total P&L`, `Win Rate`, `Max Drawdown`, `# Positions Triggered` (TSL-specific; shown as "—" for strategies without trigger semantics), `Average Hold Days`.
4. WHEN a Simulated_Strategy column is present THEN the column header SHALL show `{label} {param_summary}` (e.g., "TSL 8%", "TSL $2.50") AND a small ✕ button on the right of the header for removal.
5. WHEN the user clicks a column's ✕ button THEN that column SHALL be removed from the table AND its corresponding line SHALL be removed from the equity-curve chart.
6. WHEN a column's `Total P&L` cell renders THEN it SHALL use the existing `.badge-pos` / `.badge-neg` / `.badge-neu` coloring classes.
7. WHEN a Simulated_Strategy column differs from Actual_Baseline by at least 1% on any metric AND both values are non-zero THEN a small delta indicator (`+Δ $213` or `−Δ 2.1%`) SHALL appear below the simulated value so the comparison is readable at a glance.
8. WHEN the user has more than 5 Simulated_Strategy columns active AND attempts to add another THEN the system SHALL reject the add AND display "Limit of 5 strategies reached" — prevents UI overflow on narrow viewports.

### Requirement 6: Equity curve overlay

**User Story:** As a user, I want to see each strategy's equity curve on the same chart, so that I can visually compare growth trajectories.

#### Acceptance Criteria

1. WHEN the What-If view renders THEN it SHALL include a Chart.js line chart `#whatif-equity-canvas` below the results table with one line per active column.
2. WHEN the equity-curve chart renders THEN Actual_Baseline SHALL be the first dataset with a distinct solid-line style AND Simulated_Strategy lines SHALL use the benchmark-overlay dashed pattern (`borderDash: [4, 3]`).
3. WHEN a user adds or removes a column THEN the equity-curve chart SHALL update without destroying datasets that persist across the change.
4. WHEN the chart renders THEN its height SHALL be bounded similarly to the Benchmark chart (Req 1) — between 200px and 360px — AND `maintainAspectRatio: false`.
5. WHEN a legend toggle on the chart is clicked for a particular line THEN only that line's visibility SHALL change; the results table SHALL remain unaffected.

### Requirement 7: Per-symbol entry shortcuts

**User Story:** As a user, I want to jump into What-If pre-filtered to a specific symbol, so that I can ask strategy questions about one holding without manual filtering.

#### Acceptance Criteria

1. WHEN the Explore Panel is open for a position THEN the panel SHALL include a "🎯 What-If this symbol" button in its action row.
2. WHEN the Day Exploration panel renders a symbol card (action or hold variant) THEN the card SHALL include a "🎯 What-If this symbol" button adjacent to the existing "🔍 Explore" button.
3. WHEN the user clicks a "🎯 What-If this symbol" button THEN the view SHALL switch to What-If AND the global symbol filter SHALL be set to that symbol AND the simulation SHALL auto-run for any columns already configured.
4. WHEN no Simulated_Strategy columns are configured AND a shortcut button is clicked THEN the What-If view SHALL auto-add a default `TSL 8%` column so the user sees a non-trivial comparison immediately.
5. WHEN the shortcut sets the symbol filter THEN the period filter SHALL remain unchanged AND the user SHALL be able to toggle "Full Range" inside the What-If page if desired.

### Requirement 8: Period and filter integration

**User Story:** As a user, I want What-If to respect my global filters but also let me override to the full range when I want a long-horizon comparison.

#### Acceptance Criteria

1. WHEN the What-If view renders THEN the active period filter (`currentPeriod` + `currentFrom` / `currentTo`) SHALL be applied to determine which positions are included, identical to how Analytics resolves period bounds.
2. WHEN the What-If view renders THEN the page SHALL show a "Full Range" toggle button near the top of the view.
3. WHEN the user clicks "Full Range" while it is off THEN the view SHALL re-compute using the full data range (earliest `open_date` through `today`) AND the button SHALL show an active state.
4. WHEN the user clicks "Full Range" while it is on THEN the view SHALL revert to the global period filter.
5. WHEN account or symbol filters change THEN the What-If view SHALL re-run the simulation against the new `filtered` array.
6. WHEN the period resolves to a window with fewer than 5 closed positions AND a simulated column is active THEN the view SHALL display a soft banner "Small sample — interpret carefully" above the results table.

### Requirement 9: Parameter form UX

**User Story:** As a user, I want the TSL parameter form to be friction-free, so that I can iterate through values quickly.

#### Acceptance Criteria

1. WHEN the user opens the "Add strategy" control AND selects `Trailing Stop-Loss` THEN the form SHALL display a mode toggle (% or $) AND a numeric value input.
2. WHEN the mode is `%` THEN the value input SHALL accept values in `[0.1, 50]` with a default of `8` AND a step of `0.5`.
3. WHEN the mode is `$` THEN the value input SHALL accept values `> 0` with a default of `1.00` AND a step of `0.25`.
4. WHEN the user submits an invalid parameter (non-numeric, out of range, negative) THEN the form SHALL reject the add AND display an inline error message next to the input.
5. WHEN the user edits a parameter on an existing column via a pencil ✎ icon in the column header THEN the column SHALL be recomputed in place AND the equity-curve line SHALL update.
6. WHEN two columns would produce identical `(strategy_id, params)` tuples THEN the second add SHALL be rejected AND the system SHALL display "Duplicate strategy" — prevents redundant columns.

### Requirement 10: Simulation engine input/output contract

**User Story:** As a developer, I want the simulation engine to have a clean, testable contract, so that future strategies and property-based tests can hook into it consistently.

#### Acceptance Criteria

1. WHEN the engine is invoked as `simulateColumn(strategy_id, params, positions, ohlcCache)` THEN it SHALL return an object of shape `{columnId, label, positions: Array<{id, exitDate, exitPrice, pnl, triggered}>, metrics: {totalPnl, winRate, maxDrawdown, triggeredCount, avgHoldDays}, equitySeries: Array<{date, equity}>}`.
2. WHEN the engine receives `strategy_id === 'actual_baseline'` THEN it SHALL return a pass-through envelope containing each position's real `close_date`, `close_price`, and `realized_pnl`, with `triggered: false` and `triggeredCount: 0`.
3. WHEN the engine processes positions THEN it SHALL preserve position order (by `open_date` ascending, then `id`) so the equity series is deterministic.
4. WHEN the engine builds `equitySeries` THEN each entry SHALL be `{date: 'YYYY-MM-DD', equity: cumulative_pnl_to_date}` where `cumulative_pnl_to_date` is the sum of simulated `pnl` values for all positions whose `exitDate ≤ date`.
5. WHEN the engine encounters a position without sufficient OHLC coverage THEN it SHALL include that position in the output with `triggered: false` AND use the Actual_Baseline fallback values, AND it SHALL NOT silently drop the position.

### Requirement 11: Documentation updates

**User Story:** As a user and as a future developer, I want the feature documented in the standard places, so that I can find it later.

#### Acceptance Criteria

1. WHEN Phase 9 ships THEN `docs/CHANGELOG.md` SHALL gain an entry describing the What-If view and the benchmark chart fix as separate items under the same version.
2. WHEN Phase 9 ships THEN `docs/ARCHITECTURE.md` SHALL gain a "What-If Strategy Analysis (Phase 9)" section covering the Strategy_Registry pattern, the simulation engine contract, and the OHLC dependency.
3. WHEN Phase 9 ships THEN `docs/HANDOFF.md` SHALL note that What-If reads only from `daily_prices` (no new endpoints) AND that historical OHLC coverage directly affects simulation fidelity (missing bars → pass-through).
4. WHEN Phase 9 ships THEN `docs/BACKLOG.md` SHALL gain entries for:
   - **Averaging-down simulation** — known V1 limitation; positions with multiple entries are treated as atomic; future enhancement would split them into sub-lots.
   - **HODL strategy** — buy-and-hold through to `today` for fully-closed positions.
   - **Fixed Take-Profit, Bracket (TSL + TP), Time-Based Exit** — follow-on strategies.
   - **Position-sizing What-If** — recompute P&L under a different share-count rule.
   - **Short-position TSL** — symmetrical trailing stop from trough, trigger on upward moves.
5. WHEN Phase 9 ships THEN `docs/KNOWN_ISSUES.md` SHALL note the averaging-down limitation under a "What-If" heading.

### Requirement 12: Cross-device compatibility

**User Story:** As a user, I need What-If to render correctly on both Windows Chrome and macOS Chrome at both wide and narrow viewports.

#### Acceptance Criteria

1. WHEN any What-If UI is rendered THEN no SVG presentation attribute (`fill`, `stroke`, `color`, `stop-color`) SHALL contain `var(--...)` — hex literals are mandatory.
2. WHEN What-If's flex containers are laid out THEN no container SHALL have two flex children with `margin-left: auto` simultaneously.
3. WHEN the viewport is ≥1440px wide THEN the results table SHALL fit without horizontal scroll for up to 5 columns.
4. WHEN the viewport is <720px wide THEN the results table SHALL become horizontally scrollable inside its wrapper AND the equity chart SHALL stay within its container.
5. WHEN the UI is committed THEN `grep 'fill="var('` and `grep 'stroke="var('` against `dashboard.html` SHALL return zero matches.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system.*

### Property 1: Actual_Baseline invariance

*For any* set of positions, the Actual_Baseline column's metrics (`totalPnl`, `winRate`, `avgHoldDays`, `maxDrawdown`) *shall equal* the values computed by the existing Analytics pipeline (`computeWinRate`, `computeMaxDrawdown` over the period equity curve, `computeAverageHoldDuration`) on the same filtered positions. Adding or removing Simulated_Strategy columns *shall not* change the Actual_Baseline values.

### Property 2: TSL monotonicity in offset

*For any* position and any two TSL parameters `(mode, v1)` and `(mode, v2)` where `v1 < v2` (tighter stop vs looser stop), *when* the simulator runs, *then* the Trigger_Day for `v1` *shall be* on or before the Trigger_Day for `v2` (a tighter stop triggers sooner or equal). This property holds for `$` mode unconditionally; for `%` mode it holds provided the Running_Peak series is identical for both runs (which it is, since peak tracking is parameter-independent).

### Property 3: Fill_Price conservatism

*For any* triggered position, the Fill_Price *shall be* `≤ Trigger_Price`. Equivalently, the simulator *shall never* assume a fill better than the stop level. Follows from `Fill_Price = min(open, trigger_price)`.

### Property 4: No-trigger pass-through equivalence

*For any* position where the simulator finds no Trigger_Day within its hold window, the simulated P&L *shall equal* the Actual_Baseline P&L for that position. Ensures a loose TSL (e.g., 90%) approximates Actual without drift.

### Property 5: Column additivity

*For any* active set of Comparison_Columns `C` and any two columns `c1, c2 ∈ C`, *the* removal of `c1` *shall not* change `c2`'s metrics or equity series. Equivalently, columns are computed independently from the same inputs.

### Property 6: Atomic-position limitation (documented)

*For any* position with averaged-down entries (multiple buys at different prices aggregated into one `positions` row), the simulator treats the position as atomic using its weighted-average cost basis. The simulation *shall not* model selling each entry lot independently. This is a documented V1 limitation (see Req 11.4, Req 11.5).

### Property 7: OHLC gap tolerance

*For any* position whose simulation window contains days with `NULL` OHLC values, the simulator *shall not* raise an error AND *shall not* terminate the simulation early on NULL-only evidence. It SHALL advance past such days, updating `Running_Peak` only when `daily_close` is present.

### Property 8: Equity series consistency

*For any* column's output envelope, the final element of `equitySeries` (the last entry by date) *shall equal* `metrics.totalPnl` to within floating-point tolerance (1e−6). This is the fundamental invariant connecting the chart to the table.

### Property 9: Deterministic ordering

*For any* fixed set of inputs `(strategy_id, params, positions, ohlcCache)`, repeated calls to `simulateColumn()` *shall produce* byte-identical output envelopes. No randomness, no time-dependent behavior beyond the input's latest cached date.
