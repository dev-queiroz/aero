"""Metric checks independent of the downloaded evaluation images/model."""

import tempfile
import unittest
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from aero_detection_eval import evaluate, match_detections
from aero_detection_dataset import LICENSE, fetch_fixed_sample


class DetectionEvaluationTests(unittest.TestCase):
    def test_one_to_one_matching_and_class_mismatch(self):
        ground_truth = [("person", (10, 10, 20, 20))]
        predictions = [((10, 10, 20, 20), "person", .9),
                       ((10, 10, 20, 20), "person", .8),
                       ((10, 10, 20, 20), "dog", .7)]
        self.assertEqual(match_detections(predictions, ground_truth, {"person", "dog"}),
                         {"tp": 1, "fp": 2, "fn": 0})

    def test_ignored_classes_and_iou_boundary(self):
        gt = [("car", (0, 0, 10, 10))]
        predictions = [((0, 0, 10, 10), "boat", .9),
                       ((5, 0, 10, 10), "car", .8)]
        self.assertEqual(match_detections(predictions, gt, {"car"}, iou_threshold=.5),
                         {"tp": 0, "fp": 1, "fn": 1})

    def test_mock_detector_evaluation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "image.png"
            self.assertTrue(cv2.imwrite(str(path), np.zeros((40, 50, 3), np.uint8)))

            class Detector:
                def detect(self, image):
                    return [((5, 5, 10, 10), "person", .99)]

            manifest = {"classes": ["person"], "images": [
                {"id": "one", "file": "image.png", "ground_truth": [
                    {"label": "person", "box": [5, 5, 10, 10]}]}]}
            report = evaluate(manifest, Path(tmp), Detector(), warmup=1)
            self.assertEqual((report["tp"], report["fp"], report["fn"]), (1, 0, 0))
            self.assertEqual((report["precision"], report["recall"]), (1, 1))
            self.assertGreater(report["fps_inference_only"], 0)

    def test_fixed_sample_hash_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "one.jpg"
            image.write_bytes(b"expected")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"images": [{"id": "one", "file": "one.jpg",
                "license": LICENSE, "sha256": hashlib.sha256(b"expected").hexdigest()}]}))
            self.assertEqual(fetch_fixed_sample(manifest, root), 1)
            image.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                fetch_fixed_sample(manifest, root)


if __name__ == "__main__":
    unittest.main()
