# Requirements Document

## Introduction

The Symbol Charts feature adds visual price context to TradeLab so the user sees a symbol's price trajectory alongside the P&L numbers, not just the numbers alone. The feature has two distinct parts, each optimized for a different use case:

1. **Sparklines** — small, self-contained SVG price charts rendered directly from the locally cached `daily_prices` table. They carry entry/exit markers for the user's trades and always load with the page so the dashboard stays fast.
2. **TradingView Advanced Chart widget** — a full interactive candle chart with indicators (Moving Averages, MACD, RSI) that loads only when the user explicitly opens a chart. The TradingView script is lazy-injected on first use and only one widget is kept active at a time to keep the page responsive.

Sparklines render in the Day Exploration symbol cards and in the Explore panel header. TradingView widgets render in the Explore panel (primary) and in Day Exploration symbol cards on demand. The Table View and Calendar View cells are intentionally excluded — too cramped for useful visuals.

This feature respects the project's hard constraints: no frameworks, no build tools, no npm, zero runtime dependencies beyond the TradingView script that the user deliberately triggers.

## Glossary

- **Sparkline**: A small inline SVG line chart (roughly 120×32 px) showing a symbol's closing price across a date range, rendered purely in the browser from cached data.
- **Trade_Marker**: A dot or caret overlaid on a Sparkline at the date of an entry (buy) or exit (sell) execution.
- **TradingView_Widget**: An embedded interactive chart created by the TradingView `tv.js` script (`new TradingView.widget({...})`). Provides candlesticks, volume, indicators, and user-interactive tools.
- **TradingView_Loader**: The client-side JavaScript module responsible for injecting the `https://s3.tradingview.com/tv.js` script tag exactly once per page lifetime and invoking widget constructors once the script has loaded.
- **Active_Widget**: The single TradingView widget currently mounted in the DOM. Creating a new Active_Widget MUST dispose of the previous one.
- **Chart_Host**: A DOM container element where a Sparkline or TradingView_Widget is mounted. Each Chart_Host has a stable `id` so the TradingView_Loader can target it.
- **Daily_Prices_Cache**: The existing `daily_prices` SQLite table keyed by `(symbol, date)` holding `close_price` values. Sparklines read from this table via the existing `/api/history/{SYMBOL}?from=...&to=...` endpoint.
- **Position_Window**: The date range `[open_date, close_date]` of a position; for open positions the window extends to today.
- **Indicator_Set**: The default configuration of technical indicators applied to TradingView_Widgets — Moving Averages at periods 20, 50, and 200, RSI, and MACD.
- **Open_Chart_Button**: The UI control the user clicks to materialize a TradingView_Widget. It appears in the Explore panel and on Day Exploration symbol cards.
- **Day_Exploration_Card**: An existing per-symbol section inside the Day Exploration panel (`.dd-sym-section`) that this feature augments with a Sparkline.
- **Explore_Panel**: The existing fullscreen slide-in panel (`#explore-panel`) opened from the 🔍 icon in the Table View; this feature adds a chart region below the header.
- **System**: The TradeLab dashboard running in the browser, plus the `server.py` proxy used to read the Daily_Prices_Cache.

## Requirements

### Requirement 1: Sparkline Rendering from Local Price Data

**User Story:** As a trader reviewing my day, I want a small price chart next to each symbol's trade summary, so that I can see at a glance whether I bought near the top, the bottom, or somewhere in between.

#### Acceptance Criteria

1. THE Sparkline SHALL be rendered as an inline SVG element with no external script, stylesheet, or font dependencies.
2. WHEN a Sparkline is requested for a symbol and date range, THE Sparkline SHALL source its data points from the Daily_Prices_Cache via the existing `/api/history/{SYMBOL}?from=...&to=...` endpoint.
3. WHEN two or more price points are available for the requested range, THE Sparkline SHALL render a continuous polyline scaled to the full width and height of the Chart_Host.
4. WHEN fewer than two price points are available, THE Sparkline SHALL render a text placeholder reading "No price data" in the muted text color.
5. THE Sparkline SHALL color the polyline green when the last price is greater than or equal to the first price and red when the last price is less than the first price.
6. THE Sparkline SHALL render a filled area beneath the polyline using the polyline color at 12 percent opacity.
7. WHERE the same symbol requests the same date range more than once within a single page lifetime, THE System SHALL serve the second and subsequent requests from an in-memory cache rather than re-fetching from the server.
8. WHEN the `/api/history` request fails or returns an error, THE Sparkline SHALL render a text placeholder reading "Price unavailable" in the muted text color.

### Requirement 2: Sparkline Trade Markers

**User Story:** As a trader, I want to see where my entries and exits fall on the price line, so that I can judge my timing visually.

#### Acceptance Criteria

1. THE Sparkline SHALL overlay a Trade_Marker at every buy and sell execution whose date falls within the rendered range.
2. THE Sparkline SHALL render buy Trade_Markers as green upward-pointing triangles positioned at the price data point for the buy date.
3. THE Sparkline SHALL render sell Trade_Markers as red downward-pointing triangles positioned at the price data point for the sell date.
4. WHEN multiple executions occur on the same date, THE Sparkline SHALL render one Trade_Marker per execution, overlapping at the same x-coordinate.
5. THE Sparkline SHALL include a `<title>` element on each Trade_Marker containing the side, quantity, price, and date of the execution so that hovering reveals a native browser tooltip.
6. IF a Trade_Marker's execution date has no corresponding price in the Daily_Prices_Cache, THEN THE Sparkline SHALL position the Trade_Marker at the execution price using the same y-axis scale as the polyline.

### Requirement 3: Sparkline Placement

**User Story:** As a trader, I want sparklines to appear in the places where I already think about a single symbol, so that I see price context without opening a new view.

#### Acceptance Criteria

1. WHEN a Day_Exploration_Card is rendered, THE System SHALL render a Sparkline inside that card covering the Position_Window of the position the card represents.
2. WHEN the Explore_Panel is opened for a position, THE System SHALL render a Sparkline in the Explore_Panel header region covering that position's Position_Window.
3. THE Sparkline in a Day_Exploration_Card SHALL occupy a Chart_Host of 160 pixels wide by 40 pixels tall.
4. THE Sparkline in the Explore_Panel header SHALL occupy a Chart_Host of 280 pixels wide by 60 pixels tall.
5. THE System SHALL NOT render a Sparkline in Table View rows.
6. THE System SHALL NOT render a Sparkline in Calendar View day cells.

### Requirement 4: Sparkline Rendering Performance

**User Story:** As a user opening the Day Exploration panel, I want the sparklines to appear without noticeably delaying the panel, so that the UI still feels instant.

#### Acceptance Criteria

1. WHEN the Day Exploration panel opens, THE System SHALL begin rendering Sparklines asynchronously so that Sparkline rendering does not block the panel's initial paint.
2. WHEN multiple Sparklines are requested for the same panel render, THE System SHALL batch their `/api/history` fetches such that each distinct `(symbol, from, to)` triple results in at most one network request.
3. WHEN a Sparkline's data is already in the in-memory cache, THE System SHALL render that Sparkline synchronously within the same frame as the panel's initial paint.

### Requirement 5: TradingView Widget Lazy Loading

**User Story:** As a user who rarely needs a full chart, I don't want TradingView's script downloaded on every page load, so that my dashboard stays fast.

#### Acceptance Criteria

1. THE System SHALL NOT include the TradingView script tag in the initial HTML of `dashboard.html`.
2. WHEN the user clicks an Open_Chart_Button for the first time in a page lifetime, THE TradingView_Loader SHALL inject a `<script src="https://s3.tradingview.com/tv.js">` tag into the document head.
3. THE TradingView_Loader SHALL inject the TradingView script tag at most once per page lifetime regardless of how many times an Open_Chart_Button is clicked.
4. WHILE the TradingView script is still loading after injection, THE TradingView_Loader SHALL display a loading indicator reading "Loading chart…" inside the target Chart_Host.
5. WHEN the TradingView script finishes loading, THE TradingView_Loader SHALL construct the requested TradingView_Widget inside the target Chart_Host.
6. IF the TradingView script fails to load within 10 seconds of injection, THEN THE TradingView_Loader SHALL replace the loading indicator with an error message reading "Chart failed to load" and a retry button.
7. WHEN the user clicks the retry button, THE TradingView_Loader SHALL remove the previously injected script tag and re-inject a new one.

### Requirement 6: Single Active TradingView Widget

**User Story:** As a user, I want only one full chart active at a time, so that the dashboard stays responsive even after I've opened several symbols.

#### Acceptance Criteria

1. THE System SHALL permit at most one Active_Widget to exist in the DOM at any moment.
2. WHEN the user clicks an Open_Chart_Button and an Active_Widget already exists for a different Chart_Host, THE System SHALL remove the existing Active_Widget and its DOM container before constructing the new TradingView_Widget.
3. WHEN the user clicks an Open_Chart_Button for the Chart_Host that currently holds the Active_Widget, THE System SHALL take no action beyond leaving the existing Active_Widget in place.
4. WHEN the Explore_Panel is closed and the Active_Widget is hosted inside it, THE System SHALL remove the Active_Widget from the DOM.
5. WHEN the Day Exploration panel is closed and the Active_Widget is hosted inside a Day_Exploration_Card, THE System SHALL remove the Active_Widget from the DOM.

### Requirement 7: TradingView Widget Configuration

**User Story:** As a technical analyst, I want the embedded chart to come with my standard indicators already applied, so that I don't have to reconfigure it every time.

#### Acceptance Criteria

1. WHEN a TradingView_Widget is constructed, THE System SHALL pass the symbol using the TradingView symbol format, prefixing the ticker with its exchange if known (for example `NASDAQ:AAPL`) and falling back to the bare ticker when the exchange is not known.
2. WHEN a TradingView_Widget is constructed, THE System SHALL configure the interval as daily (`"D"`) by default.
3. WHEN a TradingView_Widget is constructed, THE System SHALL apply the Indicator_Set consisting of Moving Average at period 20, Moving Average at period 50, Moving Average at period 200, RSI, and MACD.
4. WHEN a TradingView_Widget is constructed, THE System SHALL configure the widget for the "light" theme matching the dashboard's background.
5. WHEN a TradingView_Widget is constructed, THE System SHALL size the widget to fill its Chart_Host container with `autosize: true`.
6. WHERE the user has overridden the default Indicator_Set via a configuration object on the `window.TJ_CHART_CONFIG` global, THE System SHALL apply the overridden indicators instead of the default Indicator_Set.

### Requirement 8: TradingView Widget Placement and Triggers

**User Story:** As a trader drilling into a symbol, I want a clearly labeled button that opens a full chart in the same panel I'm already in, so that I don't lose context.

#### Acceptance Criteria

1. WHEN the Explore_Panel is rendered for a position, THE System SHALL render an Open_Chart_Button labeled "Open Chart" in the Explore_Panel header.
2. WHEN a Day_Exploration_Card is rendered, THE System SHALL render an Open_Chart_Button labeled "📈 Chart" inside that card.
3. WHEN the user clicks the Open_Chart_Button in the Explore_Panel, THE System SHALL construct a TradingView_Widget in a Chart_Host immediately below the Explore_Panel header.
4. WHEN the user clicks the Open_Chart_Button inside a Day_Exploration_Card, THE System SHALL construct a TradingView_Widget in a Chart_Host expanded inline within that card.
5. THE Open_Chart_Button SHALL be hidden or disabled when the browser is offline (as reported by `navigator.onLine === false`).

### Requirement 9: Symbol Normalization for TradingView

**User Story:** As a user whose positions include tickers with dots and unusual exchanges, I want TradingView to find the right chart, so that I don't stare at "Invalid symbol".

#### Acceptance Criteria

1. WHEN a symbol containing a dot (for example `BRK.B`) is passed to the TradingView_Widget, THE System SHALL submit the symbol to TradingView using the TradingView convention of a dot separator without modification.
2. WHERE a symbol's exchange is recorded in the position's `brokerage` or a mapping configured on `window.TJ_CHART_CONFIG.exchangeMap`, THE System SHALL prefix the symbol with that exchange followed by a colon.
3. WHEN a symbol's `asset_type` is `mutual fund` or `option`, THE System SHALL hide the Open_Chart_Button because TradingView does not reliably chart these asset classes.

### Requirement 10: Styling and Visual Consistency

**User Story:** As a user, I want the charts to look like part of TradeLab, so that the visual flow stays consistent.

#### Acceptance Criteria

1. THE Sparkline SHALL use the dashboard's existing CSS variables `--green`, `--red`, `--muted`, and `--border` rather than hard-coded color literals.
2. THE Chart_Host for a TradingView_Widget SHALL have a 1-pixel border using the `--border` CSS variable and a 6-pixel border-radius matching other dashboard panels.
3. THE Open_Chart_Button SHALL use the same visual style as existing `.action-btn` elements in the dashboard.
4. WHEN a Sparkline is rendered, THE System SHALL NOT introduce any new global CSS rules that affect selectors outside the Sparkline's own scoped classes.

### Requirement 11: Accessibility

**User Story:** As a user relying on assistive technology or keyboard navigation, I want to know what each chart represents and be able to trigger it without a mouse.

#### Acceptance Criteria

1. THE Sparkline SHALL include an `aria-label` attribute describing the symbol and date range in the form "Price chart for SYMBOL from DATE to DATE".
2. THE Open_Chart_Button SHALL be reachable via keyboard Tab navigation and SHALL activate on Enter or Space key press.
3. THE Open_Chart_Button SHALL include an `aria-label` attribute in the form "Open TradingView chart for SYMBOL".
4. WHILE the TradingView script is loading, THE loading indicator SHALL include `role="status"` and `aria-live="polite"` so that screen readers announce the loading state.

### Requirement 12: No Impact on Initial Dashboard Load

**User Story:** As a user opening the dashboard, I want it to load no slower than before this feature was added, so that adding charts doesn't punish the common case of just reviewing the table.

#### Acceptance Criteria

1. THE System SHALL NOT fetch the TradingView script during the dashboard's initial page load.
2. THE System SHALL NOT issue any new `/api/history` request during the dashboard's initial page load that would not have been issued prior to this feature.
3. WHEN the Table View is active and neither the Day Exploration panel nor the Explore_Panel has been opened, THE System SHALL NOT render any Sparkline.
