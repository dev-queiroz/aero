import time
import unittest

import numpy as np

from aero_camera_source import WebcamFrameSource


class FakeCapture:
    def __init__(self, device):
        self.device = device
        self.read_count = 0
        self.released = False

    def isOpened(self):
        return True

    def read(self):
        self.read_count += 1
        return True, np.full((8, 8, 3), self.read_count % 255, np.uint8)

    def get(self, _key):
        return 24.0

    def release(self):
        self.released = True


class WebcamSourceTests(unittest.TestCase):
    def test_camera_is_opened_only_after_explicit_start_and_latest_frame_is_bounded(self):
        opened = []
        def factory(device):
            capture = FakeCapture(device)
            opened.append(capture)
            return capture
        source = WebcamFrameSource(2, capture_factory=factory, poll_interval_s=0.001)
        self.assertEqual(opened, [])
        source.start()
        deadline = time.monotonic() + 1
        item = None
        while time.monotonic() < deadline:
            item = source.poll()
            if item is not None and item[0][0, 0, 0] > 2:
                break
            time.sleep(0.005)
        self.assertEqual(opened[0].device, 2)
        self.assertIsNotNone(item)
        self.assertEqual(item[0].shape, (8, 8, 3))
        self.assertLessEqual(source.dropped_frames, opened[0].read_count)
        source.close()
        self.assertTrue(opened[0].released)

    def test_invalid_device_index_is_rejected_before_camera_open(self):
        for value in (-1, True, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                WebcamFrameSource(value)

    def test_closed_source_cannot_be_restarted(self):
        source = WebcamFrameSource(0, capture_factory=lambda _device: FakeCapture(0))
        source.close()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            source.start()


if __name__ == "__main__":
    unittest.main()
