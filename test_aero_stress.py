import unittest

from aero_stress import run_stress


class StressTests(unittest.TestCase):
    def test_randomized_runs_are_seeded_and_account_for_all_outcomes(self):
        first = run_stress(count=20, seed=99)
        second = run_stress(count=20, seed=99)
        self.assertEqual(first["summary"], second["summary"])
        self.assertEqual(first["runs"], second["runs"])
        self.assertEqual(len(first["runs"]), 20)
        self.assertEqual(first["summary"]["attempted"], 20)
        self.assertEqual(sum(first["summary"][key] for key in
                             ("completed", "collision", "communication_failure", "incomplete")), 20)
        self.assertTrue(all(row["source"] == "SIMULATED" for row in first["runs"]))


if __name__ == "__main__":
    unittest.main()
