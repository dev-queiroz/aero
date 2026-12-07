"""AERO Control Center: local desktop cockpit for simulated flights and recorded media."""

import math
import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk

from aero_control import ControlRuntime, SyntheticVideoRecorder
from aero_mission import MODES
from aero_perception import PerceptionPipeline
from aero_simulation import Obstacle, SimConfig
from aero_visual_odometry import CameraCalibration, VisualOdometry

try:
    import resource
except ImportError:  # Windows
    resource = None


BG, PANEL, PANEL2, INK, MUTED, CYAN, GREEN, AMBER, RED = (
    "#0b1018", "#121b27", "#182434", "#e7f0f8", "#8da1b4", "#55d6e5",
    "#42d392", "#f5bb52", "#ff6978")


class AeroControlCenter:
    def __init__(self, root):
        cv2.setNumThreads(1)
        self.root = root
        self.root.title("AERO • Control Center")
        self.root.geometry("1540x970")
        self.root.minsize(1220, 780)
        self.root.configure(bg=BG)
        config = SimConfig(dt=0.02, mass_kg=1.2, linear_drag=0.18,
                           gust_amplitude=0.12, sensor_noise_std=0.015,
                           drift_m_s=0.002, communication_latency_s=0.04,
                           packet_loss=0.005, obstacles=(Obstacle((7, 5, 1.5), 0.8),), seed=41)
        self.runtime = ControlRuntime(config)
        self.recorder = SyntheticVideoRecorder(fps=12)
        self.perception = PerceptionPipeline()
        calibration = CameraCalibration(np.array([[300., 0, 160], [0, 300, 90], [0, 0, 1]]),
                                        np.zeros((5, 1)), (320, 180))
        self.odometry = VisualOdometry(calibration)
        self.last_gray = None
        self.flow_confidence = 0.0
        self.framing_offset = 0.0
        self.mission = None
        self.mission_active = False
        self.mission_messages = queue.Queue(maxsize=2)
        self.route_points = []
        self.scene_photo = None
        self.camera_photos = []
        self.recorded_video = None
        self.recorded_frame = None
        self.last_perception_time = 0.0
        self.cpu_previous = (time.process_time(), time.monotonic())
        self._setup_style()
        self._build()
        self._log("Estação aberta. Nenhum dispositivo físico foi conectado.")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(60, self._tick)

    def _setup_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=PANEL, foreground=INK, font=("DejaVu Sans", 10))
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("DejaVu Sans", 9))
        style.configure("Title.TLabel", background=BG, foreground=INK, font=("DejaVu Sans", 18, "bold"))
        style.configure("Section.TLabel", background=PANEL, foreground=CYAN, font=("DejaVu Sans", 10, "bold"))
        style.configure("Value.TLabel", background=PANEL, foreground=INK, font=("DejaVu Sans", 18, "bold"))
        style.configure("TButton", background=PANEL2, foreground=INK, borderwidth=0,
                        padding=(9, 4), font=("DejaVu Sans", 9, "bold"))
        style.map("TButton", background=[("active", "#25384b")])
        style.configure("Accent.TButton", background="#155467", foreground="#f1fdff")
        style.configure("TEntry", fieldbackground="#0c1420", foreground=INK, insertcolor=INK,
                        padding=4, bordercolor="#2a3d50")
        style.configure("TCombobox", fieldbackground="#0c1420", foreground=INK, padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", "#0c1420")],
                  foreground=[("readonly", INK)])
        style.configure("Treeview", background="#0d1621", fieldbackground="#0d1621",
                        foreground=INK, rowheight=19, borderwidth=0)
        style.configure("Treeview.Heading", background=PANEL2, foreground=CYAN, relief="flat")

    def _panel(self, parent, title=None):
        frame = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        if title:
            ttk.Label(frame, text=title.upper(), style="Section.TLabel").pack(anchor="w", pady=(0, 5))
        return frame

    def _build(self):
        header = ttk.Frame(self.root, padding=(18, 12), style="TFrame")
        header.pack(fill="x")
        ttk.Label(header, text="AERO", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="CONTROL CENTER   /   FLIGHT SYSTEMS", foreground=MUTED,
                  background=BG, font=("DejaVu Sans", 10, "bold")).pack(side="left", padx=18)
        self.mode_badge = tk.Label(header, text="●  SIMULAÇÃO LOCAL · MOTORES BLOQUEADOS", bg="#12352e",
                                   fg=GREEN, padx=13, pady=7, font=("DejaVu Sans", 9, "bold"))
        self.mode_badge.pack(side="right")
        self.sys_label = tk.Label(header, text="CPU -- · RAM --", bg=BG, fg=MUTED,
                                  font=("DejaVu Sans", 9))
        self.sys_label.pack(side="right", padx=14)

        body = ttk.Frame(self.root, padding=(14, 4, 14, 12))
        body.pack(fill="both", expand=True)
        body.pack_propagate(False)
        body.columnconfigure(0, weight=7, minsize=620)
        body.columnconfigure(1, weight=4, minsize=400)
        body.rowconfigure(0, weight=6)
        body.rowconfigure(1, weight=3)

        scene_panel = self._panel(body, "Ambiente 3D · coordenadas locais XYZ")
        scene_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 9), pady=(0, 9))
        self.scene = tk.Canvas(scene_panel, bg="#0a111b", highlightthickness=0, height=430)
        self.scene.pack(fill="both", expand=True)
        self.scene.bind("<Button-1>", self._scene_add_waypoint)
        scene_footer = tk.Label(scene_panel, text="Clique no piso para inserir waypoint · ambiente virtual / escala em m",
                                bg=PANEL, fg=MUTED, font=("DejaVu Sans", 8))
        scene_footer.pack(anchor="w", pady=(7, 0))

        right = ttk.Frame(body, style="TFrame")
        right.grid(row=0, column=1, rowspan=2, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)
        right.rowconfigure(1, weight=4)
        right.rowconfigure(2, weight=2)

        telemetry = self._panel(right, "Telemetria sintética")
        telemetry.grid(row=0, column=0, sticky="nsew", pady=(0, 9))
        self.values = {}
        metric_grid = ttk.Frame(telemetry, style="Panel.TFrame")
        metric_grid.pack(fill="x", expand=True)
        metrics = (("ALTITUDE", "altitude"), ("VELOCIDADE", "speed"),
                   ("ORIENTAÇÃO", "heading"), ("BATERIA", "battery"),
                   ("POSIÇÃO · CONFIANÇA", "confidence"), ("VISÃO · CONFIANÇA", "vision"))
        for index, (label, key) in enumerate(metrics):
            card = tk.Frame(metric_grid, bg="#0e1722", padx=9, pady=4)
            card.grid(row=index // 2, column=index % 2, sticky="nsew", padx=3, pady=3)
            tk.Label(card, text=label, bg="#0e1722", fg=MUTED,
                     font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
            value = tk.Label(card, text="--", bg="#0e1722", fg=INK,
                             font=("DejaVu Sans", 15, "bold"))
            value.pack(anchor="w", pady=(4, 0))
            self.values[key] = value
        metric_grid.columnconfigure(0, weight=1)
        metric_grid.columnconfigure(1, weight=1)
        statusrow = tk.Frame(telemetry, bg=PANEL)
        statusrow.pack(fill="x", pady=(4, 0))
        self.connection = tk.Label(statusrow, text="● LOOPBACK IN-PROCESS", bg=PANEL,
                                   fg=GREEN, font=("DejaVu Sans", 8, "bold"))
        self.connection.pack(side="left")
        self.media_status = tk.Label(statusrow, text="FONTE: SINTÉTICA", bg=PANEL, fg=CYAN,
                                     font=("DejaVu Sans", 8, "bold"))
        self.media_status.pack(side="right")
        ttk.Button(telemetry, text="Abrir vídeo gravado", command=self.open_recorded_video).pack(
            fill="x", pady=(7, 0))
        tracking_row = ttk.Frame(telemetry, style="Panel.TFrame")
        tracking_row.pack(fill="x", pady=(6, 0))
        self.track_var = tk.StringVar(value="Sem alvo selecionado")
        self.track_selector = ttk.Combobox(tracking_row, textvariable=self.track_var, state="readonly")
        self.track_selector.pack(side="left", fill="x", expand=True)
        self.track_selector.bind("<<ComboboxSelected>>", self.select_track)
        self.ai_status = ttk.Label(tracking_row, text="CPU · iniciando", style="Muted.TLabel")
        self.ai_status.pack(side="right", padx=(7, 0))

        planner = self._panel(right, "Planejamento cinematográfico")
        planner.grid(row=1, column=0, sticky="nsew", pady=(0, 9))
        top = ttk.Frame(planner, style="Panel.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="MODO", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.mode_var = tk.StringVar(value="hover")
        ttk.Combobox(top, textvariable=self.mode_var, values=MODES, state="readonly", width=14).grid(
            row=1, column=0, sticky="ew", padx=(0, 8))
        ttk.Label(top, text="DURAÇÃO · s", style="Muted.TLabel").grid(row=0, column=1, sticky="w")
        self.duration = ttk.Entry(top, width=8)
        self.duration.insert(0, "5")
        self.duration.grid(row=1, column=1, sticky="ew")
        ttk.Label(top, text="ALTITUDE · m", style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=(7, 0))
        self.altitude = ttk.Entry(top, width=8)
        self.altitude.insert(0, "1.5")
        self.altitude.grid(row=3, column=0, sticky="ew", padx=(0, 8))
        ttk.Label(top, text="RAIO · m", style="Muted.TLabel").grid(row=2, column=1, sticky="w", pady=(7, 0))
        self.radius = ttk.Entry(top, width=8)
        self.radius.insert(0, "3")
        self.radius.grid(row=3, column=1, sticky="ew")
        top.columnconfigure((0, 1), weight=1)

        node_row = ttk.Frame(planner, style="Panel.TFrame")
        node_row.pack(fill="x", pady=(5, 3))
        self.node_entries = []
        for label, value in zip(("X", "Y", "Z"), ("0", "0", "1.5")):
            field = ttk.Entry(node_row, width=6)
            field.insert(0, value)
            field.pack(side="left", fill="x", expand=True, padx=(0, 5))
            self.node_entries.append(field)
        ttk.Button(node_row, text="+ WAYPOINT", command=self.add_waypoint).pack(side="left")
        self.route_tree = ttk.Treeview(planner, columns=("x", "y", "z"), show="headings", height=3)
        for key in ("x", "y", "z"):
            self.route_tree.heading(key, text=key.upper())
            self.route_tree.column(key, width=70, anchor="center")
        self.route_tree.pack(fill="x", pady=(0, 6))
        buttons = ttk.Frame(planner, style="Panel.TFrame")
        buttons.pack(fill="x")
        ttk.Button(buttons, text="PLANEJAR", command=self.plan_mission).pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.execute_button = ttk.Button(buttons, text="EXECUTAR SIM", style="Accent.TButton",
                                         command=self.execute_mission)
        self.execute_button.pack(side="left", expand=True, fill="x", padx=4)
        ttk.Button(buttons, text="EXPORTAR", command=self.export_mission).pack(side="left", expand=True, fill="x", padx=(4, 0))

        controls = self._panel(right, "Controle manual simulado")
        controls.grid(row=2, column=0, sticky="nsew")
        row = ttk.Frame(controls, style="Panel.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="↑  FRENTE", command=lambda: self.runtime.nudge(dx=0.4)).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(row, text="↓  TRÁS", command=lambda: self.runtime.nudge(dx=-0.4)).pack(side="left", expand=True, fill="x", padx=2)
        row2 = ttk.Frame(controls, style="Panel.TFrame")
        row2.pack(fill="x", pady=3)
        ttk.Button(row2, text="←  ESQ", command=lambda: self.runtime.nudge(dy=0.4)).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(row2, text="↓  ALT −", command=lambda: self.runtime.nudge(dz=-0.2)).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(row2, text="↑  ALT +", command=lambda: self.runtime.nudge(dz=0.2)).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(row2, text="DIR →", command=lambda: self.runtime.nudge(dy=-0.4)).pack(side="left", expand=True, fill="x", padx=2)
        recordrow = ttk.Frame(controls, style="Panel.TFrame")
        recordrow.pack(fill="x")
        self.record_button = ttk.Button(recordrow, text="●  INICIAR GRAVAÇÃO", command=self.toggle_recording)
        self.record_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(recordrow, text="Parar missão", command=self.stop_mission).pack(side="left", fill="x", expand=True)

        media_panel = self._panel(body, "Câmeras virtuais · quadros sintéticos ou vídeo gravado")
        media_panel.grid(row=1, column=0, sticky="nsew", padx=(0, 9))
        camera_grid = ttk.Frame(media_panel, style="Panel.TFrame")
        camera_grid.pack(fill="both", expand=True)
        camera_grid.columnconfigure(0, weight=1)
        camera_grid.columnconfigure(1, weight=1)
        camera_grid.rowconfigure(0, weight=1)
        self.camera_canvases = []
        for col, title in enumerate(("FRONTAL · RGB", "INFERIOR · RGB")):
            frame = tk.Frame(camera_grid, bg="#0a111b")
            frame.grid(row=0, column=col, sticky="nsew", padx=4)
            tk.Label(frame, text=title, bg="#0a111b", fg=CYAN,
                     font=("DejaVu Sans", 8, "bold")).pack(anchor="w", padx=8, pady=5)
            canvas = tk.Canvas(frame, bg="#0a111b", height=156, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            self.camera_canvases.append(canvas)

        footer = ttk.Frame(self.root, style="TFrame", padding=(14, 0, 14, 10))
        footer.configure(height=90)
        footer.pack(fill="x", side="bottom")
        body.pack_forget()
        body.pack(fill="both", expand=True)
        footer.pack_propagate(False)
        self.log_text = tk.Text(footer, height=3, bg="#081018", fg="#b5c7d8", insertbackground=INK,
                                relief="flat", font=("DejaVu Sans Mono", 8), wrap="none")
        self.log_text.pack(side="left", fill="x", expand=True)
        self.log_text.configure(state="disabled")
        self.history = tk.Listbox(footer, width=42, height=4, bg="#0d1621", fg=INK,
                                  selectbackground="#1a5264", relief="flat",
                                  font=("DejaVu Sans", 8))
        self.history.pack(side="right", padx=(10, 0))
        self.history.insert("end", "HISTÓRICO DE MISSÕES")
        for mission in self.runtime.missions.load()[-8:]:
            self.history.insert("end", f"{mission.get('mode', 'MISSÃO').upper()} · "
                                f"{len(mission.get('samples', []))} amostras · SIM")
        self._draw_scene()

    def _log(self, message):
        self.runtime.events.emit("ui_event", {"message": message})
        if not hasattr(self, "log_text"):
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{time.strftime('%H:%M:%S')}  {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def add_waypoint(self):
        try:
            point = tuple(float(field.get()) for field in self.node_entries)
            if not all(math.isfinite(value) for value in point) or not 0.3 <= point[2] <= 30:
                raise ValueError("Altitude precisa estar entre 0,3 e 30 m")
            self.route_points.append(point)
            self.route_tree.insert("", "end", values=tuple(f"{value:.1f}" for value in point))
            self._log(f"Waypoint local adicionado: {point}")
            self._draw_scene()
        except ValueError as exc:
            messagebox.showerror("Waypoint inválido", str(exc))

    def _scene_add_waypoint(self, event):
        width, height = max(1, self.scene.winfo_width()), max(1, self.scene.winfo_height())
        x = (event.x - width / 2) / 22
        y = (height * 0.68 - event.y) / 18
        x, y = max(-20, min(20, x)), max(-20, min(20, y))
        self.route_points.append((x, y, float(self.altitude.get() or 1)))
        self.mode_var.set("waypoint")
        self.route_tree.insert("", "end", values=(f"{x:.1f}", f"{y:.1f}", self.altitude.get()))
        self._log(f"Waypoint visual XY inserido: {x:.1f}, {y:.1f}")
        self._draw_scene()

    def plan_mission(self):
        try:
            mode = self.mode_var.get()
            target = (0.0, 0.0, float(self.altitude.get()))
            points = tuple(self.route_points)
            if mode == "waypoint" and not points:
                points = (target, (target[0] + 3, target[1], target[2]))
            self.mission = self.runtime.plan(mode, target=target, duration_s=float(self.duration.get()),
                                             radius=float(self.radius.get()), waypoints=points)
            self._log(f"Plano {mode} criado · {len(self.mission.samples)} amostras · máx {self.mission.max_speed:.2f} m/s")
            self.history.insert("end", f"{time.strftime('%H:%M:%S')}  {mode.upper()} · {len(self.mission.samples)} pts")
            self._draw_scene()
        except (ValueError, RuntimeError) as exc:
            messagebox.showerror("Plano não criado", str(exc))

    def execute_mission(self):
        if not self.mission:
            self.plan_mission()
        if not self.mission:
            return
        if self.mission_active:
            return
        self.mission_active = True
        self.runtime.begin_mission()
        self.execute_button.configure(state="disabled")
        self._log(f"Executando {self.mission.mode} em simulação local · atualização de estado ativa")

        def report(state):
            try:
                self.mission_messages.put_nowait(("state", state))
            except queue.Full:
                try:
                    self.mission_messages.get_nowait()
                except queue.Empty:
                    pass
                self.mission_messages.put_nowait(("state", state))

        def run():
            try:
                result = self.runtime.execute(self.mission, progress=report)
                self.mission_messages.put(("done", result))
            except Exception as exc:
                self.mission_messages.put(("error", str(exc)))

        threading.Thread(target=run, name="aero-sim-mission", daemon=True).start()

    def export_mission(self):
        if not self.mission:
            self.plan_mission()
        if not self.mission:
            return
        path = filedialog.asksaveasfilename(title="Exportar missão simulada", defaultextension=".json",
                                            filetypes=(("JSON", "*.json"),))
        if path:
            Path(path).write_text(self.mission.to_json(), encoding="utf-8")
            self._log(f"Plano simulado exportado: {path}")

    def stop_mission(self):
        if self.mission_active:
            self.runtime.cancel()
            self._log("Parada solicitada ao simulador; saída física não existe")
        else:
            self.mission = None
            self._log("Plano ativo removido do Control Center")

    def toggle_recording(self):
        if self.recorder.active:
            path = self.recorder.stop()
            self.record_button.configure(text="●  INICIAR GRAVAÇÃO")
            self._log(f"MP4 local fechado: {path} · {self.recorder.frames} quadros")
        else:
            image = self._camera_frames()[0]
            path = Path(__file__).parent / "resultados" / "control-center" / f"sim-{int(time.time())}.mp4"
            try:
                self.recorder.start(path, image)
                self.record_button.configure(text="■  PARAR GRAVAÇÃO")
                self._log(f"Gravação {'registrada' if self.recorded_video else 'sintética'} iniciada")
            except OSError as exc:
                messagebox.showerror("Gravação indisponível", str(exc))

    def open_recorded_video(self):
        path = filedialog.askopenfilename(title="Abrir arquivo gravado", filetypes=(
            ("Vídeo", "*.mp4 *.avi *.mov *.mkv"), ("Todos", "*.*")))
        if not path:
            return
        capture = cv2.VideoCapture(path)
        if not capture.isOpened():
            messagebox.showerror("Vídeo indisponível", "Não foi possível abrir o arquivo local.")
            return
        if self.recorded_video:
            self.recorded_video.release()
        self.recorded_video = capture
        self.recorded_frame = None
        self.media_status.configure(text="FONTE: ARQUIVO GRAVADO", fg=AMBER)
        self._log(f"Mídia local aberta para análise offline: {Path(path).name}")

    def _camera_frames(self):
        state = self.runtime.last_state
        position = state.position if state else (0, 0, 0.3)
        front = np.zeros((180, 320, 3), dtype=np.uint8)
        horizon = 85 + int(max(-25, min(25, position[2] * 4)))
        front[:horizon] = (44, 38, 29)
        front[horizon:] = (29, 43, 35)
        cv2.line(front, (0, horizon), (319, horizon), (125, 151, 148), 1)
        for i in range(-3, 4):
            x = 160 + i * 32 - int(position[0] * 3) % 32
            cv2.line(front, (160, horizon), (x, 179), (67, 92, 86), 1)
        optical_x = max(90, min(230, 160 + int(self.framing_offset * 40)))
        cv2.drawMarker(front, (optical_x, horizon), (86, 221, 236), cv2.MARKER_CROSS, 16, 1)
        cv2.putText(front, "SINTETICO / CAM FRONTAL", (9, 18), cv2.FONT_HERSHEY_SIMPLEX, .42,
                    (211, 229, 238), 1, cv2.LINE_AA)
        if self.recorded_video and self.recorded_video.isOpened():
            ok, frame = self.recorded_video.read()
            if ok:
                self.recorded_frame = cv2.resize(frame, (320, 180))
                front = self.recorded_frame.copy()
            else:
                self.recorded_video.release()
                self.recorded_video = None
                self.media_status.configure(text="FONTE: SINTÉTICA", fg=CYAN)
                self._log("Fim do vídeo gravado; visualização sintética retomada")
        bottom = np.zeros((180, 320, 3), dtype=np.uint8)
        bottom[:] = (26, 36, 30)
        cx, cy = 160, 80
        for radius in (24, 48, 72):
            cv2.ellipse(bottom, (cx, cy), (radius, radius // 2), 0, 0, 360, (61, 100, 78), 1)
        cv2.circle(bottom, (cx, cy), 6, (89, 219, 237), -1)
        cv2.putText(bottom, "SINTETICO / CAM INFERIOR", (9, 18), cv2.FONT_HERSHEY_SIMPLEX, .42,
                    (211, 229, 238), 1, cv2.LINE_AA)
        now = time.monotonic()
        if now - self.last_perception_time >= 1.0:
            source = "RECORDED" if self.recorded_frame is not None else "SIMULATED"
            report = self.perception.process(front, source)
            choices = [f"#{item['track_id']} {item['label']} {item['confidence']:.2f}"
                       for item in report.detections]
            self.track_selector.configure(values=choices)
            if not choices:
                self.track_var.set("Sem alvo selecionado")
                self.framing_offset = 0.0
            elif self.perception.selected_track_id is not None:
                selected = next((item for item in report.detections
                                 if item["track_id"] == self.perception.selected_track_id), None)
                if selected:
                    self.track_var.set(next((choice for choice in choices
                                             if choice.startswith(f"#{selected['track_id']} ")), choices[0]))
                    self.framing_offset = report.framing_offset_x
                else:
                    self.framing_offset = 0.0
            self.ai_status.configure(text=(f"YOLOX · {report.fps:.1f} FPS · {report.latency_ms:.0f} ms"
                                           if report.model_available
                                           else "SEM MODELO LOCAL"),
                                      foreground=GREEN if report.model_available else AMBER)
            for item in report.detections:
                x, y, w, h = item["box"]
                cv2.rectangle(front, (x, y), (x + w, y + h), (70, 220, 150), 2)
                cv2.putText(front, f"{item['label']} #{item['track_id']} {item['confidence']:.2f}",
                            (x, max(12, y - 3)), cv2.FONT_HERSHEY_SIMPLEX, .35, (70, 220, 150), 1)
            self.last_perception_time = now
        gray = cv2.cvtColor(front, cv2.COLOR_BGR2GRAY)
        if self.last_gray is not None:
            estimate = self.odometry.optical_flow(self.last_gray, gray)
            self.flow_confidence = estimate.confidence if estimate.valid else 0.0
        self.last_gray = gray
        return front, bottom

    def _update_values(self, state):
        speed = math.sqrt(sum(v * v for v in state.velocity))
        self.values["altitude"].configure(text=f"{state.position[2]:.2f} m")
        self.values["speed"].configure(text=f"{speed:.2f} m/s")
        r, p, y = (math.degrees(angle) for angle in state.orientation_rpy)
        self.values["heading"].configure(text=f"R {r:.0f}° · P {p:.0f}° · Y {y % 360:.0f}°")
        self.values["battery"].configure(text=f"{state.battery * 100:.0f}%")
        self.values["confidence"].configure(text=f"{state.confidence * 100:.0f}%")
        self.values["vision"].configure(text=f"{self.flow_confidence * 100:.0f}%")
        self.connection.configure(text="● LINK SIM OK" if not state.communication_failed else "● LINK SIM FALHA",
                                   fg=GREEN if not state.communication_failed else RED)

    def _project(self, x, y, z, center, scale):
        cx, cy = center
        return cx + (x - y) * scale * .72, cy + (x + y) * scale * .34 - z * scale

    def _draw_scene(self):
        if not hasattr(self, "scene"):
            return
        canvas = self.scene
        canvas.delete("all")
        width, height = max(320, canvas.winfo_width()), max(240, canvas.winfo_height())
        cx, cy = width * .50, height * .72
        scale = min(width / 31, height / 16)
        # Local 3D ground plane and vertical axes.
        for i in range(-10, 11, 2):
            a = self._project(i, -10, 0, (cx, cy), scale)
            b = self._project(i, 10, 0, (cx, cy), scale)
            c = self._project(-10, i, 0, (cx, cy), scale)
            d = self._project(10, i, 0, (cx, cy), scale)
            canvas.create_line(*a, *b, fill="#1c2b3a")
            canvas.create_line(*c, *d, fill="#1c2b3a")
        origin = self._project(0, 0, 0, (cx, cy), scale)
        for endpoint, color, label in (((3, 0, 0), RED, "X"), ((0, 3, 0), GREEN, "Y"), ((0, 0, 3), CYAN, "Z")):
            xy = self._project(*endpoint, (cx, cy), scale)
            canvas.create_line(*origin, *xy, fill=color, width=2, arrow="last")
            canvas.create_text(xy[0] + 9, xy[1], text=label, fill=color, font=("DejaVu Sans", 9, "bold"))
        for obstacle in self.runtime.simulator.config.obstacles:
            ox, oy = self._project(*obstacle.center, (cx, cy), scale)
            radius = obstacle.radius * scale * .5
            canvas.create_oval(ox - radius, oy - radius, ox + radius, oy + radius,
                               outline=AMBER, fill="#392d1c", width=2)
            canvas.create_text(ox, oy - radius - 9, text="OBSTÁCULO VIRTUAL", fill=AMBER,
                               font=("DejaVu Sans", 7, "bold"))
        path = self.mission.samples if self.mission else ()
        if path:
            coords = []
            stride = max(1, len(path) // 250)
            for sample in path[::stride]:
                coords.extend(self._project(sample.x, sample.y, sample.z, (cx, cy), scale))
            if len(coords) >= 4:
                canvas.create_line(*coords, fill=CYAN, width=2, smooth=True)
            for sample in path[::max(1, len(path) // 8)]:
                px, py = self._project(sample.x, sample.y, sample.z, (cx, cy), scale)
                canvas.create_oval(px - 3, py - 3, px + 3, py + 3, fill=CYAN, outline="")
        for point in self.route_points:
            px, py = self._project(*point, (cx, cy), scale)
            canvas.create_oval(px - 4, py - 4, px + 4, py + 4, fill=AMBER, outline="")
        state = self.runtime.last_state
        position = state.position if state else self.runtime.simulator.position
        dx, dy = self._project(*position, (cx, cy), scale)
        yaw = state.orientation_rpy[2] if state else 0
        tip = (dx + 17 * math.cos(yaw), dy - 17 * math.sin(yaw))
        canvas.create_oval(dx - 10, dy - 6, dx + 10, dy + 6, fill="#55d6e5", outline="#d2fbff", width=2)
        canvas.create_line(dx, dy, *tip, fill=INK, width=2, arrow="last")
        canvas.create_text(dx, dy + 17, text="AERO SIM", fill=CYAN, font=("DejaVu Sans", 8, "bold"))
        canvas.create_text(width - 12, 16, text="XYZ / M · SIMULADO", anchor="ne", fill=MUTED,
                           font=("DejaVu Sans Mono", 8))

    def _tick(self):
        if not self.root.winfo_exists():
            return
        while True:
            try:
                kind, payload = self.mission_messages.get_nowait()
            except queue.Empty:
                break
            if kind == "state":
                self.runtime.last_state = payload
            elif kind == "done":
                self.mission_active = False
                self.execute_button.configure(state="normal")
                self._log(f"Missão simulada {'concluída' if payload.completed else 'interrompida'} · "
                          f"colisão={payload.collision} · comunicação={payload.communication_failed}")
            elif kind == "error":
                self.mission_active = False
                self.execute_button.configure(state="normal")
                self._log(f"Falha da simulação: {payload}")
        state = self.runtime.last_state if self.mission_active else self.runtime.tick()
        front, bottom = self._camera_frames()
        if self.recorder.active:
            self.recorder.write(front)
        self._update_values(state)
        self._draw_scene()
        cpu_now, wall_now = time.process_time(), time.monotonic()
        cpu_prev, wall_prev = self.cpu_previous
        cpu_percent = 100 * (cpu_now - cpu_prev) / max(1e-6, wall_now - wall_prev)
        self.cpu_previous = cpu_now, wall_now
        ram = "--"
        if resource:
            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            rss_mb = rss / (1024 if os.name == "posix" else 1024 * 1024)
            ram = f"{rss_mb:.0f} MB"
        self.sys_label.configure(text=f"CPU {cpu_percent:.0f}% · RAM {ram}")
        self.camera_photos = [ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)))
                              for image in (front, bottom)]
        for canvas, photo in zip(self.camera_canvases, self.camera_photos):
            canvas.delete("all")
            canvas.create_image(max(1, canvas.winfo_width()) / 2, max(1, canvas.winfo_height()) / 2,
                                image=photo)
        self.root.after(80, self._tick)

    def select_track(self, event=None):
        selected = self.track_var.get()
        if selected.startswith("#"):
            try:
                track_id = int(selected.split()[0][1:])
            except ValueError:
                return
            self.perception.select_track(track_id)
            self._log(f"Alvo #{track_id} selecionado para enquadramento cinematográfico simulado")

    def close(self):
        if self.recorder.active:
            self.recorder.stop()
        if self.recorded_video:
            self.recorded_video.release()
        self.runtime.cancel_event.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    AeroControlCenter(root)
    root.mainloop()


if __name__ == "__main__":
    main()
