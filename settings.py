"""Settings window: search TradingView symbols and choose which ones the overlay shows."""
import json
import queue
import re
import threading
import tkinter as tk
import urllib.parse
import urllib.request
from tkinter import messagebox, ttk

import startup
import tray
from i18n import LANGUAGES, t

SEARCH_URL = "https://symbol-search.tradingview.com/symbol_search/v3/"
# TradingView search_type values; labels come from i18n ("type.<key>")
TYPES = {"all": "", "stock": "stock", "crypto": "crypto", "forex": "forex",
         "futures": "futures", "index": "index", "fund": "fund"}
TIMEFRAMES = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60",
              "4h": "240", "1D": "D", "1W": "W"}
COLUMNS = ("price", "change", "signal")
# Letters, digits and the punctuation TradingView tickers use (e.g. NYMEX:CL1!, NYSE:BRK.B)
SYMBOL_RE = re.compile(r"^(?:[A-Z0-9_]{1,20}:)?[A-Z0-9_.!&/-]{1,40}$")
EXCHANGE_HINTS = ["", "SET", "TFEX", "NASDAQ", "NYSE", "AMEX", "BINANCE", "OANDA", "FX_IDC", "TVC", "HKEX", "TSE"]


def search_symbols(text, search_type="", exchange=""):
    params = {
        "text": text, "hl": 0, "exchange": exchange, "lang": "en",
        "search_type": search_type, "domain": "production",
    }
    req = urllib.request.Request(
        SEARCH_URL + "?" + urllib.parse.urlencode(params),
        headers={"Origin": "https://www.tradingview.com", "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read(2_000_000))  # cap the response size
    out = []
    symbols = data.get("symbols", []) if isinstance(data, dict) else []
    for s in symbols if isinstance(symbols, list) else []:
        if not isinstance(s, dict) or not isinstance(s.get("symbol"), str):
            continue
        exch = s.get("prefix") or s.get("exchange") or ""
        ticker = f"{exch}:{s['symbol']}" if exch else s["symbol"]
        if not SYMBOL_RE.match(ticker.upper()):
            continue
        out.append({
            "ticker": ticker,
            "symbol": s["symbol"],
            "exchange": s.get("exchange", ""),
            "description": s.get("description", ""),
            "type": s.get("type", ""),
        })
    return out


class SettingsWindow(tk.Toplevel):
    def __init__(self, master, cfg, on_save):
        super().__init__(master)
        self.title(t("settings.title"))
        self.attributes("-topmost", True)
        self.geometry("920x730")
        self.minsize(840, 570)  # the "General" row needs ~800 px in Thai
        self.cfg = dict(cfg)
        self.on_save = on_save
        self._search_job = None
        self._search_seq = 0
        self._results = []
        self._results_q = queue.Queue()  # worker threads -> UI thread (Tk isn't thread-safe)
        self._poll_job = None

        self._build()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.search_entry.focus_set()
        self._poll_results()

    # ---- layout ---------------------------------------------------------
    def _build(self):
        pad = {"padx": 8, "pady": 6}
        body = ttk.Frame(self)  # packed last (see end of _build) so it is the part that shrinks
        body.columnconfigure(0, weight=3)
        body.columnconfigure(2, weight=2)
        body.rowconfigure(0, weight=1)

        # -- left: search
        left = ttk.LabelFrame(body, text=t("settings.search"))
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)

        bar = ttk.Frame(left)
        bar.grid(row=0, column=0, sticky="ew", padx=6, pady=6)
        bar.columnconfigure(0, weight=1)
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(bar, textvariable=self.search_var)
        self.search_entry.grid(row=0, column=0, sticky="ew")
        self.search_var.trace_add("write", lambda *a: self._schedule_search())
        self.search_entry.bind("<Return>", lambda e: self._search_now())

        flt = ttk.Frame(left)
        flt.grid(row=1, column=0, sticky="ew", padx=6)
        ttk.Label(flt, text=t("settings.type")).pack(side="left")
        self.type_labels = {t(f"type.{k}"): v for k, v in TYPES.items()}
        self.type_var = tk.StringVar(value=t("type.all"))
        cb = ttk.Combobox(flt, textvariable=self.type_var, values=list(self.type_labels),
                          state="readonly", width=11)
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self._search_now())
        ttk.Label(flt, text=t("settings.exchange")).pack(side="left")
        self.exch_var = tk.StringVar()
        ce = ttk.Combobox(flt, textvariable=self.exch_var, values=EXCHANGE_HINTS, width=10)
        ce.pack(side="left", padx=4)
        ce.bind("<<ComboboxSelected>>", lambda e: self._search_now())
        ce.bind("<Return>", lambda e: self._search_now())

        cols = ("ticker", "description", "type")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="extended")
        for c, text, w in (("ticker", t("settings.col_symbol"), 150), ("description", t("settings.col_name"), 240),
                            ("type", t("settings.col_type"), 70)):
            self.tree.heading(c, text=text)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "description"))
        self.tree.grid(row=2, column=0, sticky="nsew", padx=6, pady=6)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        sb.grid(row=2, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", lambda e: self._add_selected())

        self.search_status = ttk.Label(left, text=t("settings.search_hint"), foreground="#777")
        self.search_status.grid(row=3, column=0, sticky="w", padx=6, pady=(0, 6))

        # -- middle: add button
        mid = ttk.Frame(body)
        mid.grid(row=0, column=1, padx=6)
        ttk.Button(mid, text=t("settings.add"), command=self._add_selected).pack(pady=4)

        # -- right: chosen list
        right = ttk.LabelFrame(body, text=t("settings.shown"))
        right.grid(row=0, column=2, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)

        self.listbox = tk.Listbox(right, selectmode="extended", activestyle="none", font=("Segoe UI", 10))
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        for s in self.cfg.get("symbols", []):
            self.listbox.insert("end", s)
        self.listbox.bind("<Delete>", lambda e: self._remove())

        btns = ttk.Frame(right)
        btns.grid(row=0, column=1, sticky="n", padx=(0, 6), pady=6)
        ttk.Button(btns, text=t("settings.up"), width=8, command=lambda: self._move(-1)).pack(pady=2)
        ttk.Button(btns, text=t("settings.down"), width=8, command=lambda: self._move(1)).pack(pady=2)
        ttk.Button(btns, text=t("settings.remove"), width=8, command=self._remove).pack(pady=(12, 2))

        manual = ttk.Frame(right)
        manual.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 6))
        manual.columnconfigure(0, weight=1)
        self.manual_var = tk.StringVar()
        me = ttk.Entry(manual, textvariable=self.manual_var)
        me.grid(row=0, column=0, sticky="ew")
        me.bind("<Return>", lambda e: self._add_manual())
        ttk.Button(manual, text=t("settings.add_manual"), command=self._add_manual).grid(row=0, column=1, padx=(4, 0))
        ttk.Label(manual, text=t("settings.manual_hint"), foreground="#777").grid(
            row=1, column=0, columnspan=2, sticky="w")

        # -- signal options
        sigf = ttk.LabelFrame(self, text=t("settings.signal"))
        sections = [(sigf, (0, 6))]
        ttk.Label(sigf, text=t("settings.timeframe")).pack(side="left", padx=(6, 4), pady=6)
        cur_tf = str(self.cfg.get("timeframe", "D"))
        self.tf_var = tk.StringVar(value=next((k for k, v in TIMEFRAMES.items() if v == cur_tf), cur_tf))
        ttk.Combobox(sigf, textvariable=self.tf_var, values=list(TIMEFRAMES), state="readonly",
                     width=6).pack(side="left", padx=(0, 16))
        ttk.Label(sigf, text="EMA").pack(side="left")
        self.fast_var = tk.IntVar(value=self.cfg.get("ema_fast", 12))
        self.slow_var = tk.IntVar(value=self.cfg.get("ema_slow", 26))
        ttk.Spinbox(sigf, from_=2, to=200, textvariable=self.fast_var, width=4).pack(side="left", padx=2)
        ttk.Label(sigf, text="/").pack(side="left")
        ttk.Spinbox(sigf, from_=3, to=400, textvariable=self.slow_var, width=4).pack(side="left", padx=(2, 16))
        self.close_var = tk.BooleanVar(value=self.cfg.get("signal_on_close", False))
        ttk.Checkbutton(sigf, text=t("settings.closed_only"), variable=self.close_var).pack(side="left", padx=(0, 12))
        self.sound_var = tk.BooleanVar(value=self.cfg.get("alert_sound", True))
        ttk.Checkbutton(sigf, text=t("settings.sound"), variable=self.sound_var).pack(side="left")

        # -- column visibility
        colf = ttk.LabelFrame(self, text=t("settings.columns"))
        sections.append((colf, (0, 6)))
        shown = self.cfg.get("columns", {})
        self.col_vars = {}
        for key in COLUMNS:
            var = tk.BooleanVar(value=shown.get(key, True))
            self.col_vars[key] = var
            ttk.Checkbutton(colf, text=t(f"settings.col.{key}"), variable=var).pack(side="left", padx=6, pady=6)

        # -- general: appearance + Windows integration
        gen = ttk.LabelFrame(self, text=t("settings.general"))
        sections.append((gen, (0, 6)))
        bottom = ttk.Frame(gen)
        bottom.pack(fill="x", padx=6, pady=6)
        ttk.Label(bottom, text=t("settings.font_size")).pack(side="left")
        self.font_var = tk.IntVar(value=self.cfg.get("font_size", 11))
        ttk.Spinbox(bottom, from_=7, to=32, textvariable=self.font_var, width=4).pack(side="left", padx=(4, 16))
        ttk.Label(bottom, text=t("settings.opacity")).pack(side="left")
        self.alpha_var = tk.DoubleVar(value=self.cfg.get("opacity", 0.85))
        ttk.Scale(bottom, from_=0.2, to=1.0, variable=self.alpha_var, length=140).pack(side="left", padx=(4, 16))
        ttk.Label(bottom, text=t("settings.language")).pack(side="left")
        self.lang_var = tk.StringVar(value=LANGUAGES.get(self.cfg.get("language", "en"), "English"))
        ttk.Combobox(bottom, textvariable=self.lang_var, values=list(LANGUAGES.values()),
                     state="readonly", width=8).pack(side="left", padx=(4, 16))
        self.startup_var = tk.BooleanVar(value=startup.is_enabled())
        ttk.Checkbutton(bottom, text=t("settings.startup"), variable=self.startup_var).pack(side="left")

        # -- tray icon
        trayf = ttk.LabelFrame(self, text=t("settings.tray_frame"))
        sections.append((trayf, (0, 6)))
        row = ttk.Frame(trayf)
        row.pack(fill="x", padx=6, pady=6)
        state = "normal" if tray.available() else "disabled"
        self.tray_var = tk.BooleanVar(value=self.cfg.get("tray_icon", True))
        ttk.Checkbutton(row, text=t("settings.tray"), variable=self.tray_var,
                        state=state).pack(side="left", padx=(0, 16))
        ttk.Label(row, text=t("settings.tray_number")).pack(side="left")
        self.tray_sym_var = tk.StringVar(value=self.cfg.get("tray_symbol") or t("settings.tray_none"))
        self.tray_sym_box = ttk.Combobox(row, textvariable=self.tray_sym_var, width=22,
                                         state="readonly" if tray.available() else "disabled",
                                         postcommand=self._refresh_tray_symbols)
        self.tray_sym_box.pack(side="left", padx=(4, 16))
        self._refresh_tray_symbols()
        ttk.Label(row, text=t("settings.tray_value")).pack(side="left")
        self.tray_values = {t("settings.tray_value.change"): "change", t("settings.tray_value.price"): "price"}
        shown = next((k for k, v in self.tray_values.items() if v == self.cfg.get("tray_value")),
                     t("settings.tray_value.change"))
        self.tray_val_var = tk.StringVar(value=shown)
        ttk.Combobox(row, textvariable=self.tray_val_var, values=list(self.tray_values), width=14,
                     state="readonly" if tray.available() else "disabled").pack(side="left", padx=4)

        buttons = ttk.Frame(self)
        sections.append((buttons, (0, 8)))
        ttk.Button(buttons, text=t("settings.cancel"), command=self.destroy).pack(side="right")
        ttk.Button(buttons, text=t("settings.save"), command=self._save).pack(side="right", padx=6)

        # Pack the fixed rows from the bottom up first, then the symbol lists: when the window is
        # made smaller, the lists shrink instead of Save/Cancel being cut off.
        for frame, pady in reversed(sections):
            frame.pack(side="bottom", fill="x", padx=8, pady=pady)
        body.pack(side="top", fill="both", expand=True, **pad)

    # ---- search ---------------------------------------------------------
    def _schedule_search(self):
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(350, self._search_now)

    def _search_now(self):
        if self._search_job:  # Enter / filter change: drop the pending typing-delay search
            self.after_cancel(self._search_job)
        self._search_job = None
        text = self.search_var.get().strip()
        if not text:
            return
        self._search_seq += 1
        seq = self._search_seq
        stype = self.type_labels.get(self.type_var.get(), "")
        exch = self.exch_var.get().strip().upper()
        self.search_status.config(text=t("settings.searching"))

        def work():
            try:
                res, err = search_symbols(text, stype, exch), None
            except Exception as e:  # network errors etc.
                res, err = [], e
            self._results_q.put((seq, res, err))  # never touch Tk from this thread

        threading.Thread(target=work, daemon=True).start()

    def _poll_results(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            while True:
                self._show_results(*self._results_q.get_nowait())
        except queue.Empty:
            pass
        self._poll_job = self.after(100, self._poll_results)

    def destroy(self):
        for job in (self._poll_job, self._search_job):
            if job:
                try:
                    self.after_cancel(job)
                except (tk.TclError, ValueError):
                    pass
        self._poll_job = self._search_job = None
        super().destroy()

    def _show_results(self, seq, results, err):
        if seq != self._search_seq:
            return  # an older search finished after a newer one
        self.tree.delete(*self.tree.get_children())
        self._results = results
        for i, r in enumerate(results):
            self.tree.insert("", "end", iid=str(i), values=(r["ticker"], r["description"], r["type"]))
        if err:
            self.search_status.config(text=t("settings.search_failed", err=err))
        else:
            self.search_status.config(text=t("settings.found", n=len(results)))

    # ---- list editing ---------------------------------------------------
    def _current(self):
        return list(self.listbox.get(0, "end"))

    def _add(self, ticker):
        ticker = ticker.strip().upper()
        if not SYMBOL_RE.match(ticker):
            self.bell()
            return False
        if ticker not in self._current():
            self.listbox.insert("end", ticker)
            self.listbox.see("end")
        return True

    def _add_selected(self):
        for iid in self.tree.selection():
            self._add(self._results[int(iid)]["ticker"])

    def _add_manual(self):
        if self._add(self.manual_var.get()):
            self.manual_var.set("")

    def _remove(self):
        for i in reversed(self.listbox.curselection()):
            self.listbox.delete(i)

    def _move(self, d):
        sel = list(self.listbox.curselection())
        if not sel:
            return
        items = self._current()
        order = sel if d < 0 else reversed(sel)
        for i in order:
            j = i + d
            if 0 <= j < len(items) and j not in sel:
                items[i], items[j] = items[j], items[i]
                sel[sel.index(i)] = j
        self.listbox.delete(0, "end")
        for s in items:
            self.listbox.insert("end", s)
        for i in sel:
            self.listbox.selection_set(i)

    # ---- save -----------------------------------------------------------
    # ---- tray number ----------------------------------------------------
    def _refresh_tray_symbols(self):
        """Offer the symbols currently in the list (it may have changed in this window)."""
        self.tray_sym_box["values"] = [t("settings.tray_none")] + self._current()

    def _tray_symbol_choice(self, symbols):
        sym = self.tray_sym_var.get()
        return sym if sym in symbols else ""  # "None" or a symbol that was removed

    def _save(self):
        symbols = self._current()
        if not symbols:
            messagebox.showwarning(t("settings.warn_title"), t("settings.need_symbol"), parent=self)
            return
        try:
            font_size = int(self.font_var.get())
            fast, slow = int(self.fast_var.get()), int(self.slow_var.get())
        except (tk.TclError, ValueError):
            messagebox.showwarning(t("settings.warn_title"), t("settings.bad_number"), parent=self)
            return
        if fast >= slow:
            messagebox.showwarning(t("settings.warn_title"), t("settings.fast_lt_slow"), parent=self)
            return
        self.cfg.update({
            "timeframe": TIMEFRAMES.get(self.tf_var.get(), self.tf_var.get()),
            "ema_fast": fast,
            "ema_slow": slow,
            "signal_on_close": bool(self.close_var.get()),
            "alert_sound": bool(self.sound_var.get()),
            "columns": {k: bool(v.get()) for k, v in self.col_vars.items()},
            "symbols": symbols,
            "font_size": max(7, min(font_size, 32)),
            "opacity": round(float(self.alpha_var.get()), 2),
            "language": next((k for k, v in LANGUAGES.items() if v == self.lang_var.get()), "en"),
            "tray_icon": bool(self.tray_var.get()),
            "tray_symbol": self._tray_symbol_choice(symbols),
            "tray_value": self.tray_values.get(self.tray_val_var.get(), "change"),
        })
        want = bool(self.startup_var.get())
        if want != startup.is_enabled():
            try:
                startup.set_enabled(want)
            except OSError as e:  # e.g. blocked by policy; keep the other settings anyway
                messagebox.showwarning(t("settings.warn_title"),
                                       t("settings.startup_failed", err=e), parent=self)
        self.on_save(self.cfg)
        self.destroy()
