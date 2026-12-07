"""Opt-in bridge from the Control Center to AERO Studio's guarded T6 video receiver.

This adapter exposes video frames/events and camera-profile selection only. It
has no command transport; the delegated Studio receiver sends only its existing
UDP/8080 video-service requests (Bv/By), guarded by the Windows live-session
preflight. The UDP/8090 flight-control path stays isolated by that preflight.
"""

import json
import os
import queue
import threading
from pathlib import Path


VIDEO_PROFILES = ((640, 480), (240, 320))


class StudioT6VideoAdapter:
    def __init__(self, session_path, log_path=None, *, platform=None, source_factory=None):
        self.platform = platform or os.name
        self.session_path = Path(session_path).expanduser()
        self.log_path = Path(log_path or Path(__file__).parent / "resultados" / "studio" /
                             "control-center-video.jsonl")
        self._frames = queue.Queue(maxsize=1)
        self._events = queue.Queue(maxsize=8)
        self._thread = None
        self._logger = None
        self.source = None
        self._source_factory = source_factory
        self._stop = threading.Event()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.platform not in ("nt", "Windows"):
            raise RuntimeError("the guarded T6 video receiver is available only on Windows")
        if not self.session_path.is_file():
            raise ValueError("an active AERO Studio live session file is required")
        try:
            payload = json.loads(self.session_path.read_text(encoding="utf-8-sig"))
            if not isinstance(payload, dict) or not payload.get("udp") or not payload.get("tcp"):
                raise ValueError
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError("invalid AERO Studio live session file") from exc
        if self.running:
            raise RuntimeError("T6 video receiver is already running")
        if self._source_factory is None:
            from aero_studio import Source
            self.source = Source(self._frames, self._events)
        else:
            self.source = self._source_factory(self._frames, self._events)
        self._stop.clear()
        self._thread = threading.Thread(target=self._receive, name="AERO-Studio-T6-video", daemon=True)
        self._thread.start()

    def _receive(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.log_path.open("a", encoding="utf-8") as handle:
                self._logger = handle
                self.source.live(str(self.session_path), handle, lambda: False)
        except Exception as exc:
            self._put_latest(self._events, f"T6 video receiver failed: {type(exc).__name__}: {exc}")
        finally:
            self._logger = None
            self._stop.set()

    @staticmethod
    def _put_latest(target, item):
        try:
            target.put_nowait(item)
        except queue.Full:
            try:
                target.get_nowait()
            except queue.Empty:
                pass
            target.put_nowait(item)

    def poll_frame(self):
        try:
            return self._frames.get_nowait()
        except queue.Empty:
            return None

    def poll_event(self):
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def request_camera(self, profile):
        if profile not in VIDEO_PROFILES:
            raise ValueError("camera profile must be one of the validated Studio video sizes")
        if self.source is None or not self.running:
            raise RuntimeError("T6 video receiver is not running")
        try:
            self.source.camera.put_nowait(profile)
        except queue.Full as exc:
            raise RuntimeError("camera profile request queue is full") from exc

    def close(self, wait=True):
        if self.source is not None:
            self.source.stop.set()
        self._stop.set()
        if wait and self._thread is not None:
            self._thread.join(timeout=2)
