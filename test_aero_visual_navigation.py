import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from aero_visual_navigation import (IncrementalVisualMapper, VisualAssistAdvisor,
                                    bottom_camera_displacement, triangulate_relative)
from aero_visual_odometry import CameraCalibration, MotionEstimate


def calibration(size=(320, 240)):
    width, height = size
    return CameraCalibration(np.array([[300., 0, width / 2],
                                       [0, 300., height / 2], [0, 0, 1]]),
                             np.zeros((5, 1)), size)


class FixedOdometry:
    def __init__(self, estimates):
        self.estimates = iter(estimates)

    def estimate(self, old, new, source="RECORDED"):
        return next(self.estimates)


class VisualNavigationTests(unittest.TestCase):
    def test_mapper_accumulates_relative_pose_and_exports_scale_semantics(self):
        step = MotionEstimate(True, (0, 0, 0), (1, 0, 0), 30, 40, .8)
        mapper = IncrementalVisualMapper(FixedOdometry([step, step]), keyframe_distance=0.1)
        blank = np.zeros((240, 320), np.uint8)
        mapper.process(blank, 0.0)
        mapper.process(blank, 0.1)
        result = mapper.process(blank, 0.2)
        self.assertEqual(result.pose, (-2.0, 0.0, 0.0))
        self.assertEqual(len(mapper.keyframes), 3)
        self.assertFalse(mapper.scale_metric)
        exported = mapper.export_dict()
        self.assertEqual(exported["source"], "RECORDED")
        self.assertEqual(exported["scale"], "unknown")
        with tempfile.TemporaryDirectory() as folder:
            path = mapper.export(Path(folder) / "map.json")
            self.assertEqual(json.loads(path.read_text())["trajectory"][-1]["pose"], [-2, 0, 0])

    def test_mapper_marks_visual_dropout_and_recovers_reference(self):
        lost = MotionEstimate(False, (0, 0, 0), (0, 0, 0), 0, 0, 0, reason="insufficient_features")
        recovered = MotionEstimate(True, (0, 0, 0), (0, 1, 0), 24, 30, .7)
        mapper = IncrementalVisualMapper(FixedOdometry([lost, recovered]))
        blank = np.zeros((240, 320), np.uint8)
        mapper.process(blank, 0.0)
        outage = mapper.process(blank, 0.1)
        self.assertEqual(outage.reason, "insufficient_features")
        self.assertEqual(outage.confidence, 0)
        regained = mapper.process(blank, 0.2)
        self.assertTrue(regained.reference_recovered)
        self.assertEqual(regained.pose, (0.0, -1.0, 0.0))

    def test_keyframe_memory_remains_bounded_for_long_sequences(self):
        step = MotionEstimate(True, (0, 0, 0), (1, 0, 0), 30, 40, .8)
        mapper = IncrementalVisualMapper(FixedOdometry([step] * 29),
                                         keyframe_distance=.1, max_keyframes=4)
        image = np.zeros((120, 160), np.uint8)
        for frame in range(30):
            mapper.process(image, frame / 30)
        self.assertLessEqual(len(mapper.keyframes), 4)
        self.assertEqual(len(mapper.trajectory), 30)

    def test_return_to_keyframe_recognizes_place_and_corrects_relative_drift(self):
        step = MotionEstimate(True, (0, 0, 0), (1, 0, 0), 30, 40, .8)
        mapper = IncrementalVisualMapper(FixedOdometry([step] * 10),
                                         place_min_inliers=12, place_min_frame_gap=10)
        rng = np.random.default_rng(40)
        image = np.zeros((240, 320), np.uint8)
        for x, y in rng.integers([12, 12], [308, 228], size=(180, 2)):
            cv2.circle(image, (int(x), int(y)), 2, 255, -1)
        mapper.process(image, 0.0)
        for frame in range(1, 10):
            mapper.process(image, frame / 10)
        closure = mapper.process(image, 1.0)
        self.assertEqual(closure.relocalized_to, 0)
        self.assertGreater(np.linalg.norm(closure.drift_correction), 0)
        self.assertEqual(closure.pose, mapper.keyframes[0]["pose"])

    def test_ambiguous_repeated_scene_does_not_snap_to_an_arbitrary_keyframe(self):
        step = MotionEstimate(True, (0, 0, 0), (1, 0, 0), 30, 40, .8)
        mapper = IncrementalVisualMapper(FixedOdometry([step] * 20),
                                         place_min_inliers=12, place_min_frame_gap=10)
        rng = np.random.default_rng(40)
        image = np.zeros((240, 320), np.uint8)
        for x, y in rng.integers([12, 12], [308, 228], size=(180, 2)):
            cv2.circle(image, (int(x), int(y)), 2, 255, -1)
        samples = [mapper.process(image, frame / 10) for frame in range(21)]
        self.assertEqual(samples[10].relocalized_to, 0)
        self.assertIsNone(samples[20].relocalized_to)

    def test_bottom_camera_displacement_is_metric_only_with_known_height(self):
        flow = (10.0, -5.0)
        unknown = bottom_camera_displacement(flow, fx=200, fy=200)
        self.assertFalse(unknown.scale_metric)
        measured = bottom_camera_displacement(flow, fx=200, fy=200, height_m=2.0)
        self.assertTrue(measured.scale_metric)
        self.assertAlmostEqual(measured.dx_m, -0.1)
        self.assertAlmostEqual(measured.dy_m, 0.05)

    def test_marker_translation_triangulates_in_arbitrary_scale(self):
        points = np.array([[x, y, z] for z in (4., 5., 6.)
                           for x, y in ((-.5, -.3), (.4, -.2), (-.3, .5), (.5, .4))])
        k = calibration().intrinsic
        first = cv2.projectPoints(points, np.zeros(3), np.zeros(3), k, np.zeros(5))[0].reshape(-1, 2)
        second = cv2.projectPoints(points, np.zeros(3), np.array([-.4, 0, 0.]), k,
                                   np.zeros(5))[0].reshape(-1, 2)
        result = triangulate_relative(first, second, k, min_points=8)
        self.assertTrue(result.valid)
        self.assertGreater(result.points.shape[0], 8)
        self.assertFalse(result.scale_metric)

    def test_assist_advisor_only_suggests_and_rejects_low_confidence(self):
        advisor = VisualAssistAdvisor(min_confidence=.6)
        self.assertIsNone(advisor.suggest((2, -1), .2))
        suggestion = advisor.suggest((2, -1), .9)
        self.assertEqual(suggestion["action"], "suggest_only")
        self.assertEqual(suggestion["correction_px"], (-2, 1))


if __name__ == "__main__":
    unittest.main()
