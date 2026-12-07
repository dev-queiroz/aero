"""CPU-only MiDaS relative inverse-depth inference and RGB-D evaluation."""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

try:
    import resource
except ImportError:  # Windows
    resource = None

from aero_vo_eval import _data_lines, load_rgb_index


MIDAS_LICENSE = "MIT"
MIDAS_SOURCE = "https://github.com/isl-org/MiDaS"


@dataclass(frozen=True)
class RelativeDepthResult:
    depth_relative: np.ndarray
    latency_ms: float
    scale_metric: bool = False
    absolute_distance: bool = False
    source: str = "RECORDED"
    representation: str = "normalized relative inverse depth"


class MidasRelativeDepth:
    """OpenCV DNN wrapper for the MiDaS v2.1 small 256x256 ONNX release."""

    def __init__(self, model_path, input_size=(256, 256)):
        path = Path(model_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"local ONNX model is required: {path}")
        try:
            net = cv2.dnn.readNetFromONNX(str(path))
        except cv2.error as exc:
            raise ValueError("local ONNX model could not be loaded by OpenCV DNN") from exc
        self._initialize(net, input_size)
        self.model_path = path.resolve()

    @classmethod
    def from_network(cls, net, input_size=(256, 256)):
        instance = cls.__new__(cls)
        instance._initialize(net, input_size)
        instance.model_path = None
        return instance

    def _initialize(self, net, input_size):
        if (len(input_size) != 2 or any(not isinstance(value, int) or value < 16
                                         for value in input_size)):
            raise ValueError("model input size must contain width and height >= 16")
        self.net = net
        self.input_size = tuple(input_size)
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)

    @staticmethod
    def _preprocess(frame, size):
        if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or
                frame.ndim != 3 or frame.shape[2] != 3 or not frame.size):
            raise ValueError("depth input must be a non-empty uint8 BGR image")
        image = cv2.cvtColor(cv2.resize(frame, size, interpolation=cv2.INTER_CUBIC),
                             cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        mean = np.array([.485, .456, .406], dtype=np.float32)
        std = np.array([.229, .224, .225], dtype=np.float32)
        return ((image - mean) / std).transpose(2, 0, 1)[None]

    def infer(self, frame):
        blob = self._preprocess(frame, self.input_size)
        started = time.perf_counter()
        self.net.setInput(blob)
        prediction = np.asarray(self.net.forward(), dtype=np.float32).squeeze()
        latency_ms = (time.perf_counter() - started) * 1000
        if prediction.ndim != 2 or not np.isfinite(prediction).all():
            raise ValueError("depth model output must be a finite 2D map")
        height, width = frame.shape[:2]
        prediction = cv2.resize(prediction, (width, height), interpolation=cv2.INTER_CUBIC)
        low, high = np.percentile(prediction, (2, 98))
        if not math.isfinite(float(low)) or not math.isfinite(float(high)) or high - low < 1e-8:
            normalized = np.zeros(prediction.shape, np.float32)
        else:
            normalized = np.clip((prediction - low) / (high - low), 0, 1).astype(np.float32)
        return RelativeDepthResult(normalized, latency_ms)


def _rankdata(values):
    values = np.asarray(values, dtype=np.float64)
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=np.float64)
    start = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and values[order[end]] == values[order[start]]:
            end += 1
        ranks[order[start:end]] = (start + end - 1) / 2 + 1
        start = end
    return ranks


def relative_depth_metrics(predicted_inverse_depth, ground_truth_depth_m):
    prediction = np.asarray(predicted_inverse_depth, dtype=np.float64)
    reference = np.asarray(ground_truth_depth_m, dtype=np.float64)
    if prediction.shape != reference.shape or prediction.ndim != 2:
        raise ValueError("predicted relative depth and RGB-D reference must share a 2D shape")
    valid = (np.isfinite(prediction) & np.isfinite(reference) &
             (reference > .1) & (reference < 8.0))
    prediction = prediction[valid]
    inverse_reference = 1 / reference[valid]
    if len(prediction) < 100:
        raise ValueError("fewer than 100 valid RGB-D pixels are available")
    pred_rank, gt_rank = _rankdata(prediction), _rankdata(inverse_reference)
    pred_rank -= pred_rank.mean()
    gt_rank -= gt_rank.mean()
    denom = float(np.linalg.norm(pred_rank) * np.linalg.norm(gt_rank))
    spearman = float(np.dot(pred_rank, gt_rank) / denom) if denom > 1e-12 else 0.0
    design = np.column_stack((prediction, np.ones_like(prediction)))
    scale, shift = np.linalg.lstsq(design, inverse_reference, rcond=None)[0]
    aligned = scale * prediction + shift
    rmse = float(np.sqrt(np.mean((aligned - inverse_reference) ** 2)))
    return {"valid_pixels": int(len(prediction)),
            "spearman_inverse_depth": spearman,
            "scale_shift_aligned_rmse": rmse,
            "ground_truth_kind": "RGB-D depth reference",
            "prediction_kind": "relative inverse depth; not metric distance",
            "metric_prediction": False}


def _match_timestamp(entries, timestamp):
    if not entries:
        return None
    times = [item[0] for item in entries]
    index = int(np.searchsorted(times, timestamp))
    candidates = entries[max(0, index - 1):min(len(entries), index + 1)]
    return min(candidates, key=lambda item: abs(item[0] - timestamp))


def evaluate_tum_rgbd_depth(dataset, model_path, count=24, stride_pixels=8):
    """Measure relative depth on local TUM RGB-D frames; no distance calibration."""
    dataset = Path(dataset)
    depth_entries = [(timestamp, values[0]) for timestamp, values in
                     _data_lines(dataset / "depth.txt", 2)]
    if not depth_entries:
        raise ValueError("TUM depth.txt is empty")
    frames = load_rgb_index(dataset / "rgb.txt")
    cv2.setNumThreads(4)
    model = MidasRelativeDepth(model_path)
    count = min(int(count), len(frames))
    if count < 1 or stride_pixels < 1:
        raise ValueError("frame count and pixel stride must be positive")
    indices = np.linspace(0, len(frames) - 1, count, dtype=int)
    metric_rows = []
    latency = []
    cpu_start, wall_start = time.process_time(), time.perf_counter()
    for index in indices:
        frame_record = frames[index]
        depth_record = _match_timestamp(depth_entries, frame_record.timestamp)
        if depth_record is None or abs(depth_record[0] - frame_record.timestamp) > .02:
            continue
        image = cv2.imread(str(frame_record.path), cv2.IMREAD_COLOR)
        depth_path = (dataset / depth_record[1]).resolve()
        if not depth_path.is_relative_to(dataset.resolve()):
            raise ValueError("depth index references a file outside the dataset")
        depth_raw = cv2.imread(str(depth_path), cv2.IMREAD_UNCHANGED)
        if image is None or depth_raw is None:
            continue
        result = model.infer(image)
        # TUM depth PNG stores millimeters scaled by 5000; only used as a reference.
        depth_m = depth_raw.astype(np.float32) / 5000.0
        if result.depth_relative.shape != depth_m.shape:
            raise ValueError("RGB and depth reference frame dimensions differ")
        metrics = relative_depth_metrics(result.depth_relative[::stride_pixels, ::stride_pixels],
                                        depth_m[::stride_pixels, ::stride_pixels])
        metric_rows.append({"timestamp_s": frame_record.timestamp,
                            "depth_timestamp_offset_ms": (depth_record[0] - frame_record.timestamp) * 1000,
                            "latency_ms": result.latency_ms, **metrics})
        latency.append(result.latency_ms)
    elapsed = time.perf_counter() - wall_start
    cpu_elapsed = time.process_time() - cpu_start
    if not metric_rows:
        raise ValueError("no time-associated RGB-D frames could be evaluated")
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
    rss_mb = (rss / (1024 if os.name == "posix" else 1024 * 1024)) if rss else None
    return {"dataset": "TUM RGB-D freiburg1_xyz", "source": "RECORDED",
            "model": "MiDaS v2.1 small ONNX", "model_license": MIDAS_LICENSE,
            "model_source": MIDAS_SOURCE,
            "model_sha256": __import__("hashlib").sha256(Path(model_path).read_bytes()).hexdigest(),
            "output_scale_metric": False, "absolute_distance": False,
            "reference_depth_scale": "depth uint16 / 5000 = meters; reference only",
            "evaluated_frames": len(metric_rows), "requested_frames": count,
            "sampling_pixel_stride": stride_pixels,
            "opencv_threads": 4,
            "spearman_inverse_depth": float(np.mean(
                [item["spearman_inverse_depth"] for item in metric_rows])),
            "scale_shift_aligned_rmse": float(np.mean(
                [item["scale_shift_aligned_rmse"] for item in metric_rows])),
            "latency_ms_median": float(np.median(latency)),
            "latency_ms_p95": float(np.percentile(latency, 95)),
            "fps_observed": len(metric_rows) / elapsed,
            "cpu_percent_total": 100 * cpu_elapsed / max(elapsed, 1e-9),
            "rss_max_mb": rss_mb, "wall_seconds": elapsed,
            "frames": metric_rows}
