"""Minimal client for TradingView's (unofficial) websocket.

Connects anonymously, subscribes to a list of symbols and calls
`on_quote(symbol, data)` whenever a quote field update arrives. If a
`timeframe` is given it also streams candles (one chart session per symbol,
the anonymous limit) and calls `on_bars(symbol, bars)` with a list of
(bar_open_unix_time, close) tuples, oldest -> newest (an empty list if the
symbol can't be charted). Reconnects automatically if the connection drops.

Everything received from the server is treated as untrusted: malformed
messages are ignored instead of raising inside the websocket thread.
"""
import logging
import json
import math
import random
import re
import string
import threading
import time

import websocket  # pip install websocket-client

WS_URL = "wss://data.tradingview.com/socket.io/websocket?from=chart%2F"
HEADERS = {"Origin": "https://www.tradingview.com"}
FIELDS = ["lp", "ch", "chp", "short_name", "description", "currency_code", "update_mode"]

_FRAME_RE = re.compile(r"~m~(\d+)~m~")
MAX_SYMBOLS = 50  # each symbol opens one chart session; keep it bounded
log = logging.getLogger(__name__)


def is_number(v):
    """True for a real, finite int/float. Python's json accepts the non-standard NaN and
    Infinity tokens and integers of any size (too big for a float), so check all of that."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:  # int beyond float range
        return False


def _num(v):
    """Return v if it is a real, finite number, else None."""
    return v if is_number(v) else None


def _rand_id(prefix):
    return prefix + "".join(random.choices(string.ascii_lowercase + string.digits, k=12))


def _frame(payload: str) -> str:
    return f"~m~{len(payload)}~m~{payload}"


def _msg(func, params):
    return _frame(json.dumps({"m": func, "p": params}, separators=(",", ":")))


def _split(raw: str):
    """Split a raw websocket message into its framed payloads."""
    out, pos = [], 0
    while True:
        m = _FRAME_RE.match(raw, pos)
        if not m:
            break
        length = int(m.group(1))
        start = m.end()
        out.append(raw[start:start + length])
        pos = start + length
    return out


class TradingViewQuotes:
    def __init__(self, symbols, on_quote, on_status=None,
                 timeframe=None, on_bars=None, n_bars=300):
        self.symbols = [s for s in dict.fromkeys(symbols) if isinstance(s, str) and s][:MAX_SYMBOLS]
        self.on_quote = on_quote
        self.on_status = on_status or (lambda s: None)
        self.timeframe = timeframe
        self.on_bars = on_bars
        self.n_bars = n_bars
        self._charts = {}  # chart session id -> (symbol, {bar_time: close})
        self._ws = None
        self._stop = threading.Event()
        self._thread = None

    # ---- public -------------------------------------------------------
    def start(self):
        self._thread = threading.Thread(target=self._run_forever, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        ws = self._ws
        if ws:
            try:
                ws.close()
            except Exception:
                pass

    # ---- internals ----------------------------------------------------
    def _run_forever(self):
        delay = 1
        while not self._stop.is_set():
            self.on_status("connecting")
            ws = websocket.WebSocketApp(
                WS_URL,
                header=HEADERS,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=lambda ws, e: self.on_status(f"error: {e}"),
                on_close=lambda ws, *a: self.on_status("disconnected"),
            )
            self._ws = ws
            if self._stop.is_set():  # stop() ran while we were creating the socket
                break
            started = time.time()
            ws.run_forever(ping_interval=0)
            if self._stop.is_set():
                break
            if time.time() - started > 30:
                delay = 1  # connection was healthy for a while, reset backoff
            if self._stop.wait(delay):  # sleep, but wake immediately on stop()
                break
            delay = min(delay * 2, 30)

    def _send(self, ws, func, params):
        ws.send(_msg(func, params))

    def _on_open(self, ws):
        qs = _rand_id("qs_")
        self._send(ws, "set_auth_token", ["unauthorized_user_token"])
        self._send(ws, "quote_create_session", [qs])
        self._send(ws, "quote_set_fields", [qs, *FIELDS])
        self._send(ws, "quote_add_symbols", [qs, *self.symbols])
        self._charts = {}
        if self.timeframe and self.on_bars:
            for sym in self.symbols:
                cs = _rand_id("cs_")
                self._charts[cs] = (sym, {})
                self._send(ws, "chart_create_session", [cs, ""])
                self._send(ws, "resolve_symbol", [cs, "sym_1", "=" + json.dumps(
                    {"symbol": sym, "adjustment": "splits"}, separators=(",", ":"))])
                self._send(ws, "create_series",
                           [cs, "sds_1", "s1", "sym_1", self.timeframe, self.n_bars, ""])
        self.on_status("live")

    def _on_message(self, ws, raw):
        if not isinstance(raw, str):
            return
        for payload in _split(raw):
            if payload.startswith("~h~"):  # heartbeat: echo it back
                ws.send(_frame(payload))
                continue
            try:
                msg = json.loads(payload)
                if isinstance(msg, dict):
                    self._dispatch(msg)
            except Exception:  # malformed / unexpected server data must not kill the stream
                log.debug("ignored message: %.200s", payload, exc_info=True)

    def _dispatch(self, msg):
        kind, params = msg.get("m"), msg.get("p")
        if not isinstance(params, list) or not params:
            return
        if kind in ("timescale_update", "du"):
            self._handle_bars(params)
        elif kind in ("symbol_error", "series_error"):
            chart = self._charts.get(params[0])
            if chart:
                self.on_bars(chart[0], [])
        elif kind == "qsd" and len(params) > 1 and isinstance(params[1], dict):
            body = params[1]
            name = body.get("n")
            if not isinstance(name, str):
                return
            if body.get("s") != "ok":
                self.on_quote(name, {"error": True})
                return
            values = body.get("v")
            if not isinstance(values, dict):
                return
            clean = {}
            for k, v in values.items():
                if k in ("lp", "ch", "chp"):
                    v = _num(v)
                    if v is None:
                        continue
                elif not isinstance(v, str):
                    continue
                clean[k] = v
            if clean:
                self.on_quote(name, clean)

    def _handle_bars(self, params):
        chart = self._charts.get(params[0])
        if not chart or len(params) < 2 or not isinstance(params[1], dict):
            return
        sym, bars = chart
        series = params[1].get("sds_1")
        changed = False
        if not isinstance(series, dict) or not isinstance(series.get("s"), list):
            return
        for bar in series["s"]:
            v = bar.get("v") if isinstance(bar, dict) else None
            if not isinstance(v, list) or len(v) < 5:
                continue
            t, c = _num(v[0]), _num(v[4])
            if t is None or c is None:
                continue
            bars[t] = c
            changed = True
        if not changed:
            return
        if len(bars) > self.n_bars + 50:  # drop old bars as new ones arrive
            for t in sorted(bars)[:len(bars) - self.n_bars]:
                del bars[t]
        self.on_bars(sym, [(t, bars[t]) for t in sorted(bars)])


if __name__ == "__main__":
    # Quick console test: python tv_client.py
    c = TradingViewQuotes(["BINANCE:BTCUSDT", "OANDA:XAUUSD"],
                          lambda s, d: print(s, d), print, timeframe="15",
                          on_bars=lambda s, b: print(s, "bars:", len(b), b[-1]))
    c.start()
    time.sleep(10)
    c.stop()
