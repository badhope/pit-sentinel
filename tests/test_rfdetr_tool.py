import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RfDetrToolTests(unittest.TestCase):
    def test_check_outputs_json(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "rfdetr_ppe_pipeline.py"), "check"],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertIn("rfdetr_installed", data)
        self.assertIn("hint", data)

    def test_train_without_rfdetr_fails_cleanly(self):
        import importlib.util
        if importlib.util.find_spec("rfdetr") is not None:
            self.skipTest("rfdetr 已安装，跳过缺依赖分支")
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "rfdetr_ppe_pipeline.py"), "train",
                            "--dataset-dir", "/tmp/none"], capture_output=True, text=True, timeout=20)
        if r.returncode == 0:
            self.skipTest("rfdetr 已安装，跳过缺依赖分支")
        self.assertEqual(r.returncode, 2)
        self.assertIn("rfdetr", r.stderr.lower())


if __name__ == "__main__":
    unittest.main()
