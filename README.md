# TV Signal Overlay

หน้าต่าง overlay บน Windows ที่ลอยอยู่เหนือทุกโปรแกรม แสดงราคาล่าสุดจาก TradingView แบบเรียลไทม์ พร้อมสัญญาณ **EMA12 / EMA26 Cross** (BUY / SELL)

*A small always-on-top Windows overlay that streams live prices from TradingView and shows an EMA12/26 crossover signal.*

```
EMA12/26 · 1D                                   ●
BTCUSDT   44,801.98   -1.53%   ▼ SELL
XAUUSD     3,794.59   +1.64%   ▼ SELL
USOIL         83.08   -1.51%   ▼ SELL
USDTHB       33.905   +0.28%   ▲ BUY   ← hover: ตั้งแต่ 16/09/26 @ 33.363
```

## ความสามารถ

- ราคาล่าสุดและ % เปลี่ยนแปลงของวัน อัปเดตแบบเรียลไทม์ ตัวเลขกะพริบเขียวเมื่อราคาขึ้นและแดงเมื่อราคาลง
- สัญญาณ EMA Cross: **▲ BUY** เมื่อ EMA12 อยู่เหนือ EMA26 และ **▼ SELL** เมื่ออยู่ใต้ คำนวณจากราคาปิด (close) บน timeframe 1D เป็นค่าเริ่มต้น
- เอาเมาส์ไปวางบน BUY/SELL เพื่อดูว่าสัญญาณเริ่มวันไหน และราคาปิดของวันนั้นเท่าไร
- สัญญาณใหม่ (3 แท่งแรกหลังเกิด cross) แสดงเป็นพื้นสีทึบ และมีเสียงเตือนเมื่อเกิด cross ระหว่างที่โปรแกรมเปิดอยู่
- หน้าตั้งค่าสำหรับค้นหาและเลือก symbol จาก TradingView ได้ทุกตลาด (หุ้นไทย หุ้นสหรัฐฯ คริปโต Forex สินค้าโภคภัณฑ์ ฯลฯ) เปลี่ยน timeframe และค่า EMA ได้ และเลือกแสดง/ซ่อนคอลัมน์ได้
- symbol เริ่มต้น: Bitcoin (`BINANCE:BTCUSDT`), ทองคำ (`OANDA:XAUUSD`), น้ำมัน WTI (`TVC:USOIL`), `FX_IDC:USDTHB`

## ติดตั้ง

### แบบที่ 1: ไฟล์ .exe (ไม่ต้องลง Python)

1. ดาวน์โหลด `TVSignalOverlay.exe` จากหน้า [Releases](../../releases/latest)
2. วางไฟล์ไว้ในโฟลเดอร์ไหนก็ได้ แล้วดับเบิลคลิกเพื่อเปิด
3. ครั้งแรกที่เปิด โปรแกรมจะสร้าง `config.json` ไว้ในโฟลเดอร์เดียวกับ .exe ให้เอง

> Windows SmartScreen อาจขึ้นคำเตือน เพราะไฟล์ไม่ได้ลงลายเซ็นดิจิทัล ให้กด **More info → Run anyway**

### แบบที่ 2: รันจากซอร์สโค้ด

ต้องมี Python 3.10 ขึ้นไป

```powershell
git clone https://github.com/isamuch/tv-signal-overlay.git
cd tv-signal-overlay
pip install -r requirements.txt
python overlay.py
```

หรือดับเบิลคลิก `run.bat` เพื่อเปิดแบบไม่มีหน้าต่าง console

## วิธีใช้

| การกระทำ | ผลลัพธ์ |
|---|---|
| ลากด้วยเมาส์ซ้าย | ย้ายตำแหน่งหน้าต่าง (ตอนปิดโปรแกรมจะจำตำแหน่งไว้) |
| ดับเบิลคลิก | เปิดหน้าตั้งค่า |
| หมุนล้อเมาส์ | ปรับความโปร่งใส |
| คลิกขวา | เมนู: ตั้งค่า / Reload config / เปิด config.json / ปิดโปรแกรม |
| วางเมาส์บน BUY/SELL | ดูวันที่เริ่มสัญญาณ @ ราคาปิด |

จุดสถานะมุมขวาบน: 🟢 เชื่อมต่ออยู่ · 🟡 กำลังเชื่อมต่อ · 🔴 หลุด (จะเชื่อมต่อใหม่เอง)

## การตั้งค่า (`config.json`)

แก้ได้ทั้งในหน้าตั้งค่าของโปรแกรม หรือแก้ไฟล์ตรง ๆ แล้วคลิกขวาเลือก **Reload config.json**

```json
{
  "symbols": ["BINANCE:BTCUSDT", "OANDA:XAUUSD", "TVC:USOIL", "FX_IDC:USDTHB"],
  "timeframe": "D",
  "ema_fast": 12,
  "ema_slow": 26,
  "signal_on_close": false,
  "fresh_bars": 3,
  "alert_sound": true,
  "columns": { "price": true, "change": true, "signal": true },
  "opacity": 0.85,
  "font_size": 11
}
```

| Key | ความหมาย |
|---|---|
| `symbols` | รายการ symbol ใช้รูปแบบ `EXCHANGE:SYMBOL` เหมือนใน TradingView เช่น `SET:PTT`, `NASDAQ:AAPL` |
| `timeframe` | `1`, `5`, `15`, `30`, `60`, `240` (นาที), `D`, `W` |
| `ema_fast` / `ema_slow` | ค่า EMA ที่ใช้หา cross |
| `signal_on_close` | `true` = ใช้เฉพาะแท่งที่ปิดแล้ว สัญญาณจะไม่สลับไปมาระหว่างวัน แต่ช้ากว่า 1 แท่ง |
| `fresh_bars` | จำนวนแท่งหลัง cross ที่ยังแสดงเป็นพื้นสีทึบ |
| `alert_sound` | เสียงเตือนเมื่อเกิด cross |
| `columns` | แสดง/ซ่อนคอลัมน์ราคา, % เปลี่ยนแปลง และ signal |

## Build .exe เอง

```powershell
pip install pyinstaller
pyinstaller --onefile --windowed --name TVSignalOverlay overlay.py
```

ไฟล์ที่ได้จะอยู่ที่ `dist\TVSignalOverlay.exe`

## โครงสร้างโปรเจกต์

| ไฟล์ | หน้าที่ |
|---|---|
| `overlay.py` | หน้าต่าง overlay (จุดเริ่มโปรแกรม) |
| `settings.py` | หน้าตั้งค่าและการค้นหา symbol |
| `tv_client.py` | ตัวเชื่อม websocket ของ TradingView (ราคาและแท่งเทียน) |
| `signals.py` | คำนวณ EMA และหาจุด cross (สูตรเดียวกับ `ta.ema` ของ TradingView) |

## ข้อควรรู้

- TradingView **ไม่มี API สาธารณะ** โปรแกรมนี้ใช้ websocket ตัวเดียวกับที่หน้าเว็บใช้ แบบไม่ login ถ้า TradingView เปลี่ยนรูปแบบข้อมูล โปรแกรมอาจใช้ไม่ได้ การใช้งานแบบนี้อาจขัดกับข้อตกลงการใช้งาน (Terms of Service) ของ TradingView ผู้ใช้ต้องรับผิดชอบเอง
- คริปโตและ Forex ได้ราคาเรียลไทม์ แต่หุ้นบางตลาด (เช่น SET) จะได้ราคาที่ delay ประมาณ 15 นาที
- สัญญาณในโปรแกรมเป็นเพียงตัวชี้วัดทางเทคนิค **ไม่ใช่คำแนะนำการลงทุน**
