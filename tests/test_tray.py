import gc
import unittest
from unittest import mock

import i18n
import overlay
import tray
from tests import test_overlay as base  # module import: base tests aren't collected twice
from tests.test_overlay import FakeClient, FakeTray


@unittest.skipUnless(tray.available(), "pystray / Pillow not installed")
class TrayHelperTests(unittest.TestCase):
    def test_summarize(self):
        self.assertEqual(tray.summarize(["BUY", "BUY", "SELL"]), "buy")
        self.assertEqual(tray.summarize(["SELL", "SELL", "BUY"]), "sell")
        self.assertEqual(tray.summarize(["BUY", "SELL"]), "neutral")
        self.assertEqual(tray.summarize([]), "neutral")
        self.assertEqual(tray.summarize(["BUY"], live=False), "neutral")

    def test_tooltip_cut_to_windows_limit(self):
        self.assertEqual(tray.tooltip(["a", "b"]), "a\nb")
        long = tray.tooltip([f"SYMBOL{i} 12,345.67 ▲" for i in range(20)])
        self.assertLessEqual(len(long), tray.TIP_MAX)
        self.assertTrue(long.endswith("…"))

    def test_short_change(self):
        cases = {0.0: "0", 0.4: "0", -0.6: "-1", 1.64: "+2", -2.07: "-2", 12.3: "+12", -150: "-99", 250: "+99"}
        for v, exp in cases.items():
            self.assertEqual(tray.short_change(v), exp, v)

    def test_short_price_at_most_4_chars(self):
        cases = {0.5: ".50", 0.1234: ".12", 0.129: ".12", 0.29: ".29", 0.0123: ".01",
                 0.00002: "<.01", 0.0099: "<.01", 0.999: ".99", 1.0: "1.0", 8.14: "8.1",
                 9.99: "9.9", 33.905: "33", 34.9: "34", 999.99: "999", 3687.36: "3.6K",
                 46110.12: "46K", 999_999: "999K", 1_299_999: "1.2M", 2.59e9: "2.5B"}
        for v, exp in cases.items():
            self.assertEqual(tray.short_price(v), exp, v)
            self.assertLessEqual(len(tray.short_price(v)), 4)
        self.assertEqual(tray.short_price(-37.63), "-37")   # e.g. WTI in April 2020
        self.assertEqual(tray.short_price(-0.5), "-.50")
        self.assertEqual(tray.short_price(0), "0")

    def test_short_values_survive_non_finite(self):
        for v in (float("inf"), float("-inf"), float("nan"), 10 ** 400):
            self.assertEqual(tray.short_price(v), "?")
            self.assertEqual(tray.short_change(v), "?")

    def test_short_price_never_rounds_up(self):
        self.assertEqual(tray.short_price(46_900), "46K")      # not 47K
        self.assertEqual(tray.short_price(46_999.99), "46K")
        self.assertEqual(tray.short_price(3_699.9), "3.6K")    # not 3.7K
        for v in (0.07, 0.29, 0.57, 1.15, 2.675, 8.7, 46.9, 99.99, 3_699.9, 46_900, 1_999_999):
            shown = tray.short_price(v)
            num = float(shown.rstrip("KMB") or 0) * {"K": 1e3, "M": 1e6, "B": 1e9}.get(shown[-1], 1)
            self.assertLessEqual(num, v, (v, shown))  # never more than the real price

    def test_number_frames_for_every_tray_size(self):
        frames = tray.number_frames("sell", "46K")
        self.assertEqual(sorted(frames), sorted(tray.ICON_SIZES))
        for size, img in frames.items():
            self.assertEqual(img.size, (size, size))
        img = frames[64]
        bg = img.getpixel((32, 2))[:3]  # above the text (it fills ~94% of the width)
        self.assertTrue(all(abs(c - e) <= 8 for c, e in zip(bg, tray.COLORS["sell"])), bg)  # background
        whites = sum(1 for x in range(64) for y in range(64) if min(img.getpixel((x, y))[:3]) > 230)
        self.assertGreater(whites, 150)                                      # text drawn

    def test_tray_icon_size_uses_taskbar_dpi(self):
        from types import SimpleNamespace as NS
        def fake_user32(dpi):  # plain functions, which accept argtypes/restype like ctypes ones
            # this process is DPI-unaware: plain GetSystemMetrics would say 16
            return NS(FindWindowW=lambda cls, name: 1234, GetDpiForWindow=lambda hwnd: dpi,
                      GetSystemMetricsForDpi=lambda metric, d: round(16 * d / 96),
                      GetSystemMetrics=lambda metric: 16)
        for dpi, size in ((96, 16), (144, 24), (168, 28)):
            with mock.patch.object(tray.ctypes, "windll", NS(user32=fake_user32(dpi))):
                self.assertEqual(tray.tray_icon_size(), size)
            self.assertIn(size, tray.ICON_SIZES)  # a frame drawn for it, no rescaling

    def test_tray_icon_size_fallback(self):
        from types import SimpleNamespace as NS
        no_taskbar = NS(FindWindowW=lambda cls, name: 0, GetDpiForWindow=lambda hwnd: 0,
                        GetSystemMetrics=lambda metric: 16)
        old_windows = NS(FindWindowW=lambda cls, name: 1, GetSystemMetrics=lambda metric: 20)
        for u32, size in ((no_taskbar, 16), (old_windows, 20)):  # old: no GetDpiForWindow
            with mock.patch.object(tray.ctypes, "windll", NS(user32=u32)):
                self.assertEqual(tray.tray_icon_size(), size)

    def test_number_frames_cached(self):
        tray.number_frames.cache_clear()
        a = tray.number_frames("buy", "+7")
        self.assertIs(tray.number_frames("buy", "+7"), a)
        self.assertIsNot(tray.number_frames("sell", "+7"), a)

    def test_number_icon_reloaded_after_display_change(self):
        icon = tray._Icon("t", tray.make_image("buy"), "t")
        icon._tv_frames = tray.number_frames("buy", "+2")
        icon._assert_icon_handle()
        old = icon._icon_handle
        seen = []
        icon._reload_then(lambda w, l: seen.append(icon._icon_handle), 0, 0)
        self.assertTrue(seen[0])
        self.assertNotEqual(seen[0], old)  # freshly loaded for the (possibly new) scaling
        icon._release_icon()

    def test_number_icon_loads_at_tray_size(self):
        import ctypes
        icon = tray._Icon("t", tray.make_image("buy"), "t")
        icon._tv_frames = tray.number_frames("buy", "+2")
        icon._assert_icon_handle()
        self.assertTrue(icon._icon_handle)
        class ICONINFO(ctypes.Structure):
            _fields_ = [("fIcon", ctypes.c_int), ("x", ctypes.c_ulong), ("y", ctypes.c_ulong),
                        ("hbmMask", ctypes.c_void_p), ("hbmColor", ctypes.c_void_p)]
        class BITMAP(ctypes.Structure):
            _fields_ = [("t", ctypes.c_long), ("w", ctypes.c_long), ("h", ctypes.c_long),
                        ("wb", ctypes.c_long), ("p", ctypes.c_ushort), ("b", ctypes.c_ushort),
                        ("bits", ctypes.c_void_p)]
        u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
        u32.GetIconInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(ICONINFO))
        gdi.GetObjectW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
        gdi.DeleteObject.argtypes = (ctypes.c_void_p,)
        info = ICONINFO()
        self.assertTrue(u32.GetIconInfo(icon._icon_handle, ctypes.byref(info)))
        bm = BITMAP()
        gdi.GetObjectW(info.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm))
        gdi.DeleteObject(info.hbmColor); gdi.DeleteObject(info.hbmMask)
        self.assertEqual(bm.w, tray.tray_icon_size())  # no scaling by Windows
        icon._release_icon()

    def test_make_image(self):
        for state in ("buy", "sell", "neutral"):
            img = tray.make_image(state)
            self.assertEqual(img.size, (64, 64))
            self.assertEqual(img.getpixel((4, 32))[:3], tray.COLORS[state])  # background colour
            self.assertEqual(img.getpixel((32, 32))[:3], (255, 255, 255))     # white arrow / bar

    def test_update_skips_unchanged(self):
        class Icon:
            sets = 0  # changes sent to Windows: the image and the tooltip
            def __setattr__(self, k, v):
                if k in ("icon", "title"):
                    type(self).sets += 1
                object.__setattr__(self, k, v)
        ti = tray.TrayIcon(None, None, None, lambda: True, str)
        ti._icon = Icon()
        ti._ready = True
        ti.update("buy", "x")
        first = Icon.sets
        ti.update("buy", "x")
        self.assertEqual(Icon.sets, first)  # nothing re-sent to Windows
        ti.update("sell", "x")
        self.assertEqual(Icon.sets, first + 1)


    def test_update_before_icon_shown_is_applied_when_it_appears(self):
        class Icon:
            visible = False
            icon = title = None
            def stop(self):
                pass
        ti = tray.TrayIcon(None, None, None, lambda: True, str)
        ti._icon = icon = Icon()
        ti.update("sell", "early")       # Tk thread, before pystray's setup ran
        self.assertIsNone(icon.title)    # not sent yet
        ti._setup(icon)                  # pystray setup thread
        self.assertTrue(icon.visible)
        self.assertEqual(icon.title, "early")
        self.assertIsNotNone(icon.icon)


@unittest.skipUnless(tray.available(), "pystray / Pillow not installed")
class RealTrayLifecycleTests(unittest.TestCase):
    """Starts the real pystray icon briefly (it may flash in the notification area)."""

    def setUp(self):
        # Tk windows left over from earlier GUI tests must be freed on the main thread: if the
        # garbage collector happened to run on the tray thread, Tcl would abort the process.
        gc.collect()

    def make(self):
        return tray.TrayIcon(lambda: None, lambda: None, lambda: None, lambda: True, str)

    def test_stop_right_after_start_ends_thread(self):
        ti = self.make()
        ti.start()
        ti.stop()  # usually before the message loop is ready
        self.assertFalse(ti._thread.is_alive())

    def test_stop_after_running_ends_thread(self):
        ti = self.make()
        ti.start()
        ti._thread.join(0.5)
        ti.update("buy", "A 1.00 ▲")
        ti.stop()
        self.assertFalse(ti._thread.is_alive())
        ti.update("sell", "x")  # after stop: ignored, no error
        ti.stop()               # twice: harmless


class OverlayTrayTests(base.OverlayGuiTests):
    """Overlay + tray wiring, using the fake tray from test_overlay."""

    @property
    def tray(self):
        return FakeTray.instances[-1]

    def setUp(self):
        if not tray.available():
            self.skipTest("pystray / Pillow not installed")
        p = mock.patch.object(overlay, "TRAY_TIP_INTERVAL", 0)  # no throttling unless a test asks
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def test_tooltip_throttled_but_signal_change_immediate(self):
        with mock.patch.object(overlay, "TRAY_TIP_INTERVAL", 60):
            FakeClient.instances[-1].on_status("live")
            self.o._tray_sent = overlay.time.monotonic()
            n = len(self.tray.updates)
            for i in range(20):  # a burst of ticks
                self.quote("A:X", {"lp": 100.0 + i})
            self.assertEqual(len(self.tray.updates), n)  # tooltip held back
            closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
            self.bars("A:X", closes)  # signal flips the icon to BUY: sent at once
            self.assertEqual(len(self.tray.updates), n + 1)
            self.assertEqual(self.tray.updates[-1][0], "buy")
            self.assertIn("119.00", self.tray.updates[-1][1])  # with the latest price

    def test_dead_tray_thread_brings_overlay_back(self):
        self.o.hide()
        self.tray.dead = True
        self.pump()
        self.assertIsNone(self.o.tray)
        self.assertTrue(self.o._visible)

    def test_tray_started_and_updated(self):
        self.assertTrue(self.tray.started)
        FakeClient.instances[-1].on_status("live")
        self.quote("A:X", {"lp": 101.5, "short_name": "X"})
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]  # ends BUY
        self.bars("A:X", closes)
        state, tip = self.tray.updates[-1]
        self.assertEqual(state, "buy")
        self.assertIn("X 101.50 ▲", tip)
        self.assertIn("Y —", tip)

    def test_commands_queued_after_exit_are_dropped(self):
        class Inst:
            def show_requested(self):
                return True
        self.o.instance = Inst()
        for cmd in ("exit", "settings", "toggle", "exit"):  # e.g. a double click on the menu
            self.o.q.put((None, cmd, None, None))
        self.o.root.after_cancel(self.o._drain_job)
        self.o._drain()  # must not touch the destroyed window
        self.assertTrue(self.o._closed)

    def test_hide_to_tray_hint_shown_once(self):
        self.o.hide(hint=True)
        self.o.show()
        self.o.hide(hint=True)
        self.o.hide()  # from the tray icon itself: no hint needed
        self.assertEqual(self.tray.notes, ["Still running here. Click the icon to show the overlay again."])

    def test_show_requested_by_second_launch(self):
        class Inst:
            asked = False
            def show_requested(self):
                asked, Inst.asked = Inst.asked, False
                return asked
        self.o.instance = Inst()
        self.o.hide()
        self.pump()
        self.assertFalse(self.o._visible)
        Inst.asked = True
        self.pump()
        self.assertTrue(self.o._visible)

    def number_setup(self, value="change"):
        cfg = overlay.load_config()
        cfg.update(tray_symbol="B:Y", tray_value=value)
        self.o._on_settings_saved(cfg)
        FakeClient.instances[-1].on_status("live")

    def test_tray_number_change_coloured_by_that_symbol(self):
        self.number_setup("change")
        self.quote("B:Y", {"lp": 46110.12, "chp": -2.07})
        self.assertEqual(self.tray.numbers[-1], "-2")
        self.assertEqual(self.tray.updates[-1][0], "neutral")  # no signal for B:Y yet
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]  # BUY
        self.bars("B:Y", closes)
        self.assertEqual(self.tray.updates[-1][0], "buy")
        falling = [100.0 + i for i in range(40)] + [140.0 - i * 3 for i in range(10)]  # SELL
        self.bars("A:X", falling)  # another symbol's signal doesn't change the colour
        self.assertEqual(self.tray.updates[-1][0], "buy")

    def test_tray_number_price(self):
        self.number_setup("price")
        self.quote("B:Y", {"lp": 46110.12, "chp": -2.07})
        self.assertEqual(self.tray.numbers[-1], "46K")

    def test_tray_number_falls_back_to_arrow(self):
        self.number_setup("change")
        self.pump()
        self.assertIsNone(self.tray.numbers[-1])  # no data yet
        cfg = overlay.load_config()
        cfg["symbols"] = ["A:X"]  # chosen symbol removed by hand in config.json
        self.o.apply_config(overlay.sanitize_config(cfg))
        self.quote("A:X", {"lp": 1.0, "chp": 5.0})
        self.assertIsNone(self.tray.numbers[-1])

    def test_number_change_sent_at_once_despite_throttle(self):
        self.number_setup("change")
        with mock.patch.object(overlay, "TRAY_TIP_INTERVAL", 60):
            self.quote("B:Y", {"lp": 1.0, "chp": 1.2})
            self.o._tray_sent = overlay.time.monotonic()
            n = len(self.tray.updates)
            self.quote("B:Y", {"lp": 1.01, "chp": 1.3})   # still "+1": held back
            self.assertEqual(len(self.tray.updates), n)
            self.quote("B:Y", {"lp": 1.02, "chp": 2.6})   # becomes "+3": sent now
            self.assertEqual(self.tray.numbers[-1], "+3")

    def test_connecting_shown_at_start(self):
        self.pump()
        self.assertEqual(self.tray.updates[-1][1].splitlines()[0], "Connecting…")

    def test_offline_shown_in_tooltip_and_grey(self):
        FakeClient.instances[-1].on_status("disconnected")
        self.pump()
        state, tip = self.tray.updates[-1]
        self.assertEqual(state, "neutral")
        self.assertTrue(tip.startswith("Offline"))

    def test_toggle_from_tray_thread_hides_and_shows(self):
        self.tray.on_toggle()  # called on the tray thread in real life
        self.assertTrue(self.o.root.winfo_viewable())  # nothing happens until the Tk loop runs
        self.pump()
        self.assertFalse(self.o._visible)
        self.assertFalse(self.tray.is_visible())
        self.assertEqual(self.o.root.state(), "withdrawn")
        self.tray.on_toggle()
        self.pump()
        self.assertTrue(self.o._visible)
        self.assertNotEqual(self.o.root.state(), "withdrawn")

    def test_settings_and_exit_from_tray(self):
        self.tray.on_settings()
        self.pump()
        self.assertTrue(self.o.settings_win.winfo_exists())
        self.o.root.geometry("+150+160")
        self.o.root.update()
        self.tray.on_exit()
        self.tray.on_toggle()  # a second command queued behind Exit must be harmless
        self.o.root.after_cancel(self.o._drain_job)
        self.o._drain()  # Exit runs inside; must not raise or reschedule on the destroyed window
        self.assertTrue(self.tray.stopped)
        self.assertTrue(self.o._closed)
        self.assertEqual(self.read_cfg()["position"], [150, 160])

    def test_hidden_state_remembered(self):
        self.o.hide()
        self.o.quit()
        self.assertFalse(self.read_cfg()["show_overlay"])
        self.o = overlay.Overlay()  # next start: hidden, tray still there
        self.o.root.update()
        self.assertFalse(self.o._visible)
        self.assertEqual(self.o.root.state(), "withdrawn")

    def test_hidden_flag_saved_at_once_not_only_on_quit(self):
        self.o.hide()
        self.assertFalse(self.read_cfg()["show_overlay"])  # survives a shutdown / crash
        self.o.show()
        self.assertTrue(self.read_cfg()["show_overlay"])
        cfg = overlay.load_config()
        cfg["show_overlay"] = False  # stale copy held by the settings window
        self.o._on_settings_saved(cfg)
        self.assertTrue(self.read_cfg()["show_overlay"])

    def test_turning_tray_off_shows_overlay(self):
        self.o.hide()
        old = self.tray
        cfg = overlay.load_config()
        cfg["tray_icon"] = False
        self.o._on_settings_saved(cfg)
        self.assertTrue(old.stopped)
        self.assertIsNone(self.o.tray)
        self.assertTrue(self.o._visible)
        self.o.hide()  # no tray: refusing to hide keeps the overlay reachable
        self.assertTrue(self.o._visible)

    def test_no_tray_ignores_hidden_flag(self):
        self.o.close()
        self.write_cfg({"symbols": ["A:X"], "tray_icon": False, "show_overlay": False})
        self.o = overlay.Overlay()
        self.o.root.update()
        self.assertIsNone(self.o.tray)
        self.assertTrue(self.o._visible)

    def test_tray_menu_follows_language(self):
        cfg = overlay.load_config()
        cfg["language"] = "th"
        self.o._on_settings_saved(cfg)
        self.assertEqual(self.tray.text("tray.exit"), "ปิดโปรแกรม")  # labels are read when the menu opens
        i18n.set_language("en")


# Keep only the tray tests in OverlayTrayTests (the base-class tests already run in test_overlay).
for _name in [n for n in dir(base.OverlayGuiTests) if n.startswith("test_")]:
    if _name not in OverlayTrayTests.__dict__:
        setattr(OverlayTrayTests, _name, None)

if __name__ == "__main__":
    unittest.main()
