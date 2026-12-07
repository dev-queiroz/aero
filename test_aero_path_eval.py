import unittest

from aero_path_eval import evaluate_random_routes


class PathEvaluationTests(unittest.TestCase):
    def test_random_route_evaluation_is_reproducible_and_validates_paths(self):
        first = evaluate_random_routes(count=12, seed=81)
        second = evaluate_random_routes(count=12, seed=81)
        self.assertEqual(first["valid_paths"], 12)
        self.assertEqual(first["invalid_paths"], 0)
        self.assertEqual(first["no_path"], 0)
        self.assertEqual(first["mean_waypoints"], second["mean_waypoints"])
        self.assertEqual(first["mean_path_length_m"], second["mean_path_length_m"])
        self.assertGreater(first["wall_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
