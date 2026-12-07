import unittest

from aero_flight_intelligence import AdaptivePID, FlightIntelligence
from aero_simulation import AdvancedSimulator, SimCommand, SimConfig


class FlightIntelligenceTests(unittest.TestCase):
    def test_adaptive_pid_is_bounded_and_reduces_gain_when_visual_reference_is_lost(self):
        controller = AdaptivePID(max_correction_n=6.0)
        trusted = controller.update((2, 0, 1), (0, 0, 1), (0, 0, 0), 0.02, 1.0)
        uncertain = controller.update((2, 0, 1), (0, 0, 1), (0, 0, 0), 0.02, 0.0)
        self.assertLessEqual(sum(x*x for x in trusted) ** .5, 6.0 + 1e-9)
        self.assertLess(sum(x*x for x in uncertain) ** .5, sum(x*x for x in trusted) ** .5)

    def test_hold_with_gust_and_visual_dropout_stays_bounded(self):
        sim = AdvancedSimulator(SimConfig(seed=17, gust_amplitude=.18,
                                          sensor_noise_std=.015, drift_m_s=.002))
        intelligence = FlightIntelligence(sim)
        report = intelligence.hold((0, 0, 1), duration_s=6.0,
                                   visual_dropout=(2.0, 4.0))
        self.assertEqual(report.source, "SIMULATED")
        self.assertGreater(report.invalid_visual_steps, 0)
        self.assertTrue(report.completed)
        self.assertLess(report.max_position_error_m, 1.25)
        self.assertGreater(report.min_estimate_confidence, 0)

    def test_return_home_and_land_are_simulated(self):
        sim = AdvancedSimulator(SimConfig(seed=3, gust_amplitude=.06))
        sim.position[:] = [2.5, -1.4, 1.8]
        intelligence = FlightIntelligence(sim)
        home = intelligence.return_home(max_duration_s=12)
        self.assertTrue(home.completed)
        self.assertLess(sum(x*x for x in home.final_position[:2]) ** .5, .35)
        landing = intelligence.land(max_duration_s=10)
        self.assertTrue(landing.completed)
        self.assertLessEqual(landing.final_position[2], .12)

    def test_emergency_stop_clears_command_queue_and_never_uses_transport(self):
        sim = AdvancedSimulator(SimConfig(communication_latency_s=.3))
        intelligence = FlightIntelligence(sim)
        report = intelligence.emergency_stop()
        self.assertEqual(report.source, "SIMULATED")
        self.assertEqual(sim.queue, [])
        self.assertEqual(tuple(sim.last_command.force), (0.0, 0.0, 0.0))
        rejected = sim.step(SimCommand((0, 0, 18), (0, 0, 0)))
        self.assertEqual(rejected.applied_force_norm, 0.0)
        with self.assertRaises(RuntimeError):
            intelligence.hold((0, 0, 1), duration_s=1)


if __name__ == "__main__":
    unittest.main()
