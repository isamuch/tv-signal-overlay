"""Allow one running copy per user session.

A second launch (e.g. double-clicking the .exe while the first copy is hidden in the tray)
signals the first copy to show its overlay, then exits instead of opening a duplicate window
and tray icon that would both write config.json.
"""
import ctypes
from ctypes import wintypes

NAME = "Local\\TVSignalOverlay"
ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.SetEvent.argtypes = (wintypes.HANDLE,)
_k32.SetEvent.restype = wintypes.BOOL
_k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_k32.WaitForSingleObject.restype = wintypes.DWORD
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_k32.CloseHandle.restype = wintypes.BOOL


class Instance:
    """`first` is True for the copy that should run. Keep the object alive while running."""

    def __init__(self, name=NAME):
        self._mutex = _k32.CreateMutexW(None, False, name)
        exists = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
        # auto-reset event: each SetEvent wakes exactly one poll
        self._event = _k32.CreateEventW(None, False, False, name + ".show")
        # If the mutex can't be created at all, run anyway rather than never starting.
        self.first = not (self._mutex and exists)
        if not self.first and self._event:
            _k32.SetEvent(self._event)  # ask the running copy to show itself

    def show_requested(self):
        """True (once) when another launch asked this copy to show its window."""
        return bool(self._event) and _k32.WaitForSingleObject(self._event, 0) == WAIT_OBJECT_0

    def close(self):
        for h in (self._event, self._mutex):
            if h:
                _k32.CloseHandle(h)
        self._event = self._mutex = None
