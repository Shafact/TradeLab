# TradeLab — Manual Steps Reference

Commands and actions that need to be done outside of Kiro (in the browser, terminal, etc.).

---

## Browser Console Commands

Run these in the browser DevTools Console (F12 → Console tab) at `http://localhost:8765`.

### Clear saved column order
```
localStorage.removeItem('tj_col_order')
```
- **When**: After new columns are added or removed from the dashboard. If headers and data rows look misaligned (e.g., "Duration" column shows dates, "Open Date" shows durations).
- **Why**: The dashboard saves your custom column order in localStorage. When new columns are added to the code, the saved order becomes stale and causes misalignment.
- **After**: Refresh the page (Ctrl+Shift+R). Columns will reset to the default order with new columns included.

### Clear saved price cache
```
localStorage.removeItem('tj_price_cache')
```
- **When**: If live prices seem stale or missing fields (e.g., daily change % not showing).
- **Why**: Prices are cached in localStorage to avoid re-fetching on every page load. If the server response format changes (new fields added), old cached entries won't have the new fields.
- **After**: Refresh the page. Fresh prices will be fetched from Yahoo Finance.

### Clear all localStorage
```
localStorage.clear()
```
- **When**: Nuclear option if something looks wrong and you're not sure which cache is stale.
- **Why**: Clears all saved state: column order, column filters, price cache, column widths.
- **After**: Refresh the page. Everything resets to defaults.

### Force re-render live price cells
```
updateLivePriceCells()
```
- **When**: If prices loaded but the display hasn't updated (cells still show "…").
- **Why**: Sometimes the render cycle completes before prices arrive. This forces a re-render of all price-dependent cells.
- **After**: Immediate — cells update in place.

### Check live price data for a symbol
```
console.log(livePrices['SPY'])
```
- **When**: Debugging price display issues. Replace `SPY` with any symbol.
- **Why**: Shows the raw price data including `price`, `eod`, and `previousClose`.

---

## Terminal Commands

### Start the server

| OS | Command |
|---|---|
| Windows | `.\start.ps1` |
| Mac/Linux | `./start.sh` |

- **When**: To launch TradeLab. Starts the server and opens the browser.

### Stop the server

| OS | Command |
|---|---|
| Windows | `.\stop.ps1` |
| Mac/Linux | `./stop.sh` |

- **When**: To shut down the server process.

### Restart the server (after code changes)

| OS | Command |
|---|---|
| Windows | `.\stop.ps1; .\start.ps1` |
| Mac/Linux | `./stop.sh && ./start.sh` |

- **When**: After any change to `server.py` or `src/db.py`. The server reads Python files at startup — code changes require a restart.
- **Why**: Unlike `dashboard.html` (which is re-served on every request), Python code is loaded once into memory.

### Import a CSV

| OS | Command |
|---|---|
| Windows | `python import_daily.py <path_to_csv>` |
| Mac/Linux | `python3 import_daily.py <path_to_csv>` |

- **When**: After exporting trade history from your brokerage.
- **After**: Refresh the browser to see new data.

### Import all new CSVs from inputs/

| OS | Command |
|---|---|
| Windows | `.\update.ps1` |
| Mac/Linux | `./update.sh` |

- **When**: After dropping new CSV files into the `inputs/` folder.

### Import a specific CSV via update script

| OS | Command |
|---|---|
| Windows | `.\update.ps1 <path_to_csv>` |
| Mac/Linux | `./update.sh <path_to_csv>` |

### Git sync (pull + commit + push)

| OS | Command |
|---|---|
| Windows | `.\sync.ps1 "optional message"` |
| Mac/Linux | `./sync.sh "optional message"` |

- **When**: To sync local changes with the remote repository.

---

## When to Restart vs When to Refresh

| Changed file | Action needed |
|---|---|
| `dashboard.html` | Browser refresh (Ctrl+Shift+R for hard refresh) |
| `server.py` | Stop + restart server, then refresh browser |
| `src/db.py` | Stop + restart server, then refresh browser |
| `src/importers/*.py` | No restart needed (only used during import) |
| New columns added | Clear `tj_col_order` in console, then refresh |
| Price format changed | Clear `tj_price_cache` in console, then refresh |
