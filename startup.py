"""Start the overlay when the user signs in to Windows.

Uses the per-user Run key (HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run), so no
admin rights are needed and it shows up in Task Manager > Startup apps, where it can also
be turned off. The registry entry itself is the setting: nothing is kept in config.json.
"""
import os
import sys
import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "TVSignalOverlay"


def command():
    """The command line Windows should run at sign-in to start this copy of the app."""
    if getattr(sys, "frozen", False):  # packaged .exe
        return f'"{sys.executable}"'
    # From source: prefer pythonw.exe so no console window opens at sign-in.
    exe = sys.executable
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pythonw):
        exe = pythonw
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "overlay.py")
    return f'"{exe}" "{script}"'


def _read():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _type = winreg.QueryValueEx(key, VALUE_NAME)
            return value
    except OSError:  # key or value missing
        return None


def is_enabled():
    return _read() is not None


def enable():
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command())


def disable():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        pass  # already off


def set_enabled(on):
    if on:
        enable()
    else:
        disable()


def sync():
    """If startup is on but points at an old location (the .exe was moved or replaced by a
    copy elsewhere), point it at this copy. Never turns startup on by itself."""
    try:
        current = _read()
        if current is not None and current != command():
            enable()
    except OSError:
        pass
