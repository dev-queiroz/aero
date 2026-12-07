import tempfile
import unittest
from pathlib import Path

import numpy as np

from aero_control import ControlRuntime, MissionRepository, SyntheticVideoRecorder
from aero_perception import PerceptionPipeline, TemporalDetectionTracker
from aero_simulation import Obstacle, SimConfig


class TestDetector:
    def detect(self, frame):
        return [((20, 10, 40, 30), "person", 0.9)]


class ControlCoreTests(unittest.TestCase):
    def test_detection_tracks_require_two_observations_in_a_three_frame_window(self):
        tracker = TemporalDetectionTracker()
        box = (10, 10, 30, 30)
        self.assertEqual(tracker.update([(box, "person", .8)]), {})
        first = tracker.update([(box, "person", .8)])
        self.assertEqual(len(first), 1)
        self.assertEqual(tracker.update([]), {})
        again = tracker.update([(box, "person", .7)])
        self.assertEqual(list(again), list(first))

    def test_dynamic_obstacle_route_is_replanned_inside_simulator(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = ControlRuntime(SimConfig(dt=.02, seed=13), data_dir=folder)
            requested = []

            def obstacle_provider(time_s, current, goal):
                requested.append((time_s, current, goal))
                center = (.65, 0, .8) if len(requested) == 1 else (.8, -.2, .7)
                return (Obstacle(center, .2),)

            result = runtime.execute_replanned(((1.3, 0, .8),), obstacle_provider=obstacle_provider,
                                               clearance=.1)
            self.assertTrue(result.completed)
            self.assertEqual(result.source, "SIMULATED")
            self.assertGreaterEqual(result.replan_count, 1)
            self.assertGreater(len(requested), 1)
            self.assertTrue(all(len(path) >= 2 for path in result.planned_paths))

    def test_mission_persistence_and_execution_are_explicitly_simulated(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = ControlRuntime(data_dir=folder)
            mission = runtime.plan("hover", (0, 0, 1), duration_s=0.5)
            result = runtime.execute(mission)
            self.assertTrue(result.completed)
            records = MissionRepository(runtime.missions.path).load()
            self.assertEqual(records[0]["source"], "SIMULATED_PLAN")
            self.assertTrue(all(item["source"] == "SIMULATED" for item in runtime.events.events))

    def test_physical_mode_cannot_be_enabled(self):
        runtime = ControlRuntime()
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            runtime.set_mode("PHYSICAL")

    def test_simulation_config_and_emergency_latch_are_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = ControlRuntime(data_dir=folder)
            runtime.configure_simulation(SimConfig(gust_amplitude=.2, seed=9))
            self.assertEqual(runtime.simulator.config.gust_amplitude, .2)
            hold = runtime.run_assisted("hold", duration_s=1,
                                        visual_dropout=(.2, .6))
            self.assertTrue(hold.completed)
            self.assertGreater(hold.invalid_visual_steps, 0)
            stopped = runtime.emergency_stop()
            self.assertEqual(stopped.source, "SIMULATED")
            with self.assertRaisesRegex(RuntimeError, "emergency"):
                runtime.begin_mission()
            state = runtime.tick()
            self.assertEqual(state.applied_force_norm, 0)

    def test_perception_tracks_and_selects_only_offline_source(self):
        pipeline = PerceptionPipeline(detector=TestDetector())
        frame = np.zeros((80, 100, 3), dtype=np.uint8)
        pipeline.process(frame, source="SIMULATED")
        first = pipeline.process(frame, source="SIMULATED")
        pipeline.select_track(first.detections[0]["track_id"])
        second = pipeline.process(frame, source="RECORDED")
        self.assertEqual(second.selected_track_id, first.detections[0]["track_id"])
        self.assertGreater(second.fps, 0)
        self.assertGreaterEqual(second.latency_ms, 0)
        self.assertEqual(second.source, "RECORDED")
        self.assertEqual(second.detections[0]["score_semantics"],
                         "uncalibrated_model_ranking_score")
        with self.assertRaisesRegex(ValueError, "simulated, recorded"):
            pipeline.process(frame, source="LIVE")

    def test_synthetic_video_recording_writes_and_closes_local_file(self):
        import cv2
        with tempfile.TemporaryDirectory() as folder:
            frame = np.zeros((64, 96, 3), dtype=np.uint8)
            recorder = SyntheticVideoRecorder(fps=5)
            path = recorder.start(f"{folder}/sample.mp4", frame)
            recorder.write(frame)
            recorder.write(frame)
            self.assertEqual(recorder.stop(), path)
            self.assertEqual(recorder.frames, 2)
            self.assertTrue(path.exists())
            cap = cv2.VideoCapture(str(path))
            self.assertTrue(cap.isOpened())
            ok, decoded = cap.read()
            cap.release()
            self.assertTrue(ok)
            self.assertEqual(decoded.shape[:2], (64, 96))

    @unittest.skipUnless((Path(__file__).parent / "modelos" /
                          "object_detection_yolox_2022nov_int8bq.onnx").is_file(),
                         "optional OpenCV Zoo weights are not installed")
    def test_open_model_runs_cpu_inference_on_synthetic_frame(self):
        from studio_visao import Yolox
        model = Yolox()
        self.assertEqual(model.size, 640)
        detections = model.detect(np.zeros((180, 320, 3), dtype=np.uint8))
        self.assertEqual(detections, [])


if __name__ == "__main__":
    unittest.main()
