"""AERO Studio for the T6 video channel and saved captures."""

import argparse
import csv
import json
import socket
import subprocess
import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from queue import Empty, Full, Queue
from tkinter import filedialog, ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

from aero import DRONE, NOTEBOOK, Frames, WIFICAM_REPLIES
from studio_visao import Recorder, Stabilizer, Tracker, Yolox

ROOT = Path(__file__).resolve().parent
LENSES = ROOT / "studio-lentes.json"
SOURCES = ((640, 480), (240, 320))


def latest(queue, item):
    try:
        queue.put_nowait(item)
    except Full:
        try:
            queue.get_nowait()
        except Empty:
            pass
        queue.put_nowait(item)


def guard_live(session):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(ROOT / "iniciar_aero_studio.ps1"), "-VerificarSessao", str(session)],
        capture_output=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError("Identidade do T6, rota ou isolamento não confirmados.")


class Source:
    def __init__(self, queue, events):
        self.queue, self.events = queue, events
        self.stop = threading.Event()
        self.camera = Queue(maxsize=1)
        self.arrivals = deque(maxlen=120)

    def emit(self, image, at):
        if image is None:
            return
        self.arrivals.append(at)
        times = list(self.arrivals)
        if len(times) > 1:
            span = times[-1] - times[0]
            fps = (len(times) - 1) / span if span > 0 else None
            gap = float(np.percentile(np.diff(times), 95) * 1000)
        else:
            fps = gap = None
        latest(self.queue, (image, at, fps, gap))

    def replay(self, folder):
        with (folder / "quadros.csv").open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        if not rows:
            raise ValueError("A pasta não contém quadros.")
        first_flow = (rows[0]["flow"], rows[0]["header_bytes"])
        rows = [row for row in rows if (row["flow"], row["header_bytes"]) == first_flow]
        zero = float(rows[0]["unix_seconds"])
        start = time.monotonic()
        for row in rows:
            at = float(row["unix_seconds"])
            if self.stop.wait(max(0, start + at - zero - time.monotonic())):
                return
            path = folder / f"{row['flow']}_h{row['header_bytes']}" / row["jpeg"]
            self.emit(cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR), at)

    def live(self, session, log, reconnect):
        parser = Frames(8)
        current, pending, profile = None, None, None
        next_switch = 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2**20)
            listener.bind((NOTEBOOK, 0))
            listener.settimeout(.12)

            def send(payload):
                guard_live(session)
                if self.stop.is_set() or time.monotonic() >= deadline:
                    return False
                listener.sendto(payload, (DRONE, 8080))
                log.write(json.dumps({"unix": time.time(), "udp8080_tx": payload.hex(),
                                      "local_port": listener.getsockname()[1]}) + "\n")
                return True

            deadline = time.monotonic() + 90
            if not send(b"Bv"):
                return
            last_frame = time.monotonic()
            retried = False
            while not self.stop.is_set() and time.monotonic() < deadline:
                now = time.monotonic()
                if pending and now - pending[1] > 3:
                    pending = None
                    self.events.put("Troca sem mudança de resolução confirmada.")
                try:
                    target = self.camera.get_nowait()
                except Empty:
                    target = None
                if (target in SOURCES and current in SOURCES and target != current and pending is None
                        and profile != "camera_profile_1" and now >= next_switch):
                    if send(b"By"):
                        pending = (target, time.monotonic())
                        next_switch = time.monotonic() + 2
                if now - last_frame > 3:
                    if current is None or retried or not reconnect():
                        self.events.put("Recepção interrompida. Encerre fisicamente a sessão se necessário.")
                        return
                    retried = True
                    parser = Frames(8)
                    self.arrivals.clear()
                    pending = None
                    self.events.put("Uma tentativa de reconexão de vídeo.")
                    if not send(b"Bv"):
                        return
                    last_frame = time.monotonic()
                try:
                    payload, sender = listener.recvfrom(65535)
                except TimeoutError:
                    continue
                if sender != (DRONE, 8080):
                    if sender[0] == DRONE:
                        raise RuntimeError("Porta de origem inesperada. Sessão interrompida.")
                    continue
                if payload in WIFICAM_REPLIES:
                    profile = WIFICAM_REPLIES[payload]
                    continue
                for jpeg in parser.push(payload):
                    frame = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if frame is None:
                        continue
                    current = frame.shape[:2][::-1]
                    if pending and current == pending[0]:
                        pending = None
                    last_frame = at = time.monotonic()
                    self.emit(frame, at)
            self.events.put("Janela ao vivo finalizada. O T6 pode continuar emitindo até ser desligado.")


class Studio:
    def __init__(self, root, session=None, capture=None):
        self.root, self.session = root, session
        self.frames, self.events = Queue(maxsize=1), Queue()
        self.vision_input, self.vision_output = Queue(maxsize=1), Queue(maxsize=1)
        self.source_id = 0
        self.source = None
        self.source_mode = None
        self.worker = None
        self.detections = None
        self.stabilizer = Stabilizer()
        self.recorder = None
        self.current = self.photo = None
        self.shown = 0
        self.vision_error = False
        self.output = ROOT / "resultados" / "studio" / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9}"
        self.output.mkdir(parents=True)
        self.lenses = json.loads(LENSES.read_text(encoding="utf-8")) if LENSES.exists() else {}
        self.reconnect = tk.BooleanVar(value=True)
        self.retry_enabled = True
        self.detect = tk.BooleanVar(value=False)
        self.stabilize = tk.BooleanVar(value=False)
        root.title("AERO Studio")
        root.geometry("1100x770")
        root.minsize(780, 560)
        bg, ink, accent = "#111923", "#eef5fb", "#71d9c7"
        root.configure(bg=bg)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TButton", padding=(12, 9), font=("Segoe UI", 10))
        style.configure("TCheckbutton", background=bg, foreground=ink, padding=7)
        tk.Label(root, text="AERO Studio", bg=bg, fg=ink,
                 font=("Segoe UI", 24, "bold"), anchor="w").pack(fill="x", padx=22, pady=(12, 4))
        toolbar = tk.Frame(root, bg=bg)
        toolbar.pack(fill="x", padx=22, pady=6)
        actions = [("Abrir captura", self.open_capture), ("Parar", self.stop_source),
                   ("Foto", self.snapshot), ("Gravar MP4", self.toggle_record)]
        if session:
            actions.insert(0, ("Iniciar vídeo", lambda: self.start()))
        for label, action in actions:
            button = ttk.Button(toolbar, text=label, command=action)
            button.pack(side="left", padx=(0, 5))
            if label == "Gravar MP4":
                self.record_button = button
        for label, var in (("YOLO local", self.detect), ("Estabilizar", self.stabilize),
                           ("Reconectar 1×", self.reconnect)):
            ttk.Checkbutton(toolbar, text=label, variable=var).pack(side="left")
        selector = tk.Frame(root, bg=bg)
        selector.pack(fill="x", padx=22, pady=(0, 6))
        self.camera_buttons = []
        for size in SOURCES:
            button = ttk.Button(selector, command=lambda size=size: self.select_camera(size))
            button.pack(side="left", padx=(0, 5))
            self.camera_buttons.append(button)
        self.label = ttk.Combobox(selector, state="readonly", width=16, values=["Frontal", "Inferior"])
        self.label.pack(side="left", padx=(10, 5))
        ttk.Button(selector, text="Identificar lente atual", command=self.identify).pack(side="left")
        self.refresh_lenses()
        self.canvas = tk.Label(root, text="Abra uma captura ou inicie a sessão ao vivo.", bg="#090f16",
                               fg=ink, font=("Segoe UI", 12))
        self.canvas.pack(fill="both", expand=True, padx=22, pady=6)
        self.metrics = tk.Label(root, bg=bg, fg=accent, font=("Segoe UI", 11), anchor="w")
        self.metrics.pack(fill="x", padx=22, pady=(3, 0))
        self.status = tk.Label(root, bg=bg, fg=ink, anchor="w")
        self.status.pack(fill="x", padx=22, pady=(0, 13))
        self.status.configure(text="Ao vivo pronto para iniciar." if session else "Modo reprodução local.")
        root.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self.detect_worker, daemon=True).start()
        root.after(15, self.tick)
        if capture:
            self.start(capture)

    @staticmethod
    def key(size):
        return f"{size[0]}×{size[1]}"

    def refresh_lenses(self):
        for size, button in zip(SOURCES, self.camera_buttons):
            key = self.key(size)
            button.configure(text=f"{self.lenses.get(key, 'Fonte')} {key}")

    def identify(self):
        if self.current is None or not self.label.get():
            self.status.configure(text="Cubra uma lente, observe qual imagem muda e escolha Frontal ou Inferior.")
            return
        key = self.key(self.current.shape[:2][::-1])
        if key not in [self.key(s) for s in SOURCES]:
            return
        choice = self.label.get()
        self.lenses = {k: v for k, v in self.lenses.items() if v != choice}
        self.lenses[key] = choice
        LENSES.write_text(json.dumps(self.lenses, ensure_ascii=False, indent=2), encoding="utf-8")
        self.refresh_lenses()
        self.status.configure(text=f"Lente {choice.lower()} registrada pelo operador.")

    def select_camera(self, size):
        if self.source_mode != "live" or not self.worker or not self.worker.is_alive():
            self.status.configure(text="A seleção de câmera está disponível durante o vídeo ao vivo.")
        else:
            latest(self.source.camera, size)

    def open_capture(self):
        name = filedialog.askdirectory(title="Pasta que contém quadros.csv")
        if name:
            self.start(Path(name))

    def start(self, capture=None):
        if self.worker and self.worker.is_alive():
            self.status.configure(text="Aguarde o encerramento da sessão anterior.")
            return
        self.stop_source()
        while not self.frames.empty():
            self.frames.get_nowait()
        self.source_id += 1
        self.detections = None
        self.current = None
        self.stabilizer = Stabilizer()
        self.source = Source(self.frames, self.events)
        mode = "replay" if capture else "live"
        self.source_mode = mode

        def run():
            try:
                if capture:
                    self.source.replay(capture)
                else:
                    with (self.output / f"wifi-{time.time_ns()}.jsonl").open("w", buffering=1) as log:
                        self.source.live(self.session, log, lambda: self.retry_enabled)
            except (OSError, RuntimeError, ValueError, cv2.error, subprocess.TimeoutExpired) as exc:
                self.events.put(str(exc))
            finally:
                self.events.put(("finished", mode))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()
        self.status.configure(text="Reproduzindo captura." if capture else "Aguardando vídeo do T6.")

    def detect_worker(self):
        model, tracked, last_stream = None, Tracker(), None
        while True:
            stream, frame = self.vision_input.get()
            try:
                if model is None:
                    model = Yolox()
                if stream != last_stream:
                    tracked, last_stream = Tracker(), stream
                latest(self.vision_output, (stream, time.monotonic(), tracked.update(model.detect(frame))))
            except (OSError, cv2.error, ValueError, IndexError) as exc:
                self.events.put(("vision_error", str(exc).splitlines()[0]))

    def snapshot(self):
        if self.current is not None:
            path = self.output / f"foto-{time.time_ns()}.jpg"
            data = cv2.imencode(".jpg", self.current)[1]
            path.write_bytes(data.tobytes())
            self.status.configure(text=f"Foto salva em {path.name}.")

    def toggle_record(self):
        if self.recorder:
            self.stop_record()
        elif self.current is not None and self.worker and self.worker.is_alive():
            try:
                path = self.output / f"video-{time.time_ns()}.mp4"
                self.recorder = Recorder(path, self.current)
                self.record_button.configure(text="Parar gravação")
                self.status.configure(text=f"Gravando {path.name}.")
            except OSError as exc:
                self.status.configure(text=str(exc))

    def stop_record(self):
        if self.recorder:
            self.recorder.close()
            self.recorder = None
            self.record_button.configure(text="Gravar MP4")

    def stop_source(self):
        if self.source:
            self.source.stop.set()
        self.stop_record()

    def tick(self):
        self.retry_enabled = self.reconnect.get()
        messages = []
        while not self.events.empty():
            messages.append(self.events.get_nowait())
        if not self.frames.empty():
            frame, at, fps, gap = self.frames.get_nowait()
            try:
                self.detections = self.vision_output.get_nowait()
            except Empty:
                pass
            if self.stabilize.get():
                frame = self.stabilizer.apply(frame)
            else:
                self.stabilizer.previous = None
            stream = (self.source_id, frame.shape, self.stabilize.get())
            if self.detect.get() and not self.vision_error:
                if self.shown % 4 == 0:
                    latest(self.vision_input, (stream, frame.copy()))
                if self.detections and self.detections[0] == stream and time.monotonic() - self.detections[1] < .65:
                    for ident, (box, label, score) in self.detections[2].items():
                        x, y, w, h = box
                        cv2.rectangle(frame, (x, y), (x + w, y + h), (156, 226, 100), 2)
                        cv2.putText(frame, f"{ident} {label} {score:.0%}", (x, max(14, y - 5)),
                                    cv2.FONT_HERSHEY_SIMPLEX, .48, (156, 226, 100), 1)
            self.current = frame
            self.shown += 1
            if self.recorder:
                try:
                    self.recorder.write(frame, at)
                except ValueError as exc:
                    self.stop_record()
                    self.status.configure(text=str(exc))
            image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            image.thumbnail((max(320, self.canvas.winfo_width() - 4), max(300, self.canvas.winfo_height() - 4)))
            self.photo = ImageTk.PhotoImage(image)
            self.canvas.configure(image=self.photo, text="")
            key = self.key(frame.shape[:2][::-1])
            rate = f"{fps:.2f}" if fps is not None else "—"
            p95 = f"{gap:.1f} ms" if gap is not None else "—"
            self.metrics.configure(text=f"{self.lenses.get(key, 'Fonte')} {key}     {rate} FPS recebido     p95 entre quadros {p95}")
        for message in messages:
            if isinstance(message, tuple):
                if message[0] == "vision_error":
                    self.vision_error = True
                    self.detect.set(False)
                    self.status.configure(text=f"YOLO indisponível: {message[1]}")
                else:
                    self.stop_record()
                    if message[1] == "replay":
                        self.status.configure(text="Reprodução concluída.")
            else:
                self.status.configure(text=message)
        self.root.after(15, self.tick)

    def close(self):
        self.stop_source()
        if self.worker and self.worker.is_alive():
            self.root.after(100, self.close)
        else:
            self.root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--captura", type=Path)
    modes.add_argument("--sessao", type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(2)
    root = tk.Tk()
    Studio(root, args.sessao, args.captura)
    root.mainloop()
