import tempfile
import unittest
from pathlib import Path

import numpy as np

from aero_depth import MidasRelativeDepth, relative_depth_metrics
from baixar_modelo_depth import MODEL_SHA256, MODEL_URL, verify_model


class SyntheticDepthNet:
    def __init__(self):
        self.blob = None
        self.backend = None
        self.target = None

    def setPreferableBackend(self, value):
        self.backend = value

    def setPreferableTarget(self, value):
        self.target = value

    def setInput(self, blob):
        self.blob = blob

    def forward(self):
        return np.tile(np.linspace(1, 0, 32, dtype=np.float32).reshape(1, 1, 1, 32),
                       (1, 1, 24, 1))


class DepthEstimationTests(unittest.TestCase):
    def test_midas_download_verifier_checks_expected_checksum(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.onnx"
            path.write_bytes(b"sample model")
            self.assertTrue(MODEL_URL.startswith("https://github.com/isl-org/MiDaS/"))
            self.assertEqual(len(MODEL_SHA256), 64)
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_model(path)

    def test_relative_depth_is_cpu_only_and_never_claims_metric_scale(self):
        net = SyntheticDepthNet()
        model = MidasRelativeDepth.from_network(net, input_size=(32, 24))
        result = model.infer(np.full((48, 64, 3), 120, np.uint8))
        self.assertEqual(result.depth_relative.shape, (48, 64))
        self.assertGreater(result.depth_relative.max(), result.depth_relative.min())
        self.assertFalse(result.scale_metric)
        self.assertFalse(result.absolute_distance)
        self.assertEqual(result.source, "RECORDED")
        self.assertEqual(net.backend, 3)  # cv2.dnn.DNN_BACKEND_OPENCV
        self.assertEqual(net.target, 0)   # cv2.dnn.DNN_TARGET_CPU
        self.assertEqual(net.blob.shape, (1, 3, 24, 32))

    def test_depth_evaluation_uses_relative_order_and_scale_shift_invariant_error(self):
        ground_truth_m = np.tile(np.linspace(1., 4., 200).reshape(10, 20), (1, 1))
        inverse_depth = 1 / ground_truth_m
        metrics = relative_depth_metrics(inverse_depth, ground_truth_m)
        self.assertAlmostEqual(metrics["spearman_inverse_depth"], 1.0)
        self.assertAlmostEqual(metrics["scale_shift_aligned_rmse"], 0.0, places=10)
        self.assertEqual(metrics["ground_truth_kind"], "RGB-D depth reference")

    def test_missing_local_model_is_reported_without_network_download(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(FileNotFoundError, "local ONNX"):
                MidasRelativeDepth(Path(folder) / "missing.onnx")


if __name__ == "__main__":
    unittest.main()
