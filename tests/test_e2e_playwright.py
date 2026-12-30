"""Playwright 端到端冒烟：真实 uvicorn + 真实页面 + 临时视频摄像头启停（可选）。

默认跳过；设 PITSENTINEL_E2E=1 且本机存在 models/yolox_s.onnx 时运行：
  PITSENTINEL_E2E=1 python3 -m pytest tests/test_e2e_playwright.py -q
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "excavator_cc0.jpg"
MODEL = Path(os.environ.get("PITSENTINEL_E2E_MODEL", str(ROOT / "models" / "yolox_s.onnx")))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    return False


@unittest.skipUnless(os.environ.get("PITSENTINEL_E2E") == "1", "set PITSENTINEL_E2E=1 to run browser E2E")
@unittest.skipUnless(MODEL.exists() and SAMPLE.exists(), "ONNX model/sample not available for E2E")
class FrontendE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"playwright not installed: {exc}")
        import cv2
        from playwright.sync_api import sync_playwright

        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        cls.video = tmp / "e2e_sample.avi"
        img = cv2.imread(str(SAMPLE))
        if img is None:
            raise unittest.SkipTest("cannot read sample image")
        img = cv2.resize(img, (640, 480))
        writer = cv2.VideoWriter(str(cls.video), cv2.VideoWriter_fourcc(*"MJPG"), 12, (640, 480))
        for _ in range(60):
            writer.write(img)
        writer.release()
        cls.port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        env = {
            **os.environ,
            "PITSENTINEL_DB": str(tmp / "e2e.db"),
            "PITSENTINEL_DATA_DIR": str(tmp / "data"),
            "PITSENTINEL_RESTORE_CAMERAS": "0",
            "PITSENTINEL_PERSON_MODEL": str(MODEL),
        }
        env.pop("PITSENTINEL_PPE_MODEL", None)
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(cls.port)],
            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if not _wait_http(f"{cls.base_url}/api/health"):
            cls.proc.kill()
            cls.proc.wait(timeout=5)
            raise RuntimeError("uvicorn E2E server did not start")
        cls._playwright = sync_playwright().start()
        chromium = "/usr/local/bin/chromium"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"]}
        if Path(chromium).exists():
            launch_kwargs["executable_path"] = chromium
        cls.browser = cls._playwright.chromium.launch(**launch_kwargs)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            cls._playwright.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            cls.proc.terminate()
            cls.proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            cls.proc.kill()
        try:
            cls._tmp.cleanup()
        except Exception:  # noqa: BLE001
            pass

    def test_camera_form_start_stream_screenshot_stop(self):
        page = self.browser.new_page(viewport={"width": 1440, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            page.goto(self.base_url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_selector('.nav [data-view-btn="cameras"]', timeout=15000)
            # R-14：默认简洁视图，可一键切完整视图再切回
            self.assertEqual(page.evaluate("() => document.documentElement.dataset.density"), "simple")
            self.assertEqual(page.inner_text("#densityBtn"), "简洁视图")
            page.click("#densityBtn")
            self.assertEqual(page.evaluate("() => document.documentElement.dataset.density"), "comfortable")
            self.assertEqual(page.inner_text("#densityBtn"), "完整视图")
            page.click("#densityBtn")
            self.assertEqual(page.evaluate("() => document.documentElement.dataset.density"), "simple")
            page.click('.nav [data-view-btn="cameras"]')
            page.wait_for_timeout(500)
            self.assertFalse(page.eval_on_selector("#liveCamStartBtn", "e => e.disabled"))
            page.fill("#liveCamId", "CAM-E2E")
            page.fill("#liveCamName", "E2E 冒烟")
            page.select_option("#liveCamType", "file")
            page.fill("#liveCamUri", str(self.video))
            page.fill("#liveCamEvery", "3")
            page.click("#liveCamStartBtn")
            page.wait_for_function(
                "() => { const i = document.querySelector('#liveCamImg'); return i && !i.hidden && i.naturalWidth > 0; }",
                timeout=25000,
            )
            self.assertIn("后端已连接", page.inner_text("#liveCamTag"))
            self.assertIn("CAM-E2E", page.inner_text("#liveCamList"))
            counters = page.inner_text("#liveCamCounters")
            self.assertIn("检测框", counters)
            shot = Path(self._tmp.name) / "e2e_live.png"
            page.screenshot(path=str(shot))
            self.assertGreater(shot.stat().st_size, 5000)
            page.click("#liveCamStopBtn")
            page.wait_for_timeout(600)
            self.assertEqual(errors, [], f"page error: {errors}")
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main()
