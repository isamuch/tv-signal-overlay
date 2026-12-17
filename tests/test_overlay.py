import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import i18n
import overlay
from tests.regtest import isolate_startup


class HelperTests(unittest.TestCase):
    def test_fmt_price(self):
        cases = {0: "0.00", 0.0: "0.00", 38.2: "38.20", 33.905: "33.905", 1.08456: "1.0846",
                 44822.97: "44,822.97", 0.00012345: "0.000123", -2.5: "-2.50", -0.5: "-0.5",
                 None: "—", "12": "—", float("nan"): "—", True: "—"}
        for v, exp in cases.items():
            self.assertEqual(overlay.fmt_price(v), exp, v)

    def test_tf_label(self):
        self.assertEqual(overlay.tf_label("D"), "1D")
        self.assertEqual(overlay.tf_label("15"), "15m")
        self.assertEqual(overlay.tf_label("240"), "4h")
        self.assertEqual(overlay.tf_label(60), "1h")
        self.assertEqual(overlay.tf_label("abc"), "abc")  # used to raise ValueError

    def test_fmt_bar_time(self):
        self.assertRegex(overlay.fmt_bar_time(1796400000, "D"), r"^\d\d/\d\d/\d\d$")
        self.assertRegex(overlay.fmt_bar_time(1796400000, "15"), r"^\d\d/\d\d \d\d:\d\d$")

    def test_on_screen(self):
        with mock.patch.object(overlay, "virtual_screen", return_value=(-1920, 0, 1920, 1080)):
            self.assertTrue(overlay.on_screen(40, 40))
            self.assertTrue(overlay.on_screen(-1000, 500))   # left monitor
            self.assertFalse(overlay.on_screen(5000, 40))    # monitor unplugged
            self.assertFalse(overlay.on_screen(40, -500))
            self.assertFalse(overlay.on_screen(40, 1075))


class SanitizeTests(unittest.TestCase):
    def test_none_or_non_dict_gives_defaults(self):
        for raw in (None, [], "x", 5):
            self.assertEqual(overlay.sanitize_config(raw), overlay.sanitize_config({}))

    def test_defaults_not_shared(self):
        a = overlay.sanitize_config({})
        a["symbols"].append("X:Y")
        a["columns"]["price"] = False
        self.assertNotIn("X:Y", overlay.DEFAULTS["symbols"])
        self.assertTrue(overlay.DEFAULTS["columns"]["price"])

    def test_valid_values_kept(self):
        raw = {"symbols": ["SET:PTT", " NASDAQ:AAPL "], "opacity": 0.5, "font_size": 14,
               "position": [-100, 300], "language": "th", "timeframe": "60", "ema_fast": 9,
               "ema_slow": 21, "signal_on_close": True, "fresh_bars": 0, "alert_sound": False,
               "columns": {"price": False}}
        cfg = overlay.sanitize_config(raw)
        self.assertEqual(cfg["symbols"], ["SET:PTT", "NASDAQ:AAPL"])
        self.assertEqual((cfg["opacity"], cfg["font_size"], cfg["position"]), (0.5, 14, [-100, 300]))
        self.assertEqual((cfg["language"], cfg["timeframe"]), ("th", "60"))
        self.assertEqual((cfg["ema_fast"], cfg["ema_slow"], cfg["fresh_bars"]), (9, 21, 0))
        self.assertEqual(cfg["columns"], {"price": False, "change": True, "signal": True})

    def test_invalid_values_replaced(self):
        raw = {"symbols": [], "opacity": "0.5", "font_size": 500, "position": "10,10",
               "language": "xx", "timeframe": "abc", "ema_fast": 0, "ema_slow": 26,
               "signal_on_close": "yes", "fresh_bars": -1, "alert_sound": 1,
               "columns": {"price": "no"}}
        cfg = overlay.sanitize_config(raw)
        d = overlay.DEFAULTS
        for k in ("symbols", "opacity", "font_size", "position", "language", "timeframe",
                  "ema_fast", "ema_slow", "signal_on_close", "fresh_bars", "alert_sound"):
            self.assertEqual(cfg[k], d[k], k)
        self.assertTrue(cfg["columns"]["price"])

    def test_tray_number_options(self):
        cfg = overlay.sanitize_config({"tray_symbol": " SET:PTT ", "tray_value": "price"})
        self.assertEqual((cfg["tray_symbol"], cfg["tray_value"]), ("SET:PTT", "price"))
        cfg = overlay.sanitize_config({"tray_symbol": 5, "tray_value": "volume"})
        self.assertEqual((cfg["tray_symbol"], cfg["tray_value"]), ("", "change"))

    def test_tray_flags(self):
        cfg = overlay.sanitize_config({"tray_icon": False, "show_overlay": False})
        self.assertEqual((cfg["tray_icon"], cfg["show_overlay"]), (False, False))
        cfg = overlay.sanitize_config({"tray_icon": "no", "show_overlay": 0})
        self.assertEqual((cfg["tray_icon"], cfg["show_overlay"]), (True, True))

    def test_fast_must_be_below_slow(self):
        cfg = overlay.sanitize_config({"ema_fast": 30, "ema_slow": 20})
        self.assertEqual((cfg["ema_fast"], cfg["ema_slow"]), (12, 26))

    def test_symbols_deduplicated_and_capped(self):
        cfg = overlay.sanitize_config({"symbols": ["A:X", "A:X", 5] + [f"S:{i}" for i in range(80)]})
        self.assertEqual(cfg["symbols"][0], "A:X")
        self.assertEqual(len(cfg["symbols"]), overlay.MAX_SYMBOLS)


class ConfigFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "config.json")
        p = mock.patch.object(overlay, "CONFIG_PATH", self.path)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, text, encoding="utf-8"):
        with open(self.path, "w", encoding=encoding) as f:
            f.write(text)

    def test_missing_file_gives_defaults(self):
        self.assertEqual(overlay.load_config()["symbols"], overlay.DEFAULTS["symbols"])

    def test_broken_json_gives_defaults(self):
        self.write("{ not json")
        self.assertEqual(overlay.load_config()["symbols"], overlay.DEFAULTS["symbols"])

    def test_utf8_bom_is_accepted(self):
        self.write(json.dumps({"symbols": ["BINANCE:SOLUSDT"]}), encoding="utf-8-sig")
        self.assertEqual(overlay.load_config()["symbols"], ["BINANCE:SOLUSDT"])

    def test_save_round_trip(self):
        cfg = overlay.load_config()
        cfg["symbols"] = ["SET:PTT"]
        overlay.save_config(cfg)
        self.assertEqual(overlay.load_config()["symbols"], ["SET:PTT"])


class FakeClient:
    instances = []

    def __init__(self, symbols, on_quote, on_status=None, timeframe=None, on_bars=None):
        self.symbols, self.timeframe = symbols, timeframe
        self.on_quote, self.on_status, self.on_bars = on_quote, on_status, on_bars
        self.stopped = False
        FakeClient.instances.append(self)

    def start(self):
        pass

    def stop(self):
        self.stopped = True


class FakeTray:
    instances = []

    def __init__(self, on_toggle, on_settings, on_exit, is_visible, text):
        self.on_toggle, self.on_settings, self.on_exit = on_toggle, on_settings, on_exit
        self.is_visible, self.text = is_visible, text
        self.started = self.stopped = False
        self.updates = []
        self.notes = []
        self.numbers = []
        self._shown = (None, None, None)
        self.dead = False
        FakeTray.instances.append(self)

    def start(self):
        self.started = True

    def update(self, state, tip, number=None):
        self.updates.append((state, tip))
        self.numbers.append(number)
        self._shown = (state, tip, number)

    def alive(self):
        return not self.dead

    def notify(self, message):
        self.notes.append(message)

    def stop(self):
        self.stopped = True


class OverlayGuiTests(unittest.TestCase):
    """Builds the real Tk window with a fake data client."""

    def setUp(self):
        isolate_startup(self)
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "config.json")
        self.addCleanup(shutil.rmtree, self.dir)
        FakeClient.instances.clear()
        FakeTray.instances.clear()
        self.menu_calls = []
        patches = [
            mock.patch.object(overlay, "CONFIG_PATH", self.path),
            mock.patch.object(overlay, "TradingViewQuotes", FakeClient),
            mock.patch.object(overlay.Overlay, "_menu", lambda s, e: self.menu_calls.append(e)),
            mock.patch.object(overlay.winsound, "MessageBeep"),
            mock.patch.object(overlay.tray, "TrayIcon", FakeTray),  # never a real tray icon
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.write_cfg({"symbols": ["A:X", "B:Y"], "position": [100, 100]})
        self.o = overlay.Overlay()
        self.addCleanup(self.destroy)
        self.o.root.update()

    def destroy(self):
        try:
            self.o.close()
        except Exception:
            pass
        i18n.set_language("en")

    def write_cfg(self, cfg):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def read_cfg(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def pump(self):
        self.o.root.after_cancel(self.o._drain_job)  # run the loop now instead of in 50 ms
        self.o._drain()
        self.o.root.update()

    def quote(self, sym, data):
        FakeClient.instances[-1].on_quote(sym, data)
        self.pump()

    def bars(self, sym, closes, t0=1_700_000_000):
        FakeClient.instances[-1].on_bars(sym, [(t0 + i * 86400, c) for i, c in enumerate(closes)])
        self.pump()

    def test_quote_updates_labels(self):
        self.quote("A:X", {"lp": 1234.5, "chp": -1.25, "short_name": "XX"})
        row = self.o.rows["A:X"]
        self.assertEqual(row["price"].cget("text"), "1,234.50")
        self.assertEqual(row["chg"].cget("text"), "-1.25%")
        self.assertEqual(row["name"].cget("text"), "XX")

    def test_bad_update_does_not_stop_future_updates(self):
        # Before the fix, one bad value raised inside _drain and froze the overlay for good.
        with mock.patch.object(self.o, "_apply", side_effect=[RuntimeError("boom"), None]):
            self.quote("A:X", {"lp": 1.0})
            self.quote("A:X", {"lp": 2.0})
        self.quote("A:X", {"lp": 3.0})
        self.assertEqual(self.o.rows["A:X"]["price"].cget("text"), "3.00")

    def test_events_from_old_client_ignored(self):
        old = FakeClient.instances[-1]
        self.o.apply_config(overlay.load_config())
        self.assertTrue(old.stopped)
        old.on_quote("A:X", {"lp": 99.0})
        self.pump()
        self.assertEqual(self.o.rows["A:X"]["price"].cget("text"), "—")

    def test_right_click_opens_one_menu(self):
        lbl = self.o.rows["A:X"]["price"]
        lbl.event_generate("<Button-3>", x=3, y=3)
        self.o.root.update()
        self.assertEqual(len(self.menu_calls), 1)

    def test_wheel_changes_opacity_by_one_step(self):
        before = float(self.o.root.attributes("-alpha"))
        self.o.rows["A:X"]["name"].event_generate("<MouseWheel>", delta=-120, x=3, y=3)
        self.o.root.update()
        self.assertAlmostEqual(before - float(self.o.root.attributes("-alpha")), 0.05, places=2)

    def test_signal_and_tooltip(self):
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
        self.bars("A:X", closes)
        row = self.o.rows["A:X"]
        self.assertEqual(row["sig"].cget("text"), "▲ BUY")
        self.assertEqual(row["sig"].cget("bg"), overlay.UP)  # fresh cross -> highlighted
        self.assertTrue(row["tip"].text.startswith("Since "))
        self.assertIn(overlay.fmt_price(closes[-1]), row["tip"].text)

    def test_signal_ignores_missing_closes(self):
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
        closes[5] = None
        self.bars("A:X", closes)
        self.assertEqual(self.o.rows["A:X"]["sig"].cget("text"), "▲ BUY")

    def test_no_data_shows_na(self):
        self.bars("B:Y", [])
        self.assertEqual(self.o.rows["B:Y"]["sig"].cget("text"), "n/a")

    def test_cross_beeps_once_when_side_flips(self):
        up = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
        self.bars("A:X", up[:-3])   # SELL
        self.bars("A:X", up)        # BUY -> beep
        self.bars("A:X", up)        # still BUY -> no beep
        self.assertEqual(overlay.winsound.MessageBeep.call_count, 1)

    def test_tooltip_shows_on_hover(self):
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
        self.bars("A:X", closes)
        row = self.o.rows["A:X"]
        row["sig"].event_generate("<Enter>")
        self.o.root.update()
        self.assertIsNotNone(row["tip"].win)
        row["sig"].event_generate("<Leave>")
        self.o.root.update()
        self.assertIsNone(row["tip"].win)

    def test_hidden_columns_not_drawn_and_no_candles(self):
        cfg = overlay.load_config()
        cfg["columns"] = {"price": True, "change": False, "signal": False}
        self.o.apply_config(cfg)
        self.o.root.update()
        row = self.o.rows["A:X"]
        self.assertEqual(row["chg"].winfo_manager(), "")
        self.assertEqual(row["sig"].winfo_manager(), "")
        self.assertIsNone(FakeClient.instances[-1].timeframe)

    def test_language_switch(self):
        cfg = overlay.load_config()
        cfg["language"] = "th"
        self.o._on_settings_saved(cfg)
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
        self.bars("A:X", closes)
        self.assertTrue(self.o.rows["A:X"]["tip"].text.startswith("ตั้งแต่"))
        self.assertEqual(self.read_cfg()["language"], "th")

    def test_quit_keeps_edits_made_while_running(self):
        cfg = self.read_cfg()
        cfg["symbols"] = ["C:Z"]
        cfg["custom_note"] = "keep me"
        self.write_cfg(cfg)
        self.o.root.geometry("+222+111")
        self.o.root.update()
        self.o.quit()
        saved = self.read_cfg()
        self.assertEqual(saved["symbols"], ["C:Z"])
        self.assertEqual(saved["custom_note"], "keep me")
        self.assertEqual(saved["position"], [222, 111])

    def test_quit_leaves_broken_config_untouched(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{ half edited")
        self.o.quit()
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{ half edited")

    def test_offscreen_position_is_reset(self):
        self.o.close()
        self.write_cfg({"symbols": ["A:X"], "position": [99999, 99999]})
        self.o = overlay.Overlay()
        self.o.root.update()
        self.assertEqual([self.o.root.winfo_x(), self.o.root.winfo_y()], overlay.DEFAULTS["position"])


if __name__ == "__main__":
    unittest.main()
