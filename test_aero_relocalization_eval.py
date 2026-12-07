import unittest

from aero_relocalization_eval import evaluate_relocalization


class RelocalizationEvalTests(unittest.TestCase):
    def test_synthetic_place_trials_report_false_positives_and_negatives(self):
        report = evaluate_relocalization(seed=31, trials_per_class=3)
        self.assertEqual(report["source"], "SIMULATED")
        self.assertFalse(report["physical_measurement"])
        self.assertEqual(report["trials"], 6)
        self.assertIn("false_positive_rate", report)
        self.assertIn("false_negative_rate", report)
        self.assertEqual(report["confirmation"], "2_of_3")


if __name__ == "__main__":
    unittest.main()
