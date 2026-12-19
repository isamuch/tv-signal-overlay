# TV Signal Overlay

[![Tests](https://github.com/isamuch/tv-signal-overlay/actions/workflows/tests.yml/badge.svg)](https://github.com/isamuch/tv-signal-overlay/actions/workflows/tests.yml)

A small always-on-top overlay for Windows that streams live prices from TradingView and shows an **EMA12 / EMA26 crossover** signal (BUY / SELL).

![Overlay showing prices and EMA signals, with the hover tooltip on BTCUSDT](docs/overlay.png)

## Features

- Real-time last price and daily % change. The price flashes green on an uptick and red on a downtick.
- EMA crossover signal: **▲ BUY** while EMA12 is above EMA26, **▼ SELL** while it is below. Calculated from close prices on the daily (1D) timeframe by default.
- Hover over BUY/SELL to see the date the signal started and that bar's close.
- A fresh signal (the first 3 bars after a cross) gets a solid background, and a sound plays when a cross happens while the app is running.
- **Tray icon** next to the clock: green ▲ when most signals are BUY, red ▼ when most are SELL, grey when mixed or offline. Hover it to see every price, click it to show/hide the overlay. It can show a number instead — the daily % change or price of a symbol you pick.
- **Start with Windows** (optional): open the overlay automatically when you sign in.
- Settings window: search and pick symbols from any TradingView market (stocks, crypto, forex, commodities, indices…), change the timeframe and EMA periods, and show/hide columns.
- Default symbols: Bitcoin (`BINANCE:BTCUSDT`), Gold (`OANDA:XAUUSD`), WTI crude oil (`TVC:USOIL`), `FX_IDC:USDTHB`.

## Installation

### Option 1: Windows .exe (no Python needed)

1. Download `TVSignalOverlay.exe` from [Releases](../../releases/latest).
2. Put it in any folder and double-click it.
3. On first run it creates `config.json` in the same folder as the .exe.

> Windows SmartScreen may show a warning because the file is not code-signed. Click **More info → Run anyway**.

### Option 2: Run from source

Requires Python 3.10+.

```powershell
git clone https://github.com/isamuch/tv-signal-overlay.git
cd tv-signal-overlay
pip install -r requirements.txt
python overlay.py
```

Or double-click `run.bat` to start it without a console window.

## Usage

| Action | Result |
|---|---|
| Left-drag | Move the window (position is remembered on exit) |
| Double-click | Open settings |
| Mouse wheel | Change opacity |
| Right-click | Menu: Settings / Reload config / Open config.json / Hide to tray / Exit |
| Hover BUY/SELL | Show signal start date @ close price |
| Hover the tray icon | All prices with ▲/▼ signal arrows |
| Click the tray icon | Show / hide the overlay |
| Right-click the tray icon | Menu: Show overlay / Settings / Exit |

Status dot (top right): 🟢 connected · 🟡 connecting · 🔴 disconnected (reconnects automatically)

## Settings

Double-click the overlay to open the settings window. The UI is available in English (default) and Thai — switch it with **Language** at the bottom of the settings window.

![Settings window: symbol search, selected symbols, EMA signal options and column toggles](docs/settings.png)

### Start with Windows

Tick **Start with Windows** at the bottom of the settings window and click **Save**. The overlay is added to your user's startup apps (no admin rights needed), so it also appears in **Task Manager → Startup apps**, where you can turn it off as well. If you move the .exe, open it once from the new location and the startup entry follows it.

### Tray icon

The icon sits in the notification area next to the clock. On Windows 11, new icons start out hidden under the **^** arrow; to keep it always visible, drag it onto the taskbar, or turn it on in **Settings → Personalization → Taskbar → Other system tray icons**.

Choose **Hide to tray** from the overlay's right-click menu (or click the tray icon) to run with only the icon; the app remembers this for the next start. Only one copy runs at a time: launching the app again while it is hidden brings the overlay back instead of opening a second copy. Untick **Show tray icon** in the settings window to turn the icon off — the overlay is then always shown.

**Number on icon** (settings → Tray icon) shows a short number for one symbol instead of the arrow: its daily **% change** rounded to a whole number (`+2`, `-1`) or its **price** shortened to fit and cut off, never rounded up (46,900 → `46K`, 3,687 → `3.6K`, 34.9 → `34`). The colour then follows that symbol's own BUY/SELL signal. At 100% display scaling the icon is 16×16 px, so two or three characters is all that stays readable; hover for the full prices.

## Configuration (`config.json`)

Edit it from the settings window, or edit the file directly and choose **Reload config.json** from the right-click menu.

```json
{
  "symbols": ["BINANCE:BTCUSDT", "OANDA:XAUUSD", "TVC:USOIL", "FX_IDC:USDTHB"],
  "timeframe": "D",
  "ema_fast": 12,
  "ema_slow": 26,
  "signal_on_close": false,
  "fresh_bars": 3,
  "alert_sound": true,
  "tray_icon": true,
  "show_overlay": true,
  "tray_symbol": "",
  "tray_value": "change",
  "columns": { "price": true, "change": true, "signal": true },
  "opacity": 0.85,
  "font_size": 11,
  "language": "en"
}
```

| Key | Description |
|---|---|
| `symbols` | Symbols in TradingView's `EXCHANGE:SYMBOL` format, e.g. `SET:PTT`, `NASDAQ:AAPL` |
| `timeframe` | `1`, `5`, `15`, `30`, `60`, `240` (minutes), `D`, `W` |
| `ema_fast` / `ema_slow` | EMA periods used for the crossover |
| `signal_on_close` | `true` = use closed bars only. The signal won't flip during the day, but lags by one bar |
| `fresh_bars` | How many bars after a cross the signal keeps its solid background |
| `alert_sound` | Play a sound when a cross happens |
| `tray_icon` | Show the icon next to the clock |
| `show_overlay` | `false` = start hidden, with only the tray icon (ignored when `tray_icon` is `false`) |
| `tray_symbol` | Symbol whose number the tray icon shows, e.g. `BINANCE:BTCUSDT`; `""` = signal arrow |
| `tray_value` | Number on the tray icon: `change` (daily %, rounded) or `price` (shortened, cut off — never rounded up) |
| `columns` | Show/hide the price, % change and signal columns |
| `language` | UI language: `en` (English, default) or `th` (Thai) |

## Build the .exe yourself

```powershell
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --windowed --hidden-import pystray._win32 --name TVSignalOverlay overlay.py
```

The output is `dist\TVSignalOverlay.exe`.

## Running tests

```powershell
python -m unittest discover -s tests -t .
```

The tests use only the standard library. The GUI tests open real Tk windows with a fake data feed, so no network access is needed. GitHub Actions runs them on Windows with Python 3.10–3.13 for every push to `main` and every pull request.

## Releasing

Releases are built by GitHub Actions ([`release.yml`](.github/workflows/release.yml)). Push a version tag:

```powershell
git tag v1.3.0
git push origin v1.3.0
```

The workflow runs the full test suite, builds `TVSignalOverlay.exe` with PyInstaller on a clean Windows runner, checks that the .exe starts and writes its default config, and publishes a GitHub release with the .exe and a `SHA256SUMS.txt` checksum. Running the workflow manually from the Actions tab does a dry run: it builds and tests the .exe and attaches it to the run, without publishing a release.

## Project structure

| File | Purpose |
|---|---|
| `overlay.py` | Overlay window (entry point) |
| `settings.py` | Settings window and symbol search |
| `tv_client.py` | TradingView websocket client (quotes and candles) |
| `signals.py` | EMA and crossover detection (same formula as TradingView's `ta.ema`) |
| `i18n.py` | UI text in English and Thai |
| `startup.py` | "Start with Windows" (per-user Run registry key) |
| `tray.py` | Tray icon next to the clock |
| `single_instance.py` | One running copy; a second launch shows the first |

## Notes

- TradingView has **no public API**. This app uses the same websocket the TradingView website uses, without logging in. It may stop working if TradingView changes its protocol, and this kind of use may go against TradingView's Terms of Service. Use at your own risk.
- Crypto and forex prices are real-time. Some stock exchanges (e.g. SET) are delayed by about 15 minutes.
- Signals are a technical indicator only and **not investment advice**.
