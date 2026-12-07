import unittest

from aero_ui_benchmark import summarize_timestamps


class UIBenchmarkTests(unittest.TestCase):
    def test_reports_observed_rate_and_intervals(self):
        report = summarize_timestamps([0, .04, .08, .12], .16)
        self.assertEqual(report["frames"], 4)
        self.assertEqual(report["observed_fps"], 25)
        self.assertAlmostEqual(report["interval_median_ms"], 40)
        self.assertAlmostEqual(report["interval_p95_ms"], 40)

    def test_requires_observed_frames(self):
        with self.assertRaises(ValueError):
            summarize_timestamps([], 1)


if __name__ == "__main__":
    unittest.main()
