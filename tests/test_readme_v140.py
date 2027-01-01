"""v1.40.0 README 品牌化、多语言与公开数据评估文档门禁。"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READMES = ["README.md", "README.en.md", "README.ja.md", "README.es.md"]


class ReadmeV140Tests(unittest.TestCase):
    def test_multilingual_readmes_and_brand_assets_exist(self):
        for name in READMES:
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("docs/assets/brand/banner.svg", text, name)
            self.assertIn("docs/assets/brand/demo.gif", text, name)
            self.assertIn("v1.40.1", text, name)
            # 语言切换必须链接到其余三种 README（当前语言无需自链接）
            for target in READMES:
                if target != name:
                    self.assertIn(target, text, f"{name} 缺少语言切换 {target}")
        for asset in ["docs/assets/brand/banner.svg", "docs/assets/brand/banner.png",
                      "docs/assets/brand/logo.svg", "docs/assets/brand/demo.gif"]:
            p = ROOT / asset
            self.assertTrue(p.exists(), asset)
            self.assertGreater(p.stat().st_size, 300, asset)
        self.assertGreater((ROOT / "docs/assets/brand/demo.gif").stat().st_size, 100_000)

    def test_local_markdown_images_resolve(self):
        pat = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
        for name in READMES:
            text = (ROOT / name).read_text(encoding="utf-8")
            links = pat.findall(text)
            self.assertTrue(links, name)
            for link in links:
                if link.startswith(("http://", "https://", "data:")):
                    continue
                self.assertTrue((ROOT / link).exists(), f"{name}: 裂图 {link}")
        zh = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("254 项", zh)
        self.assertNotIn("217 项", zh)
        self.assertNotIn("233 passed", zh)
        self.assertNotIn("244 项", zh)
        # v1.40.0 公开数据评估与监管上报文档入口可追溯
        for doc in ["docs/V1.40-EVAL-REGULATORY-PLAN.md", "docs/FIRE_SMOKE_PUBLIC_EVAL.md",
                    "docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md"]:
            self.assertTrue((ROOT / doc).exists(), doc)
        self.assertIn("V1.40-EVAL-REGULATORY-PLAN.md", zh)
        self.assertIn("监管上报", zh)


    def test_no_private_cloud_links_or_internal_agent_paths(self):
        """公开仓库不得包含个人云空间对象直链或内部 Agent 工作区路径。"""
        import subprocess
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
        banned = ("media." + "doubao.com", "/home/user/" + ".doubao/" + "agent_mode",
                  ".skills/" + "html/" + "scripts/shot.py")
        hits = []
        for name in files:
            p = ROOT / name
            if not p.is_file() or p.stat().st_size > 800_000 or p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".db", ".onnx", ".glb"}:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for token in banned:
                if token in text:
                    hits.append(f"{name}: {token}")
        self.assertEqual(hits, [], f"发现隐私/内部路径残留：{hits}")


if __name__ == "__main__":
    unittest.main()
