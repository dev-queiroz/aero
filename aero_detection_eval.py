"""Reproducible, local CPU detection benchmark on recorded labeled images.

Inputs are explicit files and annotations. No camera, network, transport or motors.
"""

import argparse
import hashlib
import json
import os
import platform
import statistics
import time
from pathlib import Path

import cv2
import numpy as np

from studio_visao import MODELOS, Yolox, overlap
from aero_detection_models import NanoDetCPU

try:
    import resource
except ImportError:  # Windows, where Linux /proc and resource are unavailable.
    resource = None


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


def _rss_mb():
    status = Path("/proc/self/status")
    if status.exists():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    if os.name == "nt":
        try:
            import ctypes

            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                            ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            process = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
                return counters.WorkingSetSize / (1024 * 1024)
        except (AttributeError, OSError):
            return None
    return None


def _peak_rss_mb():
    if resource is not None:
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (
            1024 if os.name != "darwin" else 1024 * 1024)
    if os.name == "nt":
        try:
            import ctypes
            # Reuse the process counters to expose Windows PeakWorkingSetSize.
            class Counters(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            value = Counters(); value.cb = ctypes.sizeof(value)
            if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),
                                                        ctypes.byref(value), value.cb):
                return value.PeakWorkingSetSize / (1024 * 1024)
        except (AttributeError, OSError):
            return None
    return None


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


def mean_average_precision(predictions_by_image, truths_by_image, classes,
                           thresholds=tuple(i / 100 for i in range(50, 96, 5))):
    """COCO-style 101-point interpolated AP over explicit image/class annotations."""
    class_aps = {}
    for label in sorted(classes):
        total_truth = sum(sum(gt_label == label for gt_label, _ in truth)
                          for truth in truths_by_image)
        if not total_truth:
            continue
        threshold_aps = []
        for threshold in thresholds:
            ranked = [(float(score), image_index, box)
                      for image_index, predictions in enumerate(predictions_by_image)
                      for box, predicted_label, score in predictions if predicted_label == label]
            ranked.sort(key=lambda item: -item[0])
            matched = [set() for _ in truths_by_image]
            true_positive, false_positive = [], []
            for _score, image_index, box in ranked:
                candidates = [(overlap(box, gt_box), index)
                              for index, (gt_label, gt_box) in enumerate(truths_by_image[image_index])
                              if gt_label == label and index not in matched[image_index]]
                best_iou, best_index = max(candidates, default=(0.0, -1))
                if best_iou >= threshold:
                    matched[image_index].add(best_index)
                    true_positive.append(1)
                    false_positive.append(0)
                else:
                    true_positive.append(0)
                    false_positive.append(1)
            if not ranked:
                threshold_aps.append(0.0)
                continue
            tp = np.cumsum(true_positive)
            fp = np.cumsum(false_positive)
            recall = tp / total_truth
            precision = tp / np.maximum(tp + fp, 1)
            threshold_aps.append(float(np.mean([
                precision[recall >= target].max() if np.any(recall >= target) else 0.0
                for target in np.linspace(0, 1, 101)])))
        class_aps[label] = {"AP50": threshold_aps[0], "AP50_95": float(np.mean(threshold_aps))}
    valid = list(class_aps.values())
    return {"per_class": class_aps,
            "mAP50": float(np.mean([value["AP50"] for value in valid])) if valid else None,
            "mAP50_95": float(np.mean([value["AP50_95"] for value in valid])) if valid else None,
            "iou_thresholds": list(thresholds), "interpolation_points": 101}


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
    all_predictions, all_truths = [], []
    start_all = time.perf_counter()
    start_cpu = time.process_time()
    rss_start = _rss_mb()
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
        all_predictions.append(predictions)
        all_truths.append(truth)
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
        "average_precision": mean_average_precision(all_predictions, all_truths, classes),
        "latency_median_ms": statistics.median(latencies),
        "latency_p95_ms": _percentile(latencies, .95),
        "fps_inference_only": len(images) / total_inference_s,
        "fps_evaluation_loop": len(images) / elapsed_s,
        "current_rss_before_eval_mb": rss_start,
        "current_rss_after_eval_mb": _rss_mb(),
        "process_max_rss_mb": _peak_rss_mb(),
        "cpu_percent_total": 100 * (time.process_time() - start_cpu) / max(elapsed_s, 1e-9),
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
    parser.add_argument("--detector", choices=("yolox", "nanodet"), default="yolox")
    parser.add_argument("--model-path", type=Path)
    parser.add_argument("--labels", type=Path, default=MODELOS / "coco.names")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    default_model = (MODELOS / "object_detection_yolox_2022nov_int8bq.onnx"
                     if args.detector == "yolox" else
                     MODELOS / "nanodet" / "object_detection_nanodet_2022nov.onnx")
    model_path = args.model_path or default_model
    detector = (Yolox(model_dir=model_path.parent) if args.detector == "yolox"
                and args.model_path is None else
                NanoDetCPU(model_path, args.labels) if args.detector == "nanodet" else
                Yolox(model_dir=args.model_path.parent))
    report = evaluate(manifest, args.image_root, detector, warmup=args.warmup)
    report["model_file"] = model_path.name
    report["model_sha256"] = hashlib.sha256(model_path.read_bytes()).hexdigest()
    report["opencv_threads"] = cv2.getNumThreads()
    report["cpu"] = _cpu_name()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("images", "tp", "fp", "fn", "precision",
                                                  "recall", "fps_inference_only", "latency_median_ms",
                                                  "latency_p95_ms", "average_precision",
                                                  "current_rss_after_eval_mb", "process_max_rss_mb",
                                                  "cpu_percent_total")}, indent=2))


if __name__ == "__main__":
    main()
