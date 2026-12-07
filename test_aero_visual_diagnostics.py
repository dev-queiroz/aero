import unittest
import hashlib
import json
import tempfile
from pathlib import Path

import cv2
import numpy as np

from aero_media import LocalMediaRecorder
from aero_visual_diagnostics import analyze_capture, camera_translation_direction_error


class VisualDiagnosticsTests(unittest.TestCase):
    def test_known_manual_translation_compares_direction_but_not_monocular_scale(self):
        result = camera_translation_direction_error((1, 0, 0), (-1, 0, 0))
        self.assertEqual(result["angular_error_deg"], 0)
        self.assertFalse(result["scale_metric"])

    def test_zero_or_invalid_reference_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonzero"):
            camera_translation_direction_error((0, 0, 0), (1, 0, 0))

    def test_recorded_capture_prefers_hash_checked_raw_frames_and_exports_safe_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "capture.mp4"
            raw_dir = root / "capture_frames"
            raw_dir.mkdir()
            rng = np.random.default_rng(7)
            first = np.zeros((240, 320, 3), np.uint8)
            for x, y in rng.integers([8, 8], [312, 232], size=(200, 2)):
                cv2.circle(first, (int(x), int(y)), 2, (230, 230, 230), -1)
            frames = [first, cv2.warpAffine(first, np.float32([[1, 0, 4], [0, 1, 0]]),
                                             (320, 240))]
            recorder = LocalMediaRecorder(fps=10, resolution=(320, 240))
            recorder.start(video, "T6_VIDEO")
            for index, frame in enumerate(frames):
                raw = raw_dir / f"frame_{index:08d}.jpg"
                cv2.imwrite(str(raw), frame)
                recorder.write(frame, {"visual_diagnostic": {
                    "physical_telemetry": False, "camera_id": "front_640x480",
                    "source_capture_timestamp": index / 22,
                    "raw_frame_path": str(raw.relative_to(root)),
                    "raw_frame_sha256": hashlib.sha256(raw.read_bytes()).hexdigest()}}, index / 10)
            recorder.stop()
            calibration_path = root / "calibrations.json"
            calibration_path.write_text(json.dumps({"cameras": {"front_640x480": {
                "image_size": [320, 240],
                "intrinsic": [[280, 0, 160], [0, 280, 120], [0, 0, 1]],
                "distortion": [0, 0, 0, 0, 0]}}}))
            report = analyze_capture(video, calibration_path, root / "report.json")
            self.assertEqual(report["raw_frames_missing"], 0)
            self.assertFalse(report["physical_operation"])
            self.assertFalse(report["scale_metric"])
            self.assertEqual(len(report["records"]), 2)
            self.assertFalse(report["records"][1]["physical_command_transmitted"])


if __name__ == "__main__":
    unittest.main()
