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
        self.assertTrue(all("obstacle_centers_m" in row and
                            "nominal_min_obstacle_clearance_m" in row for row in first["runs"]))
        self.assertEqual(first["summary"]["unexpected_collision"], 0)
        summary = first["summary"]
        self.assertEqual(summary["collision"], summary["expected_collision"])
        self.assertEqual(summary["communication_failures_observed"],
                         summary["communication_failsafe_landings"] +
                         summary["communication_failsafe_collisions"] +
                         summary["communication_failsafe_unresolved"])
        self.assertEqual(summary["communication_failures_injected"],
                         summary["communication_failures_observed"] +
                         summary["communication_failures_not_observed"])
        self.assertTrue(all("communication_failure_observed" in row and
                            "safe_landing" in row and "simulation_config" in row
                            for row in first["runs"]))


if __name__ == "__main__":
    unittest.main()
