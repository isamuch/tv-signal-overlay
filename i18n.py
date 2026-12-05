"""UI translations. English is the default; call set_language("th") for Thai."""

LANGUAGES = {"en": "English", "th": "ไทย"}

STRINGS = {
    "en": {
        # overlay
        "menu.settings": "Settings / Symbols…",
        "menu.reload": "Reload config.json",
        "menu.open_config": "Open config.json",
        "menu.exit": "Exit",
        "tip.since": "Since {date} @ {price}",
        "tip.no_cross": "No cross in last {n} bars",
        # settings window
        "settings.title": "TV Signal Overlay Settings",
        "settings.search": "Search symbols",
        "settings.type": "Type",
        "settings.exchange": "Exchange",
        "settings.col_symbol": "Symbol",
        "settings.col_name": "Name",
        "settings.col_type": "Type",
        "settings.search_hint": "Type a name, e.g. PTT, AAPL, BTC",
        "settings.searching": "Searching…",
        "settings.search_failed": "Search failed: {err}",
        "settings.found": "{n} results — double-click to add",
        "settings.add": "Add →",
        "settings.shown": "Shown on overlay",
        "settings.up": "▲ Up",
        "settings.down": "▼ Down",
        "settings.remove": "Remove",
        "settings.add_manual": "Add",
        "settings.manual_hint": "Format EXCHANGE:SYMBOL, e.g. SET:PTT",
        "settings.signal": "EMA cross signal",
        "settings.timeframe": "Timeframe",
        "settings.closed_only": "Closed bars only",
        "settings.sound": "Sound on cross",
        "settings.columns": "Columns",
        "settings.col.price": "Price",
        "settings.col.change": "% Change",
        "settings.col.signal": "Signal BUY/SELL (hover for start date @ close)",
        "settings.font_size": "Font size",
        "settings.opacity": "Opacity",
        "settings.language": "Language",
        "settings.startup": "Start with Windows",
        "settings.startup_failed": "Couldn't change the Windows startup setting: {err}",
        "settings.save": "Save",
        "settings.cancel": "Cancel",
        "settings.warn_title": "Settings",
        "settings.need_symbol": "Please choose at least 1 symbol.",
        "settings.bad_number": "Please enter valid numbers.",
        "settings.fast_lt_slow": "The fast EMA must be smaller than the slow EMA.",
        "type.all": "All",
        "type.stock": "Stocks",
        "type.crypto": "Crypto",
        "type.forex": "Forex",
        "type.futures": "Futures",
        "type.index": "Indices",
        "type.fund": "Funds/ETF",
    },
    "th": {
        "menu.settings": "ตั้งค่า / เลือกหุ้น…",
        "menu.reload": "โหลด config.json ใหม่",
        "menu.open_config": "เปิด config.json",
        "menu.exit": "ปิดโปรแกรม",
        "tip.since": "ตั้งแต่ {date} @ {price}",
        "tip.no_cross": "เกิน {n} แท่ง",
        "settings.title": "ตั้งค่า TV Signal Overlay",
        "settings.search": "ค้นหา Symbol",
        "settings.type": "ประเภท",
        "settings.exchange": "ตลาด",
        "settings.col_symbol": "Symbol",
        "settings.col_name": "ชื่อ",
        "settings.col_type": "ประเภท",
        "settings.search_hint": "พิมพ์ชื่อหุ้น เช่น PTT, AAPL, BTC",
        "settings.searching": "กำลังค้นหา…",
        "settings.search_failed": "ค้นหาไม่สำเร็จ: {err}",
        "settings.found": "พบ {n} รายการ — ดับเบิลคลิกเพื่อเพิ่ม",
        "settings.add": "เพิ่ม →",
        "settings.shown": "แสดงบน Overlay",
        "settings.up": "▲ ขึ้น",
        "settings.down": "▼ ลง",
        "settings.remove": "ลบ",
        "settings.add_manual": "เพิ่มเอง",
        "settings.manual_hint": "รูปแบบ EXCHANGE:SYMBOL เช่น SET:PTT",
        "settings.signal": "สัญญาณ EMA Cross",
        "settings.timeframe": "Timeframe",
        "settings.closed_only": "ใช้เฉพาะแท่งที่ปิดแล้ว",
        "settings.sound": "เสียงเตือนเมื่อเกิด cross",
        "settings.columns": "คอลัมน์ที่แสดง",
        "settings.col.price": "ราคา",
        "settings.col.change": "% เปลี่ยนแปลง",
        "settings.col.signal": "Signal BUY/SELL (hover ดูวันที่เริ่ม @ ราคาปิด)",
        "settings.font_size": "ขนาดตัวอักษร",
        "settings.opacity": "ความทึบ",
        "settings.language": "ภาษา",
        "settings.startup": "เปิดอัตโนมัติเมื่อเปิด Windows",
        "settings.startup_failed": "เปลี่ยนการตั้งค่าเปิดพร้อม Windows ไม่สำเร็จ: {err}",
        "settings.save": "บันทึก",
        "settings.cancel": "ยกเลิก",
        "settings.warn_title": "ตั้งค่า",
        "settings.need_symbol": "กรุณาเลือกอย่างน้อย 1 symbol",
        "settings.bad_number": "กรุณากรอกตัวเลขให้ถูกต้อง",
        "settings.fast_lt_slow": "EMA เร็วต้องน้อยกว่า EMA ช้า",
        "type.all": "ทั้งหมด",
        "type.stock": "หุ้น",
        "type.crypto": "คริปโต",
        "type.forex": "Forex",
        "type.futures": "ฟิวเจอร์ส",
        "type.index": "ดัชนี",
        "type.fund": "กองทุน/ETF",
    },
}

_lang = "en"


def set_language(lang):
    global _lang
    _lang = lang if lang in STRINGS else "en"


def get_language():
    return _lang


def t(key, **kw):
    text = STRINGS[_lang].get(key) or STRINGS["en"].get(key, key)
    return text.format(**kw) if kw else text
