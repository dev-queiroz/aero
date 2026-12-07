"""Reproducible synthetic audit of geometric and temporal place confirmation."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np

from aero_visual_navigation import IncrementalVisualMapper, RelocalizationConfirmer


class _UnusedOdometry:
    pass


def _scene(seed, width=640, height=480):
    rng = np.random.default_rng(seed)
    image = np.full((height, width), int(rng.integers(15, 45)), dtype=np.uint8)
    for _ in range(420):
        x, y = rng.integers(8, width - 8), rng.integers(8, height - 8)
        color = int(rng.integers(90, 256))
        if rng.random() < .5:
            cv2.circle(image, (int(x), int(y)), int(rng.integers(1, 5)), color, -1)
        else:
            cv2.line(image, (int(x), int(y)),
                     (int(x + rng.integers(-8, 9)), int(y + rng.integers(-8, 9))),
                     color, int(rng.integers(1, 3)))
    return image


def _features(mapper, image):
    return mapper.orb.detectAndCompute(image, None)


def _candidate(mapper, image, frame_index):
    keypoints, descriptors = _features(mapper, image)
    mapper._current_keypoints = keypoints or []
    return mapper._place_match(frame_index, descriptors)


def evaluate_relocalization(seed=31, trials_per_class=20):
    if not isinstance(trials_per_class, int) or trials_per_class < 1:
        raise ValueError("trials_per_class must be a positive integer")
    cv2.setNumThreads(1)
    cv2.setRNGSeed(seed)
    rng = np.random.default_rng(seed)
    records = []
    start, cpu_start = time.perf_counter(), time.process_time()
    latency_ms = []
    for trial in range(trials_per_class * 2):
        positive = trial < trials_per_class
        reference = _scene(seed + trial * 2)
        distractor = reference if positive else _scene(seed + trial * 2 + 1)
        mapper = IncrementalVisualMapper(_UnusedOdometry(), place_min_inliers=20,
                                         place_min_frame_gap=10)
        keypoints, descriptors = _features(mapper, reference)
        mapper.keyframes = [{"frame_index": 0, "keypoints": keypoints or [],
                             "descriptors": descriptors}]
        confirmer = RelocalizationConfirmer(window=3, required=2)
        candidate_count, confirmed = 0, False
        trial_started = time.perf_counter()
        for frame_index in (10, 11, 12):
            if positive:
                dx, dy = rng.integers(-5, 6, size=2)
                current = cv2.warpAffine(distractor,
                                         np.float32([[1, 0, dx], [0, 1, dy]]),
                                         (reference.shape[1], reference.shape[0]))
                if frame_index == 11:
                    current = cv2.convertScaleAbs(current, alpha=.82, beta=22)
            else:
                current = distractor
            candidate = _candidate(mapper, current, frame_index)
            candidate_id = candidate["frame_index"] if candidate else None
            candidate_count += candidate is not None
            confirmed = confirmed or confirmer.observe(candidate_id)
        latency_ms.append((time.perf_counter() - trial_started) * 1000)
        records.append({"trial": trial, "ground_truth_same_place": positive,
                        "candidate_frames": int(candidate_count),
                        "confirmed_place": bool(confirmed),
                        "correct": bool(confirmed == positive)})
    positives = [item for item in records if item["ground_truth_same_place"]]
    negatives = [item for item in records if not item["ground_truth_same_place"]]
    false_negative = sum(not item["confirmed_place"] for item in positives)
    false_positive = sum(item["confirmed_place"] for item in negatives)
    elapsed, cpu_elapsed = time.perf_counter() - start, time.process_time() - cpu_start
    return {"source": "SIMULATED", "physical_measurement": False,
            "synthetic_only": True, "seed": seed,
            "confirmation": "2_of_3", "trials": len(records),
            "positive_trials": len(positives), "negative_trials": len(negatives),
            "false_positive_trials": false_positive,
            "false_negative_trials": false_negative,
            "false_positive_rate": false_positive / max(1, len(negatives)),
            "false_negative_rate": false_negative / max(1, len(positives)),
            "candidate_detection_rate_positive_frames":
            sum(item["candidate_frames"] for item in positives) / max(1, 3 * len(positives)),
            "latency_median_ms": float(np.median(latency_ms)),
            "latency_p95_ms": float(np.percentile(latency_ms, 95)),
            "evaluation_wall_seconds": elapsed,
            "evaluation_cpu_percent_total": 100 * cpu_elapsed / max(elapsed, 1e-9),
            "records": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=31)
    parser.add_argument("--trials-per-class", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate_relocalization(args.seed, args.trials_per_class)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("trials", "false_positive_rate", "false_negative_rate",
                       "candidate_detection_rate_positive_frames", "latency_median_ms",
                       "latency_p95_ms", "evaluation_wall_seconds")}, indent=2))


if __name__ == "__main__":
    main()
