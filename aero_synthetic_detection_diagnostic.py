"""Reproduce object detections on deterministic synthetic negative scenes."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import cv2
import numpy as np

from aero_detection_eval import match_detections
from aero_detection_models import NanoDetCPU
from studio_visao import MODELOS, Yolox


def synthetic_scenes():
    scenes = {"blank": np.full((480, 640, 3), 220, np.uint8)}
    for radius in (40, 80, 120):
        image = np.full((480, 640, 3), 220, np.uint8)
        # Abstract geometry only, not a photographic umbrella/object.
        cv2.ellipse(image, (320, 220), (radius, radius // 2), 0, 180, 360,
                    (40, 60, 180), -1)
        cv2.line(image, (320, 220), (320, 390), (30, 30, 30), 8)
        scenes[f"abstract_canopy_{radius}px"] = image
    return scenes


def evaluate(output_dir, threshold=.35):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    model_paths = {
        "YOLOX": MODELOS / "object_detection_yolox_2022nov_int8bq.onnx",
        "NanoDet": MODELOS / "nanodet" / "object_detection_nanodet_2022nov.onnx",
    }
    detectors = {"YOLOX": Yolox(),
                 "NanoDet": NanoDetCPU(model_paths["NanoDet"], MODELOS / "coco.names",
                                        threshold=threshold)}
    records = []
    for scene_id, image in synthetic_scenes().items():
        image_path = output_dir / f"{scene_id}.png"
        cv2.imwrite(str(image_path), image)
        for name, detector in detectors.items():
            start = time.perf_counter()
            predictions = detector.detect(image)
            latency = (time.perf_counter() - start) * 1000
            # Negative synthetic scene annotations are intentionally empty.
            counts = match_detections(predictions, [], {"umbrella"})
            records.append({"scene_id": scene_id, "model": name,
                            "empty_ground_truth": True, "detections": [
                                {"label": label, "raw_score": float(score),
                                 "box_xywh": list(map(int, box))}
                                for box, label, score in predictions],
                            "umbrella_fp": counts["fp"],
                            "latency_ms": round(latency, 3)})
    reports = []
    for name, path in model_paths.items():
        reports.append({"model": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "bytes": path.stat().st_size})
    report = {"schema": "aero-synthetic-object-diagnostic-v1",
              "source": "SIMULATED", "annotation_note":
              "All images are synthetic and annotated empty; the abstract canopy motif is not a photograph.",
              "threshold": threshold, "models": reports, "records": records,
              "umbrella_false_positives": {name: sum(row["umbrella_fp"] for row in records
                                                     if row["model"] == name)
                                           for name in detectors}}
    (output_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        default=Path("resultados/phase06/synthetic-detection"))
    args = parser.parse_args()
    print(json.dumps(evaluate(args.output_dir), indent=2))
