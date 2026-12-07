import unittest

import cv2
import numpy as np

from aero_vo_methods import available_methods, estimate_pair, estimate_adaptive
from aero_visual_odometry import CameraCalibration


def random_texture(seed=1, shape=(240, 320)):
    rng = np.random.default_rng(seed)
    image = np.zeros(shape, dtype=np.uint8)
    for x, y in rng.integers([8, 8], [shape[1] - 8, shape[0] - 8], size=(220, 2)):
        cv2.circle(image, (int(x), int(y)), 2, int(rng.integers(80, 255)), -1)
    return image


def calib():
    return CameraCalibration(np.array([[280., 0, 160], [0, 280., 120], [0, 0, 1]]),
                             np.zeros((5, 1)), (320, 240))


class VisualMethodTests(unittest.TestCase):
    def test_all_available_matchers_return_coverage_and_quality_metrics(self):
        first = random_texture()
        transform = np.float32([[1, 0, 5], [0, 1, 2]])
        second = cv2.warpAffine(first, transform, (320, 240))
        for method in available_methods():
            result = estimate_pair(first, second, calib(), method, "essential")
            self.assertEqual(result.method, method)
            self.assertGreater(result.matches, 0)
            self.assertGreaterEqual(result.inlier_ratio, 0)
            self.assertGreaterEqual(result.spatial_coverage, 0)
            self.assertGreater(result.latency_ms, 0)

    def test_blank_or_low_texture_pair_is_rejected_with_reason(self):
        blank = np.zeros((240, 320), np.uint8)
        result = estimate_pair(blank, blank, calib(), "orb", "essential")
        self.assertFalse(result.accepted)
        self.assertIn(result.reason, {"low_texture", "insufficient_matches"})
        self.assertFalse(result.translation_valid)

    def test_identical_textured_frames_reject_degenerate_motion_without_exception(self):
        first = random_texture()
        result = estimate_pair(first, first.copy(), calib(), "orb", "essential")
        self.assertFalse(result.translation_valid)
        self.assertIn(result.reason, {"essential_ransac_failed", "degenerate_geometry",
                                      "low_geometric_support", "rotation_only_or_near_rotation"})

    def test_homography_fit_never_claims_translation_or_metric_scale(self):
        first = random_texture()
        second = cv2.warpAffine(first, np.float32([[1, 0, 4], [0, 1, -2]]), (320, 240))
        result = estimate_pair(first, second, calib(), "orb", "homography")
        self.assertTrue(result.accepted)
        self.assertFalse(result.translation_valid)
        self.assertFalse(result.scale_metric)
        self.assertEqual(result.reason, "homography_translation_ambiguous")

    def test_rotation_only_homography_is_not_accepted_as_translation(self):
        first = random_texture()
        camera = calib().intrinsic
        rotation, _ = cv2.Rodrigues(np.array([.06, -.08, .03]))
        homography = camera @ rotation @ np.linalg.inv(camera)
        second = cv2.warpPerspective(first, homography, (320, 240))
        result = estimate_pair(first, second, calib(), "lk", "essential")
        self.assertFalse(result.translation_valid)
        self.assertEqual(result.reason, "rotation_only_or_near_rotation")

    def test_adaptive_method_rejects_blank_and_uses_low_latency_tracker_on_texture(self):
        blank = np.zeros((240, 320), np.uint8)
        self.assertFalse(estimate_adaptive(blank, blank, calib()).accepted)
        first = random_texture()
        second = cv2.warpAffine(first, np.float32([[1, 0, 3], [0, 1, 1]]), (320, 240))
        result = estimate_adaptive(first, second, calib())
        self.assertIn(result.method, available_methods())
        self.assertGreater(result.matches, 0)
        self.assertIn(result.selection_reason,
                      {"lk_quality", "descriptor_fallback", "geometry_degenerate"})
        if result.selection_reason == "geometry_degenerate":
            self.assertFalse(result.translation_valid)


if __name__ == "__main__":
    unittest.main()
