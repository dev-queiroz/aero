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
import random
import time

from aero_camera_degradation import (CAMERA_PROFILES, CameraDegradation,
                                     simulate_degradation)
from aero_visual_navigation import IncrementalVisualMapper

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


def resample_frames_for_camera(frames: list[RgbFrame], fps: float) -> list[RgbFrame]:
    """Choose recorded frames at the nearest available timestamps for a virtual FPS."""
    if not frames or not np.isfinite(fps) or fps <= 0:
        raise ValueError("camera FPS and frame list must be valid")
    times = [frame.timestamp for frame in frames]
    selected, previous_index = [], -1
    target = times[0]
    while target <= times[-1] + 1e-9:
        index = bisect_left(times, target)
        candidates = frames[max(0, index - 1):min(len(frames), index + 1)]
        candidate = min(candidates, key=lambda item: abs(item.timestamp - target))
        frame_index = bisect_left(times, candidate.timestamp)
        if frame_index > previous_index:
            selected.append(candidate)
            previous_index = frame_index
        target += 1 / fps
    return selected


def _profile_settings(profile, degraded):
    if profile == "native":
        return None, None
    if profile not in CAMERA_PROFILES:
        raise ValueError("camera profile must be native, front, or bottom")
    if not degraded:
        return CAMERA_PROFILES[profile], CameraDegradation(jpeg_quality=100,
                                                            latency_min_ms=0,
                                                            latency_max_ms=0)
    if profile == "front":
        settings = CameraDegradation(jpeg_quality=48, motion_blur_px=3, brightness=.58,
                                     drop_probability=.08, latency_min_ms=35,
                                     latency_max_ms=150)
    else:
        settings = CameraDegradation(jpeg_quality=45, motion_blur_px=5, brightness=.48,
                                     drop_probability=.12, latency_min_ms=55,
                                     latency_max_ms=210)
    return CAMERA_PROFILES[profile], settings


def _prepare_eval_frame(path, profile, settings, seed, frame_index):
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"cannot decode RGB frame {path}")
    if profile is None:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 0.0, False
    prepared = simulate_degradation(image, settings, seed=seed + frame_index,
                                    timestamp_s=0, profile=profile.name)
    rng = random.Random(seed + 1_000_003 + frame_index)
    latency = rng.uniform(settings.latency_min_ms, settings.latency_max_ms)
    if prepared is None:
        return None, latency, True
    return cv2.cvtColor(prepared, cv2.COLOR_BGR2GRAY), latency, False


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


def align_similarity(source, target):
    """Best-fit scale/rotation/translation for evaluation only (monocular scale stays unknown)."""
    source = np.asarray(source, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 3 or len(source) < 3:
        raise ValueError("similarity alignment requires at least three paired XYZ points")
    if not np.isfinite(source).all() or not np.isfinite(target).all():
        raise ValueError("similarity alignment points must be finite")
    source_mean, target_mean = source.mean(axis=0), target.mean(axis=0)
    source_centered, target_centered = source - source_mean, target - target_mean
    variance = float(np.sum(source_centered ** 2) / len(source))
    if variance < 1e-12:
        raise ValueError("estimated trajectory has no spatial variance")
    covariance = target_centered.T @ source_centered / len(source)
    left, singular, right_t = np.linalg.svd(covariance)
    correction = np.eye(3)
    correction[2, 2] = np.linalg.det(left @ right_t)
    rotation = left @ correction @ right_t
    scale = float(np.trace(np.diag(singular) @ correction) / variance)
    translation = target_mean - scale * rotation @ source_mean
    aligned = (scale * rotation @ source.T).T + translation
    return aligned, scale, rotation, translation


def evaluate_visual_mapping(dataset: Path, stride: int = 10,
                            max_offset_s: float = 0.02) -> dict:
    """Evaluate integrated unit-scale mapping against TUM camera poses by Sim(3) ATE."""
    dataset = Path(dataset)
    if stride < 1 or max_offset_s < 0:
        raise ValueError("stride must be positive and timestamp tolerance non-negative")
    frames = load_rgb_index(dataset / "rgb.txt")
    poses = load_groundtruth(dataset / "groundtruth.txt")
    selected = frames[::stride]
    if selected[-1] != frames[-1]:
        selected.append(frames[-1])
    cv2.setNumThreads(1)
    cv2.setRNGSeed(7)
    intrinsic = np.array([[525., 0., 319.5], [0., 525., 239.5], [0., 0., 1.]])
    estimator = VisualOdometry(CameraCalibration(intrinsic, np.zeros((5, 1)), (640, 480)))
    mapper = IncrementalVisualMapper(estimator, keyframe_distance=.75,
                                     relative_step_units=.1,
                                     place_min_inliers=20, place_min_frame_gap=10)
    reference_points, estimated_points, offsets = [], [], []
    latencies = []
    cpu_start, wall_start = time.process_time(), time.perf_counter()
    frame_index = 0
    for frame_record in selected:
        reference = match_pose(poses, frame_record.timestamp, max_offset_s)
        if reference is None:
            continue
        image = cv2.imread(str(frame_record.path), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"cannot decode RGB frame {frame_record.path}")
        started = time.perf_counter()
        sample = mapper.process(image, frame_record.timestamp, source="RECORDED")
        elapsed = (time.perf_counter() - started) * 1000
        if frame_index > 0:
            latencies.append(elapsed)
        frame_index += 1
        estimated_points.append(sample.pose)
        reference_points.append(reference.position)
        offsets.append((reference.timestamp - frame_record.timestamp) * 1000)
    if len(estimated_points) < 3:
        raise ValueError("at least three timestamp-associated mapper poses are required")
    aligned, scale, _rotation, _translation = align_similarity(estimated_points, reference_points)
    errors = np.linalg.norm(aligned - np.asarray(reference_points), axis=1)
    wall_elapsed = time.perf_counter() - wall_start
    cpu_elapsed = time.process_time() - cpu_start
    return {"dataset": "TUM RGB-D freiburg1_xyz RGB + pose ground truth",
            "source": "RECORDED", "map_coordinates": "relative arbitrary units",
            "map_scale_metric": False, "absolute_position_output": False,
            "evaluation_alignment": "best-fit 7-DoF similarity (scale/rotation/translation)",
            "alignment_scale_for_evaluation_only": scale,
            "stride_frames": stride, "input_frames": len(selected),
            "groundtruth_associated_frames": len(reference_points),
            "keyframes": len(mapper.keyframes),
            "visual_reference_losses": sum(not item.reference_available for item in mapper.trajectory),
            "visual_reference_recoveries": sum(item.reference_recovered for item in mapper.trajectory),
            "place_relocalizations": sum(item.relocalized_to is not None for item in mapper.trajectory),
            "map_ate_after_similarity_alignment_m_reference_only": summarize_errors(errors),
            "groundtruth_time_offset_ms": summarize_errors(offsets),
            "latency_ms": summarize_errors(latencies) if latencies else None,
            "fps_observed": len(reference_points) / wall_elapsed,
            "cpu_percent_total": 100 * cpu_elapsed / max(wall_elapsed, 1e-9),
            "opencv_threads": 1, "opencv_version": cv2.__version__,
            "scale_note": "alignment is for offline evaluation; emitted map remains unscaled",
            "trajectory": [{"timestamp_s": sample.timestamp_s,
                            "estimated_relative_xyz": list(sample.pose),
                            "confidence": sample.confidence,
                            "reference_available": sample.reference_available,
                            "reference_recovered": sample.reference_recovered,
                            "relocalized_to": sample.relocalized_to}
                           for sample in mapper.trajectory]}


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
             min_baseline_m: float = 0.01, profile="native", degraded=False,
             camera_seed=7) -> dict:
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
    camera_profile, degradation = _profile_settings(profile, degraded)
    # Official TUM recommendation for already registered RGB images: ROS default.
    intrinsic = np.array([[525., 0., 319.5], [0., 525., 239.5], [0., 0., 1.]])
    selected_source = (resample_frames_for_camera(frames, camera_profile.fps)
                       if camera_profile else frames)
    if camera_profile:
        width, height = camera_profile.resolution
        intrinsic[0, :] *= width / 640
        intrinsic[1, :] *= height / 480
    else:
        width, height = 640, 480
    calibration = CameraCalibration(intrinsic, np.zeros((5, 1)), (width, height))
    estimator = VisualOdometry(calibration)
    selected = selected_source[::stride]
    if selected[-1] != selected_source[-1]:
        selected.append(selected_source[-1])
    records = []
    rotation_errors = []
    direction_errors = []
    accepted = 0
    associated = 0
    frame_indices = {item.path: index for index, item in enumerate(frames)}
    prepared_cache = {}
    algorithm_cpu_start, wall_start = time.process_time(), time.perf_counter()
    simulated_latencies = []
    dropped_frames = 0
    for old, new in zip(selected, selected[1:]):
        old_gt = match_pose(poses, old.timestamp, max_offset_s)
        new_gt = match_pose(poses, new.timestamp, max_offset_s)
        if old_gt is None or new_gt is None:
            records.append({"start_s": old.timestamp, "end_s": new.timestamp,
                            "valid": False, "reason": "groundtruth_timestamp_unmatched"})
            continue
        associated += 1
        if old.path not in prepared_cache:
            prepared_cache[old.path] = _prepare_eval_frame(
                old.path, camera_profile, degradation, camera_seed, frame_indices[old.path])
        if new.path not in prepared_cache:
            prepared_cache[new.path] = _prepare_eval_frame(
                new.path, camera_profile, degradation, camera_seed, frame_indices[new.path])
        old_image, old_delay, old_dropped = prepared_cache[old.path]
        new_image, new_delay, new_dropped = prepared_cache[new.path]
        simulated_latencies.append((old_delay + new_delay) / 2)
        if old_dropped or new_dropped:
            dropped_frames += int(old_dropped) + int(new_dropped)
            records.append({"start_s": old.timestamp, "end_s": new.timestamp,
                            "valid": False, "reason": "simulated_camera_frame_loss",
                            "simulated_capture_latency_ms": round((old_delay + new_delay) / 2, 3)})
            prepared_cache = {new.path: prepared_cache[new.path]}
            continue
        prepared_cache = {new.path: prepared_cache[new.path]}
        started = time.perf_counter()
        estimate = estimator.estimate(old_image, new_image, source="RECORDED")
        latency_ms = (time.perf_counter() - started) * 1000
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
            "simulated_capture_latency_ms": round((old_delay + new_delay) / 2, 3),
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
    elapsed = time.perf_counter() - wall_start
    cpu_seconds = time.process_time() - algorithm_cpu_start
    if camera_profile:
        fps = camera_profile.fps
        compression = degradation.jpeg_quality
    else:
        fps, compression = 30, None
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
                       "opencv_threads": 1, "opencv_version": cv2.__version__,
                       "camera_profile": profile, "camera_nominal_fps": fps,
                       "camera_resolution": [width, height], "degradation_enabled": bool(degraded),
                       "jpeg_quality": compression,
                       "motion_blur_kernel_px": degradation.motion_blur_px if degraded and degradation else 0,
                       "brightness_factor": degradation.brightness if degraded and degradation else 1.0,
                       "frame_drop_probability": degradation.drop_probability if degraded and degradation else 0.0,
                       "latency_range_ms": [degradation.latency_min_ms, degradation.latency_max_ms]
                       if degradation else [0, 0], "camera_seed": camera_seed},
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
        "simulated_capture_latency_ms": summarize_errors(simulated_latencies)
        if simulated_latencies else None,
        "camera_frames_dropped_in_evaluated_pairs": dropped_frames,
        "algorithm_fps_observed": len(latencies) / (sum(latencies) / 1000)
        if latencies and sum(latencies) else 0.0,
        "evaluation_wall_seconds": elapsed,
        "evaluation_cpu_percent_total": 100 * cpu_seconds / max(elapsed, 1e-9),
        "pairs": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True,
                        help="Unpacked TUM sequence with rgb.txt, rgb/ and groundtruth.txt")
    parser.add_argument("--stride", type=int, default=10)
    parser.add_argument("--max-gt-offset", type=float, default=0.02)
    parser.add_argument("--min-baseline", type=float, default=0.01)
    parser.add_argument("--profile", choices=("native", "front", "bottom"), default="native")
    parser.add_argument("--degraded", action="store_true",
                        help="inject JPEG, blur, low light, packet loss, and capture latency")
    parser.add_argument("--camera-seed", type=int, default=7)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    report = evaluate(arguments.dataset, arguments.stride, arguments.max_gt_offset,
                      arguments.min_baseline, arguments.profile, arguments.degraded,
                      arguments.camera_seed)
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: report[key] for key in
                      ("counts", "relative_rotation_error_deg", "relative_direction_error_deg",
                       "vo_latency_ms", "simulated_capture_latency_ms",
                       "algorithm_fps_observed", "evaluation_cpu_percent_total")},
                     indent=2))


if __name__ == "__main__":
    main()
