import subprocess
import time
import unittest

import cv2
import numpy as np

from aero_android_screen import AndroidAdbScreenSource
from aero_perception import PerceptionPipeline


class EmptyDetector:
    def detect(self, _frame):
        return []


class AndroidAdbScreenSourceTests(unittest.TestCase):
    def png(self, value=42):
        ok, encoded = cv2.imencode(".png", np.full((8, 12, 3), value, np.uint8))
        self.assertTrue(ok)
        return encoded.tobytes()

    def wait_for_frame(self, source):
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            item = source.poll()
            if item is not None:
                return item
            time.sleep(0.005)
        self.fail("ADB screen source did not publish a frame")

    def test_source_runs_only_after_start_and_uses_read_only_screencap(self):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, self.png(), b"")

        source = AndroidAdbScreenSource("usb-serial", adb_path="adb", runner=runner,
                                        interval_s=0.02)
        self.assertEqual(calls, [])
        source.start()
        frame, captured_at, fps, gap_p95_ms = self.wait_for_frame(source)
        source.close()

        self.assertEqual(frame.shape, (8, 12, 3))
        self.assertGreater(captured_at, 0)
        self.assertEqual(calls[0][0], ["adb", "-s", "usb-serial", "exec-out", "screencap", "-p"])
        self.assertEqual(calls[0][1]["capture_output"], True)
        self.assertTrue(calls[0][1]["check"])
        self.assertGreaterEqual(source.capture_latency_ms, 0)
        self.assertTrue(fps is None or fps > 0)
        self.assertTrue(gap_p95_ms is None or gap_p95_ms >= 0)

    def test_missing_serial_is_rejected_before_any_adb_invocation(self):
        invoked = []
        for serial in ("", "  ", None):
            with self.subTest(serial=serial), self.assertRaises(ValueError):
                AndroidAdbScreenSource(serial, runner=lambda *args, **kwargs: invoked.append(args))
        self.assertEqual(invoked, [])

    def test_invalid_screenshot_emits_diagnostic_without_publishing_frame(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, b"not a PNG", b"")

        source = AndroidAdbScreenSource("usb-serial", runner=runner, interval_s=0.02)
        source.start()
        deadline = time.monotonic() + 1.0
        event = None
        while time.monotonic() < deadline:
            event = source.poll_event()
            if event:
                break
            time.sleep(0.005)
        source.close()
        self.assertIsNotNone(event)
        self.assertIn("invalid Android screen frame", event)
        self.assertIsNone(source.poll())

    def test_closed_source_cannot_be_restarted(self):
        source = AndroidAdbScreenSource("usb-serial", runner=lambda *args, **kwargs: None)
        source.close()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            source.start()

    def test_local_perception_accepts_android_screen_without_claiming_camera_telemetry(self):
        frame = np.zeros((24, 32, 3), np.uint8)
        result = PerceptionPipeline(detector=EmptyDetector()).process(frame, "ANDROID_SCREEN")
        self.assertEqual(result.source, "ANDROID_SCREEN")
        self.assertEqual(result.detections, ())


if __name__ == "__main__":
    unittest.main()
