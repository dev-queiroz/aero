"""Metric checks independent of the downloaded evaluation images/model."""

import tempfile
import unittest
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from aero_detection_eval import evaluate, match_detections, mean_average_precision
from aero_detection_models import NanoDetCPU
from studio_visao import MODELOS
from aero_detection_dataset import LICENSE, fetch_fixed_sample


class DetectionEvaluationTests(unittest.TestCase):
    @unittest.skipUnless((MODELOS / "nanodet" / "object_detection_nanodet_2022nov.onnx").is_file(),
                         "optional NanoDet weights are not installed")
    def test_nanodet_cpu_returns_valid_local_coco_boxes(self):
        detector = NanoDetCPU(MODELOS / "nanodet" / "object_detection_nanodet_2022nov.onnx",
                              MODELOS / "coco.names")
        image = np.full((160, 240, 3), 220, np.uint8)
        cv2.ellipse(image, (120, 60), (30, 15), 0, 180, 360, (40, 60, 180), -1)
        cv2.line(image, (120, 60), (120, 130), (30, 30, 30), 5)
        for box, label, score in detector.detect(image):
            self.assertIn(label, detector.classes)
            self.assertGreaterEqual(score, .35)
            self.assertGreaterEqual(box[0], 0)
            self.assertGreaterEqual(box[1], 0)
            self.assertGreaterEqual(box[2], 0)
            self.assertGreaterEqual(box[3], 0)
    def test_map_reports_ranking_quality_across_iou_thresholds(self):
        preds = [[((0, 0, 10, 10), "person", .9)]]
        truth = [[("person", (0, 0, 10, 10))]]
        result = mean_average_precision(preds, truth, {"person"})
        self.assertEqual(result["mAP50"], 1.0)
        self.assertEqual(result["mAP50_95"], 1.0)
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
