"""TV Signal Overlay: always-on-top price + EMA signal overlay for Windows, fed by TradingView.

Controls:
  - Left-drag anywhere to move the window (position is saved on exit)
  - Double-click: open settings (choose symbols, font size, opacity)
  - Mouse wheel: change opacity
  - Right-click: menu (reload / open config.json, hide to tray, exit)
  - Tray icon (next to the clock): green/red/grey by signal, hover for prices,
    left-click shows/hides the overlay, right-click for the menu

Signal column: EMA fast/slow crossover (default EMA12/26) on the timeframe set
in config.json / settings. "▲ BUY" while EMA12 > EMA26, "▼ SELL" while below;
highlighted for the first few bars after a fresh cross.
"""
import ctypes
import json
import os
import queue
import sys
import time
import tkinter as tk
import winsound
from datetime import datetime

from i18n import STRINGS, set_language, t
from settings import SettingsWindow
import single_instance
import startup
import tray
from signals import ema_cross_signal
from tv_client import TradingViewQuotes

# Keep config.json next to the .exe when packaged (PyInstaller), else next to this file.
HERE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

BG = "#111418"
FG = "#d8dee9"
DIM = "#7b8494"
UP = "#26a69a"
DOWN = "#ef5350"
FLASH_UP = "#1b3d39"
FLASH_DOWN = "#4a2224"

DEFAULTS = {
    "symbols": [
        "BINANCE:BTCUSDT",   # Bitcoin
        "OANDA:XAUUSD",      # Gold
        "TVC:USOIL",         # Crude oil (WTI)
        "FX_IDC:USDTHB",     # USD/THB
    ],
    "opacity": 0.85,
    "font_size": 11,
    "position": [40, 40],
    "language": "en",         # "en" or "th"
    "timeframe": "D",         # TradingView resolution: 1, 5, 15, 30, 60, 240, D, W
    "ema_fast": 12,           # EMAs are calculated from candle close prices
    "ema_slow": 26,
    "signal_on_close": False, # True = skip the still-forming candle (today's daily bar)
    "fresh_bars": 3,          # highlight the signal for this many bars after a cross
    "alert_sound": True,      # beep when a new cross happens while running
    "tray_icon": True,        # icon next to the clock: signal colour + prices on hover
    "show_overlay": True,     # False = start hidden (only with the tray icon on)
    "tray_symbol": "",        # symbol whose number the tray icon shows; "" = signal arrow
    "tray_value": "change",   # number on the tray icon: "change" (daily %) or "price"
    "columns": {              # show / hide overlay columns (symbol name is always shown)
        "price": True,
        "change": True,
        "signal": True,       # hover it to see when the signal started
    },
}
COLUMN_KEYS = ("price", "change", "signal")
TRAY_VALUES = ("change", "price")
TF_LABEL = {"D": "1D", "W": "1W", "M": "1M"}
TIMEFRAMES = {"1", "3", "5", "15", "30", "45", "60", "120", "180", "240", "D", "W", "M"}
MAX_SYMBOLS = 50
TRAY_TIP_INTERVAL = 1.0  # seconds; the tray tooltip is a call into Explorer, don't flood it


def tf_label(tf):
    tf = str(tf)
    if tf in TF_LABEL:
        return TF_LABEL[tf]
    try:
        m = int(tf)
    except ValueError:
        return tf
    return f"{m // 60}h" if m >= 60 and m % 60 == 0 else f"{m}m"


def _int_in(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def sanitize_config(raw):
    """Merge a parsed config with DEFAULTS, replacing any missing or invalid value with its
    default, so a hand-edited config.json can never crash the overlay."""
    d = json.loads(json.dumps(DEFAULTS))  # deep copy
    if not isinstance(raw, dict):
        return d
    cfg = dict(d)
    syms = raw.get("symbols")
    if isinstance(syms, list):
        clean = [x.strip() for x in syms if isinstance(x, str) and x.strip()]
        if clean:
            cfg["symbols"] = list(dict.fromkeys(clean))[:MAX_SYMBOLS]
    op = raw.get("opacity")
    if isinstance(op, (int, float)) and not isinstance(op, bool) and 0.2 <= op <= 1.0:
        cfg["opacity"] = float(op)
    if _int_in(raw.get("font_size"), 7, 32):
        cfg["font_size"] = raw["font_size"]
    pos = raw.get("position")
    if isinstance(pos, list) and len(pos) == 2 and all(_int_in(v, -100000, 100000) for v in pos):
        cfg["position"] = pos
    if raw.get("language") in STRINGS:
        cfg["language"] = raw["language"]
    if str(raw.get("timeframe")) in TIMEFRAMES:
        cfg["timeframe"] = str(raw["timeframe"])
    fast, slow = raw.get("ema_fast"), raw.get("ema_slow")
    if _int_in(fast, 1, 500) and _int_in(slow, 2, 1000) and fast < slow:
        cfg["ema_fast"], cfg["ema_slow"] = fast, slow
    for key in ("signal_on_close", "alert_sound", "tray_icon", "show_overlay"):
        if isinstance(raw.get(key), bool):
            cfg[key] = raw[key]
    sym = raw.get("tray_symbol")
    if isinstance(sym, str) and len(sym.strip()) <= 64:
        cfg["tray_symbol"] = sym.strip()
    if raw.get("tray_value") in TRAY_VALUES:
        cfg["tray_value"] = raw["tray_value"]
    if _int_in(raw.get("fresh_bars"), 0, 1000):
        cfg["fresh_bars"] = raw["fresh_bars"]
    cols = raw.get("columns")
    if isinstance(cols, dict):
        cfg["columns"] = {k: (cols[k] if isinstance(cols.get(k), bool) else d["columns"][k])
                          for k in COLUMN_KEYS}
    return cfg


def read_config_file():
    """Parsed config.json contents; raises OSError/ValueError if missing or not valid JSON."""
    with open(CONFIG_PATH, encoding="utf-8-sig") as f:  # also accept UTF-8 with BOM
        return json.load(f)


def load_config():
    try:
        return sanitize_config(read_config_file())
    except (OSError, ValueError):  # missing or broken config -> program defaults
        return sanitize_config(None)


def virtual_screen():
    """(left, top, right, bottom) of the whole desktop across all monitors."""
    try:
        gsm = ctypes.windll.user32.GetSystemMetrics
        x, y = gsm(76), gsm(77)  # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
        return x, y, x + gsm(78), y + gsm(79)  # SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN
    except (AttributeError, OSError):
        return 0, 0, 1920, 1080


def on_screen(x, y, margin=40):
    """True if a window placed at (x, y) would still be grabbable on some monitor."""
    left, top, right, bottom = virtual_screen()
    return left - margin <= x <= right - margin and top <= y <= bottom - margin


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def fmt_bar_time(ts, timeframe):
    """Bar open time -> local date (daily+) or date and time (intraday)."""
    dt = datetime.fromtimestamp(ts)
    return dt.strftime("%d/%m/%y") if timeframe in ("D", "W", "M") else dt.strftime("%d/%m %H:%M")


def fmt_price(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return "—"
    if v == 0:
        return "0.00"
    if abs(v) >= 1000:
        return f"{v:,.2f}"
    if abs(v) >= 1:
        s = f"{v:,.4f}".rstrip("0")
        return s + "0" * (2 - len(s.split(".")[1]))  # at least 2 decimals
    return f"{v:.6f}".rstrip("0")


class Tooltip:
    """Small popup shown while the mouse is over `widget`; text can change while visible."""

    def __init__(self, widget, font):
        self.widget, self.font, self.text, self.win = widget, font, "", None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress-1>", self.hide, add="+")  # hide while dragging

    def set(self, text):
        self.text = text
        if self.win:
            self.label.config(text=text)

    def show(self, _e=None):
        if self.win or not self.text:
            return
        self.win = tk.Toplevel(self.widget)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.label = tk.Label(self.win, text=self.text, fg=FG, bg="#2a2f37", font=self.font,
                              padx=6, pady=2, bd=1, relief="solid", highlightthickness=0)
        self.label.pack()
        self.win.update_idletasks()
        w = self.widget
        x = w.winfo_rootx() + w.winfo_width() // 2 - self.win.winfo_reqwidth() // 2
        y = w.winfo_rooty() + w.winfo_height() + 2
        if y + self.win.winfo_reqheight() > w.winfo_screenheight():  # no room below -> above
            y = w.winfo_rooty() - self.win.winfo_reqheight() - 2
        self.win.geometry(f"+{max(x, 0)}+{y}")

    def hide(self, _e=None):
        if self.win:
            self.win.destroy()
            self.win = None

    def destroy(self):
        self.hide()


class Overlay:
    def __init__(self, instance=None):
        self.instance = instance  # single_instance.Instance: another launch asks us to show
        self.cfg = load_config()
        set_language(self.cfg["language"])
        startup.sync()  # keep "Start with Windows" pointing at this copy if the .exe moved
        if not os.path.exists(CONFIG_PATH):  # first run: write defaults so the user can edit them
            try:
                save_config(self.cfg)
            except OSError:
                pass
        self.q = queue.Queue()
        self.rows = {}
        self.last = {}
        self.tray = None
        self._status = "connecting"
        self._visible = True
        self._tray_dirty = False
        self._closed = False
        self._hint_shown = False
        self._tray_sent = 0.0

        self.root = tk.Tk()
        self.root.title("TV Signal Overlay")
        self.root.overrideredirect(True)          # no title bar
        self.root.attributes("-topmost", True)    # stay above other windows
        self.root.attributes("-alpha", self.cfg.get("opacity", 0.85))
        self.root.configure(bg=BG)
        x, y = self.cfg["position"]
        if not on_screen(x, y):  # e.g. saved on a monitor that is no longer connected
            x, y = DEFAULTS["position"]
        self.root.geometry(f"+{x}+{y}")
        self._dx = self._dy = 0

        self._set_fonts()
        self.settings_win = None

        self.frame = tk.Frame(self.root, bg=BG, padx=10, pady=6)
        self.frame.pack()
        self.header = tk.Label(self.frame, text="", fg=DIM, bg=BG, font=self.font_small, anchor="w")
        self.header.grid(row=0, column=0, columnspan=3, sticky="w")
        self.status = tk.Label(self.frame, text="●", fg=DIM, bg=BG, font=self.font_small)
        self.status.grid(row=0, column=3, sticky="e")
        self._update_header()

        self._build_rows()
        # Bound once on the root: events on every label in this window bubble up to it.
        # (Binding the labels too made right-click open two menus and the wheel step twice.)
        self._bind_controls(self.root)

        self.client = None
        self._start_client()
        self._sync_tray()
        if self.tray is not None and not self.cfg["show_overlay"]:
            self.hide()
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self._drain_job = self.root.after(50, self._drain)

    # ---- UI -------------------------------------------------------------
    def _set_fonts(self):
        fs = self.cfg.get("font_size", 11)
        self.font = ("Segoe UI", fs)
        self.font_bold = ("Segoe UI Semibold", fs)
        self.font_small = ("Segoe UI", max(fs - 3, 7))

    def _update_header(self):
        c = self.cfg
        text = f"EMA{c['ema_fast']}/{c['ema_slow']} · {tf_label(c['timeframe'])}" if self._signals_shown() else ""
        self.header.config(text=text, font=self.font_small)

    def _build_rows(self):
        for w in self.rows.values():
            for lbl in w.values():
                lbl.destroy()
        self.rows.clear()
        self.last.clear()
        self.sig_state = {}
        for i, sym in enumerate(self.cfg["symbols"], start=1):
            name = tk.Label(self.frame, text=sym.split(":")[-1], fg=DIM, bg=BG,
                            font=self.font, anchor="w")
            price = tk.Label(self.frame, text="—", fg=FG, bg=BG, font=self.font_bold,
                             anchor="e", width=11)
            chg = tk.Label(self.frame, text="", fg=DIM, bg=BG, font=self.font,
                           anchor="e", width=8)
            show = self.cfg["columns"]
            name.grid(row=i, column=0, sticky="w", padx=(0, 10))
            if show["price"]:
                price.grid(row=i, column=1, sticky="e")
            sig = tk.Label(self.frame, text="…", fg=DIM, bg=BG, font=self.font_bold,
                           anchor="center", width=7)
            if show["change"]:
                chg.grid(row=i, column=2, sticky="e", padx=(8, 0))
            if show["signal"]:
                sig.grid(row=i, column=3, sticky="e", padx=(8, 0), pady=1)
            self.rows[sym] = {"name": name, "price": price, "chg": chg, "sig": sig,
                              "tip": Tooltip(sig, self.font_small)}

    def _bind_controls(self, widget):
        def mine(handler):  # ignore events from other toplevels (menus, tooltips)
            return lambda e: handler(e) if self._in_overlay(e) else None
        widget.bind("<ButtonPress-1>", mine(self._drag_start))
        widget.bind("<B1-Motion>", mine(self._drag_move))
        widget.bind("<Button-3>", mine(self._menu))
        widget.bind("<MouseWheel>", mine(self._wheel))
        widget.bind("<Double-Button-1>", mine(lambda e: self.open_settings()))

    def _in_overlay(self, e):
        try:
            return e.widget.winfo_toplevel() is self.root
        except (AttributeError, KeyError, tk.TclError):
            return False

    def _drag_start(self, e):
        self._dx = e.x_root - self.root.winfo_x()
        self._dy = e.y_root - self.root.winfo_y()

    def _drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _wheel(self, e):
        a = float(self.root.attributes("-alpha")) + (0.05 if e.delta > 0 else -0.05)
        a = min(max(a, 0.2), 1.0)
        self.root.attributes("-alpha", a)
        self.cfg["opacity"] = round(a, 2)

    def _menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=t("menu.settings"), command=self.open_settings)
        m.add_separator()
        m.add_command(label=t("menu.reload"), command=self.reload)
        m.add_command(label=t("menu.open_config"), command=self._open_config)
        m.add_separator()
        if self.tray is not None:
            m.add_command(label=t("menu.hide"), command=lambda: self.hide(hint=True))
        m.add_command(label=t("menu.exit"), command=self.quit)
        m.tk_popup(e.x_root, e.y_root)

    def _open_config(self):
        try:
            if not os.path.exists(CONFIG_PATH):
                save_config(self.cfg)
            os.startfile(CONFIG_PATH)
        except OSError:
            pass

    # ---- data -----------------------------------------------------------
    def _start_client(self):
        gen = self._gen = getattr(self, "_gen", 0) + 1  # ignore events from old clients
        self.client = TradingViewQuotes(
            self.cfg["symbols"],
            on_quote=lambda s, d: self.q.put((gen, "quote", s, d)),
            on_status=lambda st: self.q.put((gen, "status", st, None)),
            # candles are only needed for the signal columns
            timeframe=(str(self.cfg["timeframe"]) if self._signals_shown() else None),
            on_bars=lambda s, b: self.q.put((gen, "bars", s, b)),
        )
        self.client.start()

    def _signals_shown(self):
        return self.cfg["columns"]["signal"]

    def _drain(self):
        try:
            for _ in range(500):  # bounded, so a flood of messages can't freeze the UI
                if self._closed:  # a tray "Exit" just destroyed the window: drop the rest
                    return
                try:
                    gen, kind, a, b = self.q.get_nowait()
                except queue.Empty:
                    break
                if gen is None:  # command from the tray thread
                    self._tray_command(kind)
                    continue
                if gen != self._gen:
                    continue
                self._tray_dirty = True
                try:
                    if kind == "quote":
                        self._apply(a, b)
                    elif kind == "bars":
                        self._apply_signal(a, b)
                    else:
                        self._set_status(a)
                except Exception:  # one bad update must never stop all future updates
                    pass
            if self._closed:
                return
            if self.tray is not None and not self.tray.alive():
                self.tray = None  # the icon failed: never leave a hidden overlay unreachable
                self.show()
            if self._tray_dirty and self.tray is not None:
                # icon colour / number changes go out at once; tooltip text is throttled
                icon_changed = self._tray_icon_key() != (self.tray._shown[0], self.tray._shown[2])
                if icon_changed or time.monotonic() - self._tray_sent >= TRAY_TIP_INTERVAL:
                    self._tray_dirty = False
                    self._update_tray()
            if self.instance is not None and self.instance.show_requested():
                self.show()  # the .exe was launched again: bring this copy forward
        finally:
            if not self._closed:  # a tray "Exit" above may have destroyed the window
                self._drain_job = self.root.after(50, self._drain)

    def _set_status(self, st):
        self._status = st
        color = UP if st == "live" else ("#e0b000" if st == "connecting" else DOWN)
        self.status.config(fg=color)

    def _apply(self, sym, data):
        row = self.rows.get(sym)
        if not row:
            return
        if data.get("error"):
            row["price"].config(text="invalid", fg=DOWN)
            return
        st = self.last.setdefault(sym, {})
        prev = st.get("lp")
        st.update(data)

        if "short_name" in data:
            row["name"].config(text=data["short_name"])
        lp = st.get("lp")
        row["price"].config(text=fmt_price(lp))

        chp = st.get("chp")
        if isinstance(chp, (int, float)) and not isinstance(chp, bool):
            row["chg"].config(text=f"{chp:+.2f}%", fg=UP if chp >= 0 else DOWN)

        if isinstance(prev, (int, float)) and isinstance(lp, (int, float)) and lp != prev:
            up = lp > prev
            row["price"].config(fg=UP if up else DOWN, bg=FLASH_UP if up else FLASH_DOWN)
            lbl = row["price"]
            self.root.after(350, lambda: lbl.winfo_exists() and lbl.config(fg=FG, bg=BG))

    def _apply_signal(self, sym, bars):
        row = self.rows.get(sym)
        if not row:
            return
        c = self.cfg
        bars = [b for b in bars if isinstance(b[1], (int, float))]
        if c["signal_on_close"] and len(bars) > 1:
            bars = bars[:-1]  # last bar is still forming
        closes = [cl for _t, cl in bars]
        sig = ema_cross_signal(closes, int(c["ema_fast"]), int(c["ema_slow"]))
        if not sig:
            row["sig"].config(text="n/a", fg=DIM, bg=BG)
            row["tip"].set("")
            return
        if sig["cross_index"] is None:
            row["tip"].set(t("tip.no_cross", n=len(bars)))
        else:
            ts, cl = bars[sig["cross_index"]]
            row["tip"].set(t("tip.since", date=fmt_bar_time(ts, str(c["timeframe"])), price=fmt_price(cl)))
        buy = sig["side"] == "BUY"
        fresh = sig["bars_since"] is not None and sig["bars_since"] < int(c["fresh_bars"])
        row["sig"].config(
            text=("▲ BUY" if buy else "▼ SELL"),
            fg=("#ffffff" if fresh else (UP if buy else DOWN)),
            bg=((UP if buy else DOWN) if fresh else BG),
        )
        prev = self.sig_state.get(sym)
        self.sig_state[sym] = sig["side"]
        if prev and prev != sig["side"] and c["alert_sound"]:
            winsound.MessageBeep(winsound.MB_ICONASTERISK if buy else winsound.MB_ICONHAND)

    # ---- tray icon ------------------------------------------------------
    def _sync_tray(self):
        """Start or stop the tray icon to match the config."""
        want = self.cfg["tray_icon"] and tray.available()
        if want and self.tray is None:
            try:
                self.tray = tray.TrayIcon(
                    # runs on the tray thread: hand everything to the Tk thread
                    on_toggle=lambda: self.q.put((None, "toggle", None, None)),
                    on_settings=lambda: self.q.put((None, "settings", None, None)),
                    on_exit=lambda: self.q.put((None, "exit", None, None)),
                    is_visible=lambda: self._visible,
                    text=t,
                )
                self.tray.start()
            except Exception:  # no tray (e.g. Explorer not running): the overlay still works
                self.tray = None
        elif not want and self.tray is not None:
            self.tray.stop()
            self.tray = None
        if self.tray is None and not self._visible:
            self.show()  # never leave the user with nothing on screen
        if self.tray is not None:
            self._update_tray()

    def _tray_command(self, kind):
        if kind == "toggle":
            self.hide() if self._visible else self.show()
        elif kind == "settings":
            self.open_settings()
        elif kind == "exit":
            self.quit()

    def tray_text(self):
        """Tooltip: one line per symbol with price and signal arrow."""
        lines = {"live": [], "connecting": [t("tray.connecting")]}.get(self._status, [t("tray.offline")])
        for sym in self.cfg["symbols"]:
            name = self.last.get(sym, {}).get("short_name") or sym.split(":")[-1]
            side = self.sig_state.get(sym)
            arrow = {"BUY": " ▲", "SELL": " ▼"}.get(side, "")
            lines.append(f"{name} {fmt_price(self.last.get(sym, {}).get('lp'))}{arrow}")
        return tray.tooltip(lines)

    def tray_state(self):
        live = self._status == "live"
        sym = self._tray_symbol()
        if sym:  # number mode: colour by that symbol's own signal
            return tray.summarize([self.sig_state[sym]] if sym in self.sig_state else [], live=live)
        sides = [self.sig_state[s] for s in self.cfg["symbols"] if s in self.sig_state]
        return tray.summarize(sides, live=live)

    def _tray_symbol(self):
        """The symbol chosen for the tray number, if it is still in the list."""
        sym = self.cfg["tray_symbol"]
        return sym if sym in self.cfg["symbols"] else ""

    def tray_number(self):
        """Short text for the tray icon, or None for the signal arrow (also while the chosen
        symbol has no data yet)."""
        sym = self._tray_symbol()
        if not sym:
            return None
        data = self.last.get(sym, {})
        key = "chp" if self.cfg["tray_value"] == "change" else "lp"
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return None
        return tray.short_change(v) if key == "chp" else tray.short_price(v)

    def _tray_icon_key(self):
        return (self.tray_state(), self.tray_number())

    def _update_tray(self):
        if self.tray is not None:
            self._tray_sent = time.monotonic()
            self.tray.update(self.tray_state(), self.tray_text(), self.tray_number())

    def hide(self, hint=False):
        """Hide to the tray. `hint`: tell the user once where the app went (on Windows 11 a
        new tray icon starts out hidden under the ^ arrow)."""
        if self.tray is None:
            return
        self._visible = False
        for row in self.rows.values():
            row["tip"].hide()
        self.root.withdraw()
        self._persist(show_overlay=False)
        if hint and not self._hint_shown:
            self._hint_shown = True
            self.tray.notify(t("tray.hidden_hint"))

    def show(self):
        was_hidden = not self._visible
        self._visible = True
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        if was_hidden:
            self._persist(show_overlay=True)

    # ---- settings / lifecycle -------------------------------------------
    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        self.settings_win = SettingsWindow(self.root, self.cfg, self._on_settings_saved)
        self.settings_win.lift()
        self.settings_win.focus_force()  # opened from the tray, it would otherwise lack focus

    def _on_settings_saved(self, new_cfg):
        new_cfg = sanitize_config(new_cfg)
        new_cfg["position"] = [self.root.winfo_x(), self.root.winfo_y()]
        new_cfg["show_overlay"] = self._visible  # the settings window carries a stale copy
        try:
            save_config(new_cfg)
        except OSError:
            pass
        self.apply_config(new_cfg)

    def apply_config(self, cfg):
        self.client.stop()
        self.cfg = cfg
        set_language(cfg.get("language", "en"))
        self.root.attributes("-alpha", cfg.get("opacity", 0.85))
        self._set_fonts()
        self.status.config(font=self.font_small)
        self._update_header()
        self._build_rows()
        self._start_client()
        self._sync_tray()

    def reload(self):
        self.apply_config(load_config())

    def _persist(self, **changes):
        """Write only `changes` into config.json. Re-reads the file first so edits made
        elsewhere while we were running are not overwritten."""
        try:
            try:
                raw = read_config_file()
            except FileNotFoundError:
                raw = dict(self.cfg)
            # A file that exists but isn't valid JSON is left alone so the user's edits survive.
            if isinstance(raw, dict):
                raw.update(changes)
                save_config(raw)
        except (OSError, ValueError):
            pass

    def quit(self):
        # Only persist what the overlay itself changes (position, wheel opacity, hidden).
        # "hidden" is also saved as soon as it changes, so a shutdown or crash keeps it right.
        self._persist(position=[self.root.winfo_x(), self.root.winfo_y()],
                      opacity=self.cfg["opacity"], show_overlay=self._visible)
        self.close()

    def close(self):
        """Stop the data stream and the update loop, then destroy the window."""
        self._closed = True
        self.client.stop()
        if self.tray is not None:
            self.tray.stop()
            self.tray = None
        try:
            self.root.after_cancel(self._drain_job)
        except (tk.TclError, ValueError):
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    instance = single_instance.Instance()
    if not instance.first:  # already running: it has been asked to show itself
        return
    try:
        Overlay(instance).run()
    finally:
        instance.close()


if __name__ == "__main__":
    main()
