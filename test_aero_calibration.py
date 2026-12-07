import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from aero_calibration import CalibrationAssistant, CameraParameters, CalibrationViewQuality


class CalibrationAssistantTests(unittest.TestCase):
    def test_checkerboard_svg_is_printable_and_reflects_physical_dimensions(self):
        assistant = CalibrationAssistant(inner_corners=(9, 6), square_mm=25)
        svg = assistant.checkerboard_svg()
        self.assertIn('width="250mm"', svg)
        self.assertIn('height="175mm"', svg)
        self.assertEqual(svg.count("<rect "), 36)  # white background plus the 35 black cells
        self.assertIn('viewBox="0 0 1000 700"', svg)

    def test_view_quality_reports_missing_corners_without_fake_metrics(self):
        assistant = CalibrationAssistant()
        quality = assistant.inspect_frame(np.zeros((480, 640), dtype=np.uint8))
        self.assertIsInstance(quality, CalibrationViewQuality)
        self.assertFalse(quality.found)
        self.assertEqual(quality.corner_count, 0)
        self.assertIsNone(quality.coverage)

    def test_camera_parameters_persist_independently_per_camera(self):
        assistant = CalibrationAssistant(inner_corners=(9, 6), square_mm=25)
        first = CameraParameters("usb:0", (640, 480), np.array([[500., 0, 320], [0, 500, 240], [0, 0, 1]]),
                                 np.zeros((5, 1)), .42, 8)
        second = CameraParameters("t6:front", (1280, 720), np.array([[800., 0, 640], [0, 800, 360], [0, 0, 1]]),
                                  np.zeros((5, 1)), .31, 12)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "calibrations.json"
            assistant.save(path, first)
            assistant.save(path, second)
            self.assertEqual(assistant.load(path, "usb:0"), first)
            self.assertEqual(assistant.load(path, "t6:front"), second)
            self.assertEqual(set(json.loads(path.read_text())["cameras"]), {"usb:0", "t6:front"})

    def test_invalid_parameters_and_empty_camera_id_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "camera"):
            CameraParameters("", (640, 480), np.eye(3), np.zeros((5, 1)), .2, 3)
        with self.assertRaisesRegex(ValueError, "intrinsic"):
            CameraParameters("cam", (640, 480), np.zeros((3, 3)), np.zeros((5, 1)), .2, 3)

    def test_reprojection_report_and_metric_scale_caveat_are_explicit(self):
        assistant = CalibrationAssistant(inner_corners=(7, 5), square_mm=30)
        # Generate three independent synthetic checkerboard projections at varying poses.
        board = np.zeros((6 * 30, 8 * 30), np.uint8)
        for y in range(6):
            for x in range(8):
                if (x + y) % 2 == 0:
                    cv2.rectangle(board, (x * 30, y * 30), ((x + 1) * 30 - 1, (y + 1) * 30 - 1), 255, -1)
        views = []
        for angle in (-8, 0, 9, 14):
            matrix = cv2.getRotationMatrix2D((120, 90), angle, 1.1)
            matrix[:, 2] += (140 + angle, 80 + angle * 2)
            views.append(cv2.warpAffine(board, matrix, (640, 480)))
        result = assistant.calibrate("synthetic-checkerboard", views)
        self.assertIsInstance(result, CameraParameters)
        self.assertEqual(result.camera_id, "synthetic-checkerboard")
        self.assertGreaterEqual(result.view_count, 3)
        self.assertTrue(np.isfinite(result.reprojection_error_px))
        self.assertFalse(result.scale_metric)
        self.assertIn("relative", result.scale_note.lower())


if __name__ == "__main__":
    unittest.main()
