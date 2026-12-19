import json
import threading
import time
import unittest
from unittest import mock

import tv_client
from tv_client import TradingViewQuotes, _frame, _msg, _split


class FakeWS:
    def __init__(self):
        self.sent = []

    def send(self, data):
        self.sent.append(data)


def make_client(**kw):
    quotes, bars = [], []
    c = TradingViewQuotes(kw.pop("symbols", ["A:X", "B:Y"]),
                          on_quote=lambda s, d: quotes.append((s, d)),
                          on_bars=lambda s, b: bars.append((s, b)),
                          timeframe=kw.pop("timeframe", "D"), **kw)
    return c, quotes, bars


def sent_messages(ws):
    return [json.loads(p) for raw in ws.sent for p in _split(raw) if not p.startswith("~h~")]


class FramingTests(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(_split(_frame("hello")), ["hello"])

    def test_multiple_frames_and_unicode(self):
        raw = _frame('{"a":1}') + _frame("~h~5") + _frame("ไทย")
        self.assertEqual(_split(raw), ['{"a":1}', "~h~5", "ไทย"])

    def test_garbage_is_ignored(self):
        self.assertEqual(_split("not framed"), [])
        self.assertEqual(_split("~m~999~m~short"), ["short"])

    def test_msg_is_json(self):
        self.assertEqual(json.loads(_split(_msg("f", [1, "x"]))[0]), {"m": "f", "p": [1, "x"]})


class HandshakeTests(unittest.TestCase):
    def test_on_open_subscribes_quotes_and_one_chart_per_symbol(self):
        c, _, _ = make_client()
        ws = FakeWS()
        c._on_open(ws)
        msgs = sent_messages(ws)
        kinds = [m["m"] for m in msgs]
        self.assertEqual(kinds.count("chart_create_session"), 2)
        self.assertEqual(kinds.count("create_series"), 2)
        add = next(m for m in msgs if m["m"] == "quote_add_symbols")
        self.assertEqual(add["p"][1:], ["A:X", "B:Y"])
        resolve = [m for m in msgs if m["m"] == "resolve_symbol"]
        self.assertEqual(json.loads(resolve[0]["p"][2][1:])["symbol"], "A:X")

    def test_symbol_with_quotes_stays_valid_json(self):
        c, _, _ = make_client(symbols=['EVIL:"},{"x":1'])
        ws = FakeWS()
        c._on_open(ws)
        resolve = next(m for m in sent_messages(ws) if m["m"] == "resolve_symbol")
        self.assertEqual(json.loads(resolve["p"][2][1:])["symbol"], 'EVIL:"},{"x":1')

    def test_no_charts_without_timeframe(self):
        c, _, _ = make_client(timeframe=None)
        ws = FakeWS()
        c._on_open(ws)
        self.assertNotIn("create_series", [m["m"] for m in sent_messages(ws)])

    def test_symbols_deduplicated_and_capped(self):
        c, _, _ = make_client(symbols=["A:X", "A:X", "", None] + [f"S:{i}" for i in range(100)])
        self.assertEqual(c.symbols[0], "A:X")
        self.assertEqual(len(c.symbols), tv_client.MAX_SYMBOLS)


class MessageTests(unittest.TestCase):
    def setUp(self):
        self.c, self.quotes, self.bars = make_client()
        self.ws = FakeWS()
        self.c._on_open(self.ws)
        self.cs = {sym: cs for cs, (sym, _) in self.c._charts.items()}

    def feed(self, *payloads):
        self.c._on_message(self.ws, "".join(_frame(p if isinstance(p, str) else json.dumps(p))
                                            for p in payloads))

    def test_heartbeat_is_echoed(self):
        self.ws.sent.clear()
        self.feed("~h~42")
        self.assertEqual(self.ws.sent, [_frame("~h~42")])

    def test_quote_update(self):
        self.feed({"m": "qsd", "p": ["qs", {"n": "A:X", "s": "ok", "v": {"lp": 1.5, "chp": -2}}]})
        self.assertEqual(self.quotes, [("A:X", {"lp": 1.5, "chp": -2})])

    def test_quote_error(self):
        self.feed({"m": "qsd", "p": ["qs", {"n": "A:X", "s": "error"}]})
        self.assertEqual(self.quotes, [("A:X", {"error": True})])

    def test_non_numeric_prices_are_dropped(self):
        self.feed({"m": "qsd", "p": ["qs", {"n": "A:X", "s": "ok",
                                             "v": {"lp": "1e9", "ch": None, "chp": float("nan"),
                                                   "short_name": "X", "description": 5}}]})
        self.assertEqual(self.quotes, [("A:X", {"short_name": "X"})])

    def test_infinite_values_are_dropped(self):
        # raw text as a server could send it: Python's json turns these tokens into inf/nan
        self.feed('{"m": "qsd", "p": ["qs", {"n": "A:X", "s": "ok", '
                  '"v": {"lp": Infinity, "chp": -Infinity, "ch": NaN, "short_name": "X"}}]}')
        self.assertEqual(self.quotes, [("A:X", {"short_name": "X"})])
        cs = self.cs["A:X"]
        self.feed({"m": "timescale_update", "p": [cs, {"sds_1": {"s": [
            {"i": 0, "v": [100, 1, 1, 1, float("inf"), 0]}, {"i": 1, "v": [200, 1, 1, 1, 10.0, 0]}]}}]})
        self.assertEqual(self.bars[-1][1], [(200, 10.0)])  # the Infinity close is skipped

    def test_huge_integers_are_dropped(self):
        self.feed('{"m": "qsd", "p": ["qs", {"n": "A:X", "s": "ok", '
                  '"v": {"lp": ' + "9" * 400 + ', "chp": 1, "short_name": "X"}}]}')
        self.assertEqual(self.quotes, [("A:X", {"chp": 1, "short_name": "X"})])
        self.assertTrue(tv_client.is_number(10 ** 300))      # still fits a float
        self.assertFalse(tv_client.is_number(10 ** 400))

    def test_malformed_messages_do_not_raise(self):
        bad = ["{", "[]", "null", {"m": "qsd"}, {"m": "qsd", "p": []}, {"m": "qsd", "p": ["qs"]},
               {"m": "qsd", "p": ["qs", "x"]}, {"m": "qsd", "p": ["qs", {"s": "ok"}]},
               {"m": "du", "p": "x"}, {"m": "du", "p": [self.cs["A:X"]]},
               {"m": "du", "p": [self.cs["A:X"], {"sds_1": {"s": [{"v": [1]}, "x", {"v": "y"}]}}]},
               {"m": "timescale_update", "p": [{"unhashable": 1}]}]
        for b in bad:
            self.feed(b)  # must not raise
        self.assertEqual(self.quotes, [])
        self.assertEqual(self.bars, [])

    def test_bars_sorted_and_merged(self):
        cs = self.cs["A:X"]
        self.feed({"m": "timescale_update", "p": [cs, {"sds_1": {"s": [
            {"i": 0, "v": [200, 1, 1, 1, 20.0, 0]}, {"i": 1, "v": [100, 1, 1, 1, 10.0, 0]}]}}]})
        self.feed({"m": "du", "p": [cs, {"sds_1": {"s": [{"i": 1, "v": [200, 1, 1, 1, 21.0, 0]}]}}]})
        self.assertEqual(self.bars[-1], ("A:X", [(100, 10.0), (200, 21.0)]))

    def test_bars_with_bad_values_skipped(self):
        cs = self.cs["A:X"]
        self.feed({"m": "du", "p": [cs, {"sds_1": {"s": [
            {"v": [100, 1, 1, 1, None, 0]}, {"v": ["t", 1, 1, 1, 5.0]}, {"v": [300, 1, 1, 1, 7.0]}]}}]})
        self.assertEqual(self.bars[-1], ("A:X", [(300, 7.0)]))

    def test_bar_history_is_trimmed(self):
        cs = self.cs["A:X"]
        n = self.c.n_bars
        series = [{"v": [t, 0, 0, 0, float(t), 0]} for t in range(n + 60)]
        self.feed({"m": "timescale_update", "p": [cs, {"sds_1": {"s": series}}]})
        sym, out = self.bars[-1]
        self.assertEqual(len(out), n)
        self.assertEqual(out[-1], (n + 59, float(n + 59)))

    def test_symbol_error_reports_empty_bars(self):
        self.feed({"m": "symbol_error", "p": [self.cs["B:Y"], "sym_1", "invalid symbol"]})
        self.assertEqual(self.bars, [("B:Y", [])])

    def test_unknown_chart_session_ignored(self):
        self.feed({"m": "du", "p": ["cs_unknown", {"sds_1": {"s": [{"v": [1, 1, 1, 1, 1.0]}]}}]})
        self.assertEqual(self.bars, [])


class LifecycleTests(unittest.TestCase):
    def test_stop_ends_thread_quickly_even_while_backing_off(self):
        class FailingApp:
            def __init__(self, *a, **k):
                self.on_close = k["on_close"]

            def run_forever(self, **k):
                self.on_close(self)  # connection fails immediately

            def close(self):
                pass

        statuses = []
        with mock.patch.object(tv_client.websocket, "WebSocketApp", FailingApp):
            c = TradingViewQuotes(["A:X"], lambda *a: None, statuses.append)
            c.start()
            time.sleep(0.3)  # now sleeping in the reconnect back-off
            t0 = time.time()
            c.stop()
            c._thread.join(3)
        self.assertFalse(c._thread.is_alive())
        self.assertLess(time.time() - t0, 1.5)
        self.assertIn("disconnected", statuses)

    def test_stop_while_creating_socket_does_not_connect(self):
        connected = threading.Event()
        holder = {}

        class App:
            def __init__(self, *a, **k):
                holder["client"].stop()  # stop() lands while the socket is being created

            def run_forever(self, **k):
                connected.set()

            def close(self):
                pass

        with mock.patch.object(tv_client.websocket, "WebSocketApp", App):
            c = TradingViewQuotes(["A:X"], lambda *a: None)
            holder["client"] = c
            c._run_forever()
        self.assertFalse(connected.is_set())


if __name__ == "__main__":
    unittest.main()
