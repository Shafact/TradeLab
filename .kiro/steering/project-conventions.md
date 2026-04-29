# TradeLab — Project Conventions

## Hard Rules
- Zero external Python dependencies. Python 3 stdlib only.
- No frontend frameworks. Vanilla HTML/CSS/JS only.
- No build steps, no npm, no bundlers.
- SQLite is the only database. Single file: `trades.db`.
- All prices come from Yahoo Finance v8 API via the `server.py` proxy.

## Code Patterns
- All importers follow the same structure: parse CSV → hash-based dedup with occurrence counting → insert into `trades` table → return (inserted, skipped).
- Positions are rebuilt from scratch on every import via FIFO matching in `rebuild_positions()`. Never update positions incrementally.
- `data.js` is regenerated on every import via `generate_data_js()`. The dashboard reads it on page load.
- Use atomic writes (temp file + `os.replace`) for generated files like `data.js`.
- The `/api/db` endpoint has SQL guards — only SELECT for queries, allowlisted DML for execute.

## File Conventions
- Generated files (`data.js`, `import_status.json`, `trades.db`) are gitignored.
- Personal data (CSVs, `account_nicknames.json`) is gitignored.
- Shell scripts (`.sh`) for Mac/Linux, PowerShell scripts (`.ps1`) for Windows — keep both in sync.
- Spec docs live in `.kiro/specs/<feature-name>/`. Never delete completed specs.
- Update `docs/` (ARCHITECTURE, CHANGELOG, HANDOFF, KNOWN_ISSUES) after implementing features.

## Architecture Reference
- See `docs/ARCHITECTURE.md` for DB schema, FIFO logic, data flow, and server endpoints.
- See `docs/IDEAS.md` for planned features and design thinking.
- See `docs/BACKLOG.md` for prioritized feature list.
