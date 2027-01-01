"""Dashboard tests with synthetic process data and an in-memory terminal."""
import curses
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import blood_dashboard as dashboard


ROWS = """\
   1     0   1.2  500 S     14:22 Thu Dec 31 12:01:05 2026 /sbin/init
  17     1 112.4  250 R     01:00 Thu Dec 31 12:14:27 2026 /usr/bin/blood
  22    17  11.1 4096 S+    00:30 Thu Dec 31 12:14:57 2026 /tmp/hello world
  23    22   2.1  100 R     00:01 Thu Dec 31 12:15:26 2026 child
  44     1   4.7  128 R     00:01 Thu Dec 31 12:15:26 2026 /bin/ps
"""


class Screen:
    def __init__(self, height=24, width=80):
        self.height, self.width = height, width

    def getmaxyx(self):
        return self.height, self.width

    def erase(self):
        self.lines = [" " * self.width for _ in range(self.height)]

    def addstr(self, y, x, text, style):
        assert x >= 0 and x + len(text) < self.width
        line = self.lines[y]
        self.lines[y] = line[:x] + text + line[x+len(text):]

    def refresh(self):
        pass


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.m = dashboard.Monitor()
        self.rows = dashboard.parse_processes(ROWS)
        self.m.update(self.rows)

    def keys(self, sequence):
        for key in sequence:
            self.m.key(ord(key), 8)

    def ids(self):
        return [p.pid for p in self.m.visible()]

    def test_process_fields_and_helper_exclusion(self):
        self.assertEqual(self.rows[22].name, "hello world")
        self.assertEqual(self.rows[22].rss, 4096 * 1024)
        self.assertEqual(self.rows[17].cpu, 112.4)
        self.assertEqual(dashboard.readable("hi\033[A"), "hi?[A")
        with patch.object(dashboard, "capture", return_value=(ROWS, 44)):
            self.assertEqual(set(dashboard.processes()), {1, 17, 22, 23})
        self.assertIn(44, dashboard.parse_processes(ROWS, 99))

    def test_order_and_search(self):
        self.assertEqual(self.ids()[0], 17)
        self.keys("m")
        self.assertEqual(self.ids()[0], 22)
        self.keys("r")
        self.assertEqual(self.ids()[-1], 22)
        self.keys("i")
        self.assertEqual(self.ids(), [1, 17, 22, 23, 44])
        self.keys("/WORLD\r")
        self.assertEqual(self.ids(), [22])
        self.keys("/xyz\x1b")
        self.assertEqual(self.ids(), [22])
        self.keys("b")
        self.assertEqual(self.ids(), [17])
        self.keys("b/44\r")
        self.assertEqual(self.ids(), [44])

    def test_focus_excludes_unrelated_pids_and_reuse(self):
        self.keys("\r")
        self.assertEqual(self.ids(), [17, 22, 23])
        self.m.update({**self.rows, 17: replace(self.rows[17], started="later")})
        self.assertTrue(self.m.missing())
        self.assertEqual(self.ids(), [])
        self.keys("\x1b")
        self.assertEqual(len(self.ids()), 5)

    def test_family_with_self_parent(self):
        self.assertEqual(dashboard.family({**self.rows, 1: replace(self.rows[1], parent=1)}, 1),
                         set(self.rows))

    def test_selection_history(self):
        self.keys("f")
        self.m.update({**self.rows, 17: replace(self.rows[17], cpu=0)})
        self.assertEqual(self.ids()[self.m.cursor], 17)
        for _ in range(100):
            self.m.update(self.rows)
        self.assertEqual(len(self.m.history[self.rows[17].identity]), 90)
        self.m.update({1: self.rows[1]})
        self.assertIsNone(self.m.follow)
        self.assertEqual(len(self.m.history), 1)

    def test_host_cpu(self):
        raw = "cpu 100 0 5 80\ncpu0 10 0 20 65 5 0 0 0 10 0\ncpu1 20 0 0 80 0 0 0 0\n"
        ticks = dashboard.linux_ticks(raw)
        self.assertEqual(ticks, [(100, 70), (100, 80)])
        self.assertEqual(dashboard.utilization([], ticks), [])
        self.assertEqual(dashboard.utilization([(80, 60), (60, 50)], ticks), [50, 25])
        self.assertEqual(dashboard.utilization(ticks, ticks), [0, 0])

    def test_host_ram(self):
        vm = ("Mach Virtual Memory Statistics: (page size of 4096 bytes)\n"
              "Pages active: 10.\nPages wired down: 2.\nPages occupied by compressor: 1.\n")
        with patch.object(sys, "platform", "darwin"), patch.object(dashboard, "output", return_value=vm):
            self.assertEqual(dashboard.memory(99999), (13*4096, 99999))
        with patch.object(sys, "platform", "linux"), patch.object(
                Path, "read_text", return_value="MemTotal: 100 kB\nMemAvailable: 45 kB\n"):
            self.assertEqual(dashboard.memory(0), (55*1024, 100*1024))

    def test_keyboard_and_resize(self):
        self.m.cores = list(range(65))
        self.m.ram = (100, 200)
        self.keys(" -")
        self.assertTrue(self.m.paused)
        self.assertEqual(self.m.interval, 2)
        for height, width in ((18, 64), (24, 80), (35, 140)):
            screen = Screen(height, width)
            dashboard.draw(screen, self.m, "test", range(8))
            frame = "\n".join(screen.lines)
            for label in ("PAUSED", "blood", "ELAPSED", "Quit"):
                self.assertIn(label, frame)
        self.keys("?")
        dashboard.draw(screen, self.m, "test", range(8))
        self.assertIn("SHORTCUTS", screen.lines[2])
        small = Screen(8, 32)
        dashboard.draw(small, self.m, "test", range(8))
        self.assertIn("Resize", small.lines[2])
        self.assertFalse(self.m.key(ord("q"), 8))

    def test_piped_invocation(self):
        p = subprocess.run([sys.executable, Path(__file__).with_name("blood-monitor"), "dashboard"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn("interactive terminal", p.stderr)


if __name__ == "__main__":
    unittest.main()
