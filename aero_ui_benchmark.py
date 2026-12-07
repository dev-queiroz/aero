"""Reproducible Linux/X11 local Control Center recording and resource benchmark."""

import argparse
import json
import os
import statistics
import time
import tkinter as tk
from pathlib import Path

import cv2

from aero_control_center import AeroControlCenter
from aero_media import AsyncMediaRecorder

try:
    import resource
except ImportError:
    resource = None


def summarize_timestamps(timestamps, elapsed_s):
    if not timestamps or elapsed_s <= 0:
        raise ValueError("frames and positive elapsed time are required")
    deltas = [second - first for first, second in zip(timestamps, timestamps[1:])]
    result = {"frames": len(timestamps), "observed_fps": round(len(timestamps) / elapsed_s, 3)}
    if deltas:
        ordered = sorted(deltas)
        result["interval_median_ms"] = round(statistics.median(ordered) * 1000, 3)
        result["interval_p95_ms"] = round(ordered[int(.95 * (len(ordered) - 1))] * 1000, 3)
    return result


def benchmark(duration_s, fps, resolution, output):
    root = tk.Tk()
    app = AeroControlCenter(root)
    root.geometry("1220x780")
    root.update()
    app.recorder = AsyncMediaRecorder(fps, resolution)
    initial_peak_rss_mb = (round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
                           if resource and os.name == "posix" else None)
    start = time.monotonic()
    cpu_start = time.process_time()
    sampled_rss_mb = 0.0
    next_rss_sample = start
    try:
        app.toggle_recording()
        while time.monotonic() - start < duration_s:
            root.update()
            if time.monotonic() >= next_rss_sample and Path("/proc/self/status").exists():
                for line in Path("/proc/self/status").read_text().splitlines():
                    if line.startswith("VmRSS:"):
                        sampled_rss_mb = max(sampled_rss_mb, int(line.split()[1]) / 1024)
                        break
                next_rss_sample += .25
            time.sleep(.01)
        app.toggle_recording()
        elapsed = time.monotonic() - start
        cpu_percent = 100 * (time.process_time() - cpu_start) / elapsed
        path = app.recorder.path
        manifest = json.loads(path.with_suffix(".telemetry.json").read_text(encoding="utf-8"))
        timestamps = [record["timestamp_s"] for record in manifest["frames"]]
        ram_mb = None
        if resource:
            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            ram_mb = round(rss / (1024 if os.name == "posix" else 1024 * 1024), 1)
        capture = cv2.VideoCapture(str(path))
        decoded = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        capture.release()
        report = {"source": "SIMULATED", "window": [1220, 780],
                  "requested_resolution": list(resolution), "nominal_fps": fps,
                  "elapsed_wall_s": round(elapsed, 3),
                  "cpu_percent_of_one_core": round(cpu_percent, 1),
                  "peak_rss_mb": ram_mb, "encoded_frames": decoded,
                  "initial_peak_rss_mb": initial_peak_rss_mb,
                  "sampled_peak_rss_mb": round(sampled_rss_mb, 1),
                  "dropped_pending_frames": app.recorder.dropped_frames,
                  "video": str(path.resolve()),
                  **summarize_timestamps(timestamps, elapsed)}
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
    finally:
        app.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=6.0)
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--output", type=Path,
                        default=Path("resultados/control-center/phase3-ui-benchmark.json"))
    args = parser.parse_args()
    if not 1 <= args.duration <= 120:
        parser.error("duration must be between 1 and 120 seconds")
    print(json.dumps(benchmark(args.duration, args.fps, (args.width, args.height), args.output)))


if __name__ == "__main__":
    main()
