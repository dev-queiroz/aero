"""Synthetic planar-motion checks for the downward-camera displacement helper."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from aero_visual_navigation import bottom_camera_displacement


def _texture(width, height, seed, mode, brightness):
    rng = np.random.default_rng(seed)
    if mode == "textured":
        image = np.zeros((height, width), dtype=np.uint8)
        for x, y in rng.integers([6, 6], [width - 6, height - 6], size=(max(100, width * height // 1400), 2)):
            cv2.circle(image, (int(x), int(y)), int(rng.integers(1, 4)),
                       int(rng.integers(90, 256)), -1)
        image = cv2.GaussianBlur(image, (3, 3), .5)
    elif mode == "low_texture":
        image = np.full((height, width), 125, dtype=np.uint8)
        cv2.line(image, (0, height // 2), (width, height // 2 + 1), 128, 1)
    else:
        raise ValueError("unknown texture profile")
    return np.clip(image.astype(np.float32) * brightness, 0, 255).astype(np.uint8)


def _track_pair(first, second):
    points = cv2.goodFeaturesToTrack(first, maxCorners=600, qualityLevel=.008,
                                    minDistance=6, blockSize=7)
    if points is None or len(points) < 8:
        return None, 0
    moved, status, _ = cv2.calcOpticalFlowPyrLK(first, second, points, None)
    if moved is None or status is None:
        return None, 0
    returned, back_status, _ = cv2.calcOpticalFlowPyrLK(second, first, moved, None)
    if returned is None or back_status is None:
        return None, 0
    old, new, back = points.reshape(-1, 2), moved.reshape(-1, 2), returned.reshape(-1, 2)
    valid = ((status.ravel() == 1) & (back_status.ravel() == 1) &
             (np.linalg.norm(old - back, axis=1) <= 1.5))
    if valid.sum() < 8:
        return None, int(valid.sum())
    return np.median(new[valid] - old[valid], axis=0), int(valid.sum())


def evaluate_bottom_camera(seed=23, profiles=("textured", "low_texture")):
    """Exercise known planar translations across height, resolution and lighting.

    The synthetic scene uses a nadir pinhole camera and pure in-plane motion.
    It does not model T6 optics, rolling shutter, lens distortion or measured
    camera intrinsics; all meter errors are only recoverability in this setup.
    """
    cv2.setNumThreads(1)
    records, rejected = [], Counter()
    case_id = 0
    for mode in profiles:
        for width, height_px in ((320, 240), (640, 480)):
            fx = width * .875
            fy = height_px * .875
            intrinsic = np.array([[fx, 0, width / 2], [0, fy, height_px / 2], [0, 0, 1.]])
            for height_m in (.5, 1., 2.):
                translation_m = np.array([-.04, .025, 0.])
                translation_px = np.array([fx * translation_m[0] / height_m,
                                           fy * translation_m[1] / height_m])
                transform = np.array([[1., 0, translation_px[0]],
                                      [0, 1., translation_px[1]], [0, 0, 1.]])
                for light in (.5, 1.):
                    case_id += 1
                    first = _texture(width, height_px, seed + case_id, mode, light)
                    second = cv2.warpPerspective(first, transform, (width, height_px),
                                                 flags=cv2.INTER_LINEAR,
                                                 borderMode=cv2.BORDER_CONSTANT)
                    flow, tracks = _track_pair(first, second)
                    key = f"{mode}|{width}x{height_px}|h={height_m}|light={light}"
                    if flow is None:
                        rejected[mode] += 1
                        records.append({"case": key, "accepted": False,
                                        "reason": "low_texture_or_tracking_loss",
                                        "tracks": tracks, "expected_translation_m":
                                        [-float(translation_m[0]), -float(translation_m[1])]})
                        continue
                    estimate = bottom_camera_displacement(flow, fx=fx, fy=fy,
                                                         height_m=height_m)
                    expected = -translation_m[:2]
                    position_error = float(np.linalg.norm(
                        np.array([estimate.dx_m, estimate.dy_m]) - expected))
                    records.append({"case": key, "accepted": True, "reason": "",
                                    "tracks": tracks, "flow_px": flow.round(4).tolist(),
                                    "expected_translation_m": expected.round(6).tolist(),
                                    "estimated_translation_m": [estimate.dx_m, estimate.dy_m],
                                    "position_error_m": position_error,
                                    "scale_metric_only_from_supplied_height": estimate.scale_metric})
    accepted = [item for item in records if item["accepted"]]
    errors = [item["position_error_m"] for item in accepted]
    return {"source": "SIMULATED", "physical_measurement": False,
            "assumptions": ["planar static surface", "nadir pinhole camera",
                            "known supplied height and focal length", "translation-only warp",
                            "no lens distortion or rolling shutter"],
            "seed": seed, "cases": len(records), "accepted": len(accepted),
            "acceptance_rate": len(accepted) / max(1, len(records)),
            "median_position_error_m": float(np.median(errors)) if errors else None,
            "p90_position_error_m": float(np.percentile(errors, 90)) if errors else None,
            "rejections": dict(rejected), "records": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=23)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--profile", action="append", choices=("textured", "low_texture"))
    args = parser.parse_args()
    report = evaluate_bottom_camera(args.seed, tuple(args.profile or ("textured", "low_texture")))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("source", "cases", "accepted", "acceptance_rate",
                       "median_position_error_m", "p90_position_error_m", "rejections")}, indent=2))


if __name__ == "__main__":
    main()
