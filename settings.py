"""Settings window: search TradingView symbols and choose which ones the overlay shows."""
import json
import threading
import tkinter as tk
import urllib.parse
import urllib.request
from tkinter import messagebox, ttk

SEARCH_URL = "https://symbol-search.tradingview.com/symbol_search/v3/"
TYPES = {
    "ทั้งหมด": "",
    "หุ้น": "stock",
    "คริปโต": "crypto",
    "Forex": "forex",
    "ฟิวเจอร์ส": "futures",
    "ดัชนี": "index",
    "กองทุน/ETF": "fund",
}
TIMEFRAMES = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60",
              "4h": "240", "1D": "D", "1W": "W"}
COLUMNS = {"price": "ราคา", "change": "% เปลี่ยนแปลง",
           "signal": "Signal BUY/SELL (hover ดูวันที่เริ่ม @ ราคาปิด)"}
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
        data = json.load(r)
    out = []
    for s in data.get("symbols", []):
        exch = s.get("prefix") or s.get("exchange") or ""
        ticker = f"{exch}:{s['symbol']}" if exch else s["symbol"]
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
        self.title("ตั้งค่า TV Signal Overlay")
        self.attributes("-topmost", True)
        self.geometry("860x640")
        self.minsize(700, 420)
        self.cfg = dict(cfg)
        self.on_save = on_save
        self._search_job = None
        self._search_seq = 0
        self._results = []

        self._build()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.search_entry.focus_set()

    # ---- layout ---------------------------------------------------------
    def _build(self):
        pad = {"padx": 8, "pady": 6}
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, **pad)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(2, weight=2)
        body.rowconfigure(0, weight=1)

        # -- left: search
        left = ttk.LabelFrame(body, text="ค้นหา Symbol")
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
        ttk.Label(flt, text="ประเภท").pack(side="left")
        self.type_var = tk.StringVar(value="ทั้งหมด")
        cb = ttk.Combobox(flt, textvariable=self.type_var, values=list(TYPES), state="readonly", width=11)
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self._search_now())
        ttk.Label(flt, text="ตลาด").pack(side="left")
        self.exch_var = tk.StringVar()
        ce = ttk.Combobox(flt, textvariable=self.exch_var, values=EXCHANGE_HINTS, width=10)
        ce.pack(side="left", padx=4)
        ce.bind("<<ComboboxSelected>>", lambda e: self._search_now())
        ce.bind("<Return>", lambda e: self._search_now())

        cols = ("ticker", "description", "type")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="extended")
        for c, text, w in (("ticker", "Symbol", 150), ("description", "ชื่อ", 240), ("type", "ประเภท", 70)):
            self.tree.heading(c, text=text)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "description"))
        self.tree.grid(row=2, column=0, sticky="nsew", padx=6, pady=6)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        sb.grid(row=2, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", lambda e: self._add_selected())

        self.search_status = ttk.Label(left, text="พิมพ์ชื่อหุ้น เช่น PTT, AAPL, BTC", foreground="#777")
        self.search_status.grid(row=3, column=0, sticky="w", padx=6, pady=(0, 6))

        # -- middle: add button
        mid = ttk.Frame(body)
        mid.grid(row=0, column=1, padx=6)
        ttk.Button(mid, text="เพิ่ม →", command=self._add_selected).pack(pady=4)

        # -- right: chosen list
        right = ttk.LabelFrame(body, text="แสดงบน Overlay")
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
        ttk.Button(btns, text="▲ ขึ้น", width=8, command=lambda: self._move(-1)).pack(pady=2)
        ttk.Button(btns, text="▼ ลง", width=8, command=lambda: self._move(1)).pack(pady=2)
        ttk.Button(btns, text="ลบ", width=8, command=self._remove).pack(pady=(12, 2))

        manual = ttk.Frame(right)
        manual.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 6))
        manual.columnconfigure(0, weight=1)
        self.manual_var = tk.StringVar()
        me = ttk.Entry(manual, textvariable=self.manual_var)
        me.grid(row=0, column=0, sticky="ew")
        me.bind("<Return>", lambda e: self._add_manual())
        ttk.Button(manual, text="เพิ่มเอง", command=self._add_manual).grid(row=0, column=1, padx=(4, 0))
        ttk.Label(manual, text="รูปแบบ EXCHANGE:SYMBOL เช่น SET:PTT", foreground="#777").grid(
            row=1, column=0, columnspan=2, sticky="w")

        # -- signal options
        sigf = ttk.LabelFrame(self, text="สัญญาณ EMA Cross")
        sigf.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Label(sigf, text="Timeframe").pack(side="left", padx=(6, 4), pady=6)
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
        ttk.Checkbutton(sigf, text="ใช้เฉพาะแท่งที่ปิดแล้ว", variable=self.close_var).pack(side="left", padx=(0, 12))
        self.sound_var = tk.BooleanVar(value=self.cfg.get("alert_sound", True))
        ttk.Checkbutton(sigf, text="เสียงเตือนเมื่อเกิด cross", variable=self.sound_var).pack(side="left")

        # -- column visibility
        colf = ttk.LabelFrame(self, text="คอลัมน์ที่แสดง")
        colf.pack(fill="x", padx=8, pady=(0, 6))
        shown = self.cfg.get("columns", {})
        self.col_vars = {}
        for key, text in COLUMNS.items():
            var = tk.BooleanVar(value=shown.get(key, True))
            self.col_vars[key] = var
            ttk.Checkbutton(colf, text=text, variable=var).pack(side="left", padx=6, pady=6)

        # -- bottom: appearance + save
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Label(bottom, text="ขนาดตัวอักษร").pack(side="left")
        self.font_var = tk.IntVar(value=self.cfg.get("font_size", 11))
        ttk.Spinbox(bottom, from_=7, to=32, textvariable=self.font_var, width=4).pack(side="left", padx=(4, 16))
        ttk.Label(bottom, text="ความทึบ").pack(side="left")
        self.alpha_var = tk.DoubleVar(value=self.cfg.get("opacity", 0.85))
        ttk.Scale(bottom, from_=0.2, to=1.0, variable=self.alpha_var, length=140).pack(side="left", padx=4)

        ttk.Button(bottom, text="ยกเลิก", command=self.destroy).pack(side="right")
        ttk.Button(bottom, text="บันทึก", command=self._save).pack(side="right", padx=6)

    # ---- search ---------------------------------------------------------
    def _schedule_search(self):
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(350, self._search_now)

    def _search_now(self):
        self._search_job = None
        text = self.search_var.get().strip()
        if not text:
            return
        self._search_seq += 1
        seq = self._search_seq
        stype = TYPES.get(self.type_var.get(), "")
        exch = self.exch_var.get().strip().upper()
        self.search_status.config(text="กำลังค้นหา…")

        def work():
            try:
                res, err = search_symbols(text, stype, exch), None
            except Exception as e:  # network errors etc.
                res, err = [], e
            self.after(0, lambda: self._show_results(seq, res, err))

        threading.Thread(target=work, daemon=True).start()

    def _show_results(self, seq, results, err):
        if seq != self._search_seq or not self.winfo_exists():
            return  # an older search finished after a newer one
        self.tree.delete(*self.tree.get_children())
        self._results = results
        for i, r in enumerate(results):
            self.tree.insert("", "end", iid=str(i), values=(r["ticker"], r["description"], r["type"]))
        if err:
            self.search_status.config(text=f"ค้นหาไม่สำเร็จ: {err}")
        else:
            self.search_status.config(text=f"พบ {len(results)} รายการ — ดับเบิลคลิกเพื่อเพิ่ม")

    # ---- list editing ---------------------------------------------------
    def _current(self):
        return list(self.listbox.get(0, "end"))

    def _add(self, ticker):
        ticker = ticker.strip().upper()
        if ticker and ticker not in self._current():
            self.listbox.insert("end", ticker)
            self.listbox.see("end")

    def _add_selected(self):
        for iid in self.tree.selection():
            self._add(self._results[int(iid)]["ticker"])

    def _add_manual(self):
        self._add(self.manual_var.get())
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
    def _save(self):
        symbols = self._current()
        if not symbols:
            messagebox.showwarning("ตั้งค่า", "กรุณาเลือกอย่างน้อย 1 symbol", parent=self)
            return
        try:
            font_size = int(self.font_var.get())
            fast, slow = int(self.fast_var.get()), int(self.slow_var.get())
        except (tk.TclError, ValueError):
            messagebox.showwarning("ตั้งค่า", "กรุณากรอกตัวเลขให้ถูกต้อง", parent=self)
            return
        if fast >= slow:
            messagebox.showwarning("ตั้งค่า", "EMA เร็วต้องน้อยกว่า EMA ช้า", parent=self)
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
        })
        self.on_save(self.cfg)
        self.destroy()
