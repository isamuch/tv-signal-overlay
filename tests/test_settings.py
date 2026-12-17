import io
import json
import threading
import tkinter as tk
import unittest
from unittest import mock

import i18n
import settings
from tests.regtest import isolate_startup


def fake_urlopen(payload):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    return mock.patch.object(settings.urllib.request, "urlopen", lambda req, timeout: Resp(body))


class SearchTests(unittest.TestCase):
    def test_parses_results(self):
        data = {"symbols": [
            {"symbol": "PTT", "exchange": "SET", "description": "PTT Public", "type": "stock"},
            {"symbol": "BTCUSD", "exchange": "X", "prefix": "BITSTAMP", "type": "spot"},
        ]}
        with fake_urlopen(data):
            res = settings.search_symbols("ptt")
        self.assertEqual([r["ticker"] for r in res], ["SET:PTT", "BITSTAMP:BTCUSD"])
        self.assertEqual(res[0]["description"], "PTT Public")

    def test_malformed_results_skipped(self):
        data = {"symbols": [None, "x", {"exchange": "SET"}, {"symbol": 5},
                            {"symbol": "BAD SYMBOL", "exchange": "SET"},
                            {"symbol": "OK", "exchange": "SET"}]}
        with fake_urlopen(data):
            self.assertEqual([r["ticker"] for r in settings.search_symbols("x")], ["SET:OK"])

    def test_unexpected_shapes(self):
        for payload in ([], {"symbols": "nope"}, {}):
            with fake_urlopen(payload):
                self.assertEqual(settings.search_symbols("x"), [])

    def test_query_is_url_encoded(self):
        seen = {}

        def urlopen(req, timeout):
            seen["url"] = req.full_url
            raise OSError("offline")

        with mock.patch.object(settings.urllib.request, "urlopen", urlopen):
            with self.assertRaises(OSError):
                settings.search_symbols("a&b=c d", "stock", "SET")
        self.assertIn("text=a%26b%3Dc+d", seen["url"])
        self.assertTrue(seen["url"].startswith("https://"))


class SymbolValidationTests(unittest.TestCase):
    def test_valid(self):
        for s in ("SET:PTT", "NYMEX:CL1!", "NYSE:BRK.B", "AAPL", "FX_IDC:USDTHB", "BINANCE:BTCUSDT.P"):
            self.assertRegex(s, settings.SYMBOL_RE)

    def test_invalid(self):
        for s in ("", "bad sym", "A:B:C", '"X"', "X" * 80, "SET:", "<script>"):
            self.assertNotRegex(s, settings.SYMBOL_RE)


class WindowTests(unittest.TestCase):
    def setUp(self):
        isolate_startup(self)
        self.root = tk.Tk()
        self.root.withdraw()
        self.saved = []
        cfg = {"symbols": ["A:X", "B:Y", "C:Z"], "columns": {}, "language": "en"}
        self.w = settings.SettingsWindow(self.root, cfg, self.saved.append)
        self.root.update()

    def tearDown(self):
        self.root.destroy()
        i18n.set_language("en")

    def items(self):
        return list(self.w.listbox.get(0, "end"))

    def select(self, *idx):
        self.w.listbox.selection_clear(0, "end")
        for i in idx:
            self.w.listbox.selection_set(i)

    def test_save_button_visible_at_minimum_size(self):
        w, h = self.w.minsize()
        self.w.geometry(f"{w}x{h}")
        self.w.update()
        save = [c for c in self.w.winfo_children()[-1].winfo_children()
                if c.cget("text") == i18n.t("settings.save")][0]
        self.assertTrue(save.winfo_ismapped())  # used to be cut off below the symbol lists
        self.assertLessEqual(save.winfo_rooty() + save.winfo_height(), self.w.winfo_rooty() + h)

    def test_move_up_and_down(self):
        self.select(2)
        self.w._move(-1)
        self.assertEqual(self.items(), ["A:X", "C:Z", "B:Y"])
        self.select(0, 1)
        self.w._move(1)
        self.assertEqual(self.items(), ["B:Y", "A:X", "C:Z"])
        self.select(0)
        self.w._move(-1)  # already at the top
        self.assertEqual(self.items(), ["B:Y", "A:X", "C:Z"])

    def test_add_validates_and_deduplicates(self):
        self.w.manual_var.set("set:ptt")
        self.w._add_manual()
        self.w.manual_var.set("SET:PTT")
        self.w._add_manual()
        self.w.manual_var.set("not a symbol")
        self.w._add_manual()
        self.assertEqual(self.items(), ["A:X", "B:Y", "C:Z", "SET:PTT"])
        self.assertEqual(self.w.manual_var.get(), "not a symbol")  # kept so the user can fix it

    def test_save_validation(self):
        with mock.patch.object(settings.messagebox, "showwarning") as warn:
            self.w.fast_var.set(30)
            self.w.slow_var.set(20)
            self.w._save()
            self.assertEqual(warn.call_count, 1)
            self.assertEqual(self.saved, [])
            self.w.listbox.delete(0, "end")
            self.w._save()
            self.assertEqual(warn.call_count, 2)

    def test_save_collects_values(self):
        self.w.tf_var.set("1h")
        self.w.lang_var.set("ไทย")
        self.w.col_vars["change"].set(False)
        self.w._save()
        cfg = self.saved[0]
        self.assertEqual((cfg["timeframe"], cfg["language"]), ("60", "th"))
        self.assertFalse(cfg["columns"]["change"])
        self.assertEqual(cfg["symbols"], ["A:X", "B:Y", "C:Z"])
        self.assertTrue(cfg["tray_icon"])

    def test_tray_number_choice_saved(self):
        self.w._refresh_tray_symbols()
        self.assertEqual(list(self.w.tray_sym_box["values"]), ["None (signal arrow)", "A:X", "B:Y", "C:Z"])
        self.w.tray_sym_var.set("B:Y")
        self.w.tray_val_var.set("Price")
        self.w._save()
        self.assertEqual((self.saved[0]["tray_symbol"], self.saved[0]["tray_value"]), ("B:Y", "price"))

    def test_tray_number_symbol_removed_in_same_window(self):
        self.w.tray_sym_var.set("C:Z")
        self.select(2)
        self.w._remove()
        self.w._save()
        self.assertEqual(self.saved[0]["tray_symbol"], "")  # back to the arrow

    def test_tray_option_saved(self):
        self.w.tray_var.set(False)
        self.w._save()
        self.assertFalse(self.saved[0]["tray_icon"])

    def test_search_results_delivered_on_ui_thread(self):
        threads = []

        def fake_search(text, stype, exch):
            return [{"ticker": "SET:PTT", "symbol": "PTT", "exchange": "SET",
                     "description": "PTT", "type": "stock"}]

        orig_show = self.w._show_results

        def show(*a):
            threads.append(threading.current_thread() is threading.main_thread())
            orig_show(*a)

        with mock.patch.object(settings, "search_symbols", fake_search), \
                mock.patch.object(self.w, "_show_results", show):
            self.w.search_var.set("PTT")
            self.w._search_now()
            for _ in range(50):
                self.root.update()
                if threads:
                    break
                self.root.after(20)
        self.assertEqual(threads, [True])
        self.assertEqual(self.w.tree.item("0")["values"][0], "SET:PTT")

    def test_closing_during_search_is_safe(self):
        gate = threading.Event()

        def slow_search(*a):
            gate.wait(2)
            return []

        with mock.patch.object(settings, "search_symbols", slow_search):
            self.w.search_var.set("X")
            self.w._search_now()
            self.w.destroy()
            gate.set()
            for _ in range(10):
                self.root.update()
                self.root.after(20)  # no TclError from a late result


class I18nTests(unittest.TestCase):
    def test_both_languages_have_same_keys(self):
        self.assertEqual(set(i18n.STRINGS["en"]), set(i18n.STRINGS["th"]))

    def test_unknown_language_falls_back_to_english(self):
        i18n.set_language("xx")
        self.assertEqual(i18n.get_language(), "en")

    def test_format_args_are_not_reinterpreted(self):
        i18n.set_language("en")
        self.assertEqual(i18n.t("settings.search_failed", err="{x}"), "Search failed: {x}")


if __name__ == "__main__":
    unittest.main()
