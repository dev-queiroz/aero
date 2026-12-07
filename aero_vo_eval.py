"""Reproducible *relative* monocular VO evaluation on timestamped TUM RGB frames.

No metric trajectory is reconstructed or aligned. The only ground-truth comparisons
are relative rotation and translation *direction* between two camera poses.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from aero_visual_odometry import CameraCalibration, VisualOdometry


@dataclass(frozen=True)
class RgbFrame:
    timestamp: float
    path: Path


@dataclass(frozen=True)
class GroundTruthPose:
    timestamp: float
    position: np.ndarray
    rotation_world_camera: np.ndarray


def _data_lines(path: Path, columns: int):
    previous = -float("inf")
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) != columns:
            raise ValueError(f"{path}:{number}: expected {columns} columns")
        timestamp = float(parts[0])
        if not np.isfinite(timestamp) or timestamp <= previous:
            raise ValueError(f"{path}:{number}: timestamps must be finite and increasing")
        previous = timestamp
        yield timestamp, parts[1:]


def load_rgb_index(path: Path) -> list[RgbFrame]:
    path = Path(path)
    root = path.parent.resolve()
    frames = []
    for timestamp, (name,) in _data_lines(path, 2):
        frame = (root / name).resolve()
        if not frame.is_relative_to(root):
            raise ValueError("RGB index references a file outside the dataset")
        frames.append(RgbFrame(timestamp, frame))
    if len(frames) < 2:
        raise ValueError("RGB index needs at least two frames")
    return frames


def _quaternion_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    q = np.array([x, y, z, w], dtype=np.float64)
    norm = np.linalg.norm(q)
    if not np.isfinite(norm) or norm < 1e-8:
        raise ValueError("ground truth has an invalid quaternion")
    x, y, z, w = q / norm
    return np.array([
        [1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
        [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
        [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)],
    ])


def load_groundtruth(path: Path) -> list[GroundTruthPose]:
    poses = []
    for timestamp, values in _data_lines(Path(path), 8):
        numbers = np.array([float(value) for value in values], dtype=np.float64)
        if not np.isfinite(numbers).all():
            raise ValueError("ground truth has non-finite pose values")
        poses.append(GroundTruthPose(timestamp, numbers[:3], _quaternion_matrix(*numbers[3:])))
    if len(poses) < 2:
        raise ValueError("ground truth needs at least two poses")
    return poses


def match_pose(poses: list[GroundTruthPose], timestamp: float,
               max_offset_s: float = 0.02) -> GroundTruthPose | None:
    if not np.isfinite(timestamp) or not np.isfinite(max_offset_s) or max_offset_s < 0:
        raise ValueError("invalid timestamp tolerance")
    times = [pose.timestamp for pose in poses]
    index = bisect_left(times, timestamp)
    candidates = poses[max(0, index - 1):min(len(poses), index + 1)]
    if not candidates:
        return None
    pose = min(candidates, key=lambda item: abs(item.timestamp - timestamp))
    return pose if abs(pose.timestamp - timestamp) <= max_offset_s else None


def camera_motion_from_poses(first: GroundTruthPose, second: GroundTruthPose):
    """Return R_21, unit t_21 and metric baseline, for x_2 = R_21 x_1 + t_21.

    Ground truth lists camera-to-world rotations and world camera centers.
    The direction is expressed in camera 2 coordinates, as recoverPose returns.
    Baseline is used only to reject numerically weak direction comparisons.
    """
    rotation = second.rotation_world_camera.T @ first.rotation_world_camera
    displacement = second.position - first.position
    baseline = float(np.linalg.norm(displacement))
    direction = -second.rotation_world_camera.T @ displacement
    if baseline > 0:
        direction /= baseline
    return rotation, direction, baseline


def angular_error_deg(first, second) -> float:
    a = np.asarray(first, dtype=np.float64).reshape(3)
    b = np.asarray(second, dtype=np.float64).reshape(3)
    lengths = np.linalg.norm(a) * np.linalg.norm(b)
    if lengths < 1e-12 or not np.isfinite(lengths):
        raise ValueError("direction vectors must have nonzero finite length")
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b) / lengths, -1, 1))))


def rotation_error_deg(estimated: np.ndarray, ground_truth: np.ndarray) -> float:
    relative = np.asarray(estimated) @ np.asarray(ground_truth).T
    cosine = np.clip((np.trace(relative) - 1) / 2, -1, 1)
    return float(np.degrees(np.arccos(cosine)))


def summarize_errors(values) -> dict[str, float]:
    array = np.asarray(list(values), dtype=np.float64)
    if not array.size:
        raise ValueError("error array is empty")
    if not np.isfinite(array).all():
        raise ValueError("error array must contain finite values")
    return {
        "mean": float(np.mean(array)),
        "median": float(np.median(array)),
        "p90": float(np.percentile(array, 90)),
        "rmse": float(np.sqrt(np.mean(array * array))),
        "max": float(np.max(array)),
    }


def evaluate(dataset: Path, stride: int = 10, max_offset_s: float = 0.02,
             min_baseline_m: float = 0.01) -> dict:
    dataset = Path(dataset)
    if stride < 1 or max_offset_s < 0 or min_baseline_m < 0:
        raise ValueError("stride, timestamp tolerance and baseline must be non-negative")
    frames = load_rgb_index(dataset / "rgb.txt")
    poses = load_groundtruth(dataset / "groundtruth.txt")
    for frame in frames:
        if not frame.path.is_file():
            raise FileNotFoundError(frame.path)
    cv2.setNumThreads(1)
    cv2.setRNGSeed(7)
    # Official TUM recommendation for already registered RGB images: ROS default.
    intrinsic = np.array([[525., 0., 319.5], [0., 525., 239.5], [0., 0., 1.]])
    calibration = CameraCalibration(intrinsic, np.zeros((5, 1)), (640, 480))
    estimator = VisualOdometry(calibration)
    selected = frames[::stride]
    if selected[-1] != frames[-1]:
        selected.append(frames[-1])
    records = []
    rotation_errors = []
    direction_errors = []
    accepted = 0
    associated = 0
    previous = None
    for old, new in zip(selected, selected[1:]):
        old_gt = match_pose(poses, old.timestamp, max_offset_s)
        new_gt = match_pose(poses, new.timestamp, max_offset_s)
        if old_gt is None or new_gt is None:
            records.append({"start_s": old.timestamp, "end_s": new.timestamp,
                            "valid": False, "reason": "groundtruth_timestamp_unmatched"})
            continue
        associated += 1
        if previous is None or previous[0] != old.path:
            old_image = cv2.imread(str(old.path), cv2.IMREAD_GRAYSCALE)
        else:
            old_image = previous[1]
        new_image = cv2.imread(str(new.path), cv2.IMREAD_GRAYSCALE)
        if old_image is None or new_image is None:
            raise ValueError(f"cannot decode RGB frames {old.path} and {new.path}")
        previous = new.path, new_image
        started = perf_counter()
        estimate = estimator.estimate(old_image, new_image, source="RECORDED")
        latency_ms = (perf_counter() - started) * 1000
        gt_rotation, gt_direction, baseline = camera_motion_from_poses(old_gt, new_gt)
        record = {
            "start_s": old.timestamp, "end_s": new.timestamp,
            "start_gt_offset_ms": round((old_gt.timestamp - old.timestamp)*1000, 3),
            "end_gt_offset_ms": round((new_gt.timestamp - new.timestamp)*1000, 3),
            "baseline_m_groundtruth_only": round(baseline, 6),
            "valid": bool(estimate.valid), "reason": estimate.reason,
            "matches": estimate.matches, "inliers": estimate.inliers,
            "confidence": round(estimate.confidence, 6),
            "latency_ms": round(latency_ms, 3),
        }
        if estimate.valid:
            accepted += 1
            estimated_rotation, _ = cv2.Rodrigues(np.asarray(estimate.rotation_rvec))
            error = rotation_error_deg(estimated_rotation, gt_rotation)
            rotation_errors.append(error)
            record["relative_rotation_error_deg"] = round(error, 6)
            if baseline >= min_baseline_m:
                error = angular_error_deg(estimate.translation_direction, gt_direction)
                direction_errors.append(error)
                record["relative_direction_error_deg"] = round(error, 6)
            else:
                record["direction_reason"] = "baseline_below_threshold"
        records.append(record)
    latencies = [item["latency_ms"] for item in records if "latency_ms" in item]
    return {
        "dataset": "TUM RGB-D freiburg1_xyz RGB PNG + groundtruth",
        "source": "RECORDED",
        "scale_metric": False,
        "absolute_trajectory_evaluated": False,
        "assumptions": [
            "RGB timestamps read from official rgb.txt; nearest ground-truth pose within tolerance; no interpolation",
            "TUM ground truth is camera center and orientation in world coordinates",
            "OpenCV recoverPose translation is a unit direction in camera 2 coordinates",
            "RGB images use TUM-recommended ROS default intrinsics (525 px, zero distortion)",
            "Samples are pairs separated by stride frames, with final frame included",
        ],
        "parameters": {"stride": stride, "max_gt_offset_s": max_offset_s,
                       "min_direction_baseline_m": min_baseline_m, "opencv_rng_seed": 7,
                       "opencv_threads": 1, "opencv_version": cv2.__version__},
        "inputs": {"rgb_index_sha256": sha256((dataset / "rgb.txt").read_bytes()).hexdigest(),
                   "groundtruth_sha256": sha256((dataset / "groundtruth.txt").read_bytes()).hexdigest(),
                   "rgb_frames": len(frames), "gt_poses": len(poses)},
        "counts": {"pairs": len(records), "gt_associated_pairs": associated,
                   "vo_valid_pairs": accepted, "vo_rejected_pairs": len(records) - accepted,
                   "rotation_error_pairs": len(rotation_errors),
                   "direction_error_pairs": len(direction_errors)},
        "relative_rotation_error_deg": summarize_errors(rotation_errors) if rotation_errors else None,
        "relative_direction_error_deg": summarize_errors(direction_errors) if direction_errors else None,
        "vo_latency_ms": summarize_errors(latencies) if latencies else None,
        "pairs": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True,
                        help="Unpacked TUM sequence with rgb.txt, rgb/ and groundtruth.txt")
    parser.add_argument("--stride", type=int, default=10)
    parser.add_argument("--max-gt-offset", type=float, default=0.02)
    parser.add_argument("--min-baseline", type=float, default=0.01)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    report = evaluate(arguments.dataset, arguments.stride, arguments.max_gt_offset,
                      arguments.min_baseline)
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: report[key] for key in
                      ("counts", "relative_rotation_error_deg", "relative_direction_error_deg", "vo_latency_ms")},
                     indent=2))


if __name__ == "__main__":
    main()
