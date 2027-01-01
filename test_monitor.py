"""Offline regression tests. No compiler or third-party packages required."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "samples/baseline.json"
SLOW = ROOT / "samples/slow.json"
BENCH = ROOT / "samples/bench.json"


def cli(*args):
    return subprocess.run([sys.executable, ROOT / "blood-monitor", *args],
                          text=True, capture_output=True)


class Reports(unittest.TestCase):
    def test_slowdown(self):
        p = cli("report", SLOW, "--compare", BASE, "--fail-over", "15", "--json")
        self.assertEqual(p.returncode, 2, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual(d["exceeded"], ["pulse.main"])
        self.assertAlmostEqual(d["change_pct"]["pulse.main"], 99.4, places=1)

    def test_improvement(self):
        p = cli("report", BASE, "--compare", SLOW, "--fail-over", "0")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("PASS", p.stdout)

    def test_bench(self):
        p = cli("report", BENCH, "--compare", BENCH, "--fail-over", "0")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("pulse.bench_mix", p.stdout)
        self.assertIn("pulse.bench_sum", p.stdout)

    def test_wrong_kind(self):
        p = cli("report", BASE, "--compare", BENCH)
        self.assertEqual(p.returncode, 1)
        self.assertIn("Incompatible kind", p.stderr)

    def test_changed_workload(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = json.loads(BASE.read_text())
            d["workload"] = "different"
            f = Path(tmp) / "other.json"
            f.write_text(json.dumps(d))
            p = cli("report", f, "--compare", BASE)
            self.assertEqual(p.returncode, 1)
            self.assertIn("Incompatible workload", p.stderr)

    def test_existing_file(self):
        p = cli("profile", "--save", BASE)
        self.assertEqual(p.returncode, 1)
        self.assertIn("exists", p.stderr)

    def test_usage_errors(self):
        for args in [("profile", "--runs", "0"), ("watch", "-1"),
                     ("bench", "--fail-over", "10"), ("profile", "--fail-over", "nan")]:
            self.assertEqual(cli(*args).returncode, 64)

    def test_invalid_file(self):
        p = cli("report", ROOT / "blood-monitor")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
