"""Local asynchronous video analysis and frame-aligned synthetic telemetry.

This module accepts only numpy frames from simulation or local recordings. It
does not discover cameras, open sockets, or address any vehicle transport.
"""

from __future__ import annotations

import json
import math
import os
import queue
import re
import threading
import csv
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from aero_perception import PerceptionPipeline


SOURCES = frozenset(("SIMULATED", "RECORDED", "T6_VIDEO", "WEBCAM", "ANDROID_SCREEN"))


def render_synthetic_front(position, framing_offset=0.0, resolution=(320, 180)):
    """Render synthetic camera geometry at the requested native resolution."""
    width, height = resolution
    front = np.zeros((height, width, 3), dtype=np.uint8)
    horizon = int(height * (.47 + max(-.13, min(.13, position[2] * .02))))
    front[:horizon] = (44, 38, 29)
    front[horizon:] = (29, 43, 35)
    cv2.line(front, (0, horizon), (width - 1, horizon), (125, 151, 148), max(1, width // 320))
    for i in range(-8, 9):
        x = width // 2 + i * width // 10 - int(position[0] * width / 100) % max(1, width // 10)
        cv2.line(front, (width // 2, horizon), (x, height - 1), (67, 92, 86), max(1, width // 640))
    optical_x = max(width // 4, min(width * 3 // 4,
                                    width // 2 + int(framing_offset * width / 8)))
    cv2.drawMarker(front, (optical_x, horizon), (86, 221, 236), cv2.MARKER_CROSS,
                   max(12, width // 20), max(1, width // 640))
    cv2.putText(front, "SINTETICO / CAM FRONTAL", (width // 40, height // 10),
                cv2.FONT_HERSHEY_SIMPLEX, max(.4, width / 760), (211, 229, 238),
                max(1, width // 640), cv2.LINE_AA)
    return front


def _source(value: str) -> str:
    if value not in SOURCES:
        raise ValueError("media source must be SIMULATED, RECORDED, T6_VIDEO, WEBCAM, or ANDROID_SCREEN")
    return value


def _local_video_path(value: os.PathLike | str, *, output: bool) -> Path:
    if isinstance(value, (int, float)):
        raise ValueError("a local video file path is required")
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw or re.match(r"^[a-z][a-z0-9+.-]*://", raw, re.I):
        raise ValueError("a local video file path is required")
    if raw.startswith(("\\\\", "//", "/dev/video")):
        raise ValueError("a local video file path is required")
    path = Path(raw).expanduser()
    allowed = {".mp4"} if output else {".mp4", ".avi", ".mov", ".mkv"}
    if path.suffix.lower() not in allowed:
        raise ValueError("a supported local video file path is required")
    if not output and not path.is_file():
        raise FileNotFoundError(path)
    return path


def _frame(frame: np.ndarray) -> np.ndarray:
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or
            frame.ndim != 3 or frame.shape[2] != 3 or min(frame.shape[:2]) < 2):
        raise ValueError("frame must be a uint8 BGR image")
    return frame


@dataclass(frozen=True)
class AsyncMediaResult:
    sequence: int
    source: str
    result: Any = None
    error: str | None = None


class AsyncPerception:
    """Latest-frame CPU worker; polling and submitting never run inference.

    The input queue holds one pending frame. Slow inference drops stale pending
    frames; the current inference is allowed to complete. Instantiate the model
    inside the worker so model loading cannot stall the Tk main loop.
    """

    def __init__(self, pipeline_factory: Callable[[], Any] = PerceptionPipeline):
        self.pipeline_factory = pipeline_factory
        self._inputs: queue.Queue[tuple[int, np.ndarray, str]] = queue.Queue(maxsize=1)
        self._outputs: queue.Queue[AsyncMediaResult] = queue.Queue(maxsize=1)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._sequence = 0
        self._dropped = 0
        self._selected_track_id: int | None = None
        self._enabled = False
        self._model_loaded = False
        self._thread = threading.Thread(target=self._run, name="AERO-local-perception", daemon=True)
        self._thread.start()

    @property
    def dropped_frames(self) -> int:
        with self._lock:
            return self._dropped

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def model_loaded(self) -> bool:
        with self._lock:
            return self._model_loaded

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                while True:
                    try:
                        self._inputs.get_nowait()
                        self._dropped += 1
                    except queue.Empty:
                        break
                while True:
                    try:
                        self._outputs.get_nowait()
                    except queue.Empty:
                        break
        self._wake.set()

    def submit(self, frame: np.ndarray, source: str = "SIMULATED") -> int:
        _source(source)
        image = _frame(frame).copy()
        with self._lock:
            if self._stop.is_set():
                raise RuntimeError("media worker is closed")
            if not self._enabled:
                raise RuntimeError("perception worker is disabled")
            self._sequence += 1
            sequence = self._sequence
            try:
                self._inputs.put_nowait((sequence, image, source))
            except queue.Full:
                self._inputs.get_nowait()
                self._dropped += 1
                self._inputs.put_nowait((sequence, image, source))
        return sequence

    def poll(self) -> AsyncMediaResult | None:
        try:
            return self._outputs.get_nowait()
        except queue.Empty:
            return None

    def select_track(self, track_id: int | None) -> None:
        """Request a track selection without mutating the worker's model on Tk."""
        if track_id is not None and (not isinstance(track_id, int) or track_id < 0):
            raise ValueError("track ID must be a non-negative integer or None")
        with self._lock:
            self._selected_track_id = track_id

    def _run(self) -> None:
        pipeline = None
        while not self._stop.is_set():
            if not self.enabled:
                pipeline = None
                with self._lock:
                    self._model_loaded = False
                self._wake.wait(.05)
                self._wake.clear()
                continue
            try:
                sequence, frame, source = self._inputs.get(timeout=0.05)
            except queue.Empty:
                continue
            if not self.enabled:
                continue
            try:
                if pipeline is None:
                    pipeline = self.pipeline_factory()
                    with self._lock:
                        self._model_loaded = True
                with self._lock:
                    selected_track_id = self._selected_track_id
                pipeline.select_track(selected_track_id)
                result = AsyncMediaResult(sequence, source, result=pipeline.process(frame, source))
            except Exception as exc:  # Preserve the UI loop and expose the error.
                result = AsyncMediaResult(sequence, source, error=f"{type(exc).__name__}: {exc}")
            if not self.enabled:
                continue
            try:
                self._outputs.put_nowait(result)
            except queue.Full:
                self._outputs.get_nowait()
                self._outputs.put_nowait(result)

    def close(self, wait: bool = False) -> None:
        self._stop.set()
        self._wake.set()
        if wait:
            self._thread.join()


@dataclass(frozen=True)
class PlaybackSample:
    frame_index: int
    timestamp_s: float
    frame: np.ndarray
    telemetry: dict[str, Any] | None
    source: str = "RECORDED"


class LocalMediaRecorder:
    """MP4 plus JSON sidecar with one telemetry record per encoded frame.

    `timestamp_s` is caller supplied simulation/capture time. The MP4 nominal
    playback clock is frame_index/fps; the sidecar preserves source timestamps.
    Callers should pace `write` at the selected FPS for real-time recording.
    """

    def __init__(self, fps: float = 24, resolution: tuple[int, int] = (640, 360)):
        if not isinstance(fps, (int, float)) or not math.isfinite(fps) or not 1 <= fps <= 120:
            raise ValueError("recording FPS must be between 1 and 120")
        if (len(resolution) != 2 or any(not isinstance(item, int) or item % 2 or
                                          not 64 <= item <= 3840 for item in resolution)):
            raise ValueError("recording resolution must contain even dimensions from 64 to 3840")
        self.fps = float(fps)
        self.resolution = tuple(resolution)
        self._writer = None
        self.path: Path | None = None
        self.source: str | None = None
        self.frames: list[dict[str, Any]] = []
        self._last_timestamp = -math.inf

    @property
    def active(self) -> bool:
        return self._writer is not None

    def start(self, path: os.PathLike | str, source: str = "SIMULATED") -> Path:
        if self.active:
            raise RuntimeError("recording is already active")
        _source(source)
        path = _local_video_path(path, output=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"),
                                 self.fps, self.resolution)
        if not writer.isOpened():
            writer.release()
            raise OSError("MP4V codec is unavailable")
        self.path, self.source, self._writer = path, source, writer
        self.frames = []
        self._last_timestamp = -math.inf
        return path


    def write(self, frame: np.ndarray, telemetry: dict[str, Any] | Any = None,
              timestamp_s: float | None = None) -> int:
        if not self.active:
            raise RuntimeError("recording is not active")
        _frame(frame)
        if timestamp_s is None:
            timestamp_s = len(self.frames) / self.fps
        if not isinstance(timestamp_s, (int, float)) or not math.isfinite(timestamp_s):
            raise ValueError("frame timestamp must be finite")
        if timestamp_s < self._last_timestamp:
            raise ValueError("frame timestamps must be monotonic")
        if telemetry is None:
            data = {}
        elif is_dataclass(telemetry) and not isinstance(telemetry, type):
            data = asdict(telemetry)
        elif isinstance(telemetry, dict):
            data = dict(telemetry)
        else:
            raise ValueError("telemetry must be a dictionary or dataclass")
        try:
            json.dumps(data, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("telemetry must contain JSON-safe finite values") from exc
        width, height = self.resolution
        image = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        self._writer.write(image)
        index = len(self.frames)
        self.frames.append({"frame_index": index, "timestamp_s": float(timestamp_s),
                            "telemetry": data})
        self._last_timestamp = timestamp_s
        return index

    def stop(self) -> Path | None:
        if not self.active:
            return None
        self._writer.release()
        self._writer = None
        path = self.path
        manifest = {"version": 1, "source": self.source, "fps": self.fps,
                    "resolution": list(self.resolution), "frames": self.frames}
        sidecar = path.with_suffix(".telemetry.json")
        temporary = sidecar.with_suffix(sidecar.suffix + ".tmp")
        temporary.write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8")
        temporary.replace(sidecar)
        return path


class AsyncMediaRecorder:
    """Encode local frames off the UI thread with a bounded queue.

    When overloaded, the oldest pending frame is discarded. The sidecar keeps
    timestamps for every frame that was actually encoded. No hardware input is
    opened by this class.
    """

    def __init__(self, fps: float = 24, resolution: tuple[int, int] = (640, 360)):
        self._recorder = LocalMediaRecorder(fps, resolution)
        self._inputs: queue.Queue = queue.Queue(maxsize=16)
        self._worker: threading.Thread | None = None
        self._error: Exception | None = None
        self.dropped_frames = 0

    @property
    def fps(self):
        return self._recorder.fps

    @property
    def resolution(self):
        return self._recorder.resolution

    @property
    def active(self):
        return self._worker is not None

    @property
    def frames(self):
        return self._recorder.frames

    @property
    def path(self):
        return self._recorder.path

    def start(self, path, source="SIMULATED"):
        if self.active:
            raise RuntimeError("recording is already active")
        self._recorder.start(path, source)
        self._inputs = queue.Queue(maxsize=16)
        self._error = None
        self.dropped_frames = 0

        def encode():
            while True:
                item = self._inputs.get()
                if item is None:
                    break
                try:
                    if self._error is None:
                        if item[0] == "synthetic":
                            _, position, framing_offset, telemetry, timestamp_s = item
                            frame = render_synthetic_front(position, framing_offset, self.resolution)
                        else:
                            _, frame, telemetry, timestamp_s = item
                        self._recorder.write(frame, telemetry, timestamp_s)
                except Exception as exc:
                    self._error = exc
            self._recorder.stop()

        self._worker = threading.Thread(target=encode, name="AERO-local-encoder", daemon=True)
        self._worker.start()
        return self._recorder.path

    def write(self, frame, telemetry=None, timestamp_s=None):
        if not self.active:
            raise RuntimeError("recording is not active")
        if self._error is not None:
            raise RuntimeError("local video encoding failed") from self._error
        item = ("frame", _frame(frame).copy(), telemetry, timestamp_s)
        self._enqueue(item)

    def write_synthetic(self, position, framing_offset=0.0, telemetry=None, timestamp_s=None):
        if not self.active:
            raise RuntimeError("recording is not active")
        if self._error is not None:
            raise RuntimeError("local video encoding failed") from self._error
        if (len(position) != 3 or not all(math.isfinite(float(v)) for v in position)
                or not math.isfinite(float(framing_offset))):
            raise ValueError("synthetic camera pose must be finite")
        self._enqueue(("synthetic", tuple(float(v) for v in position), float(framing_offset),
                       telemetry, timestamp_s))

    def _enqueue(self, item):
        try:
            self._inputs.put_nowait(item)
        except queue.Full:
            try:
                self._inputs.get_nowait()
                self.dropped_frames += 1
            except queue.Empty:
                pass
            self._inputs.put_nowait(item)

    def stop(self):
        if not self.active:
            return None
        self._inputs.put(None)
        self._worker.join()
        self._worker = None
        if self._error is not None:
            raise RuntimeError("local video encoding failed") from self._error
        return self._recorder.path


class LocalPlayback:
    """Sequential or indexed playback of a local video and matching telemetry."""

    def __init__(self, path: os.PathLike | str):
        self.path = _local_video_path(path, output=False)
        self._capture = cv2.VideoCapture(str(self.path))
        if not self._capture.isOpened():
            self._capture.release()
            raise OSError("local video cannot be decoded")
        self.fps = self._capture.get(cv2.CAP_PROP_FPS) or 0.0
        self.frame_count = int(self._capture.get(cv2.CAP_PROP_FRAME_COUNT))
        self._index = 0
        self.source = None
        sidecar = self.path.with_suffix(".telemetry.json")
        self._records = None
        if sidecar.is_file():
            try:
                manifest = json.loads(sidecar.read_text(encoding="utf-8"))
                records = manifest["frames"]
                if (manifest["version"] != 1 or manifest["source"] not in SOURCES or
                        not isinstance(records, list) or
                        any(item.get("frame_index") != index for index, item in enumerate(records))):
                    raise ValueError("invalid telemetry manifest")
                self._records = records
                self.source = manifest["source"]
            except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                self.close()
                raise ValueError("invalid local telemetry manifest") from exc

    def read(self) -> PlaybackSample | None:
        ok, frame = self._capture.read()
        if not ok:
            return None
        index = self._index
        self._index += 1
        record = self._records[index] if self._records is not None and index < len(self._records) else None
        timestamp = float(record["timestamp_s"]) if record else index / max(self.fps, 1)
        return PlaybackSample(index, timestamp, frame, record["telemetry"] if record else None)

    def seek(self, frame_index: int) -> PlaybackSample | None:
        if not isinstance(frame_index, int) or not 0 <= frame_index < self.frame_count:
            raise ValueError("frame index outside recording")
        self._capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        self._index = frame_index
        return self.read()

    def close(self) -> None:
        self._capture.release()

    def __enter__(self) -> LocalPlayback:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


class CapturedJpegPlayback:
    """Offline playback of the JPEG folder produced by AERO Studio's PCAP path."""

    def __init__(self, folder: os.PathLike | str):
        root = Path(folder).expanduser().resolve(strict=True)
        manifest = root / "quadros.csv"
        with manifest.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            required = {"flow", "header_bytes", "unix_seconds", "jpeg"}
            if not reader.fieldnames or not required.issubset(reader.fieldnames):
                raise ValueError("invalid AERO capture frame manifest")
            rows = list(reader)
        if not rows:
            raise ValueError("AERO capture contains no decoded frames")
        stream = (rows[0]["flow"], rows[0]["header_bytes"])
        if (not re.fullmatch(r"[A-Za-z0-9._-]+", stream[0]) or
                not re.fullmatch(r"\d+", stream[1])):
            raise ValueError("capture stream identifier is invalid")
        rows = [row for row in rows if (row["flow"], row["header_bytes"]) == stream]
        timestamps = []
        paths = []
        stream_dir = (root / f"{stream[0]}_h{stream[1]}").resolve()
        try:
            stream_dir.relative_to(root)
        except ValueError as exc:
            raise ValueError("capture stream folder must stay inside its selected root") from exc
        for row in rows:
            timestamp = float(row["unix_seconds"])
            if not math.isfinite(timestamp) or (timestamps and timestamp < timestamps[-1]):
                raise ValueError("capture timestamps must be finite and monotonic")
            filename = Path(row["jpeg"])
            if filename.name != row["jpeg"] or filename.suffix.lower() not in (".jpg", ".jpeg"):
                raise ValueError("capture frame path must be a local JPEG filename")
            path = (stream_dir / filename).resolve(strict=True)
            if path.parent != stream_dir or not path.is_file():
                raise ValueError("capture frame is outside its stream folder")
            timestamps.append(timestamp)
            paths.append(path)
        self.paths = tuple(paths)
        self._timestamps = tuple(value - timestamps[0] for value in timestamps)
        self.frame_count = len(paths)
        intervals = [b - a for a, b in zip(self._timestamps, self._timestamps[1:]) if b > a]
        self.fps = 1 / (sum(intervals) / len(intervals)) if intervals else 0.0
        self.source = "RECORDED"
        self._index = 0

    def read(self) -> PlaybackSample | None:
        if self._index >= self.frame_count:
            return None
        index = self._index
        image = cv2.imread(str(self.paths[index]), cv2.IMREAD_COLOR)
        if image is None:
            raise OSError(f"captured JPEG cannot be decoded: {self.paths[index].name}")
        self._index += 1
        return PlaybackSample(index, self._timestamps[index], image, None, self.source)

    def seek(self, frame_index: int) -> PlaybackSample | None:
        if not isinstance(frame_index, int) or not 0 <= frame_index < self.frame_count:
            raise ValueError("frame index outside capture")
        self._index = frame_index
        return self.read()

    def close(self) -> None:
        return None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
