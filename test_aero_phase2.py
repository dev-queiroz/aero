import math
import unittest

from aero_mission import CinematicPlanner, MODES
from aero_simulation import AdvancedSimulator, Obstacle, SimConfig, SimCommand
from aero_transport import LoopbackTransport, PhysicalTransport


class IntegratedSimulationTests(unittest.TestCase):
    def test_all_cinematic_modes_export_bounded_smooth_missions(self):
        planner = CinematicPlanner(max_speed_m_s=3.0)
        for mode in MODES:
            with self.subTest(mode=mode):
                mission = planner.plan(mode, target=(4, 2, 1.5), duration_s=3)
                self.assertGreaterEqual(len(mission.samples), 2)
                self.assertLessEqual(mission.max_speed, 3.0 + 1e-6)
                self.assertEqual(mission.export_dict()["mode"], mode)
                self.assertAlmostEqual(mission.samples[-1].time_s, mission.duration_s)
                self.assertGreaterEqual(mission.duration_s, mission.requested_duration_s)
                if mode == "orbit":
                    self.assertAlmostEqual(mission.samples[0].x, mission.samples[-1].x, places=3)
                    self.assertAlmostEqual(mission.samples[0].y, mission.samples[-1].y, places=3)

    def test_complete_hover_mission_and_abort_on_communication_failure(self):
        mission = CinematicPlanner().plan("hover", target=(0, 0, 1), duration_s=1)
        completed = AdvancedSimulator(SimConfig(dt=0.02)).execute(mission.samples)
        self.assertTrue(completed.completed)
        failed = AdvancedSimulator(SimConfig(dt=0.02, communication_failure_after_s=0.2)).execute(mission.samples)
        self.assertTrue(failed.communication_failed)
        self.assertFalse(failed.completed)

    def test_full_cinematic_mission_family_runs_to_completion(self):
        planner = CinematicPlanner(max_speed_m_s=2.0)
        for mode in MODES:
            with self.subTest(mode=mode):
                mission = planner.plan(mode, target=(0, 0, 1.5), duration_s=2, radius=1)
                config = SimConfig(dt=0.02, mass_kg=1.2, linear_drag=.18,
                                   gust_amplitude=.12, sensor_noise_std=.015,
                                   drift_m_s=.002, communication_latency_s=.04,
                                   packet_loss=.005,
                                   obstacles=(Obstacle((7, 5, 1.5), .8),), seed=41)
                result = AdvancedSimulator(config).execute(mission.samples)
                self.assertTrue(result.completed)

    def test_simulator_exposes_six_degree_of_freedom_state_and_battery(self):
        sim = AdvancedSimulator(SimConfig(seed=7, dt=0.02))
        state = sim.step(SimCommand(force=(0, 0, 2), torque=(0, 0, 0)))
        self.assertEqual(len(state.position), 3)
        self.assertEqual(len(state.orientation_rpy), 3)
        self.assertEqual(len(state.angular_velocity), 3)
        self.assertLess(state.battery, 1.0)
        self.assertEqual(state.source, "SIMULATED")

    def test_simulator_stops_and_reports_obstacle_intersection(self):
        mission = CinematicPlanner().plan("waypoint", target=(1.2, 0, 1.5), duration_s=3)
        config = SimConfig(dt=0.02, obstacles=(Obstacle((0.4, 0, 0.7), 0.35),))
        result = AdvancedSimulator(config).execute(mission.samples)
        self.assertFalse(result.completed)
        self.assertTrue(result.collision)
        self.assertLessEqual(math.dist(result.final_position, (0.4, 0, 0.7)), 0.35)

    def test_simulator_rejects_obstacle_collision_and_clamps_commands(self):
        sim = AdvancedSimulator(SimConfig(dt=0.1, max_force_n=2, obstacles=(Obstacle((0, 0, 0.35), 0.4),)))
        state = sim.step(SimCommand(force=(100, 0, 0), torque=(100, 0, 0)))
        self.assertTrue(state.collision)
        self.assertLessEqual(state.applied_force_norm, 2.0)

    def test_communication_loss_uses_simulated_controlled_landing(self):
        mission = CinematicPlanner().plan("hover", target=(0, 0, 1), duration_s=1)
        run = AdvancedSimulator(SimConfig(dt=0.02, communication_failure_after_s=0.2)).execute(
            mission.samples, max_steps=3000)
        self.assertTrue(run.communication_failed)
        self.assertFalse(run.completed)
        self.assertTrue(run.safe_landing)
        failsafe = [state for state in run.telemetry if state.failsafe_active]
        self.assertTrue(failsafe)
        self.assertAlmostEqual(run.final_position[2], 0.0, places=6)
        self.assertTrue(all(state.source == "SIMULATED" for state in failsafe))
        self.assertLessEqual(run.telemetry[-1].touchdown_speed_m_s, 0.35)

    def test_simulator_records_precontact_speed_before_ground_clamp(self):
        sim = AdvancedSimulator(SimConfig(dt=0.02))
        sim.position[2] = 0.005
        sim.velocity[2] = -1.0
        state = sim.step(SimCommand((0, 0, 0), (0, 0, 0)))
        self.assertEqual(state.position[2], 0.0)
        self.assertGreater(state.touchdown_speed_m_s, 1.0)

    def test_communication_failsafe_routes_to_an_obstacle_clear_landing_column(self):
        config = SimConfig(seed=89773878, dt=.02, mass_kg=.113, linear_drag=.018,
                           wind_acceleration=(-.03305521198819622, .006394407220280951, 0),
                           gust_amplitude=.09480464117753977, sensor_noise_std=.010250280894094908,
                           drift_m_s=.009250987382337773, communication_latency_s=.0676329050794391,
                           packet_loss=.04433939324956449, communication_failure_after_s=1.8963,
                           obstacles=(Obstacle((-.851, -.195, 1.5), .45),))
        mission = CinematicPlanner().plan("reveal", target=(0, 0, 1.5), duration_s=2.8876,
                                          radius=1.4338)
        run = AdvancedSimulator(config).execute(mission.samples, max_steps=1500)
        self.assertTrue(run.communication_failed)
        self.assertTrue(run.safe_landing)
        self.assertFalse(run.collision)
        self.assertEqual(run.final_position[2], 0.0)

    def test_default_mass_matches_documented_t6_mass_but_remains_simulated(self):
        self.assertAlmostEqual(SimConfig().mass_kg, 0.113)

    def test_loss_and_comms_failure_reduce_confidence_and_stop_progress(self):
        config = SimConfig(seed=2, dt=0.02, packet_loss=1.0, communication_failure_after_s=0.05)
        sim = AdvancedSimulator(config)
        samples = [sim.step(SimCommand(force=(1, 0, 0), torque=(0, 0, 0))) for _ in range(8)]
        self.assertTrue(any(sample.communication_failed for sample in samples))
        self.assertLess(samples[-1].confidence, 0.5)
        self.assertTrue(all(sample.source == "SIMULATED" for sample in samples))
        self.assertTrue(all(sample.failsafe_active for sample in samples if sample.communication_failed))

    def test_physical_transport_is_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            PhysicalTransport().send(b"motor")
        loopback = LoopbackTransport()
        self.assertEqual(loopback.send(b"test"), b"test")


if __name__ == "__main__":
    unittest.main()
