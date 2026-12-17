import os
import subprocess
import sys
import unittest
import uuid
from unittest import mock

import single_instance


class SingleInstanceTests(unittest.TestCase):
    def name(self):
        return f"Local\\TVSignalOverlayTest-{uuid.uuid4()}"  # never the real app's name

    def test_second_copy_is_refused_and_wakes_the_first(self):
        name = self.name()
        first = single_instance.Instance(name)
        self.addCleanup(first.close)
        self.assertTrue(first.first)
        self.assertFalse(first.show_requested())
        second = single_instance.Instance(name)
        second.close()
        self.assertFalse(second.first)
        self.assertTrue(first.show_requested())
        self.assertFalse(first.show_requested())  # auto-reset: once per launch

    def test_released_after_close(self):
        name = self.name()
        a = single_instance.Instance(name)
        a.close()
        b = single_instance.Instance(name)
        self.addCleanup(b.close)
        self.assertTrue(b.first)

    def test_runs_if_mutex_cannot_be_created(self):
        with mock.patch.object(single_instance._k32, "CreateMutexW", return_value=None):
            inst = single_instance.Instance(self.name())
        self.addCleanup(inst.close)
        self.assertTrue(inst.first)

    def test_second_process_exits_without_opening_a_window(self):
        name = self.name()
        first = single_instance.Instance(name)
        self.addCleanup(first.close)
        code = ("import sys, single_instance; single_instance.NAME = sys.argv[1];"
                "i = single_instance.Instance(single_instance.NAME); sys.exit(0 if not i.first else 1)")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run([sys.executable, "-c", code, name], cwd=root, timeout=30)
        self.assertEqual(r.returncode, 0)
        self.assertTrue(first.show_requested())


if __name__ == "__main__":
    unittest.main()
