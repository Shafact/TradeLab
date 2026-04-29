#!/usr/bin/env python3
"""
server.py — local HTTP server for TradeLab dashboard.

Copyright (C) 2026 Sharon Zhou
Licensed under the GNU Affero General Public License v3.0 or later.
See the LICENSE file for full terms.

Serves static files and proxies Yahoo Finance prices.
All database operations go through two generic endpoints:

  POST /api/db
      { "action": "query"|"execute", "sql": "...", "params": [...] }
      query   → { "rows": [{...}, ...] }
      execute → { "rows_affected": N }

  POST /api/rebuild
      Rebuilds positions (FIFO) and regenerates data.js.
      → { "ok": true }

  POST /api/file
      { "action": "write", "file": "<name>", "data": <any> }
      Writes a JSON file from the WRITABLE_FILES allowlist.
      → { "ok": true }

  POST /api/backup-db
      Copies trades.db → trades.db.backup-YYYYMMDD-HHMMSS next to the DB.
      → { "backup": "<filename>", "size": <bytes> }

  GET /api/price/{symbol}
      Yahoo Finance price proxy (CORS workaround).

Usage:
    python3 server.py          # http://localhost:8765
    python3 server.py 9000     # custom port
"""
import http.server
import json
import mimetypes
import os
import re
import shutil
import sys
import sqlite3
import urllib.parse
import urllib.request
import urllib.error
import uuid as _uuid_mod
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PORT     = int(sys.argv[1]) if len(sys.argv) > 1 else 8765

YAHOO_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d"
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

# Only these filenames may be written via POST /api/file
WRITABLE_FILES = {"account_nicknames.json", "pending_edits.json"}

STATIC = {
    "/":                       ("dashboard.html",         "text/html"),
    "/dashboard.html":         ("dashboard.html",         "text/html"),
    "/data.js":                ("data.js",                "application/javascript"),
    "/import_status.json":     ("import_status.json",     "application/json"),
    "/account_nicknames.json": ("account_nicknames.json", "application/json"),
    "/testdata/Manual_Template.csv": ("testdata/Manual_Template.csv", "text/csv"),
}

# Phase 8 — Notes system constants + helpers.
ATTACHMENTS_DIR = os.path.join(BASE_DIR, "attachments")
_DATE_RE        = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_ATTACH_ALLOWED = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif'}
_MAX_ATTACH_BYTES = 5 * 1024 * 1024          # 5 MB per Req 3.6
_MAX_NOTE_BYTES   = 100 * 1024               # 100 KB per Req 1.8


def _parse_multipart(headers_dict, body_bytes):
    """Parse a multipart/form-data body using stdlib email.parser. Returns a
    dict mapping field name → str (text field) or dict {filename,
    content_type, data} (file field). Raises ValueError on malformed input.
    Phase 8 — used by /api/attachment uploads."""
    ct = headers_dict.get('Content-Type') or headers_dict.get('content-type') or ''
    if 'multipart/form-data' not in ct:
        raise ValueError("expected multipart/form-data")
    # Reconstruct a MIME envelope that BytesParser can handle.
    envelope = b'Content-Type: ' + ct.encode() + b'\r\n\r\n' + body_bytes
    msg = BytesParser(policy=policy.default).parsebytes(envelope)
    out = {}
    for part in msg.iter_parts():
        if part.get_content_disposition() != 'form-data':
            continue
        name = part.get_param('name', header='content-disposition')
        if not name:
            continue
        filename = part.get_filename()
        if filename:
            out[name] = {
                'filename':     filename,
                'content_type': part.get_content_type(),
                'data':         part.get_payload(decode=True) or b'',
            }
        else:
            payload = part.get_payload(decode=True) or b''
            out[name] = payload.decode('utf-8', errors='replace')
    return out


# Phase 7 — shared Yahoo OHLCV parser. `_proxy_history` and `backfill_prices.py`
# both extract the same five fields from Yahoo's v8 chart response; keeping the
# parse co-located with the server ensures the /api/history fetch path never
# drifts from the import-time backfill path. Defensive against missing
# sub-arrays and length mismatches (Yahoo occasionally returns a short volume
# array for thinly-traded tickers).
def _parse_yahoo_ohlcv(result_obj):
    """Extract (date_str, open, high, low, close, volume) tuples from a
    Yahoo v8 /chart response body's `chart.result`. Skips dates with null
    close. Missing sub-arrays surface as None for that field only."""
    if not result_obj or not isinstance(result_obj, list):
        return []
    first = result_obj[0] or {}
    timestamps = first.get("timestamp") or []
    quote_arr  = (first.get("indicators", {}) or {}).get("quote", [{}]) or [{}]
    quote      = quote_arr[0] or {}
    opens  = quote.get("open",   []) or []
    highs  = quote.get("high",   []) or []
    lows   = quote.get("low",    []) or []
    closes = quote.get("close",  []) or []
    vols   = quote.get("volume", []) or []
    out = []
    for i, ts in enumerate(timestamps):
        close = closes[i] if i < len(closes) else None
        if close is None:
            continue
        o  = opens[i]  if i < len(opens)  else None
        h  = highs[i]  if i < len(highs)  else None
        lo = lows[i]   if i < len(lows)   else None
        v  = vols[i]   if i < len(vols)   else None
        d  = datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d')
        out.append((d, o, h, lo, close, v))
    return out


class Handler(http.server.BaseHTTPRequestHandler):

    # ── Logging ───────────────────────────────────────────────────────────

    def log_message(self, fmt, *args):
        if args and str(args[1]) not in ('200', '304'):
            super().log_message(fmt, *args)

    # ── Response helpers ──────────────────────────────────────────────────

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",  "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def err(self, msg, status=400):
        self.send_json({"error": msg}, status)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        body   = self.rfile.read(length)
        try:
            return json.loads(body) if body else {}
        except json.JSONDecodeError:
            self.err("invalid JSON")
            return None

    # ── Routing ───────────────────────────────────────────────────────────

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]

        if path.startswith("/api/price/"):
            self._proxy_price(urllib.parse.unquote(path[len("/api/price/"):]))
            return

        if path.startswith("/api/history/"):
            self._proxy_history(urllib.parse.unquote(path[len("/api/history/"):]))
            return

        # Phase 8 — Notes system GET routes
        if path.startswith("/api/day-note/"):
            self._api_day_note_get(urllib.parse.unquote(path[len("/api/day-note/"):]))
            return
        if path == "/api/day-notes":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            self._api_day_notes_list(qs)
            return
        if path.startswith("/attachments/"):
            self._serve_attachment(path[len("/attachments/"):])
            return

        # Phase 11 — Cash Flows list route
        if path == "/api/cash-flows":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            self._api_cash_flows_list(qs)
            return

        # Import log tail — read-only view of import_log.txt
        if path == "/api/import-log":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                limit = int(qs.get("limit", ["500"])[0])
            except (TypeError, ValueError):
                limit = 500
            self._api_import_log_tail(max(10, min(5000, limit)))
            return

        if path in STATIC:
            fname, ctype = STATIC[path]
            self._serve_file(fname, ctype)
        else:
            self._serve_404()

    def do_POST(self):
        path    = self.path.split("?")[0]

        # Phase 8 — multipart upload route (not JSON; read raw body inside handler)
        if path == "/api/attachment":
            self._api_attachment_post()
            return

        payload = self._read_json()
        if payload is None:
            return  # error already sent

        if path == "/api/db":
            self._api_db(payload)
        elif path == "/api/rebuild":
            self._api_rebuild()
        elif path == "/api/file":
            self._api_file(payload)
        elif path == "/api/history-batch":
            self._api_history_batch(payload)
        elif path == "/api/backup-db":
            self._api_backup_db()
        else:
            self.err("not found", 404)

    def do_PUT(self):
        path = self.path.split("?")[0]
        # Phase 8 — PUT /api/day-note/{date}
        if path.startswith("/api/day-note/"):
            payload = self._read_json()
            if payload is None:
                return
            self._api_day_note_put(urllib.parse.unquote(path[len("/api/day-note/"):]), payload)
            return
        self.err("not found", 404)

    def do_DELETE(self):
        path = self.path.split("?")[0]
        # Phase 8 — DELETE /api/attachment/{id}
        if path.startswith("/api/attachment/"):
            self._api_attachment_delete(path[len("/api/attachment/"):])
            return
        self.err("not found", 404)

    # ── POST /api/db ──────────────────────────────────────────────────────

    # Statements allowed for "execute" — only safe DML on known tables.
    _EXECUTE_ALLOW = re.compile(
        r'^\s*(UPDATE\s+trades\b|UPDATE\s+positions\b|INSERT\s+INTO\s+trades\b'
        r'|INSERT\s+INTO\s+positions\b|INSERT\s+OR\s+IGNORE\s+INTO\s+position_trades\b'
        r'|INSERT\s+OR\s+IGNORE\s+INTO\s+daily_prices\b'
        r'|UPDATE\s+daily_prices\b'                            # Phase 7: OHLC rebuild + future corrections
        r'|UPDATE\s+accounts\s+SET\s+(is_external|display_name|notes|opening_balance|opening_date)\b'  # Phase 11/12: account metadata
        r'|DELETE\s+FROM\s+trades\b|DELETE\s+FROM\s+positions\b'
        r'|DELETE\s+FROM\s+position_trades\b)',
        re.IGNORECASE,
    )

    def _api_db(self, payload):
        action = payload.get("action")
        sql    = payload.get("sql", "")
        params = payload.get("params", [])

        if action not in ("query", "execute"):
            self.err('action must be "query" or "execute"'); return
        if not isinstance(sql, str) or not sql.strip():
            self.err("sql must be a non-empty string"); return
        if not isinstance(params, list):
            self.err("params must be an array"); return

        # Guard: "query" must be SELECT only
        if action == "query" and not sql.strip().upper().startswith("SELECT"):
            self.err("query action only allows SELECT statements"); return

        # Guard: "execute" must match the allowlist
        if action == "execute" and not self._EXECUTE_ALLOW.match(sql):
            self.err("execute action only allows UPDATE/INSERT/DELETE on trades, positions, position_trades"); return

        db_path = os.path.join(BASE_DIR, "trades.db")
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cur  = conn.execute(sql, params)
            if action == "query":
                rows = [dict(r) for r in cur.fetchall()]
                conn.close()
                self.send_json({"rows": rows})
            else:
                conn.commit()
                affected = cur.rowcount
                conn.close()
                self.send_json({"rows_affected": affected})
        except Exception as e:
            self.err(str(e), 500)

    # ── POST /api/rebuild ─────────────────────────────────────────────────

    def _api_rebuild(self):
        db_path = os.path.join(BASE_DIR, "trades.db")
        try:
            sys.path.insert(0, BASE_DIR)
            from src.db import rebuild_positions, generate_data_js
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            rebuild_positions(conn)
            generate_data_js(conn)
            conn.close()
            self.send_json({"ok": True})
        except Exception as e:
            self.err(str(e), 500)

    # ── POST /api/file ────────────────────────────────────────────────────

    def _api_file(self, payload):
        action   = payload.get("action")
        filename = payload.get("file", "")
        data     = payload.get("data")

        if action != "write":
            self.err('action must be "write"'); return
        if filename not in WRITABLE_FILES:
            self.err(f"'{filename}' is not in the writable files list"); return
        if data is None:
            self.err("data is required"); return

        filepath = os.path.join(BASE_DIR, filename)
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            self.send_json({"ok": True})
        except Exception as e:
            self.err(str(e), 500)

    # ── POST /api/backup-db ───────────────────────────────────────────────

    def _api_backup_db(self):
        """POST /api/backup-db — copy trades.db → trades.db.backup-YYYYMMDD-HHMMSS."""
        db_path = os.path.join(BASE_DIR, "trades.db")
        if not os.path.exists(db_path):
            self.err("trades.db not found", 500)                   # Req 2.14
            return
        stamp       = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_name = f"trades.db.backup-{stamp}"                  # Req 2.12
        backup_path = os.path.join(BASE_DIR, backup_name)
        try:
            shutil.copy2(db_path, backup_path)                     # Req 2.12 — preserves mtime/atime
            size = os.path.getsize(backup_path)
            self.send_json({"backup": backup_name, "size": size})  # Req 2.13
        except (shutil.Error, OSError, PermissionError) as e:
            # Clean up partial file before reporting the error — Req 2.14
            try:
                if os.path.exists(backup_path):
                    os.unlink(backup_path)
            except OSError:
                pass
            self.err(f"backup failed: {e}", 500)                   # Req 2.14

    # ── GET /api/import-log ───────────────────────────────────────────────

    def _api_import_log_tail(self, limit):
        """GET /api/import-log?limit=N — tail of import_log.txt, newest last.

        Returns {lines: [str, ...]} with up to `limit` lines (10-5000). Rows are
        returned in file order (chronological) so the frontend can render
        newest-first via reversal. Missing file → empty list, not 404.
        """
        log_path = os.path.join(BASE_DIR, "import_log.txt")
        lines = []
        if os.path.exists(log_path):
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                    # Deque with maxlen is O(1) per append and bounds memory.
                    from collections import deque
                    buf = deque(f, maxlen=limit)
                lines = [ln.rstrip("\n") for ln in buf]
            except OSError as e:
                self.err(f"cannot read import_log.txt: {e}", 500)
                return
        self.send_json({"lines": lines, "count": len(lines)})

    # ── GET /api/price/{symbol} ───────────────────────────────────────────

    def _proxy_price(self, symbol):
        try:
            url = YAHOO_URL.format(symbol=urllib.parse.quote(symbol))
            req = urllib.request.Request(url, headers=YAHOO_HEADERS)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read())
            meta = data["chart"]["result"][0]["meta"]

            price = meta.get("regularMarketPrice")
            eod   = False
            if not price:
                price = meta.get("previousClose") or meta.get("chartPreviousClose")
                eod   = True
            if not price:
                raise ValueError("no price in response")

            name = meta.get("shortName") or meta.get("longName") or symbol
            prev_close = meta.get("previousClose") or meta.get("chartPreviousClose")
            self.send_json({"price": price, "eod": eod, "name": name, "previousClose": prev_close})
            print(f"  price {symbol:20} ${price:.4f}{'  [EOD]' if eod else ''}")

        except urllib.error.HTTPError as e:
            self.err(f"Yahoo HTTP {e.code}", 502)
        except Exception as e:
            self.err(str(e), 502)

    # ── GET /api/history/{SYMBOL} ─────────────────────────────────────────

    def _proxy_history(self, symbol):
        """GET /api/history/{SYMBOL}?date=...  or  ?from=...&to=..."""
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        db_path = os.path.join(BASE_DIR, "trades.db")

        date_re = re.compile(r'^\d{4}-\d{2}-\d{2}$')

        if 'date' in params:
            date_str = params['date'][0]
            if not date_re.match(date_str):
                self.err("invalid date format, expected YYYY-MM-DD")
                return
            try:
                datetime.strptime(date_str, '%Y-%m-%d')
            except ValueError:
                self.err("invalid date format, expected YYYY-MM-DD")
                return

            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            price_row = self._get_or_fetch_price(conn, symbol, date_str)
            conn.close()
            if price_row is None:
                self.err(f"price unavailable for {symbol} on {date_str}", 502)
            else:
                # Phase 7: single-day response includes full OHLCV alongside
                # the existing close_price. Req 4.1.
                self.send_json({
                    "symbol":      symbol,
                    "date":        date_str,
                    "close_price": price_row['close_price'],
                    "open":        price_row['open'],
                    "high":        price_row['high'],
                    "low":         price_row['low'],
                    "volume":      price_row['volume'],
                    "cached":      True,
                })

        elif 'from' in params and 'to' in params:
            from_date = params['from'][0]
            to_date = params['to'][0]
            for d in (from_date, to_date):
                if not date_re.match(d):
                    self.err("invalid date format, expected YYYY-MM-DD")
                    return
            try:
                fd = datetime.strptime(from_date, '%Y-%m-%d')
                td = datetime.strptime(to_date, '%Y-%m-%d')
            except ValueError:
                self.err("invalid date format, expected YYYY-MM-DD")
                return
            if fd > td:
                self.err("from date must be before to date")
                return

            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            prices = self._get_range_prices(conn, symbol, from_date, to_date)
            conn.close()
            self.send_json({"symbol": symbol, "prices": prices})

        else:
            self.err("date or from+to params required")

    def _get_or_fetch_price(self, conn, symbol, date_str):
        """Cache-through single price lookup. Returns a row with keys
        close_price/open/high/low/volume, or None. Phase 7: returns the full
        OHLCV tuple so the single-date response can surface all five fields."""
        # Check cache first
        row = conn.execute(
            "SELECT close_price, open, high, low, volume FROM daily_prices "
            "WHERE symbol=? AND date=?",
            (symbol, date_str)
        ).fetchone()
        if row:
            return row

        # Cache miss — fetch from Yahoo Finance
        try:
            dt = datetime.strptime(date_str, '%Y-%m-%d')
            period1 = int(dt.timestamp())
            period2 = int((dt + timedelta(days=1)).timestamp())
            url = (
                f"https://query2.finance.yahoo.com/v8/finance/chart/"
                f"{urllib.parse.quote(symbol)}?interval=1d"
                f"&period1={period1}&period2={period2}"
            )
            req = urllib.request.Request(url, headers=YAHOO_HEADERS)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read())

            result = data.get("chart", {}).get("result")
            if result and result[0].get("timestamp"):
                # Phase 7: parse + insert full OHLCV via shared helper.
                for d, o, h, lo, close, v in _parse_yahoo_ohlcv(result):
                    conn.execute(
                        "INSERT OR IGNORE INTO daily_prices "
                        "(symbol, date, close_price, open, high, low, volume) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (symbol, d, close, o, h, lo, v)
                    )
                conn.commit()

                # Re-check cache for the requested date
                row = conn.execute(
                    "SELECT close_price, open, high, low, volume FROM daily_prices "
                    "WHERE symbol=? AND date=?",
                    (symbol, date_str)
                ).fetchone()
                if row:
                    return row

        except Exception:
            pass

        # Fallback: nearest cached price within 5 days. Phase 7: pull all
        # OHLCV columns so the single-day response retains full context even
        # on market holidays. Req 4.5.
        row = conn.execute(
            "SELECT close_price, open, high, low, volume FROM daily_prices "
            "WHERE symbol=? AND date<=? AND date>=date(?,'-5 days') "
            "ORDER BY date DESC LIMIT 1",
            (symbol, date_str, date_str)
        ).fetchone()
        return row if row else None

    def _get_range_prices(self, conn, symbol, from_date, to_date):
        """Cache-through range price lookup. Returns list of {date, close_price} dicts.

        Performance optimization: only re-fetches from Yahoo if the MOST RECENT
        weekday in the range is missing from the cache. Older missing dates are
        assumed to be market holidays (Yahoo never has data for those) or
        already-attempted failures. This prevents perpetual Yahoo refetches on
        every page load when permanent holiday gaps exist in the cached range.

        The backfill script (backfill_prices.py) handles one-time historical
        population; this endpoint only fills recent gaps on-demand.
        """
        # Query all cached prices in range. Phase 7: include full OHLCV.
        cached = conn.execute(
            "SELECT date, close_price, open, high, low, volume FROM daily_prices "
            "WHERE symbol=? AND date>=? AND date<=? ORDER BY date",
            (symbol, from_date, to_date)
        ).fetchall()
        cached_dates = {r['date'] for r in cached}

        # Find the most recent weekday in the range. Only refetch if that's
        # missing (indicates stale data). Older missing dates stay as-is.
        today = datetime.now().strftime('%Y-%m-%d')
        end_d = datetime.strptime(to_date, '%Y-%m-%d')
        # Cap the "recent check" at today — no point checking future dates
        probe_end = min(end_d, datetime.strptime(today, '%Y-%m-%d'))

        # Walk back from probe_end to find the most recent weekday
        probe = probe_end
        while probe >= datetime.strptime(from_date, '%Y-%m-%d'):
            if probe.weekday() < 5:  # Mon-Fri
                break
            probe -= timedelta(days=1)
        most_recent_weekday = probe.strftime('%Y-%m-%d') if probe >= datetime.strptime(from_date, '%Y-%m-%d') else None

        need_fetch = (most_recent_weekday is not None
                      and most_recent_weekday not in cached_dates)

        # Batch-fetch from Yahoo only when the most recent weekday is missing
        if need_fetch:
            try:
                fd = datetime.strptime(from_date, '%Y-%m-%d')
                td = datetime.strptime(to_date, '%Y-%m-%d') + timedelta(days=1)
                period1 = int(fd.timestamp())
                period2 = int(td.timestamp())
                url = (
                    f"https://query2.finance.yahoo.com/v8/finance/chart/"
                    f"{urllib.parse.quote(symbol)}?interval=1d"
                    f"&period1={period1}&period2={period2}"
                )
                req = urllib.request.Request(url, headers=YAHOO_HEADERS)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read())

                result = data.get("chart", {}).get("result")
                if result and result[0].get("timestamp"):
                    # Phase 7: parse + insert full OHLCV via shared helper.
                    for d, o, h, lo, close, v in _parse_yahoo_ohlcv(result):
                        conn.execute(
                            "INSERT OR IGNORE INTO daily_prices "
                            "(symbol, date, close_price, open, high, low, volume) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (symbol, d, close, o, h, lo, v)
                        )
                    conn.commit()
            except Exception:
                pass

        # Return all prices in range (cached + newly fetched). Phase 7: each
        # element carries full OHLCV (some fields may be null for pre-Phase-7
        # rows until refetched). Req 4.2.
        rows = conn.execute(
            "SELECT date, close_price, open, high, low, volume FROM daily_prices "
            "WHERE symbol=? AND date>=? AND date<=? ORDER BY date",
            (symbol, from_date, to_date)
        ).fetchall()
        return [{
            "date":        r['date'],
            "close_price": r['close_price'],
            "open":        r['open'],
            "high":        r['high'],
            "low":         r['low'],
            "volume":      r['volume'],
        } for r in rows]

    # ── POST /api/history-batch ────────────────────────────────────────────

    def _api_history_batch(self, payload):
        """Batch historical price lookup.

        Payload: { "symbols": ["AAPL", "MSFT", ...], "from": "YYYY-MM-DD", "to": "YYYY-MM-DD" }
        Returns: { "prices": { "AAPL": [{date, close_price}, ...], "MSFT": [...] } }

        Motivation: the frontend's fetchHistoricalPrices used to fire one HTTP
        request per symbol (N requests). The browser caps to ~6 concurrent
        connections per origin, so 24 symbols × 3 dates = 24 requests ran
        serially in batches of 6, adding ~700ms of pure network overhead even
        when each individual SQL query is fast. Batching all symbols into one
        request eliminates that overhead entirely.
        """
        symbols = payload.get("symbols")
        from_date = payload.get("from")
        to_date = payload.get("to")

        if not isinstance(symbols, list) or not symbols:
            self.err("symbols must be a non-empty array")
            return
        if not isinstance(from_date, str) or not isinstance(to_date, str):
            self.err("from and to are required strings (YYYY-MM-DD)")
            return
        date_re = re.compile(r'^\d{4}-\d{2}-\d{2}$')
        if not date_re.match(from_date) or not date_re.match(to_date):
            self.err("invalid date format, expected YYYY-MM-DD")
            return
        if from_date > to_date:
            self.err("from date must be before to date")
            return
        # Cap to prevent abuse
        if len(symbols) > 500:
            self.err("symbols array too large (max 500)")
            return

        db_path = os.path.join(BASE_DIR, "trades.db")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row

        result = {}
        for symbol in symbols:
            if not isinstance(symbol, str) or not symbol:
                continue
            try:
                result[symbol] = self._get_range_prices(conn, symbol, from_date, to_date)
            except Exception:
                result[symbol] = []

        conn.close()
        self.send_json({"prices": result})

    # ── Phase 8 — Notes system endpoints ───────────────────────────────────

    def _db(self):
        """Open a short-lived connection for a Phase 8 endpoint handler."""
        conn = sqlite3.connect(os.path.join(BASE_DIR, "trades.db"))
        conn.row_factory = sqlite3.Row
        return conn

    def _api_day_note_get(self, date):
        """GET /api/day-note/{date} — Req 1.3, 1.4."""
        if not _DATE_RE.match(date):
            self.err("invalid date format, expected YYYY-MM-DD", 400); return
        conn = self._db()
        try:
            row = conn.execute("SELECT body FROM day_notes WHERE date=?", (date,)).fetchone()
            atts = conn.execute(
                "SELECT id, filename, original_name, mime_type, size_bytes "
                "FROM attachments WHERE owner_type='day' AND owner_key=? "
                "ORDER BY id",
                (date,)
            ).fetchall()
            self.send_json({
                "date": date,
                "body": row['body'] if row else '',
                "attachments": [{
                    "id":            a['id'],
                    "url":           f"/attachments/{a['filename']}",
                    "filename":      a['filename'],
                    "original_name": a['original_name'],
                    "mime_type":     a['mime_type'],
                    "size_bytes":    a['size_bytes'],
                } for a in atts],
            })
        finally:
            conn.close()

    def _api_day_note_put(self, date, payload):
        """PUT /api/day-note/{date} — Req 1.5, 1.6, 1.7, 1.8."""
        if not _DATE_RE.match(date):
            self.err("invalid date format, expected YYYY-MM-DD", 400); return
        body = payload.get('body', '')
        if not isinstance(body, str):
            self.err("body must be a string", 400); return
        if len(body.encode('utf-8')) > _MAX_NOTE_BYTES:
            self.err("body too large (max 100 KB)", 413); return

        conn = self._db()
        try:
            att_count = conn.execute(
                "SELECT COUNT(*) FROM attachments "
                "WHERE owner_type='day' AND owner_key=?",
                (date,)
            ).fetchone()[0]
            if body == '' and att_count == 0:
                # Cleanup empty row (Req 1.7)
                conn.execute("DELETE FROM day_notes WHERE date=?", (date,))
            else:
                conn.execute(
                    "INSERT INTO day_notes (date, body) VALUES (?, ?) "
                    "ON CONFLICT(date) DO UPDATE SET "
                    "body=excluded.body, updated_at=datetime('now')",
                    (date, body)
                )
            conn.commit()
        finally:
            conn.close()
        # Return refreshed envelope
        self._api_day_note_get(date)

    def _api_day_notes_list(self, qs):
        """GET /api/day-notes?from=...&to=... — Req 5.1, 7.3."""
        f = (qs.get('from') or [''])[0]
        t = (qs.get('to')   or [''])[0]
        if not (_DATE_RE.match(f) and _DATE_RE.match(t)):
            self.err("invalid date range, expected from=YYYY-MM-DD&to=YYYY-MM-DD", 400); return
        conn = self._db()
        try:
            # Dates with non-empty body OR at least one attachment.
            rows = conn.execute("""
                SELECT DISTINCT date FROM (
                    SELECT date FROM day_notes
                     WHERE date>=? AND date<=? AND body != ''
                    UNION
                    SELECT owner_key AS date FROM attachments
                     WHERE owner_type='day' AND owner_key>=? AND owner_key<=?
                ) ORDER BY date
            """, (f, t, f, t)).fetchall()
            self.send_json({"dates": [r['date'] for r in rows]})
        finally:
            conn.close()

    # ── Phase 11 — Cash Flows ─────────────────────────────────────────────

    def _api_cash_flows_list(self, qs):
        """
        GET /api/cash-flows?from=&to=&account=&brokerage=&types=
        Returns {rows: [...], total: N}. Each row includes its paired_flow
        summary (when paired_flow_id is populated) for frontend collapse-rendering.
        """
        f         = (qs.get('from')      or [''])[0]
        t         = (qs.get('to')        or [''])[0]
        account   = (qs.get('account')   or [''])[0]
        brokerage = (qs.get('brokerage') or [''])[0]
        types_csv = (qs.get('types')     or [''])[0]

        if f and not _DATE_RE.match(f):
            self.err("invalid from date, expected YYYY-MM-DD", 400); return
        if t and not _DATE_RE.match(t):
            self.err("invalid to date, expected YYYY-MM-DD", 400); return

        # Build parameterized SQL — never string-concat user input into the query.
        sql  = 'SELECT * FROM cash_flows WHERE 1=1'
        args = []
        if f:         sql += ' AND date >= ?';      args.append(f)
        if t:         sql += ' AND date <= ?';      args.append(t + 'T23:59:59')
        if account:   sql += ' AND account = ?';    args.append(account)
        if brokerage: sql += ' AND brokerage = ?';  args.append(brokerage)
        if types_csv:
            tlist = [x.strip().upper() for x in types_csv.split(',') if x.strip()]
            if tlist:
                ph = ','.join('?' for _ in tlist)
                sql += f' AND type IN ({ph})'
                args.extend(tlist)
        sql += ' ORDER BY date DESC, id DESC'

        conn = self._db()
        try:
            rows = [dict(r) for r in conn.execute(sql, args).fetchall()]

            # Hydrate paired-flow summaries in one extra query so the frontend
            # doesn't need a second round-trip.
            paired_ids = sorted({r['paired_flow_id'] for r in rows if r.get('paired_flow_id')})
            paired_map = {}
            if paired_ids:
                ph = ','.join('?' for _ in paired_ids)
                for pr in conn.execute(
                    f'SELECT id, date, account, brokerage, amount, type '
                    f'FROM cash_flows WHERE id IN ({ph})',
                    paired_ids,
                ).fetchall():
                    paired_map[pr['id']] = dict(pr)

            for r in rows:
                pid = r.get('paired_flow_id')
                r['paired_flow'] = paired_map.get(pid) if pid else None

            self.send_json({'rows': rows, 'total': len(rows)})
        finally:
            conn.close()

    def _api_attachment_post(self):
        """POST /api/attachment — multipart upload. Req 3.1-3.9."""
        length = int(self.headers.get('Content-Length', '0'))
        # Header check + envelope slack
        if length > _MAX_ATTACH_BYTES + 8192:
            self.err("file too large (max 5 MB)", 413); return
        body = self.rfile.read(length)
        try:
            fields = _parse_multipart(dict(self.headers), body)
        except ValueError as e:
            self.err(str(e), 400); return

        owner_type = fields.get('owner_type', '')
        owner_key  = fields.get('owner_key', '')
        file_part  = fields.get('file')

        if owner_type not in ('day', 'position'):
            self.err("owner_type must be 'day' or 'position'", 400); return
        if not isinstance(owner_key, str) or not owner_key or '/' in owner_key or '..' in owner_key:
            self.err("invalid owner_key", 400); return      # Req 9.4 path-traversal guard
        if not file_part or 'data' not in file_part:
            self.err("file field missing", 400); return

        data = file_part['data']
        if len(data) > _MAX_ATTACH_BYTES:
            self.err("file too large (max 5 MB)", 413); return

        ct = file_part.get('content_type', '')
        if ct not in _ATTACH_ALLOWED:
            self.err("unsupported media type (allowed: image/png, image/jpeg, image/gif)", 415); return

        # Resolve month-bucket
        if owner_type == 'day':
            if not _DATE_RE.match(owner_key):
                self.err("owner_key for 'day' must be YYYY-MM-DD", 400); return
            yyyy_mm = owner_key[:7]
        else:
            conn = self._db()
            try:
                row = conn.execute(
                    "SELECT open_date FROM positions WHERE id=?",
                    (owner_key,)
                ).fetchone()
            finally:
                conn.close()
            if not row or not row['open_date']:
                self.err("position not found", 404); return
            yyyy_mm = row['open_date'][:7]
        if '-' not in yyyy_mm:
            self.err("could not resolve month bucket", 400); return
        year, month = yyyy_mm.split('-')

        subdir = os.path.join(ATTACHMENTS_DIR, year, month)
        os.makedirs(subdir, exist_ok=True)
        ext = _ATTACH_ALLOWED[ct]
        name = _uuid_mod.uuid4().hex + ext
        final_path = os.path.join(subdir, name)
        tmp_path   = final_path + '.tmp'
        try:
            with open(tmp_path, 'wb') as f:
                f.write(data)
            os.replace(tmp_path, final_path)                 # Req 3.8 atomic write
        except (OSError, IOError) as e:
            try: os.unlink(tmp_path)
            except OSError: pass
            self.err(f"write failed: {e}", 500); return

        rel_filename = f"{year}/{month}/{name}"
        conn = self._db()
        try:
            cur = conn.execute(
                "INSERT INTO attachments "
                "(owner_type, owner_key, filename, original_name, mime_type, size_bytes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (owner_type, owner_key, rel_filename,
                 file_part.get('filename'), ct, len(data))
            )
            conn.commit()
            att_id = cur.lastrowid
        finally:
            conn.close()

        self.send_json({
            "id":            att_id,
            "url":           f"/attachments/{rel_filename}",
            "filename":      rel_filename,
            "original_name": file_part.get('filename'),
            "size_bytes":    len(data),
            "mime_type":     ct,
        }, status=201)

    def _api_attachment_delete(self, att_id_str):
        """DELETE /api/attachment/{id} — Req 3.11."""
        try:
            iid = int(att_id_str)
        except ValueError:
            self.err("invalid id", 400); return
        conn = self._db()
        try:
            row = conn.execute(
                "SELECT filename FROM attachments WHERE id=?", (iid,)
            ).fetchone()
            if not row:
                self.err("not found", 404); return
            full_path = os.path.join(ATTACHMENTS_DIR, row['filename'])
            try:
                os.unlink(full_path)
            except OSError:
                pass                                         # best-effort; missing file ok
            conn.execute("DELETE FROM attachments WHERE id=?", (iid,))
            conn.commit()
        finally:
            conn.close()
        # 204 No Content
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    def _serve_attachment(self, rel_path):
        """GET /attachments/* — static image server. Req 3.10."""
        rel_path = urllib.parse.unquote(rel_path)
        if '..' in rel_path or rel_path.startswith('/'):
            self.err("forbidden", 403); return                # Req 3.10 path traversal
        full = os.path.join(ATTACHMENTS_DIR, rel_path)
        # Canonical-path check
        canon_root = os.path.realpath(ATTACHMENTS_DIR)
        try:
            canon_req = os.path.realpath(full)
        except OSError:
            self.err("forbidden", 403); return
        if not (canon_req == canon_root or canon_req.startswith(canon_root + os.sep)):
            self.err("forbidden", 403); return
        if not os.path.isfile(full):
            self._serve_404(rel_path); return
        mime, _ = mimetypes.guess_type(full)
        size = os.path.getsize(full)
        self.send_response(200)
        self.send_header('Content-Type', mime or 'application/octet-stream')
        self.send_header('Cache-Control', 'private, max-age=3600')
        self.send_header('Content-Disposition', 'inline')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Length', str(size))
        self.end_headers()
        with open(full, 'rb') as f:
            shutil.copyfileobj(f, self.wfile)

    # ── Static file serving ───────────────────────────────────────────────

    def _serve_file(self, filename, content_type):
        filepath = os.path.join(BASE_DIR, filename)
        try:
            with open(filepath, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type",  content_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self._serve_404(filename)

    def _serve_404(self, name=""):
        body = (f"{name} not found" if name else "Not found").encode()
        self.send_response(404)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    # Phase 7: ensure the daily_prices OHLCV migration has run before the first
    # /api/history request arrives. Importers call init_db() on every CSV load,
    # but a user who starts the server first would otherwise hit "no such
    # column: open" errors. Calling init_db() here is idempotent.
    try:
        sys.path.insert(0, BASE_DIR)
        from src.db import get_conn, init_db
        _conn = get_conn()
        init_db(_conn)
        _conn.close()
    except Exception as e:
        print(f"[warn] schema migration skipped: {e}")

    # ThreadingHTTPServer handles concurrent requests — each /api/history call
    # runs in its own thread so 20+ browser fetches resolve in parallel instead
    # of serially. Single-threaded HTTPServer was causing ~4-5s delays on
    # period filter changes with 20+ symbols.
    # Bind to 0.0.0.0 so Tailscale / LAN clients can reach the dashboard.
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    url    = f"http://localhost:{PORT}"
    print(f"TradeLab server running at {url}")
    print(f"Open: {url}/dashboard.html")
    print("Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
