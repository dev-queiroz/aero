import unittest

import cv2
import numpy as np

from studio_visao import Stabilizer


class StabilizationTests(unittest.TestCase):
    def test_optical_stabilization_reduces_small_camera_translation(self):
        frame = np.zeros((180, 240, 3), dtype=np.uint8)
        for y in range(15, 170, 20):
            for x in range(15, 230, 20):
                cv2.circle(frame, (x, y), 3, (255, 255, 255), -1)
        moved = np.roll(frame, 3, axis=1)
        stabilizer = Stabilizer()
        original_first = stabilizer.apply(frame)
        corrected_second = stabilizer.apply(moved)
        before = np.mean(np.abs(frame[:, 15:-15].astype(float) - moved[:, 15:-15].astype(float)))
        after = np.mean(np.abs(original_first[:, 15:-15].astype(float) -
                               corrected_second[:, 15:-15].astype(float)))
        self.assertLess(after, before)


if __name__ == "__main__":
    unittest.main()
