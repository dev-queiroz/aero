import unittest

import cv2
import numpy as np

from aero_visual_markers import VisualMarkerDetector
from aero_visual_odometry import CameraCalibration


class VisualMarkerTests(unittest.TestCase):
    def test_aruco_family_detects_known_marker_and_metric_height(self):
        if not hasattr(cv2, "aruco"):
            self.skipTest("OpenCV build has no aruco module")
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
        marker = cv2.aruco.generateImageMarker(dictionary, 7, 240)
        image = np.full((480, 640), 255, np.uint8)
        image[120:360, 200:440] = marker
        calibration = CameraCalibration(np.array([[600., 0, 320], [0, 600., 240], [0, 0, 1]]),
                                        np.zeros((5, 1)), (640, 480))
        detector = VisualMarkerDetector(calibration, marker_size_m=.2,
                                        dictionary="APRILTAG_36H11")
        result = detector.detect(image)
        self.assertEqual([marker.marker_id for marker in result], [7])
        self.assertAlmostEqual(result[0].camera_distance_m, .5, delta=.15)
        self.assertTrue(result[0].scale_metric)

    def test_landing_pad_uses_detected_marker_ids_only(self):
        if not hasattr(cv2, "aruco"):
            self.skipTest("OpenCV build has no aruco module")
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        marker = cv2.aruco.generateImageMarker(dictionary, 4, 180)
        image = np.full((240, 320), 255, np.uint8)
        image[30:210, 70:250] = marker
        detector = VisualMarkerDetector(calibration=CameraCalibration(
            np.array([[300., 0, 160], [0, 300., 120], [0, 0, 1]]), np.zeros((5, 1)), (320, 240)),
            marker_size_m=.2, dictionary="ARUCO_4X4_50", landing_pad_ids={4})
        result = detector.detect(image)
        self.assertTrue(any(marker.is_landing_pad for marker in result))


if __name__ == "__main__":
    unittest.main()
