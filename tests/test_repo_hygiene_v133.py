"""v1.33.0 仓库卫生与前端模块化回归：源码壳可复现构建、无跟踪运行产物、无残旧单文件。"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from tools import build_web

ROOT = Path(__file__).resolve().parent.parent


class RepoHygieneV133Tests(unittest.TestCase):
    def test_prototype_is_split_and_build_is_reproducible(self):
        shell = (ROOT / "prototype" / "index.html").read_text(encoding="utf-8")
        self.assertIn("@include:styles.css", shell)
        self.assertIn("@include:app.js", shell)
        self.assertIn("@include:twin.js", shell)
        # 源码壳本身保持精简（不再回退成 380KB 单文件）
        self.assertLess(len(shell.encode("utf-8")), 80_000)
        for name in ("styles.css", "app.js", "twin.js"):
            p = ROOT / "prototype" / name
            self.assertTrue(p.is_file(), name)
            self.assertGreater(p.stat().st_size, 5_000, name)
        rendered = build_web.render(build_web.DEFAULT_SRC, replacements=True, backend_marker=True)
        self.assertNotIn("@include:", rendered)
        built = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(rendered, built, "web/index.html 与 prototype 构建结果不一致，请运行 tools/build_web.py")

    def test_static_build_is_standalone_without_backend_marker(self):
        html = build_web.render(build_web.DEFAULT_SRC, replacements=False, backend_marker=False)
        self.assertNotIn("@include:", html)
        self.assertNotIn('<meta name="pitsentinel-backend"', html)
        self.assertIn("echarts", html)
        self.assertIn("twin-module", html)

    def test_no_runtime_artifacts_tracked(self):
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
        bad = [f for f in out if f.endswith((".db", ".sqlite3", ".pyc", ".onnx", ".log"))
               or "__pycache__" in f or f.startswith("data/") or f.startswith(".pytest_cache/")]
        self.assertEqual(bad, [], f"不应跟踪的运行产物：{bad}")

    def test_architecture_doc_lists_core_modules(self):
        doc = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
        for name in ("access.py", "store.py", "engine.py", "forecast.py", "reports.py",
                     "behaviors.py", "gb28181_gateway.py", "styles.css", "app.js", "twin.js",
                     "api_models.py", "hse_api.py"):
            self.assertIn(name, doc)


if __name__ == "__main__":
    unittest.main()
