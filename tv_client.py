"""Minimal client for TradingView's (unofficial) websocket.

Connects anonymously, subscribes to a list of symbols and calls
`on_quote(symbol, data)` whenever a quote field update arrives. If a
`timeframe` is given it also streams candles (one chart session per symbol,
the anonymous limit) and calls `on_bars(symbol, bars)` with a list of
(bar_open_unix_time, close) tuples, oldest -> newest. Reconnects automatically if the connection drops.
"""
import json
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
        self.symbols = list(symbols)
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
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    # ---- internals ----------------------------------------------------
    def _run_forever(self):
        delay = 1
        while not self._stop.is_set():
            self.on_status("connecting")
            self._ws = websocket.WebSocketApp(
                WS_URL,
                header=HEADERS,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=lambda ws, e: self.on_status(f"error: {e}"),
                on_close=lambda ws, *a: self.on_status("disconnected"),
            )
            started = time.time()
            self._ws.run_forever(ping_interval=0)
            if self._stop.is_set():
                break
            if time.time() - started > 30:
                delay = 1  # connection was healthy for a while, reset backoff
            time.sleep(delay)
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
        for payload in _split(raw):
            if payload.startswith("~h~"):  # heartbeat: echo it back
                ws.send(_frame(payload))
                continue
            try:
                msg = json.loads(payload)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("m") in ("timescale_update", "du"):
                self._handle_bars(msg["p"])
                continue
            if msg.get("m") != "qsd":
                continue
            body = msg["p"][1]
            if body.get("s") != "ok":
                self.on_quote(body.get("n"), {"error": True})
                continue
            self.on_quote(body["n"], body.get("v", {}))


    def _handle_bars(self, params):
        chart = self._charts.get(params[0])
        if not chart:
            return
        sym, bars = chart
        series = params[1].get("sds_1") if isinstance(params[1], dict) else None
        if not series or not series.get("s"):
            return
        for bar in series["s"]:
            t, _o, _h, _l, c = bar["v"][:5]
            bars[t] = c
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
