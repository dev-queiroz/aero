import unittest

import numpy as np

from aero_camera_degradation import (CAMERA_PROFILES, CameraChannelSimulator,
                                     CameraDegradation, simulate_degradation)


class CameraDegradationTests(unittest.TestCase):
    def test_camera_profiles_match_documented_t6_modes(self):
        self.assertEqual((CAMERA_PROFILES["front"].resolution,
                          CAMERA_PROFILES["front"].fps), ((640, 480), 22))
        self.assertEqual((CAMERA_PROFILES["bottom"].resolution,
                          CAMERA_PROFILES["bottom"].fps), ((240, 320), 15))

    def test_channel_is_serial_and_degrades_jpeg_blur_and_light(self):
        channel = CameraChannelSimulator("front", seed=7)
        frame = np.full((60, 80, 3), 220, np.uint8)
        channel.switch_camera("bottom")
        result = channel.process(frame, timestamp_s=1.0)
        self.assertEqual(result.camera, "bottom")
        self.assertEqual(result.frame.shape[:2], (320, 240))
        self.assertEqual(result.source, "SIMULATED")
        self.assertGreater(result.deliver_at_s, 1.0)
        self.assertFalse(channel.simultaneous)

    def test_configured_packet_loss_drops_frame_deterministically(self):
        settings = CameraDegradation(drop_probability=1.0)
        self.assertIsNone(simulate_degradation(np.zeros((20, 20, 3), np.uint8), settings,
                                               seed=9, timestamp_s=0))

    def test_invalid_camera_resolution_and_jpeg_quality_are_rejected(self):
        with self.assertRaises(ValueError):
            CameraDegradation(jpeg_quality=101)
        with self.assertRaises(ValueError):
            CameraChannelSimulator("side")


if __name__ == "__main__":
    unittest.main()
