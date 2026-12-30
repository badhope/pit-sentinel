"""R-08 基准工具纯函数测试。"""
from __future__ import annotations

import unittest

from tools.benchmark import _stats, percentile


class BenchmarkToolTests(unittest.TestCase):
    def test_percentile_and_stats(self):
        vals = [10.0, 20.0, 30.0, 40.0, 50.0]
        self.assertEqual(percentile(vals, 50), 30.0)
        self.assertEqual(percentile(vals, 95), 50.0)
        s = _stats(vals, 1.0)
        self.assertEqual(s["count"], 5)
        self.assertEqual(s["rps"], 5.0)
        self.assertEqual(s["mean_ms"], 30.0)
        self.assertEqual(s["max_ms"], 50.0)
        self.assertEqual(_stats([], 1.0)["mean_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()
