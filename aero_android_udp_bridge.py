"""Opt-in, USB-only ADB reverse relay for the T6 UDP/8080 video channel.

Only Bv/By/Bw may cross the bridge. The Linux listener is loopback-only and
UDP payloads retain their datagram boundaries across a length-prefixed TCP
stream. No control port, arbitrary destination, or host route is exposed.
"""
from __future__ import annotations

import json
import queue
import socket
import struct
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

from aero import DRONE, Frames


ADB_PACKAGE = "local.aero.labusb"
ADB_ACTIVITY = "local.aero.labusb/.BridgeActivity"
DEFAULT_REVERSE_PORT = 47808


class DatagramFramer:
    """Incremental 16-bit network-order framing for UDP payloads over TCP."""

    def __init__(self, max_packet: int = 65507):
        self.max_packet = max_packet
        self.buffer = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self.buffer.extend(data)
        packets = []
        while len(self.buffer) >= 2:
            size = struct.unpack_from("!H", self.buffer)[0]
            if size == 0 or size > self.max_packet:
                self.buffer.clear()
                raise ValueError(f"invalid UDP frame length: {size}")
            if len(self.buffer) < size + 2:
                break
            packets.append(bytes(self.buffer[2:size + 2]))
            del self.buffer[:size + 2]
        return packets

    @staticmethod
    def encode(payload: bytes) -> bytes:
        if not payload or len(payload) > 65507:
            raise ValueError("UDP payload must contain 1..65507 bytes")
        return struct.pack("!H", len(payload)) + payload


class VideoDatagramGate:
    """Strict protocol boundary: the T6 video requests and source only."""

    COMMANDS = frozenset((b"Bv", b"By", b"Bw"))

    def __init__(self, drone: str = DRONE):
        self.drone = drone

    def accept_command(self, payload: bytes) -> bool:
        return payload in self.COMMANDS

    def accept_source(self, source: tuple[str, int]) -> bool:
        return source == (self.drone, 8080)


@dataclass(frozen=True)
class AndroidVideoFrame:
    image: np.ndarray
    monotonic_time: float
    fps: float | None
    gap_p95_ms: float | None
    camera_profile: str | None


class AndroidT6VideoSource:
    """Opt-in physical video receive through Android Wi-Fi and USB ADB reverse."""

    def __init__(self, serial: str, adb_path: str, drone: str = DRONE,
                 reverse_port: int = DEFAULT_REVERSE_PORT, timeout: float = 12.0,
                 log_path: str | None = None):
        if not serial or any(ch.isspace() for ch in serial):
            raise ValueError("an explicit ADB device serial is required")
        if not (1024 <= int(reverse_port) <= 65535):
            raise ValueError("ADB reverse port must be in 1024..65535")
        self.serial, self.adb_path, self.drone = serial, adb_path, drone
        self.reverse_port, self.timeout = int(reverse_port), float(timeout)
        self.log_path = log_path
        self.gate = VideoDatagramGate(drone)
        self.frames: queue.Queue[AndroidVideoFrame] = queue.Queue(maxsize=1)
        self.events: queue.Queue[str] = queue.Queue()
        self.stop_event = threading.Event()
        self.listener: socket.socket | None = None
        self.peer: socket.socket | None = None
        self.thread: threading.Thread | None = None
        self._send_lock = threading.Lock()
        self._arrival_times: deque[float] = deque(maxlen=100)
        self._camera_profile: str | None = None
        self._log = None
        self._stats_lock = threading.Lock()
        self._stats = {"tcp_bytes": 0, "udp_datagrams": 0, "udp_bytes": 0,
                       "jpeg_frames": 0, "invalid_jpegs": 0, "queue_overwrites": 0,
                       "largest_datagram": 0, "last_frame_monotonic": None}

    def stats(self) -> dict:
        """Snapshot Linux-side relay counters; counters are observations, not T6 telemetry."""
        with self._stats_lock:
            return dict(self._stats)

    def _adb(self, *args: str, timeout: float | None = None) -> str:
        result = subprocess.run([self.adb_path, "-s", self.serial, *args],
                                capture_output=True, text=True,
                                timeout=timeout or self.timeout, check=False)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or
                               f"adb {args[0]} failed ({result.returncode})")
        return result.stdout

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        devices = subprocess.run([self.adb_path, "devices"], capture_output=True,
                                 text=True, timeout=self.timeout, check=False).stdout
        if f"{self.serial}\tdevice" not in devices:
            raise RuntimeError("Android serial is not connected and authorized by ADB")
        if self.log_path:
            from pathlib import Path
            Path(self.log_path).parent.mkdir(parents=True, exist_ok=True)
            self._log = open(self.log_path, "a", encoding="utf-8")
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", self.reverse_port))
        self.listener.listen(1)
        # Android service startup can take several seconds on vendor ROMs;
        # keep the reverse listener alive longer than the adb command timeout.
        self.listener.settimeout(max(30.0, self.timeout))
        try:
            # A previous stop can leave BridgeActivity at the top of the task stack;
            # `am start` then delivers an intent to that instance without reliably
            # restarting its service. Reset only our auxiliary app process before a
            # new opt-in session. This does not touch the T6 app or Android networking.
            self._adb("shell", "am", "force-stop", ADB_PACKAGE)
            self._adb("reverse", f"tcp:{self.reverse_port}", f"tcp:{self.reverse_port}")
            self._adb("shell", "am", "start", "-n", ADB_ACTIVITY,
                      "--ei", "port", str(self.reverse_port),
                      "--es", "drone", self.drone, "--ez", "auto", "true")
        except Exception:
            self._remove_reverse()
            self.listener.close()
            self.listener = None
            raise
        self.thread = threading.Thread(target=self._accept, name="AERO-Android-T6-UDP8080",
                                       daemon=True)
        self.thread.start()
        self.events.put("ADB USB reverse ativo; aguardando relay Android (vídeo UDP/8080 apenas).")

    def _accept(self) -> None:
        try:
            peer, address = self.listener.accept()
            if address[0] != "127.0.0.1":
                peer.close()
                raise RuntimeError("relay não-loopback recusado")
            self.peer = peer
            self.peer.settimeout(0.25)
            self.events.put("Relay Android conectado por USB; solicitação Bv enviada ao T6.")
            self.send_command(b"Bv")
            self._receive()
        except socket.timeout:
            self.events.put("Timeout: app Android não abriu o relay TCP reverso.")
        except (OSError, RuntimeError, ValueError) as exc:
            if not self.stop_event.is_set():
                self.events.put(f"Relay de vídeo interrompido: {exc}")
        finally:
            self._cleanup_sockets()

    def send_command(self, payload: bytes) -> None:
        if not self.gate.accept_command(payload):
            raise ValueError("somente Bv, By e Bw são permitidos no relay")
        if self.peer is None:
            raise RuntimeError("relay Android ainda não está conectado")
        with self._send_lock:
            self.peer.sendall(DatagramFramer.encode(payload))
        self._record("linux_to_android_video_request", payload)

    def switch_camera(self) -> None:
        self.send_command(b"By")

    def _receive(self) -> None:
        parser, framer = Frames(8), DatagramFramer()
        while not self.stop_event.is_set():
            try:
                chunk = self.peer.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                break
            received_at = time.monotonic()
            with self._stats_lock:
                self._stats["tcp_bytes"] += len(chunk)
            for datagram in framer.feed(chunk):
                with self._stats_lock:
                    self._stats["udp_datagrams"] += 1
                    self._stats["udp_bytes"] += len(datagram)
                    self._stats["largest_datagram"] = max(self._stats["largest_datagram"], len(datagram))
                self._record("t6_udp8080", datagram)
                if datagram in (bytes.fromhex("5500010000000199"),
                                 bytes.fromhex("5500020000000299")):
                    self._camera_profile = "camera_profile_1" if datagram[2] == 1 else "camera_profile_2"
                for jpeg in parser.push(datagram):
                    image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if image is None:
                        with self._stats_lock:
                            self._stats["invalid_jpegs"] += 1
                        self.events.put("Datagrama recebido, mas JPEG inválido foi rejeitado.")
                        continue
                    with self._stats_lock:
                        self._stats["jpeg_frames"] += 1
                        self._stats["last_frame_monotonic"] = received_at
                    self._arrival_times.append(received_at)
                    times = np.fromiter(self._arrival_times, dtype=float)
                    fps = (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] else None
                    gap = float(np.percentile(np.diff(times), 95) * 1000) if len(times) > 1 else None
                    frame = AndroidVideoFrame(image, received_at, fps, gap, self._camera_profile)
                    try:
                        self.frames.get_nowait()
                        with self._stats_lock:
                            self._stats["queue_overwrites"] += 1
                    except queue.Empty:
                        pass
                    self.frames.put_nowait(frame)
        if not self.stop_event.is_set():
            self.events.put("Conexão USB relay encerrada; fonte física desconectada.")

    def _record(self, event: str, payload: bytes) -> None:
        if self._log:
            self._log.write(json.dumps({"unix": time.time(), "event": event,
                                        "length": len(payload), "hex": payload[:16].hex()}) + "\n")
            self._log.flush()

    def _remove_reverse(self) -> None:
        subprocess.run([self.adb_path, "-s", self.serial, "reverse", "--remove",
                        f"tcp:{self.reverse_port}"], capture_output=True,
                       timeout=self.timeout, check=False)

    def _cleanup_sockets(self) -> None:
        for sock in (self.peer, self.listener):
            if sock:
                try:
                    sock.close()
                except OSError:
                    pass
        self.peer = self.listener = None

    def close(self) -> None:
        if self.stop_event.is_set():
            return
        self.stop_event.set()
        if self.peer:
            try:
                self.send_command(b"Bw")
            except (OSError, RuntimeError):
                pass
        try:
            self._adb("shell", "am", "start", "-n", ADB_ACTIVITY,
                      "--ez", "stop", "true")
        except (RuntimeError, subprocess.TimeoutExpired):
            pass
        self._cleanup_sockets()
        self._remove_reverse()
        if self._log:
            self._log.close()
            self._log = None


class AndroidT6ControlCenterAdapter:
    """Control Center adapter matching the guarded Studio video API."""

    def __init__(self, serial: str, adb_path: str, log_path: str | None = None):
        self.source = AndroidT6VideoSource(serial, adb_path, log_path=log_path)

    @property
    def running(self) -> bool:
        return self.source.thread is not None and self.source.thread.is_alive()

    def start(self) -> None:
        self.source.start()

    def poll_frame(self):
        try:
            item = self.source.frames.get_nowait()
        except queue.Empty:
            return None
        return item.image, item.monotonic_time, item.fps, item.gap_p95_ms

    def poll_event(self):
        try:
            return self.source.events.get_nowait()
        except queue.Empty:
            return None

    def request_camera(self, _target) -> None:
        self.source.switch_camera()

    def close(self, wait: bool = True) -> None:
        self.source.close()
        if wait and self.source.thread:
            self.source.thread.join(timeout=2.0)
