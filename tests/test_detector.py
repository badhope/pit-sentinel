import unittest
from pathlib import Path

from pitsentinel.detector import ExcavatorRFDetector, read_image

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "excavator_cc0.jpg"
EXC_MODEL = ROOT / "models" / "excavator_rfdetr_nano.onnx"


@unittest.skipUnless(EXC_MODEL.exists() and SAMPLE.exists(), "excavator model/sample not downloaded")
class ExcavatorDetectorTests(unittest.TestCase):
    def test_excavator_parts_merge_to_machinery(self):
        det = ExcavatorRFDetector(EXC_MODEL, conf_threshold=0.35)
        results = det.infer(read_image(SAMPLE))
        machinery = [d for d in results if d.label == "machinery"]
        self.assertGreaterEqual(len(machinery), 1)
        self.assertEqual(machinery[0].raw_class, "excavator")
        self.assertGreater(machinery[0].confidence, 0.8)
        x1, y1, x2, y2 = machinery[0].bbox
        self.assertTrue(x2 > x1 and y2 > y1)


if __name__ == "__main__":
    unittest.main()