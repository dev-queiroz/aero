"""Held-out comparison of feature/model choices on TUM RGB-D sequences.

Metrics are relative camera translation-direction errors. Homography is assessed
as image registration only and is never assigned metric or translation scale.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import cv2
import numpy as np

from aero_vo_eval import (angular_error_deg, camera_motion_from_poses,
                          load_groundtruth, load_rgb_index, match_pose, resample_frames_for_camera,
                          summarize_errors)
from aero_visual_odometry import CameraCalibration
from aero_vo_methods import available_methods, estimate_adaptive, estimate_pair


def evaluate(dataset: Path, stride: int = 10, max_pairs: int | None = None,
             min_parallax_px: float = 2.4, min_baseline_m: float = .05,
             split_role="held_out_evaluation", max_rotation_homography_ratio=1.05,
             camera_fps=22.0) -> dict:
    dataset = Path(dataset)
    frames = load_rgb_index(dataset / "rgb.txt")
    poses = load_groundtruth(dataset / "groundtruth.txt")
    width, height = cv2.imread(str(frames[0].path)).shape[1::-1]
    intrinsic = np.array([[525. * width / 640, 0, width / 2],
                          [0, 525. * height / 480, height / 2], [0, 0, 1.]])
    calibration = CameraCalibration(intrinsic, np.zeros((5, 1)), (width, height))
    selected_source = (resample_frames_for_camera(frames, camera_fps)
                       if camera_fps is not None else frames)
    selected = selected_source[::stride]
    if selected[-1] != selected_source[-1]:
        selected.append(selected_source[-1])
    if max_pairs:
        selected = selected[:max_pairs + 1]
    methods = (*available_methods(), "adaptive")
    results = {}
    run_started, cpu_started = time.perf_counter(), time.process_time()
    cv2.setNumThreads(1)
    cv2.setRNGSeed(7)
    for method in methods:
        geometries = ("essential",) if method == "adaptive" else ("essential", "homography")
        for geometry in geometries:
            key = f"{method}_{geometry}"
            records, errors, latencies = [], [], []
            for old, new in zip(selected, selected[1:]):
                old_gt, new_gt = (match_pose(poses, old.timestamp, .02),
                                  match_pose(poses, new.timestamp, .02))
                if old_gt is None or new_gt is None:
                    records.append({"accepted": False, "reason": "groundtruth_timestamp_unmatched"})
                    continue
                first, second = cv2.imread(str(old.path), cv2.IMREAD_GRAYSCALE), cv2.imread(
                    str(new.path), cv2.IMREAD_GRAYSCALE)
                frame_interval_s = new.timestamp - old.timestamp
                call_started = time.perf_counter()
                estimate = (estimate_adaptive(first, second, calibration, min_parallax_px,
                                              frame_interval_s, max_rotation_homography_ratio)
                            if method == "adaptive" else
                            estimate_pair(first, second, calibration, method, geometry,
                                          min_parallax_px, frame_interval_s,
                                          max_rotation_homography_ratio))
                call_latency = (time.perf_counter() - call_started) * 1000
                latencies.append(call_latency)
                rotation, direction, baseline = camera_motion_from_poses(old_gt, new_gt)
                error = None
                if estimate.translation_direction is not None and baseline >= min_baseline_m:
                    error = angular_error_deg(estimate.translation_direction, direction)
                    if estimate.translation_valid:
                        errors.append(error)
                records.append({"accepted": estimate.accepted,
                                "translation_accepted": estimate.translation_valid,
                                "method_selected": estimate.method,
                                "selection_reason": estimate.selection_reason,
                                "rotation_only_detected": estimate.rotation_only,
                                "homography_singular_ratio": estimate.homography_singular_ratio,
                                "frame_interval_s": frame_interval_s,
                                "reason": estimate.reason,
                                "matches": estimate.matches, "inliers": estimate.inliers,
                                "coverage": round(estimate.spatial_coverage, 5),
                                "parallax_px": round(estimate.median_parallax_px, 4),
                                "required_parallax_px": round(estimate.required_parallax_px, 4),
                                "rotation_projection_ratio": estimate.rotation_projection_ratio,
                                "candidate_direction_error_deg": None if error is None else round(error, 4),
                                "latency_ms": round(call_latency, 3),
                                "selected_method_latency_ms": round(estimate.latency_ms, 3),
                                "direction_error_deg": None if error is None else round(error, 4),
                                "baseline_m_groundtruth_only": round(float(baseline), 5)})
            accepted = sum(r.get("translation_accepted", False) for r in records)
            registrations = sum(r.get("accepted", False) for r in records)
            results[key] = {"method": method, "geometry": geometry,
                            "pairs": len(records), "accepted_translation": accepted,
                            "acceptance_rate": accepted / max(1, len(records)),
                            "accepted_registration": registrations,
                            "registration_rate": registrations / max(1, len(records)),
                            "candidate_pairs_with_groundtruth_direction": sum(
                                r.get("candidate_direction_error_deg") is not None for r in records),
                            "latency_median_ms": float(np.median(latencies)) if latencies else None,
                            "latency_p95_ms": float(np.percentile(latencies, 95)) if latencies else None,
                            "algorithm_fps": len(latencies) / (sum(latencies) / 1000)
                            if latencies and sum(latencies) else 0.0,
                            "direction_error_deg": summarize_errors(errors) if errors else None,
                            "pairs_detail": records}
    wall_elapsed = time.perf_counter() - run_started
    cpu_elapsed = time.process_time() - cpu_started
    return {"dataset": dataset.name, "split_role": split_role,
            "split_note": "Thresholds are supplied by the caller; use xyz only for tuning and a separate sequence for held-out reporting.",
            "stride": stride, "opencv_version": cv2.__version__,
            "camera_fps_resampled": camera_fps,
            "opencv_threads": cv2.getNumThreads(),
            "evaluation_wall_seconds": wall_elapsed,
            "evaluation_cpu_seconds": cpu_elapsed,
            "evaluation_cpu_percent_total": 100 * cpu_elapsed / max(wall_elapsed, 1e-9),
            "min_parallax_px_at_22fps_640w": min_parallax_px,
            "max_rotation_homography_singular_ratio": max_rotation_homography_ratio,
            "min_gt_baseline_m": min_baseline_m,
            "parallax_threshold_reference_width_px": 640,
            "methods_available": list(methods), "models": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--stride", type=int, default=10)
    parser.add_argument("--camera-fps", type=float, default=22.0,
                        help="resample to this nominal camera FPS before stride; use 0 for native timestamps")
    parser.add_argument("--max-pairs", type=int)
    parser.add_argument("--min-parallax-px", type=float, default=2.4,
                        help="threshold for 640-wide 22 FPS; scaled by actual pair interval and width")
    parser.add_argument("--min-baseline-m", type=float, default=.05)
    parser.add_argument("--split-role", choices=("training", "held_out_evaluation",
                                                   "degeneracy_diagnostic"),
                        default="held_out_evaluation")
    parser.add_argument("--rotation-homography-ratio", type=float, default=1.05)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate(args.dataset, args.stride, args.max_pairs,
                      args.min_parallax_px, args.min_baseline_m, args.split_role,
                      args.rotation_homography_ratio,
                      args.camera_fps if args.camera_fps > 0 else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: {"accepted_translation": val["accepted_translation"],
                           "acceptance_rate": round(val["acceptance_rate"], 4),
                           "direction_error_deg": val["direction_error_deg"]}
                      for key, val in report["models"].items()}, indent=2))


if __name__ == "__main__":
    main()
