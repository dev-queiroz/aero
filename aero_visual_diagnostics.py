"""Offline visual diagnostics for passive, locally recorded camera sessions.

The tool reads raw JPEGs preserved beside Control Center video sidecars. It can
compare relative direction with manually entered displacement references, but
does not infer metric monocular scale or emit flight commands.
"""

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from aero_visual_odometry import CameraCalibration, VisualOdometry


def camera_translation_direction_error(reference_translation, estimated_direction):
    """Compare camera motion vectors; estimate is recoverPose's opposite t direction."""
    reference = np.asarray(reference_translation, dtype=np.float64).reshape(3)
    estimate = np.asarray(estimated_direction, dtype=np.float64).reshape(3)
    if (not np.isfinite(reference).all() or np.linalg.norm(reference) < 1e-9 or
            not np.isfinite(estimate).all() or np.linalg.norm(estimate) < 1e-9):
        raise ValueError("reference and estimate must be finite nonzero 3D directions")
    # recoverPose translation is the second camera's extrinsic translation t.
    cosine = float(np.clip(np.dot(-reference, estimate) /
                           (np.linalg.norm(reference) * np.linalg.norm(estimate)), -1, 1))
    return {"angular_error_deg": float(np.degrees(np.arccos(cosine))),
            "scale_metric": False, "reference_units": "manual displacement units"}


def _load_calibrations(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cameras = data.get("cameras")
    if not isinstance(cameras, dict) or not cameras:
        raise ValueError("calibration store must contain per-camera entries")
    result = {}
    for camera_id, item in cameras.items():
        result[camera_id] = CameraCalibration(np.asarray(item["intrinsic"]),
                                              np.asarray(item["distortion"]),
                                              tuple(item["image_size"]))
    return result


def _load_references(path):
    if path is None:
        return []
    result = []
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            start, end = int(row["start_frame"]), int(row["end_frame"])
            vector = tuple(float(row[f"d{axis}_camera"]) for axis in "xyz")
            if start < 0 or end <= start or not np.isfinite(vector).all() or np.linalg.norm(vector) < 1e-9:
                raise ValueError("reference rows need ordered frames and nonzero finite dx/dy/dz")
            result.append({"start_frame": start, "end_frame": end, "vector": vector,
                           "camera_id": row.get("camera_id") or None})
    return result


def analyze_capture(video_path, calibration_path, output_path, reference_csv=None):
    video_path, output_path = Path(video_path), Path(output_path)
    sidecar = video_path.with_suffix(".telemetry.json")
    manifest = json.loads(sidecar.read_text(encoding="utf-8"))
    if manifest.get("source") not in ("T6_VIDEO", "WEBCAM", "RECORDED"):
        raise ValueError("visual diagnostic requires a locally recorded or captured source")
    calibrations = _load_calibrations(calibration_path)
    references = _load_references(reference_csv)
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise OSError("recorded video cannot be opened")
    records, errors, method_counts, rejected = [], [], Counter(), Counter()
    previous_frame, previous_camera, estimator = None, None, None
    previous_timestamp = None
    camera_switches, missing_raw = 0, 0
    try:
        for item in manifest.get("frames", []):
            frame_index = int(item["frame_index"])
            telemetry = item.get("telemetry") or {}
            diagnostic = telemetry.get("visual_diagnostic") or {}
            camera_id = diagnostic.get("camera_id") or "unknown"
            timestamp = float(diagnostic.get("source_capture_timestamp")
                              if diagnostic.get("source_capture_timestamp") is not None
                              else item["timestamp_s"])
            raw_name = diagnostic.get("raw_frame_path")
            frame = None
            if raw_name:
                raw_path = (video_path.parent / raw_name).resolve()
                if not raw_path.is_relative_to(video_path.parent.resolve()):
                    raise ValueError("raw-frame path escapes the capture directory")
                data = raw_path.read_bytes()
                expected_hash = diagnostic.get("raw_frame_sha256")
                if expected_hash and hashlib.sha256(data).hexdigest() != expected_hash:
                    raise ValueError(f"raw-frame SHA-256 mismatch at frame {frame_index}")
                frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                missing_raw += 1
                ok, frame = capture.read()
                if not ok:
                    records.append({"frame_index": frame_index, "timestamp_s": timestamp,
                                    "camera_id": camera_id, "accepted": False,
                                    "reason": "frame_unavailable"})
                    rejected["frame_unavailable"] += 1
                    continue
            if camera_id not in calibrations:
                raise ValueError(f"no saved calibration for camera {camera_id}")
            calibration = calibrations[camera_id]
            if frame.shape[1::-1] != calibration.image_size:
                raise ValueError(f"frame {frame_index} size differs from calibration for {camera_id}")
            if camera_id != previous_camera:
                if previous_camera is not None:
                    camera_switches += 1
                previous_frame, estimator = None, VisualOdometry(calibration, method="adaptive")
            if previous_frame is None:
                records.append({"frame_index": frame_index, "timestamp_s": timestamp,
                                "camera_id": camera_id, "accepted": False,
                                "reason": "first_frame_or_camera_change"})
                previous_frame, previous_camera, previous_timestamp = frame, camera_id, timestamp
                continue
            motion = estimator.estimate(previous_frame, frame, source="RECORDED",
                                        frame_interval_s=max(timestamp - previous_timestamp, 1e-3))
            row = {"frame_index": frame_index, "timestamp_s": timestamp,
                   "camera_id": camera_id, "source_gap_ms":
                   None if previous_timestamp is None else (timestamp - previous_timestamp) * 1000,
                   "accepted": motion.valid, "reason": motion.reason,
                   "method": motion.method, "geometry": motion.geometry,
                   "matches": motion.matches, "inliers": motion.inliers,
                   "spatial_coverage": motion.spatial_coverage,
                   "parallax_px": motion.parallax_px,
                   "confidence_index": motion.confidence,
                   "confidence_is_calibrated_probability": False,
                   "algorithm_latency_ms": motion.latency_ms,
                   "relative_translation_direction": list(motion.translation_direction),
                   "scale_metric": False,
                   "physical_command_transmitted": False,
                   "physical_telemetry_available": False}
            method_counts[motion.method] += 1
            if motion.valid:
                advice = estimator.optical_flow(previous_frame, frame)
                row["suggestion_only"] = ({"correction_px": [-advice.displacement_px[0],
                                                               -advice.displacement_px[1]],
                                           "confidence_index": advice.confidence,
                                           "transmitted": False} if advice.valid else None)
            else:
                rejected[motion.reason or "unspecified"] += 1
                row["suggestion_only"] = None
            reference = next((entry for entry in references
                              if entry["start_frame"] < frame_index <= entry["end_frame"] and
                              (entry["camera_id"] is None or entry["camera_id"] == camera_id)), None)
            if reference:
                row["manual_reference"] = list(reference["vector"])
                row["reference_units"] = "manual displacement units; direction only"
                if motion.valid:
                    comparison = camera_translation_direction_error(reference["vector"],
                                                                    motion.translation_direction)
                    row["direction_error_deg"] = comparison["angular_error_deg"]
                    errors.append(comparison["angular_error_deg"])
                else:
                    row["reference_rejected"] = True
            records.append(row)
            previous_frame, previous_camera, previous_timestamp = frame, camera_id, timestamp
    finally:
        capture.release()
    estimates = [row for row in records if row.get("relative_translation_direction")]
    manual_rows = [row for row in records if "manual_reference" in row]
    report = {"schema": "aero-passive-visual-diagnostics-v1", "source": manifest["source"],
              "physical_operation": False, "scale_metric": False,
              "input_video": video_path.name, "raw_frames_missing": missing_raw,
              "camera_switches": camera_switches, "calibrations": sorted(calibrations),
              "frames": len(records), "direction_estimates": len(estimates),
              "accepted_translation": sum(bool(row.get("accepted")) for row in records),
              "rejection_reasons": dict(rejected), "methods": dict(method_counts),
              "manual_reference_pairs": len(manual_rows),
              "manual_reference_accepted": sum(not row.get("reference_rejected", False)
                                                for row in manual_rows),
              "manual_direction_error_deg": {
                  "mean": float(np.mean(errors)), "median": float(np.median(errors)),
                  "p90": float(np.percentile(errors, 90))} if errors else None,
              "confidence_semantics": "heuristic index, not calibrated probability",
              "absolute_position_or_metric_monocular_scale": False, "records": records}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True,
                        help="Control Center capture video with its .telemetry.json sidecar")
    parser.add_argument("--calibrations", type=Path, required=True,
                        help="CalibrationAssistant camera store JSON")
    parser.add_argument("--references", type=Path,
                        help="CSV: start_frame,end_frame,dx_camera,dy_camera,dz_camera[,camera_id]")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = analyze_capture(args.video, args.calibrations, args.output, args.references)
    print(json.dumps({key: report[key] for key in (
        "frames", "direction_estimates", "accepted_translation", "rejection_reasons",
        "camera_switches", "manual_direction_error_deg", "raw_frames_missing")}, indent=2))


if __name__ == "__main__":
    main()
