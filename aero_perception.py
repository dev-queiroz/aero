"""Local CPU detection and temporal tracking for simulated/recorded frames only."""

import time
from dataclasses import dataclass
from pathlib import Path

from studio_visao import MODELOS, Tracker, Yolox


@dataclass(frozen=True)
class PerceptionFrame:
    source: str
    detections: tuple[dict, ...]
    latency_ms: float
    fps: float
    selected_track_id: int | None
    framing_offset_x: float
    model_available: bool
    warning: str


class PerceptionPipeline:
    def __init__(self, detector=None, model_dir=MODELOS):
        self.tracker = Tracker()
        self.selected_track_id = None
        self.last_time = None
        self.frame_count = 0
        self.total_latency_ms = 0.0
        self.detector = detector
        self.warning = ""
        if detector is None:
            try:
                self.detector = Yolox(model_dir=model_dir)
                self.detector.net.setPreferableBackend(0)
            except (FileNotFoundError, OSError, ValueError) as exc:
                self.warning = f"Modelo CPU indisponível: {exc}"

    def select_track(self, track_id):
        self.selected_track_id = track_id

    def process(self, frame, source="RECORDED"):
        if source not in ("SIMULATED", "RECORDED", "T6_VIDEO", "WEBCAM"):
            raise ValueError("AI pipeline accepts simulated, recorded, guarded T6, or local webcam frames only")
        start = time.perf_counter()
        raw = self.detector.detect(frame) if self.detector is not None else []
        tracked = self.tracker.update(raw)
        detections = tuple({"track_id": int(key), "box": tuple(map(int, value[0])),
                            "label": value[1], "confidence": float(value[2])}
                           for key, value in tracked.items())
        latency = (time.perf_counter() - start) * 1000
        now = time.perf_counter()
        self.frame_count += 1
        self.total_latency_ms += latency
        elapsed = now - self.last_time if self.last_time else 0
        self.last_time = now
        fps = 1 / elapsed if elapsed > 0 else 0.0
        selected = next((item for item in detections if item["track_id"] == self.selected_track_id), None)
        center_x = frame.shape[1] / 2
        offset = max(-1.0, min(1.0, (center_x - (selected["box"][0] + selected["box"][2] / 2)) /
                               max(center_x, 1))) if selected else 0.0
        return PerceptionFrame(source, detections, latency, fps,
                               self.selected_track_id if selected else None, offset,
                               self.detector is not None, self.warning)

    @property
    def mean_latency_ms(self):
        return self.total_latency_ms / max(1, self.frame_count)
