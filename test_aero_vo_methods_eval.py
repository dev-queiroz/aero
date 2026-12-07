import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from aero_vo_methods_eval import evaluate


class VisualMethodEvaluationTests(unittest.TestCase):
    def test_report_keeps_acceptance_error_and_latency_together(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "rgb").mkdir()
            image = np.zeros((240, 320), np.uint8)
            rng = np.random.default_rng(2)
            for x, y in rng.integers([8, 8], [312, 232], size=(120, 2)):
                cv2.circle(image, (int(x), int(y)), 2, 220, -1)
            cv2.imwrite(str(root / "rgb" / "a.png"), image)
            cv2.imwrite(str(root / "rgb" / "b.png"),
                        cv2.warpAffine(image, np.float32([[1, 0, 10], [0, 1, 2]]), (320, 240)))
            (root / "rgb.txt").write_text("# timestamp filename\n0.0 rgb/a.png\n0.1 rgb/b.png\n")
            (root / "groundtruth.txt").write_text(
                "# timestamp tx ty tz qx qy qz qw\n"
                "0.0 0 0 0 0 0 0 1\n0.1 0.1 0 0 0 0 0 1\n")
            report = evaluate(root, stride=1, max_pairs=1, min_parallax_px=24,
                              min_baseline_m=.05, split_role="training")
            self.assertEqual(report["split_role"], "training")
            self.assertEqual(report["camera_fps_resampled"], 22)
            adaptive = report["models"]["adaptive_essential"]
            self.assertEqual(adaptive["pairs"], 1)
            self.assertIn("acceptance_rate", adaptive)
            self.assertIn("latency_p95_ms", adaptive)
            self.assertIn("direction_error_deg", adaptive)
            self.assertIn("evaluation_cpu_percent_total", report)


if __name__ == "__main__":
    unittest.main()
