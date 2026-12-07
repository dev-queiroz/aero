import tempfile
import unittest
from pathlib import Path

import numpy as np

from aero_vo_eval import (
    angular_error_deg, camera_motion_from_poses, load_groundtruth,
    load_rgb_index, match_pose, rotation_error_deg, summarize_errors,
)


class VisualOdometryEvaluationTests(unittest.TestCase):
    def test_groundtruth_and_rgb_index_are_time_sorted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "rgb.txt").write_text("# test\n1.0 rgb/a.png\n2.0 rgb/b.png\n")
            (root / "groundtruth.txt").write_text(
                "# test\n1.0 0 0 0 0 0 0 1\n2.0 1 0 0 0 0 0 1\n")
            self.assertEqual(len(load_rgb_index(root / "rgb.txt")), 2)
            self.assertEqual(len(load_groundtruth(root / "groundtruth.txt")), 2)
            (root / "rgb.txt").write_text("2.0 rgb/b.png\n1.0 rgb/a.png\n")
            with self.assertRaisesRegex(ValueError, "increasing"):
                load_rgb_index(root / "rgb.txt")

    def test_pose_association_enforces_timestamp_tolerance(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gt.txt"
            path.write_text("1.0 0 0 0 0 0 0 1\n1.1 1 0 0 0 0 0 1\n")
            poses = load_groundtruth(path)
            self.assertIsNotNone(match_pose(poses, 1.006, 0.01))
            self.assertIsNone(match_pose(poses, 1.05, 0.01))

    def test_gt_relative_pose_uses_camera_two_translation_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gt.txt"
            path.write_text("1.0 0 0 0 0 0 0 1\n1.1 1 0 0 0 0 0 1\n")
            first, second = load_groundtruth(path)
            rotation, direction, baseline = camera_motion_from_poses(first, second)
            np.testing.assert_allclose(rotation, np.eye(3))
            np.testing.assert_allclose(direction, [-1, 0, 0])
            self.assertAlmostEqual(baseline, 1.0)
            self.assertAlmostEqual(angular_error_deg(direction, [-1, 0, 0]), 0.0)

    def test_groundtruth_rotation_is_camera_one_to_camera_two(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gt.txt"
            path.write_text("1.0 0 0 0 0 0 0 1\n"
                            "1.1 1 0 0 0 0 0.7071067812 0.7071067812\n")
            first, second = load_groundtruth(path)
            rotation, direction, _ = camera_motion_from_poses(first, second)
            np.testing.assert_allclose(rotation, [[0, 1, 0], [-1, 0, 0], [0, 0, 1]], atol=1e-8)
            np.testing.assert_allclose(direction, [0, 1, 0], atol=1e-8)
            self.assertAlmostEqual(rotation_error_deg(rotation, rotation), 0.0)

    def test_error_summary_rejects_empty_or_nonfinite_values(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            summarize_errors([])
        with self.assertRaisesRegex(ValueError, "finite"):
            summarize_errors([float("nan")])
        summary = summarize_errors([0, 10, 20])
        self.assertAlmostEqual(summary["median"], 10)
        self.assertAlmostEqual(summary["rmse"], (500 / 3) ** 0.5)


if __name__ == "__main__":
    unittest.main()
