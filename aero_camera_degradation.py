"""Deterministic T6-like camera limits for offline and simulated frames."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class CameraProfile:
    name: str
    resolution: tuple[int, int]
    fps: int


CAMERA_PROFILES = {
    "front": CameraProfile("front", (640, 480), 22),
    "bottom": CameraProfile("bottom", (240, 320), 15),
}


@dataclass(frozen=True)
class CameraDegradation:
    jpeg_quality: int = 78
    motion_blur_px: int = 0
    brightness: float = 1.0
    drop_probability: float = 0.0
    latency_min_ms: float = 20.0
    latency_max_ms: float = 90.0

    def __post_init__(self):
        if not isinstance(self.jpeg_quality, int) or not 1 <= self.jpeg_quality <= 100:
            raise ValueError("JPEG quality must be an integer from 1 to 100")
        if not isinstance(self.motion_blur_px, int) or not 0 <= self.motion_blur_px <= 31:
            raise ValueError("motion blur kernel must be an integer from 0 to 31")
        if not math.isfinite(self.brightness) or not 0.05 <= self.brightness <= 2:
            raise ValueError("brightness must be between 0.05 and 2")
        if not 0 <= self.drop_probability <= 1:
            raise ValueError("frame drop probability must be between 0 and 1")
        if (not math.isfinite(self.latency_min_ms) or not math.isfinite(self.latency_max_ms) or
                self.latency_min_ms < 0 or self.latency_max_ms < self.latency_min_ms):
            raise ValueError("latency bounds are invalid")


@dataclass(frozen=True)
class CameraFrame:
    camera: str
    frame: np.ndarray | None
    captured_at_s: float
    deliver_at_s: float
    dropped: bool
    source: str = "SIMULATED"


def simulate_degradation(frame, settings=CameraDegradation(), *, seed=1, timestamp_s=0.0,
                         profile="front"):
    if profile not in CAMERA_PROFILES:
        raise ValueError("camera profile must be front or bottom")
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3 or
            frame.shape[2] != 3 or not frame.size):
        raise ValueError("camera frame must be a non-empty uint8 BGR image")
    if not math.isfinite(timestamp_s):
        raise ValueError("capture timestamp must be finite")
    rng = random.Random(seed)
    if rng.random() < settings.drop_probability:
        return None
    width, height = CAMERA_PROFILES[profile].resolution
    image = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
    if settings.motion_blur_px:
        kernel = settings.motion_blur_px | 1
        weights = np.zeros((kernel, kernel), np.float32)
        weights[kernel // 2, :] = 1 / kernel
        image = cv2.filter2D(image, -1, weights)
    if settings.brightness != 1:
        image = cv2.convertScaleAbs(image, alpha=settings.brightness, beta=0)
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, settings.jpeg_quality])
    if not ok:
        raise RuntimeError("JPEG camera degradation encoding failed")
    decoded = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    if decoded is None:
        raise RuntimeError("JPEG camera degradation decoding failed")
    return decoded


class CameraChannelSimulator:
    """Single active camera selector; alternation explicitly models shared transport."""

    simultaneous = False

    def __init__(self, camera="front", settings=CameraDegradation(), seed=1):
        if camera not in CAMERA_PROFILES:
            raise ValueError("camera must be front or bottom")
        self.camera = camera
        self.settings = settings
        self.rng = random.Random(seed)
        self.switches = 0
        self.dropped_frames = 0
        self.delivered_frames = 0

    def switch_camera(self, camera):
        if camera not in CAMERA_PROFILES:
            raise ValueError("camera must be front or bottom")
        if camera != self.camera:
            self.camera = camera
            self.switches += 1
        return self.camera

    @property
    def profile(self):
        return CAMERA_PROFILES[self.camera]

    def process(self, frame, timestamp_s):
        seed = self.rng.randrange(0, 2**32)
        output = simulate_degradation(frame, self.settings, seed=seed,
                                      timestamp_s=timestamp_s, profile=self.camera)
        latency = self.rng.uniform(self.settings.latency_min_ms,
                                  self.settings.latency_max_ms) / 1000
        if output is None:
            self.dropped_frames += 1
        else:
            self.delivered_frames += 1
        return CameraFrame(self.camera, output, timestamp_s, timestamp_s + latency,
                           output is None)
