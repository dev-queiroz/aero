import unittest

from aero_path_planning import NoPathError, plan_around_obstacles, validate_path
from aero_simulation import Obstacle


class PathPlanningTests(unittest.TestCase):
    def test_astar_routes_around_inflated_obstacle_and_smooths_path(self):
        obstacle = Obstacle((1, 0, 1), .7)
        path = plan_around_obstacles((0, 0, 1), (2, 0, 1), (obstacle,),
                                     resolution=.25, clearance=.2)
        self.assertEqual(path[0], (0.0, 0.0, 1.0))
        self.assertEqual(path[-1], (2.0, 0.0, 1.0))
        self.assertTrue(validate_path(path, (obstacle,), clearance=.2, resolution=.25))
        self.assertGreater(max(max(abs(point[1]) for point in path),
                               max(abs(point[2] - 1) for point in path)), .4)

    def test_astar_reports_no_path_when_goal_is_inside_obstacle(self):
        with self.assertRaises(NoPathError):
            plan_around_obstacles((0, 0, 1), (2, 0, 1),
                                  (Obstacle((2, 0, 1), .8),), resolution=.2)

    def test_clear_route_is_direct(self):
        self.assertEqual(plan_around_obstacles((0, 0, 1), (2, 0, 1), (), resolution=.25),
                         ((0.0, 0.0, 1.0), (2.0, 0.0, 1.0)))


if __name__ == "__main__":
    unittest.main()
