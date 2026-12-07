"""Explicitly selected local webcam source with a latest-frame-only worker."""

import math
import queue
import threading
import time
from collections import deque

import cv2
import numpy as np


class WebcamFrameSource:
    """Open one locally selected OpenCV device; never probes devices automatically."""

    def __init__(self, device_index, *, capture_factory=cv2.VideoCapture, poll_interval_s=0.01):
        if isinstance(device_index, bool) or not isinstance(device_index, int) or device_index < 0:
            raise ValueError("webcam device index must be a non-negative integer")
        if not math.isfinite(poll_interval_s) or poll_interval_s <= 0:
            raise ValueError("poll interval must be positive and finite")
        self.device_index = device_index
        self.capture_factory = capture_factory
        self.poll_interval_s = poll_interval_s
        self._frames = queue.Queue(maxsize=1)
        self._events = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        self._thread = None
        self._closed = False
        self.dropped_frames = 0
        self._arrivals = deque(maxlen=60)

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self._closed:
            raise RuntimeError("webcam source is closed")
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._capture, name="AERO-webcam", daemon=True)
        self._thread.start()

    def _latest(self, target, item):
        try:
            target.put_nowait(item)
        except queue.Full:
            try:
                target.get_nowait()
                self.dropped_frames += 1
            except queue.Empty:
                pass
            target.put_nowait(item)

    def _capture(self):
        capture = None
        try:
            capture = self.capture_factory(self.device_index)
            if not capture.isOpened():
                self._latest(self._events, f"webcam device {self.device_index} could not be opened")
                return
            while not self._stop.is_set():
                ok, frame = capture.read()
                if not ok or frame is None:
                    self._latest(self._events, f"webcam device {self.device_index} frame read failed")
                    self._stop.wait(0.05)
                    continue
                if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or
                        frame.ndim != 3 or frame.shape[2] != 3 or min(frame.shape[:2]) < 2):
                    self._latest(self._events, "webcam returned an invalid BGR frame")
                    self._stop.wait(0.05)
                    continue
                arrival = time.monotonic()
                self._arrivals.append(arrival)
                if len(self._arrivals) > 1:
                    differences = np.diff(np.asarray(self._arrivals))
                    fps = (len(self._arrivals) - 1) / (self._arrivals[-1] - self._arrivals[0])
                    gap_p95_ms = float(np.percentile(differences, 95) * 1000)
                else:
                    fps = gap_p95_ms = None
                self._latest(self._frames, (frame.copy(), arrival, fps, gap_p95_ms))
                self._stop.wait(self.poll_interval_s)
        except Exception as exc:
            self._latest(self._events, f"webcam error: {type(exc).__name__}: {exc}")
        finally:
            if capture is not None:
                capture.release()

    def poll(self):
        try:
            return self._frames.get_nowait()
        except queue.Empty:
            return None

    def poll_event(self):
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def close(self, wait=True):
        self._closed = True
        self._stop.set()
        if wait and self._thread is not None:
            self._thread.join(timeout=2)
