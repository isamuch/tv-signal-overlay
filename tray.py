"""System tray icon (next to the clock).

The icon is green with an up arrow when most signals are BUY, red with a down arrow when
most are SELL, and grey otherwise (mixed, no data yet, or offline). Hovering shows every
symbol's price and signal; the right-click menu shows/hides the overlay, opens settings
and exits. Left-click toggles the overlay.

pystray runs its own Win32 message loop on a background thread. Menu callbacks therefore
arrive on that thread: TrayIcon only forwards them to the callbacks it was given, and the
overlay hands them over to the Tk thread through a queue. The menu is rebuilt on that same
thread each time it is opened, so its labels and check mark are always current and the Tk
thread never touches it.
"""
import threading

try:
    import pystray
    from PIL import Image, ImageDraw
except ImportError:  # optional dependency; the overlay works without a tray icon
    pystray = None

WM_RBUTTONUP = 0x0205
STOP_TIMEOUT = 2.0  # seconds to wait for the icon to be removed on exit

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

        # Explorer restart / display change re-add the icon on the tray thread
        def _on_taskbarcreated(self, wparam, lparam):
            return self._locked(super()._on_taskbarcreated, wparam, lparam)

        def _on_display_change(self, wparam, lparam):
            return self._locked(super()._on_display_change, wparam, lparam)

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
        self._want = (None, None)   # latest (state, tooltip) asked for
        self._shown = (None, None)  # (state, tooltip) currently displayed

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

    def update(self, state, tip):
        """Change the icon / tooltip; does nothing if they are unchanged. Updates asked for
        before the icon is shown are applied when it appears, so none is lost to the race
        with the setup thread."""
        with self._lock:
            self._want = (state, tip)
            if self._ready:
                self._apply()

    def _apply(self):
        icon = self._icon
        if icon is None:
            return
        state, tip = self._want
        state_was, tip_was = self._shown
        try:
            if state is not None and state != state_was:
                icon.icon = make_image(state)
            if tip is not None and tip != tip_was:
                icon.title = tip
        except Exception:  # e.g. Explorer restarting; the next update retries
            return
        self._shown = (state, tip)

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
