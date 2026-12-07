import unittest

import cv2
import numpy as np

from aero_visual_odometry import CameraCalibration, VisualOdometry


class VisualOdometryTests(unittest.TestCase):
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
