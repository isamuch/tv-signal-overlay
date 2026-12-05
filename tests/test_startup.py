import os
import sys
import tkinter as tk
import unittest
import winreg
from unittest import mock

import i18n
import settings
import startup
from tests.regtest import isolate_startup


def read_value(key):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        return winreg.QueryValueEx(k, startup.VALUE_NAME)[0]


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.key = isolate_startup(self)

    def test_off_by_default(self):
        self.assertFalse(startup.is_enabled())

    def test_enable_and_disable(self):
        startup.enable()
        self.assertTrue(startup.is_enabled())
        self.assertEqual(read_value(self.key), startup.command())
        startup.disable()
        self.assertFalse(startup.is_enabled())
        startup.disable()  # turning off twice is fine

    def test_set_enabled(self):
        startup.set_enabled(True)
        self.assertTrue(startup.is_enabled())
        startup.set_enabled(False)
        self.assertFalse(startup.is_enabled())

    def test_command_from_source_uses_pythonw_and_overlay(self):
        cmd = startup.command()
        self.assertTrue(cmd.endswith('overlay.py"'))
        if os.path.exists(os.path.join(os.path.dirname(sys.executable), "pythonw.exe")):
            self.assertIn("pythonw.exe", cmd)

    def test_command_when_frozen_is_the_exe(self):
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", r"C:\Apps\Folder With Space\TVSignalOverlay.exe"):
            self.assertEqual(startup.command(), r'"C:\Apps\Folder With Space\TVSignalOverlay.exe"')

    def test_sync_repoints_moved_app_but_never_turns_on(self):
        startup.sync()
        self.assertFalse(startup.is_enabled())  # off stays off
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.key) as k:
            winreg.SetValueEx(k, startup.VALUE_NAME, 0, winreg.REG_SZ, r'"C:\old\place\TVSignalOverlay.exe"')
        startup.sync()
        self.assertEqual(read_value(self.key), startup.command())


class SettingsStartupTests(unittest.TestCase):
    def setUp(self):
        isolate_startup(self)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.addCleanup(i18n.set_language, "en")
        self.saved = []

    def open(self):
        cfg = {"symbols": ["A:X"], "columns": {}, "language": "en"}
        return settings.SettingsWindow(self.root, cfg, self.saved.append)

    def test_checkbox_reflects_and_changes_registry(self):
        w = self.open()
        self.assertFalse(w.startup_var.get())
        w.startup_var.set(True)
        w._save()
        self.assertTrue(startup.is_enabled())
        w = self.open()
        self.assertTrue(w.startup_var.get())
        w.startup_var.set(False)
        w._save()
        self.assertFalse(startup.is_enabled())
        self.assertEqual(len(self.saved), 2)

    def test_registry_error_warns_but_still_saves_other_settings(self):
        w = self.open()
        w.startup_var.set(True)
        with mock.patch.object(startup, "enable", side_effect=PermissionError("denied")), \
                mock.patch.object(settings.messagebox, "showwarning") as warn:
            w._save()
        self.assertEqual(warn.call_count, 1)
        self.assertEqual(len(self.saved), 1)


if __name__ == "__main__":
    unittest.main()
