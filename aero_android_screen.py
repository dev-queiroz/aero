"""Opt-in, receive-only Android display capture over an explicitly selected ADB USB device.

This captures rendered screen pixels, not original camera frames or a raw T6 stream.
The only device operation is ``adb exec-out screencap -p``; no taps, installs,
network forwarding, radio changes, or flight commands are issued.
"""

import math
import queue
import re
import subprocess
import threading
import time
from collections import deque

import cv2
import numpy as np


class AndroidAdbScreenSource:
    def __init__(self, serial, *, adb_path="adb", runner=subprocess.run,
                 interval_s=0.05, timeout_s=5.0):
        if not isinstance(serial, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", serial.strip()):
            raise ValueError("an explicit ADB device serial is required")
        if not isinstance(adb_path, str) or not adb_path.strip():
            raise ValueError("ADB executable path is required")
        if (isinstance(interval_s, bool) or not math.isfinite(interval_s) or
                interval_s <= 0 or interval_s > 2):
            raise ValueError("capture interval must be between 0 and 2 seconds")
        if (isinstance(timeout_s, bool) or not math.isfinite(timeout_s) or
                timeout_s <= 0 or timeout_s > 10):
            raise ValueError("ADB timeout must be between 0 and 10 seconds")
        self.serial = serial.strip()
        self.adb_path = adb_path.strip()
        self.runner = runner
        self.interval_s = interval_s
        self.timeout_s = timeout_s
        self._frames = queue.Queue(maxsize=1)
        self._events = queue.Queue(maxsize=4)
        self._arrivals = deque(maxlen=60)
        self._thread = None
        self._stop = threading.Event()
        self._closed = False
        self._capture_latency_ms = None
        self.dropped_frames = 0

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    @property
    def capture_latency_ms(self):
        """Host ADB screenshot round-trip plus PNG decode; not camera/network latency."""
        return self._capture_latency_ms

    def start(self):
        if self._closed:
            raise RuntimeError("Android screen source is closed")
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._capture, name="AERO-Android-ADB-screen", daemon=True)
        self._thread.start()

    @staticmethod
    def _latest(target, item, on_drop=None):
        try:
            target.put_nowait(item)
        except queue.Full:
            try:
                target.get_nowait()
                if on_drop:
                    on_drop()
            except queue.Empty:
                pass
            target.put_nowait(item)

    def _event(self, message):
        self._latest(self._events, message)

    def _capture(self):
        command = [self.adb_path, "-s", self.serial, "exec-out", "screencap", "-p"]
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                result = self.runner(command, capture_output=True, timeout=self.timeout_s, check=True)
                encoded = np.frombuffer(result.stdout, dtype=np.uint8)
                frame = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
                if (frame is None or frame.ndim != 3 or frame.shape[2] != 3 or
                        frame.dtype != np.uint8 or min(frame.shape[:2]) < 2):
                    self._event("invalid Android screen frame (PNG decode failed)")
                    self._stop.wait(self.interval_s)
                    continue
                captured_at = time.monotonic()
                self._capture_latency_ms = (captured_at - started) * 1000
                self._arrivals.append(captured_at)
                if len(self._arrivals) > 1:
                    gaps = np.diff(np.asarray(self._arrivals))
                    fps = (len(self._arrivals) - 1) / (self._arrivals[-1] - self._arrivals[0])
                    gap_p95_ms = float(np.percentile(gaps, 95) * 1000)
                else:
                    fps = gap_p95_ms = None
                self._latest(self._frames, (frame, captured_at, fps, gap_p95_ms),
                             on_drop=lambda: setattr(self, "dropped_frames", self.dropped_frames + 1))
            except (OSError, subprocess.SubprocessError, AttributeError) as exc:
                self._event(f"Android ADB screenshot failed: {type(exc).__name__}: {exc}")
                self._stop.wait(self.interval_s)
                continue
            self._stop.wait(self.interval_s)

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
            self._thread.join(timeout=self.timeout_s + 0.25)
