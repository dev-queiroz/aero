"""Reproducible, local CPU detection benchmark on recorded labeled images.

Inputs are explicit files and annotations. No camera, network, transport or motors.
"""

import argparse
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

import cv2
import numpy as np

from studio_visao import MODELOS, Yolox, overlap


def match_detections(predictions, ground_truth, classes, iou_threshold=.5):
    """Score each prediction against at most one same-class ground-truth box."""
    if not 0 < iou_threshold <= 1:
        raise ValueError("IoU threshold must be in (0, 1]")
    relevant = sorted((item for item in predictions if item[1] in classes),
                      key=lambda item: -item[2])
    available = set(range(len(ground_truth)))
    true_positive = false_positive = 0
    for box, label, _score in relevant:
        candidates = [(overlap(box, gt_box), index) for index, (gt_label, gt_box)
                      in enumerate(ground_truth) if index in available and gt_label == label]
        best_iou, best_index = max(candidates, default=(0, -1))
        if best_iou >= iou_threshold:
            true_positive += 1
            available.remove(best_index)
        else:
            false_positive += 1
    return {"tp": true_positive, "fp": false_positive, "fn": len(available)}


def _percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))]


def _cpu_name():
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.uname().processor or platform.uname().machine


def _ground_truth(item, width, height):
    output = []
    for annotation in item["ground_truth"]:
        label = annotation["label"]
        if "box_normalized" in annotation:
            xmin, ymin, xmax, ymax = annotation["box_normalized"]
            box = (round(xmin * width), round(ymin * height),
                   round((xmax - xmin) * width), round((ymax - ymin) * height))
        else:
            box = tuple(annotation["box"])
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
            raise ValueError(f"Invalid ground truth box in {item['id']}")
        output.append((label, box))
    return output


def evaluate(manifest, image_root, detector, warmup=2, iou_threshold=.5):
    """Evaluate fixed detector output, timing inference separately from file loading.

    Precision/recall here are micro averages for explicitly listed classes only.
    The image manifest must contain all selected-class boxes for each image.
    """
    classes = set(manifest["classes"])
    if not classes or not manifest["images"]:
        raise ValueError("Nonempty classes and images required")
    images = []
    for item in manifest["images"]:
        path = (Path(image_root) / item["file"]).resolve()
        if not path.is_relative_to(Path(image_root).resolve()):
            raise ValueError("Image path escapes image root")
        data = path.read_bytes()
        if item.get("sha256") and hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {item['id']}")
        frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError(f"Image cannot be decoded: {item['id']}")
        height, width = frame.shape[:2]
        truth = _ground_truth(item, width, height)
        if any(label not in classes for label, _ in truth):
            raise ValueError(f"Unselected ground-truth label: {item['id']}")
        images.append((item, frame, truth))
    for _ in range(max(0, warmup)):
        detector.detect(images[0][1])
    latencies = []
    totals = {"tp": 0, "fp": 0, "fn": 0}
    per_class = {label: {"tp": 0, "fp": 0, "fn": 0} for label in sorted(classes)}
    per_image = []
    start_all = time.perf_counter()
    for item, frame, truth in images:
        start = time.perf_counter()
        predictions = detector.detect(frame)
        latency_ms = (time.perf_counter() - start) * 1000
        latencies.append(latency_ms)
        counts = match_detections(predictions, truth, classes, iou_threshold)
        for key in totals:
            totals[key] += counts[key]
        for label in classes:
            label_counts = match_detections(predictions, [entry for entry in truth if entry[0] == label],
                                            {label}, iou_threshold)
            for key in totals:
                per_class[label][key] += label_counts[key]
        per_image.append({"id": item["id"], "latency_ms": latency_ms,
                          "ground_truth_boxes": len(truth), "detections_selected_classes":
                          sum(prediction[1] in classes for prediction in predictions), **counts})
    elapsed_s = time.perf_counter() - start_all
    total_inference_s = sum(latencies) / 1000

    def ratio(n, d):
        return n / d if d else None

    return {
        "schema_version": 1, "source": "RECORDED", "physical_operation": False,
        "dataset": manifest.get("dataset", "user-supplied"),
        "sample_selection": manifest.get("sample_selection", "explicit manifest"),
        "classes": sorted(classes), "images": len(images), "iou_threshold": iou_threshold,
        **totals, "precision": ratio(totals["tp"], totals["tp"] + totals["fp"]),
        "recall": ratio(totals["tp"], totals["tp"] + totals["fn"]),
        "per_class": {label: {**counts,
                               "precision": ratio(counts["tp"], counts["tp"] + counts["fp"]),
                               "recall": ratio(counts["tp"], counts["tp"] + counts["fn"])}
                      for label, counts in per_class.items()},
        "latency_median_ms": statistics.median(latencies),
        "latency_p95_ms": _percentile(latencies, .95),
        "fps_inference_only": len(images) / total_inference_s,
        "fps_evaluation_loop": len(images) / elapsed_s,
        "warmup_runs_excluded": max(0, warmup),
        "opencv_version": cv2.__version__, "python_version": platform.python_version(),
        "per_image": per_image,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--image-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--warmup", type=int, default=2)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    detector = Yolox()
    report = evaluate(manifest, args.image_root, detector, warmup=args.warmup)
    model_path = MODELOS / "object_detection_yolox_2022nov_int8bq.onnx"
    if not model_path.exists():
        model_path = MODELOS / "yolox_tiny.onnx"
    report["model_file"] = model_path.name
    report["model_sha256"] = hashlib.sha256(model_path.read_bytes()).hexdigest()
    report["opencv_threads"] = cv2.getNumThreads()
    report["cpu"] = _cpu_name()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("images", "tp", "fp", "fn", "precision",
                                                  "recall", "fps_inference_only", "latency_median_ms",
                                                  "latency_p95_ms")}, indent=2))


if __name__ == "__main__":
    main()
