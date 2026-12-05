"""Point startup.py at a throwaway registry key so tests never touch the real Run key."""
import uuid
import winreg
from unittest import mock

import startup

PARENT = r"Software\TVSignalOverlayTests"


def isolate_startup(testcase):
    key = rf"{PARENT}\{uuid.uuid4().hex}\Run"
    patch = mock.patch.object(startup, "RUN_KEY", key)
    patch.start()
    testcase.addCleanup(patch.stop)
    testcase.addCleanup(_delete_tree, PARENT)
    return key


def _delete_tree(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            children = []
            i = 0
            while True:
                try:
                    children.append(winreg.EnumKey(k, i))
                except OSError:
                    break
                i += 1
        for c in children:
            _delete_tree(rf"{path}\{c}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass
