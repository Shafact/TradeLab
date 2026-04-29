"""
src/db.py — Core database logic: schema, FIFO position builder, data.js generator.
"""
import sqlite3
import hashlib
import os
import json
import tempfile
from datetime import datetime, timezone
from collections import defaultdict

BASE_DIR  = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH   = os.path.join(BASE_DIR, 'trades.db')
DATA_JS   = os.path.join(BASE_DIR, 'data.js')
STATUS_JS = os.path.join(BASE_DIR, 'import_status.json')

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT    NOT NULL,
    symbol        TEXT    NOT NULL,
    side          TEXT    NOT NULL,
    currency      TEXT    DEFAULT 'USD',
    underlying    TEXT,
    asset_type    TEXT    DEFAULT 'stock',
    price         REAL,
    quantity      REAL,
    commission    REAL    DEFAULT 0,
    fees          REAL    DEFAULT 0,
    stop_loss     REAL,
    profit_target REAL,
    tags          TEXT,
    notes         TEXT,
    spread_id     TEXT,
    account       TEXT    DEFAULT 'default',
    brokerage     TEXT    DEFAULT 'Manual',
    source_file   TEXT,
    import_hash   TEXT    UNIQUE,
    realized_pnl  REAL,
    created_at    TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS positions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol          TEXT NOT NULL,
    account         TEXT DEFAULT 'default',
    brokerage       TEXT DEFAULT 'Manual',
    asset_type      TEXT DEFAULT 'stock',
    underlying      TEXT,
    spread_id       TEXT,
    open_date       TEXT,
    close_date      TEXT,
    status          TEXT DEFAULT 'open',
    direction       TEXT DEFAULT 'long',
    total_buy_qty   REAL DEFAULT 0,
    total_sell_qty  REAL DEFAULT 0,
    remaining_qty   REAL DEFAULT 0,
    avg_buy_price   REAL,
    avg_sell_price  REAL,
    buy_cost_basis  REAL DEFAULT 0,
    sell_cost_basis REAL DEFAULT 0,
    realized_pnl         REAL DEFAULT 0,
    total_commission     REAL DEFAULT 0,
    total_fees           REAL DEFAULT 0,
    fifo_avg_buy_closed  REAL,
    fifo_avg_buy_open    REAL,
    last_sell_price      REAL,
    stop_loss            REAL,
    profit_target        REAL,
    tags                 TEXT,
    notes                TEXT,
    updated_at           TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS position_trades (
    position_id INTEGER NOT NULL REFERENCES positions(id) ON DELETE CASCADE,
    trade_id    INTEGER NOT NULL REFERENCES trades(id)    ON DELETE CASCADE,
    PRIMARY KEY (position_id, trade_id)
);

CREATE INDEX IF NOT EXISTS idx_t_symbol  ON trades(symbol);
CREATE INDEX IF NOT EXISTS idx_t_date    ON trades(date);
CREATE INDEX IF NOT EXISTS idx_t_account ON trades(account);
CREATE INDEX IF NOT EXISTS idx_t_hash    ON trades(import_hash);
CREATE INDEX IF NOT EXISTS idx_p_symbol  ON positions(symbol);
CREATE INDEX IF NOT EXISTS idx_p_status  ON positions(status);
CREATE INDEX IF NOT EXISTS idx_p_account ON positions(account);

CREATE TABLE IF NOT EXISTS daily_prices (
    symbol      TEXT NOT NULL,
    date        TEXT NOT NULL,
    close_price REAL NOT NULL,
    open        REAL,                  -- Phase 7: OHLCV, nullable
    high        REAL,                  -- Phase 7
    low         REAL,                  -- Phase 7
    volume      INTEGER,               -- Phase 7
    fetched_at  TEXT DEFAULT (datetime('now')),
    UNIQUE(symbol, date)
);
CREATE INDEX IF NOT EXISTS idx_dp_symbol_date ON daily_prices(symbol, date);

-- Phase 8: Notes system — per-day journal entries.
CREATE TABLE IF NOT EXISTS day_notes (
    date       TEXT PRIMARY KEY,            -- YYYY-MM-DD
    body       TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

-- Phase 8: Notes system — image attachments for day notes and position notes.
CREATE TABLE IF NOT EXISTS attachments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type    TEXT NOT NULL CHECK(owner_type IN ('day', 'position')),
    owner_key     TEXT NOT NULL,            -- date for 'day', positions.id as str for 'position'
    filename      TEXT NOT NULL,            -- relative path: "2026/04/abc123.png"
    original_name TEXT,
    mime_type     TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    created_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_att_owner ON attachments(owner_type, owner_key);

-- Phase 11: Cash Flows — deposits, withdrawals, internal transfers, dividends,
-- interest, fees, tax withholdings, contributions, rollovers, conversions.
-- NOT trades. Routed from Fidelity CSV rows that previously got silently
-- skipped. See .kiro/specs/cash-flows-v1/ for the full spec.
CREATE TABLE IF NOT EXISTS cash_flows (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    date                 TEXT    NOT NULL,           -- ISO 8601, same shape as trades.date
    account              TEXT    NOT NULL,
    brokerage            TEXT    NOT NULL,
    type                 TEXT    NOT NULL,           -- see Cash_Flow_Type enum in spec
    amount               REAL    NOT NULL,           -- signed; + = money in, - = money out
    symbol               TEXT,                        -- populated for DIVIDEND, REINVESTMENT, etc.
    description          TEXT,                        -- raw Description + Action for audit
    counterparty_account TEXT,                        -- for paired INTERNAL_TRANSFER rows
    paired_flow_id       INTEGER REFERENCES cash_flows(id),
    source_file          TEXT,
    import_hash          TEXT    NOT NULL UNIQUE,
    raw_action           TEXT,                        -- verbatim Fidelity Action cell
    created_at           TEXT    DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_cf_account ON cash_flows(account, brokerage);
CREATE INDEX IF NOT EXISTS idx_cf_date    ON cash_flows(date);
CREATE INDEX IF NOT EXISTS idx_cf_type    ON cash_flows(type);

-- Phase 11: Per-account metadata. is_external flags accounts like employer
-- 401(k) plans that should be skipped from cash-flow ingestion in V1 and
-- excluded from equity/return analysis in Phase 12.
-- Phase 12: opening_balance + opening_date anchor the equity curve for
-- accounts whose history predates the earliest imported CSV.
CREATE TABLE IF NOT EXISTS accounts (
    account          TEXT    NOT NULL,
    brokerage        TEXT    NOT NULL,
    is_external      INTEGER NOT NULL DEFAULT 0,
    display_name     TEXT,
    notes            TEXT,
    opening_balance  REAL    NOT NULL DEFAULT 0,
    opening_date     TEXT,
    created_at       TEXT    DEFAULT (datetime('now')),
    PRIMARY KEY (account, brokerage)
);
"""

# Phase 7 — additive OHLCV columns. Runs on every init_db() via the Python
# migration loop below; idempotent because each ADD COLUMN is guarded by a
# PRAGMA table_info check. No version tracking needed.
_OHLCV_COLS = (
    ('open',   'REAL'),
    ('high',   'REAL'),
    ('low',    'REAL'),
    ('volume', 'INTEGER'),
)

# Phase 12 — additive accounts columns for opening balance + opening date.
# Same idempotent-migration pattern as the OHLCV columns above.
_ACCOUNTS_COLS = (
    ('opening_balance', 'REAL NOT NULL DEFAULT 0'),
    ('opening_date',    'TEXT'),
)


# ── DB helpers ───────────────────────────────────────────────────────────────

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    # Phase 7: idempotent OHLCV migration for existing pre-Phase-7 databases.
    # Fresh installs already have the columns via the CREATE TABLE above, so
    # the `existing` set below contains all four names and every ALTER is a
    # no-op. For upgraded databases, the ADD COLUMNs fire once and leave
    # existing rows with NULL OHLCV (lazy migration per design 1).
    existing = {row['name'] for row in conn.execute("PRAGMA table_info(daily_prices)")}
    for col, decl in _OHLCV_COLS:
        if col not in existing:
            conn.execute(f"ALTER TABLE daily_prices ADD COLUMN {col} {decl}")

    # Phase 12: idempotent accounts migration. Pre-Phase-12 rows get
    # opening_balance=0, opening_date=NULL. User sets values via
    # tools/set_opening_balance.py or POST /api/db.
    existing_ac = {row['name'] for row in conn.execute("PRAGMA table_info(accounts)")}
    for col, decl in _ACCOUNTS_COLS:
        if col not in existing_ac:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {col} {decl}")

    conn.commit()


def parse_float(val):
    if val is None:
        return None
    s = str(val).strip().replace(',', '')
    if s in ('', '-', 'N/A', 'None', 'n/a', 'NA'):
        return None
    try:
        return float(s.lstrip('$').strip())
    except ValueError:
        return None


def make_hash(*parts):
    key = '|'.join(str(p) for p in parts)
    return hashlib.sha256(key.encode()).hexdigest()


# ── FIFO position builder ────────────────────────────────────────────────────

def rebuild_positions(conn):
    """Drop and rebuild the positions table via FIFO matching."""
    print("  Positions: rebuilding (FIFO per symbol+account+brokerage)…")
    conn.execute("DELETE FROM position_trades")
    conn.execute("DELETE FROM positions")
    conn.commit()

    trades = conn.execute(
        "SELECT * FROM trades ORDER BY date ASC, id ASC"
    ).fetchall()

    groups: dict = defaultdict(list)
    for t in trades:
        groups[(t['symbol'], t['account'], t['brokerage'])].append(dict(t))

    total = 0
    for key, group in sorted(groups.items()):
        total += _fifo(conn, *key, group)
    conn.commit()
    print(f"  Positions: {total} created")


def _new_pos(symbol, account, brokerage, trade):
    return dict(
        symbol=symbol, account=account, brokerage=brokerage,
        asset_type=trade.get('asset_type', 'stock'),
        underlying=trade.get('underlying'),
        spread_id=trade.get('spread_id'),
        open_date=trade['date'], close_date=None,
        status='open', direction='long',
        total_buy_qty=0.0, total_sell_qty=0.0, remaining_qty=0.0,
        buy_cost_basis=0.0, sell_cost_basis=0.0, realized_pnl=0.0,
        total_commission=0.0, total_fees=0.0,
        _matched_buy_cost=0.0, _matched_buy_qty=0.0,
        _last_sell_price=None,
        stop_loss=trade.get('stop_loss'),
        profit_target=trade.get('profit_target'),
        tags=trade.get('tags'), notes=trade.get('notes'),
        _ids=[], _lots=[],
    )


def _fifo(conn, symbol, account, brokerage, trades):
    positions, active = [], None
    trade_pnl = {}

    for t in trades:
        qty   = abs(float(t.get('quantity') or 0))
        price = float(t.get('price') or 0)
        side  = (t.get('side') or '').strip().lower()
        comm  = float(t.get('commission') or 0)
        fees  = float(t.get('fees') or 0)

        if qty == 0 or side not in ('buy', 'sell'):
            continue

        if active is None or active['status'] == 'closed':
            active = _new_pos(symbol, account, brokerage, t)
            positions.append(active)

        active['total_commission'] += comm
        active['total_fees']       += fees
        active['_ids'].append(t['id'])
        lots = active['_lots']
        rem  = qty
        exec_pnl = 0.0

        if side == 'buy':
            while rem > 0 and lots and lots[0]['side'] == 'short':
                lot     = lots[0]
                matched = min(rem, lot['qty'])
                pnl_chunk = (lot['price'] - price) * matched
                exec_pnl                  += pnl_chunk
                active['realized_pnl']    += pnl_chunk
                active['buy_cost_basis']  += price * matched
                active['total_buy_qty']   += matched
                active['remaining_qty']   += matched
                lot['qty'] -= matched
                rem        -= matched
                if lot['qty'] < 1e-6:
                    lots.pop(0)
            if rem > 0:
                lots.append({'qty': rem, 'price': price, 'side': 'long'})
                active['buy_cost_basis'] += price * rem
                active['total_buy_qty']  += rem
                active['remaining_qty']  += rem
                active['direction']       = 'long'
            trade_pnl[t['id']] = exec_pnl if exec_pnl != 0.0 else None

        elif side == 'sell':
            while rem > 0 and lots and lots[0]['side'] == 'long':
                lot     = lots[0]
                matched = min(rem, lot['qty'])
                pnl_chunk = (price - lot['price']) * matched
                exec_pnl                       += pnl_chunk
                active['realized_pnl']         += pnl_chunk
                active['sell_cost_basis']       += price * matched
                active['total_sell_qty']        += matched
                active['remaining_qty']         -= matched
                active['_matched_buy_cost']     += lot['price'] * matched
                active['_matched_buy_qty']      += matched
                lot['qty'] -= matched
                rem        -= matched
                if lot['qty'] < 1e-6:
                    lots.pop(0)
            if rem > 0:
                lots.append({'qty': rem, 'price': price, 'side': 'short'})
                active['sell_cost_basis'] += price * rem
                active['total_sell_qty']  += rem
                active['remaining_qty']   -= rem
                active['direction']        = 'short'
            active['_last_sell_price'] = price
            trade_pnl[t['id']] = exec_pnl if exec_pnl != 0.0 else None

        if abs(active['remaining_qty']) < 1e-4:
            active['remaining_qty'] = 0.0
            active['status']        = 'closed'
            active['close_date']    = t['date']

    for tid, pnl in trade_pnl.items():
        conn.execute("UPDATE trades SET realized_pnl=? WHERE id=?", (pnl, tid))

    count = 0
    for pos in positions:
        tbq = pos['total_buy_qty']
        tsq = pos['total_sell_qty']
        mbq = pos['_matched_buy_qty']
        open_lots      = [l for l in pos['_lots'] if l['side'] == 'long']
        open_lots_qty  = sum(l['qty'] for l in open_lots)
        open_lots_cost = sum(l['price'] * l['qty'] for l in open_lots)
        fifo_avg_open   = open_lots_cost / open_lots_qty if open_lots_qty > 1e-9 else None
        fifo_avg_closed = pos['_matched_buy_cost'] / mbq if mbq > 1e-9 else None
        conn.execute("""
            INSERT INTO positions
              (symbol,account,brokerage,asset_type,underlying,spread_id,
               open_date,close_date,status,direction,
               total_buy_qty,total_sell_qty,remaining_qty,
               avg_buy_price,avg_sell_price,buy_cost_basis,sell_cost_basis,
               realized_pnl,total_commission,total_fees,
               fifo_avg_buy_closed,fifo_avg_buy_open,last_sell_price,
               stop_loss,profit_target,tags,notes)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            pos['symbol'], pos['account'], pos['brokerage'],
            pos['asset_type'], pos['underlying'], pos['spread_id'],
            pos['open_date'], pos['close_date'], pos['status'], pos['direction'],
            tbq, tsq, pos['remaining_qty'],
            pos['buy_cost_basis'] / tbq if tbq > 0 else None,
            pos['sell_cost_basis'] / tsq if tsq > 0 else None,
            pos['buy_cost_basis'], pos['sell_cost_basis'],
            pos['realized_pnl'], pos['total_commission'], pos['total_fees'],
            fifo_avg_closed, fifo_avg_open, pos['_last_sell_price'],
            pos['stop_loss'], pos['profit_target'], pos['tags'], pos['notes'],
        ))
        pos_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        count += 1
        for tid in pos['_ids']:
            conn.execute(
                "INSERT OR IGNORE INTO position_trades VALUES (?,?)",
                (pos_id, tid)
            )
    return count


# ── data.js generator ────────────────────────────────────────────────────────

DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']


def _parse_date(s):
    if not s:
        return None
    s = s.strip().replace('+0000', '+00:00')
    for fmt in ('%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%dT%H:%M:%S',
                '%Y-%m-%d %H:%M:%S', '%Y-%m-%d'):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def generate_data_js(conn):
    """Query the DB and write data.js for the dashboard."""
    print("  data.js:   generating…")

    pos_rows = conn.execute(
        "SELECT p.* FROM positions p ORDER BY p.open_date DESC"
    ).fetchall()

    trade_rows = conn.execute("""
        SELECT t.*, pt.position_id
        FROM trades t
        JOIN position_trades pt ON pt.trade_id = t.id
        ORDER BY t.date ASC
    """).fetchall()

    trades_by_pos: dict = defaultdict(list)
    for r in trade_rows:
        trades_by_pos[r['position_id']].append(dict(r))

    positions    = []
    closed_pnl   = 0.0
    total_comm   = 0.0
    total_fees   = 0.0
    gross_profit = 0.0
    gross_loss   = 0.0
    win_count    = 0
    loss_count   = 0
    pnl_by_date: dict = defaultdict(float)
    pnl_by_hour: dict = defaultdict(float)
    pnl_by_dow:  dict = defaultdict(float)

    for p in pos_rows:
        pd = dict(p)
        pd['trades'] = trades_by_pos.get(pd['id'], [])
        pd['total_volume'] = sum(
            abs((t.get('price') or 0) * (t.get('quantity') or 0))
            for t in pd['trades']
        )
        positions.append(pd)

        total_comm += pd.get('total_commission') or 0
        total_fees += pd.get('total_fees') or 0

        if pd['status'] == 'closed':
            rpnl = pd.get('realized_pnl') or 0
            closed_pnl += rpnl
            if rpnl > 0:
                win_count    += 1
                gross_profit += rpnl
            elif rpnl < 0:
                loss_count  += 1
                gross_loss  += abs(rpnl)

            dt = _parse_date(pd.get('close_date'))
            if dt:
                ds  = dt.strftime('%Y-%m-%d')
                dow = DOW[(dt.weekday() + 1) % 7]
                pnl_by_date[ds]      += rpnl
                pnl_by_hour[dt.hour] += rpnl
                pnl_by_dow[dow]      += rpnl

    sorted_dates = sorted(pnl_by_date.keys())
    running = 0.0
    equity_curve = []
    for d in sorted_dates:
        running += pnl_by_date[d]
        equity_curve.append({'date': d, 'equity': round(running, 2)})

    total_closed  = win_count + loss_count
    profit_factor = round(gross_profit / gross_loss, 3) if gross_loss > 0 else None

    accounts = conn.execute(
        "SELECT DISTINCT account, brokerage FROM trades ORDER BY brokerage, account"
    ).fetchall()
    asset_types = conn.execute(
        "SELECT DISTINCT asset_type FROM trades WHERE asset_type IS NOT NULL ORDER BY asset_type"
    ).fetchall()
    # Phase 12: expose the accounts metadata table (is_external, opening_balance,
    # opening_date, display_name). Consumers: Analytics account scope dropdown +
    # buildAccountEquityCurve() for opening-balance anchoring.
    accounts_meta_rows = conn.execute("""
        SELECT account, brokerage, is_external,
               COALESCE(display_name, '') AS display_name,
               COALESCE(opening_balance, 0) AS opening_balance,
               opening_date
        FROM accounts
        ORDER BY brokerage, account
    """).fetchall()

    data = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'positions': positions,
        'summary': {
            'total_realized_pnl':  round(closed_pnl, 2),
            'total_commission':    round(total_comm, 2),
            'total_fees':          round(total_fees, 2),
            'total_charges':       round(total_comm + total_fees, 2),
            'win_count':           win_count,
            'loss_count':          loss_count,
            'total_closed_trades': total_closed,
            'profit_factor':       profit_factor,
            'avg_pnl_per_trade':   round(closed_pnl / total_closed, 2) if total_closed else 0,
            'gross_profit':        round(gross_profit, 2),
            'gross_loss':          round(gross_loss, 2),
        },
        'pnl_by_date': {d: round(pnl_by_date[d], 2) for d in sorted_dates},
        'pnl_by_hour': {str(h): round(pnl_by_hour.get(h, 0), 2) for h in range(24)},
        'pnl_by_dow':  {d: round(pnl_by_dow.get(d, 0), 2) for d in DOW},
        'equity_curve': equity_curve,
        'accounts':     [{'account': a['account'], 'brokerage': a['brokerage']} for a in accounts],
        'accounts_meta': [dict(r) for r in accounts_meta_rows],
        'asset_types':  [a['asset_type'] for a in asset_types],
    }

    js = 'window.TRADE_DATA = ' + json.dumps(data, indent=2, default=str) + ';\n'
    tmp_fd, tmp_path = tempfile.mkstemp(dir=BASE_DIR, suffix='.js', prefix='.data_')
    try:
        with os.fdopen(tmp_fd, 'w', encoding='utf-8') as f:
            f.write(js)
        os.replace(tmp_path, DATA_JS)
    except Exception:
        os.unlink(tmp_path)
        raise
    print(f"  data.js:   {len(positions)} positions written")
    write_import_status(conn)


def write_import_status(conn):
    """Write/update import_status.json with per-account import metadata."""
    now_iso = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')

    rows = conn.execute("""
        SELECT brokerage, account,
               MAX(date) as latest_trade,
               COUNT(*)  as total_trades
        FROM trades
        GROUP BY brokerage, account
        ORDER BY brokerage, account
    """).fetchall()

    existing: dict = {}
    if os.path.exists(STATUS_JS):
        try:
            with open(STATUS_JS, encoding='utf-8') as f:
                prev = json.load(f)
            for a in prev.get('accounts', []):
                key = f"{a['brokerage']}|{a['account']}"
                existing[key] = a.get('last_imported', now_iso)
        except Exception:
            pass

    accounts = []
    for r in rows:
        key = f"{r['brokerage']}|{r['account']}"
        raw = r['latest_trade'] or ''
        try:
            dt     = datetime.strptime(raw[:10], '%Y-%m-%d')
            latest = dt.strftime('%Y-%m-%d')
        except ValueError:
            latest = raw[:10]
        accounts.append({
            'brokerage':         r['brokerage'],
            'account':           r['account'],
            'latest_trade_date': latest,
            'last_imported':     existing.get(key, now_iso),
            'total_trades':      r['total_trades'],
        })

    status = {
        'last_import_time': now_iso,
        'accounts': accounts,
    }
    with open(STATUS_JS, 'w', encoding='utf-8') as f:
        json.dump(status, f, indent=2)
    print(f"  status:    import_status.json updated")
