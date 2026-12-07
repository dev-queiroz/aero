import unittest

from aero_voo import AltitudeEstimator, FlightSimulator, Route, Waypoint


class FlightSimulationTests(unittest.TestCase):
    def test_route_completes_in_3d_with_wind_correction(self):
        route = Route((Waypoint(0, 0, 1), Waypoint(8, 5, 3), Waypoint(12, 0, 2)))
        result = FlightSimulator(dt=0.05, wind=(1.2, -0.4, 0)).run(route)

        self.assertTrue(result.completed)
        self.assertGreater(max(point.z for point in result.positions), 2.5)
        self.assertLess(result.final_error, route.tolerance)
        self.assertGreater(result.wind_correction_count, 0)

    def test_route_rejects_altitude_outside_safety_envelope(self):
        with self.assertRaisesRegex(ValueError, "altitude"):
            Route((Waypoint(0, 0, 0),))

    def test_simulator_has_no_real_actuation_path(self):
        simulator = FlightSimulator()
        self.assertFalse(hasattr(simulator, "arm"))
        self.assertFalse(hasattr(simulator, "motor_command"))

    def test_altitude_estimator_fuses_barometer_and_vision_inputs(self):
        estimator = AltitudeEstimator(vision_weight=0.5)
        self.assertEqual(estimator.update(10, 12), 11)
        self.assertAlmostEqual(estimator.update(10, 12), 11)


if __name__ == "__main__":
    unittest.main()
