import unittest

from aero_bottom_camera_eval import evaluate_bottom_camera


class BottomCameraEvalTests(unittest.TestCase):
    def test_synthetic_planar_profiles_report_metric_error_and_rejections(self):
        report = evaluate_bottom_camera(seed=23, profiles=("textured", "low_texture"))
        self.assertEqual(report["source"], "SIMULATED")
        self.assertFalse(report["physical_measurement"])
        self.assertGreater(report["cases"], 0)
        self.assertGreater(report["accepted"], 0)
        self.assertIn("median_position_error_m", report)
        self.assertIn("acceptance_rate", report)
        self.assertIn("low_texture", report["rejections"])


if __name__ == "__main__":
    unittest.main()
