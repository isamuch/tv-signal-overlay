"""System tray icon (next to the clock).

The icon is green with an up arrow when most signals are BUY, red with a down arrow when
most are SELL, and grey otherwise (mixed, no data yet, or offline). It can instead show a
short number (daily % change or price) for one chosen symbol, coloured by that symbol's
signal; the number is drawn separately for each tray icon size so it stays sharp. Hovering shows every
symbol's price and signal; the right-click menu shows/hides the overlay, opens settings
and exits. Left-click toggles the overlay.

pystray runs its own Win32 message loop on a background thread. Menu callbacks therefore
arrive on that thread: TrayIcon only forwards them to the callbacks it was given, and the
overlay hands them over to the Tk thread through a queue. The menu is rebuilt on that same
thread each time it is opened, so its labels and check mark are always current and the Tk
thread never touches it.
"""
import ctypes
import functools
import math
import os
import tempfile
import threading
from decimal import ROUND_DOWN, Decimal

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # optional dependency; the overlay works without a tray icon
    pystray = None

WM_RBUTTONUP = 0x0205
STOP_TIMEOUT = 2.0  # seconds to wait for the icon to be removed on exit

ICON_SIZES = (16, 20, 24, 28, 32, 40, 48, 64)  # tray sizes at 100%-400% display scaling
FONTS = ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf")  # Segoe UI Semibold, fallbacks
SM_CXSMICON = 49


def tray_icon_size():
    """Pixel size of a tray icon right now. This process is not DPI-aware, so plain
    GetSystemMetrics would say 16 even at 150% scaling; ask at the taskbar's real DPI."""
    u32 = ctypes.windll.user32
    try:
        u32.FindWindowW.restype = ctypes.c_void_p
        u32.GetDpiForWindow.argtypes = (ctypes.c_void_p,)
        hwnd = u32.FindWindowW("Shell_TrayWnd", None)
        dpi = u32.GetDpiForWindow(hwnd) if hwnd else 0
        if dpi:
            return u32.GetSystemMetricsForDpi(SM_CXSMICON, dpi) or round(16 * dpi / 96)
    except (AttributeError, OSError):  # older Windows without these APIs
        pass
    return u32.GetSystemMetrics(SM_CXSMICON) or 16

COLORS = {"buy": (38, 166, 154), "sell": (239, 83, 80), "neutral": (123, 132, 148)}
TIP_MAX = 127  # Windows limit for a tray tooltip (szTip is 128 chars with the terminator)


if pystray is not None:
    class _Icon(pystray.Icon):
        _tv_lock = None  # TrayIcon's lock: icon handle changes come from the Tk thread too

        def _locked(self, fn, *args):
            if self._tv_lock is None:
                return fn(*args)
            with self._tv_lock:
                return fn(*args)

        # Explorer restart / display change re-add the icon on the tray thread. The scaling
        # may have changed too: drop the cached handle so the matching frame is loaded.
        def _on_taskbarcreated(self, wparam, lparam):
            return self._locked(self._reload_then, super()._on_taskbarcreated, wparam, lparam)

        def _on_display_change(self, wparam, lparam):
            return self._locked(self._reload_then, super()._on_display_change, wparam, lparam)

        def _reload_then(self, handler, wparam, lparam):
            if self._tv_frames:
                self._release_icon()
                self._assert_icon_handle()
            return handler(wparam, lparam)

        _tv_frames = None  # {size: image} drawn for each tray size (number icons)

        def _assert_icon_handle(self):
            """Load the frame made for the current tray size instead of letting Windows
            shrink a large one, which blurs small text."""
            if self._icon_handle or not self._tv_frames:
                return super()._assert_icon_handle()
            from pystray._util import win32
            size = tray_icon_size()
            frames = self._tv_frames
            base = frames[max(frames)]
            fd, path = tempfile.mkstemp(suffix=".ico")
            os.close(fd)
            try:
                base.save(path, "ICO", sizes=[(s, s) for s in sorted(frames)],
                          append_images=[frames[s] for s in sorted(frames) if s != max(frames)])
                self._icon_handle = win32.LoadImage(None, path, win32.IMAGE_ICON, size, size,
                                                    win32.LR_LOADFROMFILE)
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass

        def _on_notify(self, wparam, lparam):
            if lparam == WM_RBUTTONUP:  # rebuild the menu on the tray thread right before showing it
                try:
                    self._update_menu()
                except Exception:
                    pass
            return super()._on_notify(wparam, lparam)


def available():
    return pystray is not None


def summarize(sides, live=True):
    """'buy' / 'sell' / 'neutral' from the BUY/SELL sides of the shown symbols."""
    sides = list(sides)
    buys, sells = sides.count("BUY"), sides.count("SELL")
    if not live or buys == sells:
        return "neutral"
    return "buy" if buys > sells else "sell"


def tooltip(lines):
    """Join lines for the tooltip, cut to what Windows can show."""
    text = "\n".join(lines)
    if len(text) <= TIP_MAX:
        return text
    return text[:TIP_MAX - 1].rstrip() + "…"


def _finite(v):
    try:
        return math.isfinite(v)
    except OverflowError:  # int beyond float range
        return False


def short_change(chp):
    """Daily % change in at most 3 characters: '+2', '-12', '0'."""
    if not _finite(chp):
        return "?"
    r = round(chp)
    if r == 0:
        return "0"
    return f"{max(-99, min(99, r)):+d}"


def _cut(x, places):
    """Truncate (never round up) to `places` decimals. Decimal avoids float slips such as
    0.29 * 100 = 28.999..."""
    return Decimal(repr(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_DOWN)


def short_price(v):
    """Price in at most 4 characters (plus a minus sign if negative), cut off rather than
    rounded so it never shows more than the real price: 46,900 -> '46K', 3,687 -> '3.6K',
    34.9 -> '34', 9.99 -> '9.9', 0.129 -> '.12', also '1.2M', '2.5B', '<.01', '-37'."""
    if not _finite(v):
        return "?"
    sign, v = ("-" if v < 0 else ""), abs(v)
    for unit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= unit:
            n = Decimal(repr(v)) / Decimal(repr(unit))
            if n < 10:
                return f"{sign}{n.quantize(Decimal('0.1'), rounding=ROUND_DOWN)}{suffix}"
            return f"{sign}{min(int(n), 999)}{suffix}"
    if v == 0:
        return "0"
    if v < 0.01:  # e.g. meme coins: too small for 4 characters
        return sign + "<.01"
    if v < 1:
        return sign + str(_cut(v, 2))[1:]  # ".12"
    if v < 10:
        return sign + str(_cut(v, 1))      # "9.9"
    return sign + str(int(v))              # "34", "999"


@functools.lru_cache(maxsize=64)
def _font(size):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_font(d, text, box_w, box_h, start):
    """Largest font (cached) whose text fits the box: one measurement gives a close guess,
    then a few small steps correct it."""
    fs = start
    font = _font(fs)
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    if r > l and b > t:
        fs = max(6, int(fs * min(box_w / (r - l), box_h / (b - t))))
    for _ in range(12):
        font = _font(fs)
        l, t, r, b = d.textbbox((0, 0), text, font=font)
        if (r - l <= box_w and b - t <= box_h) or fs <= 6:
            return font, (l, t, r, b)
        fs -= 1
    return font, (l, t, r, b)


def make_number_image(state, text, size):
    """`text` in white on the state colour, fitted to a size x size icon. Drawn 4x larger and
    scaled down, which keeps the strokes full at 16 px."""
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=big // 6, fill=COLORS[state] + (255,))
    font, (l, t, r, b) = _fit_font(d, text, big * 0.94, big * 0.8, big)
    d.text(((big - (r - l)) / 2 - l, (big - (b - t)) / 2 - t), text, font=font, fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


@functools.lru_cache(maxsize=128)  # few (colour, text) pairs come up again and again
def number_frames(state, text):
    return {s: make_number_image(state, text, s) for s in ICON_SIZES}


def make_image(state, size=64):
    """Rounded square in the state colour with a white up/down arrow (or a bar if neutral)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 5, fill=COLORS[state] + (255,))
    m, white = size * 0.22, (255, 255, 255, 255)
    if state == "buy":
        d.polygon([(size / 2, m), (size - m, size - m), (m, size - m)], fill=white)
    elif state == "sell":
        d.polygon([(m, m), (size - m, m), (size / 2, size - m)], fill=white)
    else:
        h = size * 0.09
        d.rectangle((m, size / 2 - h, size - m, size / 2 + h), fill=white)
    return img


class TrayIcon:
    def __init__(self, on_toggle, on_settings, on_exit, is_visible, text):
        """Callbacks run on the tray thread. `text(key)` returns a translated menu label and
        `is_visible()` whether the overlay is shown; both are re-read each time the menu opens."""
        self._on_toggle, self._on_settings, self._on_exit = on_toggle, on_settings, on_exit
        self._is_visible, self._text = is_visible, text
        self._icon = None
        self._thread = None
        self._stopping = False
        self._lock = threading.Lock()
        self._ready = False         # icon added to the notification area
        self._want = (None, None, None)   # latest (state, tooltip, number) asked for
        self._shown = (None, None, None)  # (state, tooltip, number) currently displayed

    def start(self):
        item = pystray.MenuItem
        menu = pystray.Menu(
            item(lambda i: self._text("tray.show_overlay"), lambda: self._on_toggle(),
                 checked=lambda i: self._is_visible(), default=True),
            item(lambda i: self._text("tray.settings"), lambda: self._on_settings()),
            pystray.Menu.SEPARATOR,
            item(lambda i: self._text("tray.exit"), lambda: self._on_exit()),
        )
        icon = self._icon = _Icon("TVSignalOverlay", make_image("neutral"), "TV Signal Overlay", menu)
        icon._tv_lock = self._lock
        self._thread = threading.Thread(target=lambda: icon.run(setup=self._setup), name="tray", daemon=True)
        self._thread.start()

    def _setup(self, icon):
        """Runs on pystray's setup thread once the message loop is ready."""
        if self._stopping:  # stop() came before the message loop was ready
            icon.stop()
            return
        icon.visible = True
        with self._lock:  # apply anything update() was asked while the icon was being added
            self._ready = True
            self._apply()

    def update(self, state, tip, number=None):
        """Change the icon / tooltip; does nothing if they are unchanged. `number`: short text
        to draw instead of the arrow, or None. Updates asked for before the icon is shown are
        applied when it appears, so none is lost to the race with the setup thread."""
        with self._lock:
            self._want = (state, tip, number)
            if self._ready:
                self._apply()

    def _apply(self):
        icon = self._icon
        if icon is None:
            return
        state, tip, number = self._want
        state_was, tip_was, number_was = self._shown
        try:
            if state is not None and (state, number) != (state_was, number_was):
                if number:
                    frames = number_frames(state, number)
                    icon._tv_frames = frames
                    icon.icon = frames[max(frames)]
                else:
                    icon._tv_frames = None
                    icon.icon = make_image(state)
            if tip is not None and tip != tip_was:
                icon.title = tip
        except Exception:  # e.g. Explorer restarting; the next update retries
            return
        self._shown = (state, tip, number)

    def alive(self):
        """False if the tray thread died (e.g. the icon could not be created)."""
        return self._thread is None or self._thread.is_alive()

    def notify(self, message):
        """One-off balloon / toast from the tray icon."""
        icon = self._icon
        if icon is not None and self._ready:
            try:
                icon.notify(message, "TV Signal Overlay")
            except Exception:
                pass

    def stop(self):
        """Remove the icon. Waits briefly for the tray thread so the icon doesn't linger in the
        notification area as a ghost after the process exits (the thread is a daemon)."""
        self._stopping = True
        with self._lock:
            icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()  # no-op if the loop isn't running yet; _setup handles that case
            except Exception:
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(STOP_TIMEOUT)
