# Requirements Document

## Introduction

Phase 6 is a UI Polish pass on the TradeLab dashboard. Five separate UX improvements are bundled into this phase because they share a single touched file (`dashboard.html`) and each one is small enough that shipping it alone would be overhead. The improvements are: (1) a three-row header layout that moves infrequent controls into a new Tools dropdown, (2) a one-click "Today" button next to the period picker, (3) clickable dates across Analytics rollups, Position table, expanded execution rows, and the Explore panel that open the existing Day Exploration panel, (4) a drag-to-resize bottom edge on both TradingView chart hosts with per-scope height persistence, and (5) a brighter calendar heatmap so cells are no longer muddy.

Phase 6 is strictly visual and interaction-layer work plus one new server endpoint (`/api/backup-db`) that the Tools dropdown exposes. No schema changes, no new frontend dependencies, no changes to the P&L engine, and no changes to existing filter behavior. Every existing control must continue to work unchanged — this phase adds surface, it does not remove any. All CSS additions must honor the cross-device-compatibility steering rule (no `var()` in SVG presentation attributes, no stacked `margin-left:auto` in a single flex row, prefer `gap` over per-child margin, verify both Windows Chrome and macOS Chrome at wide 1440px+ and narrow <720px viewports).

The feature builds on existing dashboard infrastructure: the existing popover pattern used by `#period-btn`, the existing `selectPeriod()` and `applyFilters()` entry points, the existing `openDayDetail(dateStr)` handler used by calendar day cells, the existing `mountTradingViewWidget()` function, and the existing `computeHeatmapIntensity()` helper. Only the new Backup DB action requires a new server endpoint.

## Glossary

- **Dashboard**: The single-page HTML frontend (`dashboard.html`) that displays positions, trades, and summary statistics.
- **Header_Rows**: The top section of the Dashboard consisting of three rows — Row 1 (brand and status), Row 2 (filters), and Row 3 (contextual bars shown only when active).
- **Row_1**: The always-visible top row containing the TradeLab logo, the Live_Mode_Badge, the Generated_At_Label, the Tools_Button, and the Help_Icon.
- **Row_2**: The always-visible filter row containing the period picker (`#period-btn`), the Today_Button, the account filter, the type filter, the symbol filter, the tag filter, and the Reset_Button (rightmost).
- **Row_3**: The contextual row shown only when at least one context applies; contains the Column_Filters_Bar and/or the Bulk_Tag_Bar.
- **Live_Mode_Badge**: The existing price-mode indicator currently rendered in the header, unchanged in this phase aside from placement in Row_1.
- **Generated_At_Label**: The existing "Updated Nm ago" text currently rendered in the header, unchanged in this phase aside from placement in Row_1.
- **Help_Icon**: The existing `?` icon in the header that links to `docs/README.md`, unchanged in this phase.
- **Tools_Button**: A new button in Row_1 labeled `⚙️ Tools` that opens the Tools_Dropdown. Maximum width approximately 80px.
- **Tools_Dropdown**: A new popover anchored to the Tools_Button containing the Tools_Items. Follows the same open/close pattern as the existing `#period-btn` popover (opens downward, closes on outside click, closes on Escape).
- **Tools_Items**: The action items inside the Tools_Dropdown — Bulk_Tag, Export_Edits, Accounts, Import_Log, and Backup_DB.
- **Bulk_Tag**: The existing bulk-tag action that starts bulk-tag mode; currently rendered as a top-level control in Row_2 and moved into the Tools_Dropdown in this phase.
- **Export_Edits**: The existing Export Edits action; currently rendered as a top-level control in Row_2 and moved into the Tools_Dropdown.
- **Accounts**: The existing action that opens the account manager panel; currently rendered as a top-level control in Row_2 and moved into the Tools_Dropdown.
- **Import_Log**: The existing action that toggles the import-log popover; currently rendered as a top-level control in Row_2 and moved into the Tools_Dropdown.
- **Backup_DB**: A new action in the Tools_Dropdown that calls the Backup_DB_Endpoint to copy `trades.db` to a timestamped backup file.
- **Backup_DB_Endpoint**: A new server endpoint at `/api/backup-db` that copies `trades.db` to `trades.db.backup-YYYYMMDD-HHMMSS` alongside the database file and returns the backup filename on success.
- **Today_Button**: A new button placed immediately to the right of `#period-btn` with the label `Today`. Calls the existing `selectPeriod('today')` path on click.
- **Reset_Button**: The existing filter-reset button, repositioned as the rightmost element of Row_2.
- **Column_Filters_Bar**: The contextual bar in Row_3 shown only when one or more column filters are active; displays a count ("N column filters active") and an `✕ Clear Col Filters` action.
- **Bulk_Tag_Bar**: The contextual bar in Row_3 shown only when bulk-tag mode is on; displays a selected-row count ("N selected"), a Bulk_Tag_Input control, and a Cancel action.
- **Bulk_Tag_Input**: The control in the Bulk_Tag_Bar that accepts a tag value and applies it to the selected rows when submitted.
- **Clickable_Date**: A rendered date string in a designated call site that acts as an interactive control opening the Day_Exploration_Panel for that date. Rendered with `cursor: pointer`, an underline-on-hover, and keyboard reachability (either a real `<button>` element or a `<span>` with `role="button" tabindex="0"`).
- **Clickable_Date_Sites**: The set of locations in the Dashboard where dates become Clickable_Dates — (a) the Period column of the Analytics_Rollup_Tables, (b) the Open Date and Close Date columns of the Position_Table, (c) the Date column of the Expanded_Execution_Rows, (d) the Executions section of the Explore_Panel, and (e) the calendar day cells (existing behavior, preserved).
- **Non_Clickable_Date_Sites**: The set of locations where dates remain plain text and receive no interactive treatment — the Generated_At_Label, status badges, summary stats, and every field inside the Day_Exploration_Panel itself.
- **Day_Exploration_Panel**: The existing slide-in panel opened by the `openDayDetail(dateStr)` function, originally delivered in Phase 2.
- **Analytics_Rollup_Tables**: The existing rollup tables rendered inside `#analytics-wrap` containing weekly, monthly, and quarterly rows with a Period column.
- **Position_Table**: The existing Table_View, containing Open Date and Close Date columns.
- **Expanded_Execution_Rows**: The existing sub-table rendered under a position row when the row is expanded, containing a Date column.
- **Explore_Panel**: The existing per-symbol explore slide-in panel that contains an Executions section.
- **Chart_Host**: A container element that hosts a TradingView chart widget. There are two classes in the Dashboard — `.tv-chart-host` in the Explore_Panel and `.dd-sym-chart-host` in the Day_Exploration_Panel's symbol cards.
- **Chart_Host_Scope**: One of the two Chart_Host variants — `explore` for `.tv-chart-host` hosts and `daydetail` for `.dd-sym-chart-host` hosts. Each scope has an independent persisted height.
- **Chart_Host_Min_Height**: The minimum allowed height of a Chart_Host, equal to its current default height. Persisted values smaller than this fall back to the default.
- **Chart_Host_Max_Height**: The maximum allowed height of a Chart_Host, equal to `90vh`. Persisted values larger than this fall back to the default.
- **Chart_Host_Default_Height**: The original default height for a Chart_Host, recorded in a `data-default-height` attribute on the host element so the fallback value is always available without reading a constant from JS.
- **Chart_Host_Storage_Keys**: The two `localStorage` keys used to persist Chart_Host heights — `tj_tv_explore_height` for the `explore` scope and `tj_tv_daydetail_height` for the `daydetail` scope. Values are stored as integer pixel strings.
- **Heatmap_Alpha_Formula**: The function that maps a normalized intensity value in `[0, 1]` to an RGBA alpha value applied to a calendar day cell's background. Current value is `0.08 + 0.37 * intensity`. New value is `0.15 + 0.60 * intensity`.
- **Heatmap_Text_Colors**: The hex color values used for P&L text inside a colored calendar cell — `#15803d` for green cells and `#b91c1c` for red cells. Selected to meet WCAG AA contrast (4.5:1) against the brightest cell background produced by the Heatmap_Alpha_Formula.
- **Today_Cell_Outline**: The 2px accent outline drawn on the current day's calendar cell, unchanged in this phase but required to remain visible against the brighter backgrounds.
- **Open_Popover_Set**: The set of dismissible overlay controls on the Dashboard — Tools_Dropdown, period popover, import-log popover, column filter popup, symbol filter popover, tag filter popover, and the bulk-tag dropdown. At most one member of this set may be open at any moment.
- **System**: The combined TradeLab frontend (`dashboard.html`) and `server.py` backend that together serve the Dashboard.

## Requirements

### Requirement 1: Header Restructure into Three Rows

**User Story:** As a trader using the Dashboard, I want the header to be organized into a clear three-row layout, so that the filter row is not cluttered with infrequent actions and the contextual bars only appear when I need them.

#### Acceptance Criteria

1. THE Dashboard SHALL render the Header_Rows as three distinct rows in the order Row_1, Row_2, Row_3.
2. THE Dashboard SHALL always render Row_1 and Row_2 regardless of application state.
3. THE Dashboard SHALL render Row_3 only when at least one of its contextual bars is applicable as defined in Requirement 5.
4. THE Row_1 SHALL contain, left to right, the TradeLab logo, a flexible spacer, the Live_Mode_Badge, the Generated_At_Label, the Tools_Button, and the Help_Icon.
5. THE Row_2 SHALL contain, left to right, `#period-btn`, the Today_Button, the account filter, the type filter, the symbol filter, the tag filter, and the Reset_Button.
6. THE Dashboard SHALL preserve the existing behavior of the Live_Mode_Badge, the Generated_At_Label, and the Help_Icon exactly as they behave today aside from their placement in Row_1.
7. THE Row_1 SHALL use a single `margin-left: auto` or a `flex: 1 1 auto` spacer to push the right-hand group of controls to the right edge, and SHALL NOT layer two `margin-left: auto` children in the same flex container.
8. THE Header_Rows SHALL use `gap` on each flex row rather than per-child `margin-left` or `margin-right` for spacing between controls.

### Requirement 2: Tools Dropdown

**User Story:** As a trader, I want a single Tools menu that groups infrequent actions, so that Row_2 stays focused on filters and I can still reach Bulk_Tag, Export_Edits, Accounts, Import_Log, and the new Backup_DB action from one place.

#### Acceptance Criteria

1. THE Row_1 SHALL render the Tools_Button with the label `⚙️ Tools` and a maximum rendered width of approximately 80 pixels.
2. WHEN the user clicks the Tools_Button, THE Dashboard SHALL open the Tools_Dropdown as a popover anchored below the Tools_Button.
3. THE Tools_Dropdown SHALL contain the Tools_Items in this order: Bulk_Tag, Export_Edits, Accounts, Import_Log, Backup_DB.
4. WHEN the user clicks Bulk_Tag inside the Tools_Dropdown, THE Dashboard SHALL start bulk-tag mode using the same code path as the existing Row_2 Bulk_Tag control and SHALL close the Tools_Dropdown.
5. WHEN the user clicks Export_Edits inside the Tools_Dropdown, THE Dashboard SHALL trigger the existing Export_Edits action and SHALL close the Tools_Dropdown.
6. WHEN the user clicks Accounts inside the Tools_Dropdown, THE Dashboard SHALL open the existing account manager panel and SHALL close the Tools_Dropdown.
7. WHEN the user clicks Import_Log inside the Tools_Dropdown, THE Dashboard SHALL toggle the existing import-log popover and SHALL close the Tools_Dropdown.
8. WHEN the user clicks Backup_DB inside the Tools_Dropdown, THE Dashboard SHALL issue a request to the Backup_DB_Endpoint and SHALL close the Tools_Dropdown.
9. WHEN the user clicks anywhere outside the Tools_Dropdown and its trigger, THE Dashboard SHALL close the Tools_Dropdown.
10. WHEN the user presses the Escape key while the Tools_Dropdown is open, THE Dashboard SHALL close the Tools_Dropdown.
11. THE System SHALL expose the Backup_DB_Endpoint at the path `/api/backup-db` responding to the POST method.
12. WHEN the Backup_DB_Endpoint is invoked, THE System SHALL copy `trades.db` to `trades.db.backup-YYYYMMDD-HHMMSS` in the same directory as `trades.db`, where `YYYYMMDD-HHMMSS` is the server-local timestamp at invocation.
13. WHEN the Backup_DB_Endpoint succeeds, THE System SHALL respond with HTTP 200 and a JSON body containing the created backup filename.
14. IF the Backup_DB_Endpoint fails to copy the database file, THEN THE System SHALL respond with an HTTP 5xx status and a JSON body containing an error message, and SHALL NOT leave a partially written backup file on disk.
15. WHEN the Backup_DB action completes, THE Dashboard SHALL display a short inline confirmation of the created backup filename or the error returned by the Backup_DB_Endpoint.

### Requirement 3: Today Button

**User Story:** As a trader, I want a one-click Today button next to the period picker, so that I can jump to today's data without opening the period popover.

#### Acceptance Criteria

1. THE Row_2 SHALL render the Today_Button immediately to the right of `#period-btn` with the label `Today`.
2. WHEN the user clicks the Today_Button, THE Dashboard SHALL invoke `selectPeriod('today')` exactly once.
3. THE Dashboard SHALL trigger at most one `applyFilters()` call per Today_Button click.
4. WHERE the current period is `today`, THE Today_Button SHALL render with the same active styling applied to `#period-btn` when a period is active.
5. WHERE the current period is not `today`, THE Today_Button SHALL render with its default non-active styling.
6. THE Today_Button SHALL be reachable via Tab key focus and SHALL activate on Enter or Space key press.

### Requirement 4: Reset Button Placement

**User Story:** As a trader, I want the Reset button to stay in Row_2 where I already use it, so that the restructure does not change where I reach for it.

#### Acceptance Criteria

1. THE Row_2 SHALL render the Reset_Button as its rightmost element.
2. THE Dashboard SHALL preserve the existing Reset_Button behavior unchanged from its current implementation.
3. THE Row_2 SHALL NOT contain the Bulk_Tag, Export_Edits, Accounts, or Import_Log controls, because those controls have moved into the Tools_Dropdown.

### Requirement 5: Contextual Row 3

**User Story:** As a trader, I want the contextual actions (clear column filters, cancel bulk-tag mode) to only appear when they apply, so that the header stays compact when I'm not using them.

#### Acceptance Criteria

1. WHEN at least one column filter is active, THE Dashboard SHALL render the Column_Filters_Bar inside Row_3 displaying the text "N column filters active" where N is the current count, followed by an `✕ Clear Col Filters` action.
2. WHEN the user clicks `✕ Clear Col Filters` inside the Column_Filters_Bar, THE Dashboard SHALL clear all active column filters using the same code path as the existing `✕ Col Filters` control and SHALL hide the Column_Filters_Bar when the count reaches zero.
3. WHEN bulk-tag mode is on, THE Dashboard SHALL render the Bulk_Tag_Bar inside Row_3 displaying the text "N selected" where N is the number of selected rows, followed by the Bulk_Tag_Input and a Cancel action.
4. WHEN the user submits the Bulk_Tag_Input, THE Dashboard SHALL apply the entered tag to the selected rows using the existing bulk-tag implementation.
5. WHEN the user clicks Cancel inside the Bulk_Tag_Bar, THE Dashboard SHALL exit bulk-tag mode using the existing code path and SHALL hide the Bulk_Tag_Bar.
6. WHERE both the Column_Filters_Bar and the Bulk_Tag_Bar are applicable simultaneously, THE Row_3 SHALL render both bars stacked vertically inside Row_3 with the Column_Filters_Bar above the Bulk_Tag_Bar.
7. WHERE neither the Column_Filters_Bar nor the Bulk_Tag_Bar is applicable, THE Dashboard SHALL NOT render Row_3 and SHALL NOT reserve vertical space for it.

### Requirement 6: Clickable Date Call Sites

**User Story:** As a trader, I want dates in my data rows to act as links into Day Exploration, so that I can jump from any row to the full day context in one click.

#### Acceptance Criteria

1. THE Analytics_Rollup_Tables SHALL render the Period column of each weekly rollup row as a Clickable_Date whose resolved date is the Monday of that week.
2. THE Analytics_Rollup_Tables SHALL render the Period column of each monthly rollup row as a Clickable_Date whose resolved date is the first trading day in that month.
3. THE Analytics_Rollup_Tables SHALL render the Period column of each quarterly rollup row as a Clickable_Date whose resolved date is the first trading day in that quarter.
4. THE Position_Table SHALL render the Open Date column of every position row as a Clickable_Date whose resolved date is the position's open date.
5. THE Position_Table SHALL render the Close Date column of every closed position row as a Clickable_Date whose resolved date is the position's close date.
6. THE Expanded_Execution_Rows SHALL render the Date column of every execution sub-row as a Clickable_Date whose resolved date is the execution date.
7. THE Explore_Panel SHALL render every Date value in its Executions section as a Clickable_Date whose resolved date is the execution date.
8. THE Dashboard SHALL preserve the existing calendar day cell click behavior; a calendar day cell SHALL remain a Clickable_Date call site.
9. THE Dashboard SHALL NOT render a Clickable_Date at any Non_Clickable_Date_Site, including the Generated_At_Label, status badges, summary stats, and every field inside the Day_Exploration_Panel itself.
10. THE Dashboard SHALL render every Clickable_Date with `cursor: pointer` and with a visible underline that appears on hover or focus.
11. THE Dashboard SHALL make every Clickable_Date reachable via Tab key focus, either by using a `<button>` element styled inline as text or by using a `<span>` with the attributes `role="button"` and `tabindex="0"`.
12. THE Dashboard SHALL render every Non_Clickable_Date_Site with exactly the same visual treatment it has today and SHALL NOT add a pointer cursor, underline, or focus ring to it.

### Requirement 7: Clickable Date Behavior

**User Story:** As a trader, I want clicking a date anywhere on the Dashboard to open Day Exploration for that date, so that I can drill into a day from any surface without hunting for the calendar.

#### Acceptance Criteria

1. WHEN the user clicks a Clickable_Date, THE Dashboard SHALL invoke `openDayDetail(dateStr)` with the Clickable_Date's resolved date string.
2. WHEN the user activates a Clickable_Date via the Enter or Space key while it has keyboard focus, THE Dashboard SHALL invoke `openDayDetail(dateStr)` with the same resolved date string as the click path.
3. IF a Clickable_Date's resolved date string is empty, THEN THE Dashboard SHALL treat the activation as a no-op and SHALL NOT open the Day_Exploration_Panel.
4. IF a Clickable_Date's resolved date is strictly after the current local date, THEN THE Dashboard SHALL treat the activation as a no-op and SHALL NOT open the Day_Exploration_Panel.
5. THE Dashboard SHALL add an accessible label to every Clickable_Date in the form "Open day detail for YYYY-MM-DD" so that screen readers announce the target.
6. THE Dashboard SHALL NOT modify any filter state when a Clickable_Date is activated.

### Requirement 8: Resizable TradingView Chart Host

**User Story:** As a trader studying a symbol, I want to drag the bottom of a TradingView chart to change its height, so that I can give the chart more vertical space when I'm analyzing it and shrink it back when I'm not.

#### Acceptance Criteria

1. THE Dashboard SHALL apply `resize: vertical` to every Chart_Host so the browser renders a native resize handle in the bottom-right corner.
2. THE Dashboard SHALL apply `min-height: Chart_Host_Default_Height` and `max-height: 90vh` to every Chart_Host.
3. THE Dashboard SHALL set the `data-default-height` attribute on every Chart_Host to the Chart_Host_Default_Height expressed as an integer pixel value.
4. WHEN the user finishes resizing a Chart_Host (on `mouseup`, `pointerup`, or the equivalent native end-of-resize event), THE Dashboard SHALL persist the resulting pixel height to the Chart_Host_Storage_Keys entry matching the host's Chart_Host_Scope.
5. WHEN a Chart_Host is about to mount a TradingView widget, THE Dashboard SHALL read the Chart_Host_Storage_Keys entry matching the host's Chart_Host_Scope and SHALL apply the stored value as the host's `height` style before invoking `mountTradingViewWidget`.
6. WHEN the stored Chart_Host height for a scope is smaller than Chart_Host_Min_Height or larger than Chart_Host_Max_Height expressed in pixels, THE Dashboard SHALL fall back to the Chart_Host_Default_Height read from the host's `data-default-height` attribute for the initial mount.
7. WHEN the stored Chart_Host height for a scope is missing or not a valid integer, THE Dashboard SHALL fall back to the Chart_Host_Default_Height for the initial mount.
8. WHERE a user has a persisted height for the `explore` scope, THE Dashboard SHALL apply that height only to `.tv-chart-host` hosts and SHALL NOT apply it to `.dd-sym-chart-host` hosts.
9. WHERE a user has a persisted height for the `daydetail` scope, THE Dashboard SHALL apply that height only to `.dd-sym-chart-host` hosts and SHALL NOT apply it to `.tv-chart-host` hosts.
10. WHEN the user closes and reopens the Explore_Panel, THE Dashboard SHALL use the last persisted `explore` scope height as the initial Chart_Host height on reopen.
11. WHEN the user reloads the page, THE Dashboard SHALL use the last persisted heights for both scopes on the first Chart_Host mount after reload.

### Requirement 9: Calendar Heatmap Brightness

**User Story:** As a trader glancing at the calendar, I want the daily P&L color intensity to be clearly visible instead of muddy, so that I can read magnitude at a glance.

#### Acceptance Criteria

1. THE Dashboard SHALL compute the Heatmap_Alpha_Formula as `0.15 + 0.60 * intensity` for every calendar day cell where `intensity` is the normalized daily-delta intensity in `[0, 1]`.
2. THE Dashboard SHALL apply the resulting alpha value to the green or red background color of the cell according to the sign of the daily delta.
3. THE Dashboard SHALL preserve the existing `.cal-day.neu` background treatment for flat days with zero intensity and SHALL NOT apply the Heatmap_Alpha_Formula to flat cells.
4. THE Dashboard SHALL render the P&L text inside a green calendar cell using the Heatmap_Text_Colors value `#15803d`.
5. THE Dashboard SHALL render the P&L text inside a red calendar cell using the Heatmap_Text_Colors value `#b91c1c`.
6. THE Dashboard SHALL achieve a minimum contrast ratio of 4.5:1 between the Heatmap_Text_Colors and the brightest cell background produced by the Heatmap_Alpha_Formula at `intensity == 1.0`, measured against the underlying page background color as the composition base.
7. THE Dashboard SHALL preserve the Today_Cell_Outline 2px accent outline on the current day cell and SHALL ensure the outline remains visible against both the brightest green and brightest red cell backgrounds produced by the new Heatmap_Alpha_Formula.
8. THE Dashboard SHALL NOT use `var(--foo)` inside any SVG presentation attribute introduced or modified by this requirement, in compliance with the cross-device-compatibility steering rule.

### Requirement 10: Zero Regression of Existing Controls and Views

**User Story:** As a trader relying on the current Dashboard behavior, I want every existing control to keep working unchanged, so that the polish pass does not break my flow.

#### Acceptance Criteria

1. THE Dashboard SHALL preserve the existing Bulk_Tag, Export_Edits, Accounts, and Import_Log code paths unchanged from their current implementations; this phase only changes how they are reached (via the Tools_Dropdown instead of top-level Row_2 controls).
2. THE Position_Table SHALL preserve every existing column, sort, filter, selection, edit, and expand behavior unchanged aside from the Clickable_Date treatment applied to the Open Date and Close Date columns.
3. THE Analytics_Rollup_Tables SHALL preserve every existing row, column, value, and aggregation behavior unchanged aside from the Clickable_Date treatment applied to the Period column.
4. THE Day_Exploration_Panel SHALL preserve every existing section, control, and behavior unchanged.
5. THE Explore_Panel SHALL preserve every existing section, control, and behavior unchanged aside from the Clickable_Date treatment in its Executions section and the Chart_Host resize handle on `.tv-chart-host`.
6. THE calendar view SHALL preserve every existing control and behavior unchanged aside from the Heatmap_Alpha_Formula update, the Heatmap_Text_Colors update, and the preserved Today_Cell_Outline.
7. THE Dashboard SHALL NOT introduce any new Python package dependency, frontend framework, npm dependency, or build step as part of this phase.
8. THE System SHALL NOT introduce any schema change, new database table, or new database column as part of this phase; the only backend change is the addition of the Backup_DB_Endpoint.

### Requirement 11: Cross-Device Compatibility

**User Story:** As a user who opens the Dashboard from both Windows Chrome and macOS Chrome and from wide and narrow viewports, I want the new UI to render consistently, so that the polish looks the same on every device I use.

#### Acceptance Criteria

1. THE Dashboard SHALL NOT use `var()` inside any SVG presentation attribute (`fill`, `stroke`, `color`, `stop-color`) introduced or modified by this phase; hex literals SHALL be used instead.
2. THE Dashboard SHALL NOT layer two `margin-left: auto` flex children in the same flex container within any new or modified layout in the Header_Rows or Row_3.
3. THE Dashboard SHALL prefer `gap` on flex and grid containers over per-child `margin` for spacing between controls introduced or repositioned by this phase.
4. THE Dashboard SHALL render correctly at viewport widths of 1440 pixels and wider without horizontal overflow in Row_1, Row_2, or Row_3.
5. THE Dashboard SHALL render correctly at viewport widths below 720 pixels without hiding any control that is reachable at wider viewports; Row_2 and Row_3 MAY wrap to multiple visual lines at narrow widths.
6. THE Dashboard SHALL be verified on both Windows Chrome and macOS Chrome before this phase is considered complete.

### Requirement 12: Correctness Properties

**User Story:** As the maintainer of the Phase 6 UI behavior, I want a set of invariants that the new controls uphold under arbitrary interactions, so that regressions are catchable by property-based tests.

#### Acceptance Criteria

1. WHEN the user clicks any item inside the Tools_Dropdown, THE Dashboard SHALL run the item's action and close the Tools_Dropdown within the same event dispatch (property P1).
2. WHEN the user clicks anywhere outside the Tools_Dropdown and its trigger, OR presses the Escape key while the Tools_Dropdown is open, THE Dashboard SHALL close the Tools_Dropdown (property P2).
3. THE Dashboard SHALL maintain the invariant that at most one member of the Open_Popover_Set is open at any moment; opening any member SHALL close every other member first (property P3).
4. WHEN the user clicks the Today_Button, THE Dashboard SHALL set the current period to `today` and SHALL trigger exactly one `applyFilters()` invocation (property P4).
5. IF a Clickable_Date's resolved date string is empty OR is strictly after the current local date, THEN THE Dashboard SHALL treat the activation as a no-op and SHALL NOT open the Day_Exploration_Panel (property P5).
6. THE Dashboard SHALL maintain the invariant that the persisted Chart_Host height for each Chart_Host_Scope survives closing and reopening the Explore_Panel and surviving a full page reload, and that a persisted value outside `[Chart_Host_Min_Height, Chart_Host_Max_Height]` falls back to the Chart_Host_Default_Height for the next mount (property P6).
7. FOR ALL inputs passed to the Heatmap_Alpha_Formula where the resulting intensity is non-zero, THE computed alpha SHALL lie within the closed interval `[0.15, 0.75]`; FOR ALL inputs with zero intensity, THE computed alpha SHALL be 0 (property P7).
8. THE Dashboard SHALL maintain the invariant that every new interactive element (Tools_Button, Today_Button, every Clickable_Date, and every Chart_Host resize affordance) is reachable via Tab key focus and activates on Enter or Space key press (property P8).
