import unittest

import cv2
import numpy as np

from aero_visual_odometry import CameraCalibration, VisualOdometry


class VisualOdometryTests(unittest.TestCase):
    def test_default_odometry_does_not_report_planar_homography_as_translation(self):
        rng = np.random.default_rng(14)
        image = np.zeros((240, 320), np.uint8)
        for x, y in rng.integers([8, 8], [312, 232], size=(220, 2)):
            cv2.circle(image, (int(x), int(y)), 2, 220, -1)
        moved = cv2.warpAffine(image, np.float32([[1, 0, 4], [0, 1, -2]]), (320, 240))
        calibration = CameraCalibration(np.array([[280., 0, 160], [0, 280., 120], [0, 0, 1]]),
                                        np.zeros((5, 1)), (320, 240))
        result = VisualOdometry(calibration).estimate(image, moved)
        self.assertFalse(result.valid)
        self.assertIn(result.reason, {"homography_translation_ambiguous",
                                      "rotation_only_or_near_rotation"})
    def test_singleton_knn_match_is_rejected_without_unpacking_error(self):
        class OneDescriptor:
            def detectAndCompute(self, frame, mask):
                return [cv2.KeyPoint(10., 10., 1.)], np.zeros((1, 32), np.uint8)

        calibration = CameraCalibration(np.array([[300., 0, 160], [0, 300, 120], [0, 0, 1]]),
                                        np.zeros((5, 1)), (320, 240))
        estimator = VisualOdometry(calibration, method="orb")
        estimator.orb = OneDescriptor()
        frame = np.zeros((240, 320), dtype=np.uint8)
        result = estimator.estimate(frame, frame)
        self.assertFalse(result.valid)
        self.assertEqual(result.reason, "insufficient_matches")

    def test_blank_images_are_rejected_as_low_confidence(self):
        calibration = CameraCalibration(np.array([[300., 0, 160], [0, 300, 120], [0, 0, 1]]),
                                        np.zeros((5, 1)), (320, 240))
        result = VisualOdometry(calibration).estimate(np.zeros((240, 320), np.uint8),
                                                      np.zeros((240, 320), np.uint8))
        self.assertFalse(result.valid)
        self.assertLess(result.confidence, 0.2)
        self.assertFalse(result.scale_metric)
        self.assertEqual(result.source, "RECORDED")

    def test_calibration_rejects_bad_intrinsics(self):
        with self.assertRaisesRegex(ValueError, "intrinsic"):
            CameraCalibration(np.zeros((3, 3)), np.zeros((5, 1)), (320, 240))

    def test_optical_flow_tracks_synthetic_pixel_shift(self):
        image = np.zeros((180, 240), dtype=np.uint8)
        rng = np.random.default_rng(7)
        for x, y in rng.integers([10, 10], [230, 170], size=(120, 2)):
            cv2.circle(image, (int(x), int(y)), 2, 255, -1)
        moved = np.roll(image, 4, axis=1)
        calibration = CameraCalibration(np.array([[300., 0, 120], [0, 300, 90], [0, 0, 1]]),
                                        np.zeros((5, 1)), (240, 180))
        result = VisualOdometry(calibration).optical_flow(image, moved)
        self.assertTrue(result.valid)
        self.assertAlmostEqual(result.displacement_px[0], 4, delta=0.5)
        self.assertGreater(result.confidence, 0.5)

    def test_visual_odometry_cannot_receive_live_frames(self):
        calibration = CameraCalibration(np.array([[300., 0, 160], [0, 300, 120], [0, 0, 1]]),
                                        np.zeros((5, 1)), (320, 240))
        estimator = VisualOdometry(calibration)
        frame = np.zeros((240, 320), dtype=np.uint8)
        with self.assertRaisesRegex(ValueError, "simulated or recorded"):
            estimator.estimate(frame, frame, source="LIVE")


if __name__ == "__main__":
    unittest.main()
