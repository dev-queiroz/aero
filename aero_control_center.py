"""AERO Control Center: local desktop cockpit for simulated flights and recorded media."""

import math
import os
import queue
import shutil
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import cv2
import numpy as np
import hashlib
from PIL import Image, ImageDraw, ImageFont, ImageTk

from aero_control import ControlRuntime
from aero_media import (AsyncMediaRecorder, AsyncPerception, CapturedJpegPlayback,
                        LocalPlayback, render_synthetic_front)
from aero_mission import MODES
from aero_scene import SceneView, WaypointEditor
from aero_simulation import Obstacle, SimConfig, SimState
from aero_visual_odometry import CameraCalibration, VisualOdometry
from aero_studio_adapter import StudioT6VideoAdapter
from aero_calibration import CalibrationAssistant
from aero_camera_source import WebcamFrameSource
from aero_android_udp_bridge import AndroidT6ControlCenterAdapter
from aero_camera_degradation import CameraChannelSimulator, CameraDegradation
from aero_visual_navigation import IncrementalVisualMapper, VisualAssistAdvisor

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
        self._closed = False
        self.root.title("AERO • Control Center")
        self.root.geometry("1540x970")
        self.root.minsize(1220, 780)
        self.root.configure(bg=BG)
        config = SimConfig(dt=0.02, mass_kg=0.113, linear_drag=0.018,
                           gust_amplitude=0.12, sensor_noise_std=0.015,
                           drift_m_s=0.002, communication_latency_s=0.04,
                           packet_loss=0.005, obstacles=(Obstacle((7, 5, 1.5), 0.8),), seed=41)
        self.runtime = ControlRuntime(config)
        self.recorder = AsyncMediaRecorder(fps=24, resolution=(640, 360))
        self.recording_defaults = (self.recorder.fps, self.recorder.resolution)
        self._recording_uses_native_size = False
        self.recording_started_wall = None
        self.perception = AsyncPerception()
        self.ai_enabled = False
        self.latest_perception = None
        self.selected_track_id = None
        calibration = CameraCalibration(np.array([[300., 0, 160], [0, 300, 90], [0, 0, 1]]),
                                        np.zeros((5, 1)), (320, 180))
        self.odometry = VisualOdometry(calibration)
        self.visual_advisor = VisualAssistAdvisor()
        self.visual_suggestion = None
        self.visual_mapper = None
        self.visual_map_points = []
        self.visual_map_active = False
        self.visual_map_messages = queue.Queue(maxsize=1)
        self.camera_channel = CameraChannelSimulator(
            "front", CameraDegradation(jpeg_quality=76, motion_blur_px=3, brightness=.82,
                                       drop_probability=.04, latency_min_ms=35,
                                       latency_max_ms=140), seed=config.seed)
        self.camera_capture_time = -math.inf
        self.camera_pending_frame = None
        self.camera_last_frame = None
        self.camera_stream_frame = None
        self.last_gray = None
        self.flow_confidence = 0.0
        self.framing_offset = 0.0
        self.mission = None
        self.mission_active = False
        self.mission_messages = queue.Queue(maxsize=2)
        self.waypoint_editor = WaypointEditor()
        self.route_points = self.waypoint_editor.points
        self.scene_view = SceneView()
        self.scene_drag = None
        self.trajectory = deque(maxlen=2000)
        self.metric_history = deque(maxlen=1200)
        self.graph_last_draw = 0.0
        self.scene_photo = None
        self.camera_photos = []
        self.recorded_video = None
        self.studio_video = None
        self.webcam_source = None
        self.android_t6_video = None
        self.live_frame = None
        self.live_frame_source = None
        self.live_frame_arrival = None
        self.live_frame_source_timestamp = None
        self.live_frame_fps = None
        self.live_frame_gap_p95_ms = None
        self.live_camera_id = None
        self.live_frame_sequence = 0
        self._last_recorded_live_sequence = -1
        self._last_recorded_camera_id = None
        self.recorded_frame = None
        self.playback_next = None
        self.playback_telemetry = None
        self.display_state = None
        self.playback_start_wall = None
        self.playback_start_timestamp = 0.0
        self.playback_paused = False
        self.playback_pause_wall = None
        self.playback_seek_internal = False
        self.last_perception_time = 0.0
        self.cpu_previous = (time.process_time(), time.monotonic())
        self._setup_style()
        self._build()
        self._log("Estação aberta. Nenhum dispositivo físico foi conectado.")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._tick_after_id = self.root.after(60, self._tick)
        self._video_after_id = self.root.after(40, self._video_tick)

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
        style.configure("Danger.TButton", background="#702c37", foreground="#fff4f5")
        style.map("Danger.TButton", background=[("active", "#9d3747")])
        style.configure("TEntry", fieldbackground="#0c1420", foreground=INK, insertcolor=INK,
                        padding=4, bordercolor="#2a3d50")
        style.configure("TCombobox", fieldbackground="#0c1420", foreground=INK, padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", "#0c1420")],
                  foreground=[("readonly", INK)])
        style.configure("Treeview", background="#0d1621", fieldbackground="#0d1621",
                        foreground=INK, rowheight=19, borderwidth=0)
        style.configure("Treeview.Heading", background=PANEL2, foreground=CYAN, relief="flat")
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL2, foreground=MUTED,
                        padding=(14, 5), font=("DejaVu Sans", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", CYAN)])

    def _panel(self, parent, title=None):
        frame = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        if title:
            ttk.Label(frame, text=title.upper(), style="Section.TLabel").pack(anchor="w", pady=(0, 5))
        return frame

    def _build(self):
        header = ttk.Frame(self.root, padding=(18, 12), style="TFrame")
        header.pack(fill="x")
        ttk.Label(header, text="AERO", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="CONTROL CENTER", foreground=MUTED,
                  background=BG, font=("DejaVu Sans", 10, "bold")).pack(side="left", padx=18)
        self.mode_badge = tk.Label(header, text="●  SIMULAÇÃO LOCAL · MOTORES BLOQUEADOS", bg="#12352e",
                                   fg=GREEN, padx=13, pady=7, font=("DejaVu Sans", 9, "bold"))
        self.mode_badge.pack(side="right")
        self.sys_label = tk.Label(header, text="CPU -- · RAM --", bg=BG, fg=MUTED,
                                  font=("DejaVu Sans", 9))
        self.sys_label.pack(side="right", padx=14)
        ttk.Button(header, text="EMERGÊNCIA SIM", style="Danger.TButton",
                   command=self.emergency_stop).pack(side="right", padx=4)
        ttk.Button(header, text="MAPA VISUAL", command=self.analyze_visual_video).pack(side="right", padx=4)
        ttk.Button(header, text="ASSISTÊNCIA", command=self.open_assisted_panel).pack(side="right", padx=4)
        ttk.Button(header, text="CONFIGURAR SIM", command=self.open_simulation_settings).pack(side="right", padx=4)

        body = ttk.Frame(self.root, padding=(14, 4, 14, 12))
        body.pack(fill="both", expand=True)
        body.pack_propagate(False)
        body.columnconfigure(0, weight=7, minsize=620)
        body.columnconfigure(1, weight=4, minsize=400)
        body.rowconfigure(0, weight=6)
        body.rowconfigure(1, weight=3, minsize=210)

        scene_tabs = ttk.Notebook(body)
        scene_tabs.grid(row=0, column=0, sticky="nsew", padx=(0, 9), pady=(0, 9))
        scene_panel = self._panel(scene_tabs, "Ambiente 3D · coordenadas locais XYZ")
        scene_tabs.add(scene_panel, text="AMBIENTE 3D")
        self.scene = tk.Canvas(scene_panel, bg="#0a111b", highlightthickness=0, height=300)
        self.scene.pack(fill="both", expand=True)
        self.scene.bind("<Button-1>", self._scene_add_waypoint)
        self.scene.bind("<MouseWheel>", self._scene_zoom)
        self.scene.bind("<Button-4>", lambda event: self._scene_zoom(event, factor=1.12))
        self.scene.bind("<Button-5>", lambda event: self._scene_zoom(event, factor=1 / 1.12))
        self.scene.bind("<ButtonPress-3>", self._scene_drag_start)
        self.scene.bind("<B3-Motion>", self._scene_rotate)
        scene_footer = tk.Label(scene_panel, text="Clique: waypoint · rolagem: zoom · arraste direito: rotação/inclinação · XYZ local simulado",
                                bg=PANEL, fg=MUTED, font=("DejaVu Sans", 8))
        scene_footer.pack(anchor="w", pady=(7, 0))
        graph_panel = self._panel(scene_tabs, "Séries temporais · telemetria simulada / replay")
        scene_tabs.add(graph_panel, text="GRÁFICOS")
        graph_grid = ttk.Frame(graph_panel, style="Panel.TFrame")
        graph_grid.pack(fill="both", expand=True)
        self.graph_canvases = {}
        for index, (key, label, color) in enumerate((("altitude", "ALTITUDE · m", CYAN),
                                                      ("speed", "VELOCIDADE · m/s", GREEN),
                                                      ("battery", "BATERIA · %", AMBER),
                                                      ("error", "ERRO ESPACIAL · m", RED),
                                                      ("vision", "CONFIANÇA VISUAL · %", "#9d8cf3"))):
            graph = tk.Canvas(graph_grid, bg="#0a111b", height=130, highlightthickness=0)
            graph.grid(row=index // 2, column=index % 2, sticky="nsew", padx=3, pady=3)
            self.graph_canvases[key] = (graph, label, color)
        graph_grid.columnconfigure(0, weight=1)
        graph_grid.columnconfigure(1, weight=1)
        for row in range(3):
            graph_grid.rowconfigure(row, weight=1)
        self.scene_tabs = scene_tabs
        self.scene_tabs.bind("<<NotebookTabChanged>>", lambda _event: self.root.after_idle(self._draw_graphs))

        right_shell = ttk.Frame(body, style="TFrame")
        right_shell.grid(row=0, column=1, rowspan=2, sticky="nsew")
        right_canvas = tk.Canvas(right_shell, bg=BG, highlightthickness=0)
        right_scroll = ttk.Scrollbar(right_shell, orient="vertical", command=right_canvas.yview)
        right_canvas.configure(yscrollcommand=right_scroll.set)
        right_canvas.pack(side="left", fill="both", expand=True)
        right_scroll.pack(side="right", fill="y")
        right = ttk.Frame(right_canvas, style="TFrame")
        right_window = right_canvas.create_window((0, 0), window=right, anchor="nw")
        right.bind("<Configure>", lambda _event: right_canvas.configure(scrollregion=right_canvas.bbox("all")))
        right_canvas.bind("<Configure>", lambda event: right_canvas.itemconfigure(right_window, width=event.width))
        self.right_canvas = right_canvas
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)
        right.rowconfigure(1, weight=4)
        right.rowconfigure(2, weight=2)

        telemetry = self._panel(right, "Telemetria sintética")
        self.telemetry_heading = telemetry.winfo_children()[0]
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
        ttk.Button(telemetry, text="Reproduzir captura AERO Studio / PCAP",
                   command=self.open_capture_replay).pack(fill="x", pady=(4, 0))
        ttk.Button(telemetry, text="Conectar vídeo T6 · protocolo Studio",
                   command=self.open_t6_video).pack(fill="x", pady=(4, 0))
        ttk.Button(telemetry, text="Trocar perfil de câmera T6 · UDP 8080",
                   command=self.switch_t6_camera).pack(fill="x", pady=(4, 0))
        ttk.Button(telemetry, text="Abrir webcam local selecionada",
                   command=self.open_webcam).pack(fill="x", pady=(4, 0))
        ttk.Button(telemetry, text="Vídeo real T6 via Android USB · UDP 8080",
                   command=self.open_android_t6_video).pack(fill="x", pady=(4, 0))
        ttk.Button(telemetry, text="Assistente de calibração visual",
                   command=self.open_calibration_assistant).pack(fill="x", pady=(4, 0))
        tracking_row = ttk.Frame(telemetry, style="Panel.TFrame")
        tracking_row.pack(fill="x", pady=(6, 0))
        self.track_var = tk.StringVar(value="Sem alvo selecionado")
        self.ai_toggle = ttk.Button(tracking_row, text="Ativar IA local", command=self.toggle_ai)
        self.ai_toggle.pack(side="left", padx=(0, 6))
        self.track_selector = ttk.Combobox(tracking_row, textvariable=self.track_var, state="readonly")
        self.track_selector.pack(side="left", fill="x", expand=True)
        self.track_selector.bind("<<ComboboxSelected>>", self.select_track)
        self.ai_status = ttk.Label(tracking_row, text="IA local desligada", style="Muted.TLabel")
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
        self.route_tree.bind("<<TreeviewSelect>>", self._load_selected_waypoint)
        editor = ttk.Frame(planner, style="Panel.TFrame")
        editor.pack(fill="x", pady=(0, 5))
        for title, action in (("EDITAR", self.edit_waypoint), ("EXCLUIR", self.delete_waypoint),
                              ("↑", lambda: self.move_waypoint(-1)), ("↓", lambda: self.move_waypoint(1))):
            ttk.Button(editor, text=title, command=action).pack(side="left", expand=True, fill="x", padx=2)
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

        media_panel = self._panel(body, "Vídeo · sintético, gravado ou ao vivo")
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
            canvas = tk.Canvas(frame, bg="#0a111b", height=110, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            self.camera_canvases.append(canvas)
        playback_controls = ttk.Frame(media_panel, style="Panel.TFrame")
        playback_controls.pack(fill="x")
        self.playback_button = ttk.Button(playback_controls, text="PAUSAR REPLAY", command=self.toggle_playback)
        self.playback_button.pack(side="left", padx=(0, 5))
        self.playback_slider = ttk.Scale(playback_controls, from_=0, to=1, command=self.seek_playback)
        self.playback_slider.pack(side="left", fill="x", expand=True)
        self.playback_label = ttk.Label(playback_controls, text="SEM REPLAY", style="Muted.TLabel")
        self.playback_label.pack(side="left", padx=(6, 0))
        ttk.Button(playback_controls, text="ALTERNAR CÂMERA SIM",
                   command=self.toggle_simulated_camera).pack(side="right", padx=(5, 0))
        ttk.Button(playback_controls, text="EXPORTAR MAPA",
                   command=self.export_visual_map).pack(side="right", padx=(5, 0))
        self.camera_sim_label = ttk.Label(media_panel, text="SIMULADOR DE CÂMERA T6 · frontal 640×480 · 22 FPS nominais",
                                          style="Muted.TLabel")
        self.camera_sim_label.pack(anchor="w", pady=(4, 0))
        self.visual_assist_status = ttk.Label(media_panel,
                                              text="ASSISTÊNCIA VISUAL: sugestões locais somente; sem transmissão",
                                              style="Muted.TLabel")
        self.visual_assist_status.pack(anchor="w", pady=(2, 0))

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
            index = self.waypoint_editor.add(point)
            self.mission = None
            self._refresh_route_tree(index)
            self._log(f"Waypoint local adicionado: {point}")
            self._draw_scene()
        except ValueError as exc:
            messagebox.showerror("Waypoint inválido", str(exc))

    def _scene_add_waypoint(self, event):
        try:
            width, height = max(320, self.scene.winfo_width()), max(240, self.scene.winfo_height())
            scale = min(width / 31, height / 16)
            altitude = float(self.altitude.get())
            x, y = self.scene_view.unproject_ground((event.x, event.y),
                                                     (width * .5, height * .72), altitude, scale)
            index = self.waypoint_editor.add((x, y, altitude))
            self.mission = None
            self.mode_var.set("waypoint")
            self._refresh_route_tree(index)
            self._log(f"Waypoint visual XYZ inserido: {x:.1f}, {y:.1f}, {altitude:.1f}")
            self._draw_scene()
        except ValueError as exc:
            messagebox.showerror("Waypoint inválido", str(exc))

    def _refresh_route_tree(self, selected=None):
        for item in self.route_tree.get_children():
            self.route_tree.delete(item)
        for index, point in enumerate(self.route_points):
            self.route_tree.insert("", "end", iid=str(index),
                                   values=tuple(f"{value:.2f}" for value in point))
        if selected is not None and 0 <= selected < len(self.route_points):
            self.route_tree.selection_set(str(selected))
            self.route_tree.see(str(selected))

    def _selected_waypoint_index(self):
        selection = self.route_tree.selection()
        return int(selection[0]) if selection else None

    def _load_selected_waypoint(self, event=None):
        index = self._selected_waypoint_index()
        if index is None:
            return
        for field, value in zip(self.node_entries, self.route_points[index]):
            field.delete(0, "end")
            field.insert(0, f"{value:.2f}")

    def edit_waypoint(self):
        index = self._selected_waypoint_index()
        if index is None:
            return
        try:
            self.waypoint_editor.replace(index, tuple(float(field.get()) for field in self.node_entries))
            self.mission = None
            self._refresh_route_tree(index)
            self._draw_scene()
            self._log(f"Waypoint {index + 1} alterado; plano anterior invalidado")
        except ValueError as exc:
            messagebox.showerror("Waypoint inválido", str(exc))

    def delete_waypoint(self):
        index = self._selected_waypoint_index()
        if index is None:
            return
        self.waypoint_editor.delete(index)
        self.mission = None
        self._refresh_route_tree(min(index, len(self.route_points) - 1))
        self._draw_scene()
        self._log(f"Waypoint {index + 1} excluído; plano anterior invalidado")

    def move_waypoint(self, offset):
        index = self._selected_waypoint_index()
        if index is None:
            return
        try:
            selected = self.waypoint_editor.move(index, offset)
        except IndexError:
            return
        self.mission = None
        self._refresh_route_tree(selected)
        self._draw_scene()
        self._log("Ordem dos waypoints alterada; plano anterior invalidado")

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
        try:
            self.runtime.begin_mission()
        except RuntimeError as exc:
            messagebox.showerror("Execução indisponível", str(exc))
            return
        self.mission_active = True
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

    def emergency_stop(self):
        self.runtime.emergency_stop()
        self.execute_button.configure(state="disabled")
        self.mode_badge.configure(text="●  EMERGÊNCIA SIMULADA · TRAVA ATIVA", bg="#53252e", fg=RED)
        self._log("Emergência simulada: comandos zerados e travados; reconfigure a simulação para reiniciar")

    def _start_assisted(self, action, duration, dropout=None):
        if self.mission_active:
            self._log("Aguarde a missão simulada em execução")
            return
        try:
            self.runtime.begin_mission()
        except RuntimeError as exc:
            messagebox.showerror("Assistência indisponível", str(exc))
            return
        self.mission_active = True
        self.execute_button.configure(state="disabled")
        self._log(f"Assistência simulada: {action} · {duration:.1f}s")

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
                result = self.runtime.run_assisted(action, duration, dropout, report)
                self.mission_messages.put(("assist_done", result))
            except Exception as exc:
                self.mission_messages.put(("error", str(exc)))
        threading.Thread(target=run, name="aero-assisted-sim", daemon=True).start()

    def open_assisted_panel(self):
        window = tk.Toplevel(self.root, bg=PANEL)
        window.title("Assistência de voo · somente simulação")
        window.geometry("385x240")
        ttk.Label(window, text="CONTROLE EXPERIMENTAL · SIMULADO", style="Section.TLabel").pack(pady=10)
        duration = ttk.Entry(window)
        duration.insert(0, "8")
        duration.pack(fill="x", padx=15)
        ttk.Label(window, text="Duração máxima em segundos", style="Muted.TLabel").pack(anchor="w", padx=15)
        dropout = ttk.Entry(window)
        dropout.insert(0, "2,5")
        dropout.pack(fill="x", padx=15, pady=(7, 0))
        ttk.Label(window, text="Perda visual no hold: início,fim em segundos", style="Muted.TLabel").pack(anchor="w", padx=15)

        def launch(action):
            try:
                seconds = float(duration.get())
                interval = tuple(float(value.strip()) for value in dropout.get().split(",")) if action == "hold" else None
                if not math.isfinite(seconds) or seconds <= 0 or (interval is not None and len(interval) != 2):
                    raise ValueError("Duração ou intervalo inválido")
                self._start_assisted(action, seconds, interval)
                window.destroy()
            except ValueError as exc:
                messagebox.showerror("Assistência inválida", str(exc))
        actions = ttk.Frame(window, style="Panel.TFrame")
        actions.pack(fill="x", padx=12, pady=12)
        for title, action in (("MANTER POSIÇÃO", "hold"), ("RETORNAR", "return_home"), ("POUSAR", "land")):
            ttk.Button(actions, text=title, command=lambda a=action: launch(a)).pack(fill="x", pady=2)

    def open_simulation_settings(self):
        window = tk.Toplevel(self.root, bg=PANEL)
        window.title("Parâmetros locais do simulador")
        window.geometry("420x575")
        cfg = self.runtime.simulator.config
        specs = (("Vento X (m/s²)", "wind_x", cfg.wind_acceleration[0]),
                 ("Vento Y (m/s²)", "wind_y", cfg.wind_acceleration[1]),
                 ("Rajadas (m/s)", "gust_amplitude", cfg.gust_amplitude),
                 ("Ruído de sensores (m)", "sensor_noise_std", cfg.sensor_noise_std),
                 ("Deriva (m/s)", "drift_m_s", cfg.drift_m_s),
                 ("Latência (s)", "communication_latency_s", cfg.communication_latency_s),
                 ("Perda de pacotes (0–1)", "packet_loss", cfg.packet_loss),
                 ("Falha de link em (s; vazio desliga)", "failure", cfg.communication_failure_after_s or ""),
                 ("Obstáculos x,y,z,raio; ...", "obstacles", "; ".join(
                     ",".join(str(v) for v in (*ob.center, ob.radius)) for ob in cfg.obstacles)),
                 ("Semente", "seed", cfg.seed), ("Gravação FPS", "fps", self.recorder.fps),
                 ("Gravação largura×altura", "resolution", f"{self.recorder.resolution[0]}x{self.recorder.resolution[1]}"))
        entries = {}
        for label, key, initial in specs:
            row = ttk.Frame(window, style="Panel.TFrame")
            row.pack(fill="x", padx=12, pady=3)
            ttk.Label(row, text=label, style="Muted.TLabel", width=29).pack(side="left")
            field = ttk.Entry(row)
            field.insert(0, str(initial))
            field.pack(side="left", fill="x", expand=True)
            entries[key] = field

        def apply():
            try:
                if self.mission_active or self.recorder.active:
                    raise ValueError("Pare missão e gravação antes de reconfigurar")
                value = {key: entry.get().strip() for key, entry in entries.items()}
                obstacles = []
                for item in value["obstacles"].split(";"):
                    if item.strip():
                        x, y, z, radius = (float(part.strip()) for part in item.split(","))
                        obstacles.append(Obstacle((x, y, z), radius))
                width, height = (int(part) for part in value["resolution"].lower().replace("×", "x").split("x"))
                new_recorder = AsyncMediaRecorder(float(value["fps"]), (width, height))
                new_cfg = replace(cfg, wind_acceleration=(float(value["wind_x"]), float(value["wind_y"]), 0.0),
                                  gust_amplitude=float(value["gust_amplitude"]),
                                  sensor_noise_std=float(value["sensor_noise_std"]), drift_m_s=float(value["drift_m_s"]),
                                  communication_latency_s=float(value["communication_latency_s"]),
                                  packet_loss=float(value["packet_loss"]),
                                  communication_failure_after_s=float(value["failure"]) if value["failure"] else None,
                                  obstacles=tuple(obstacles), seed=int(value["seed"]))
                self.runtime.configure_simulation(new_cfg)
                self.recorder = new_recorder
                self.recording_defaults = (new_recorder.fps, new_recorder.resolution)
                self.mission = None
                self.trajectory.clear()
                self.metric_history.clear()
                self.mode_badge.configure(text="●  SIMULAÇÃO LOCAL · MOTORES BLOQUEADOS", bg="#12352e", fg=GREEN)
                self.execute_button.configure(state="normal")
                self._log("Simulador reiniciado com parâmetros locais; plano anterior invalidado")
                window.destroy()
            except (ValueError, TypeError) as exc:
                messagebox.showerror("Configuração inválida", str(exc))
        ttk.Button(window, text="APLICAR E REINICIAR SIMULAÇÃO", command=apply,
                   style="Accent.TButton").pack(fill="x", padx=12, pady=12)

    def toggle_recording(self):
        if self.recorder.active:
            try:
                path = self.recorder.stop()
            except RuntimeError as exc:
                self._log(f"Falha da gravação local: {exc}")
                path = None
            frames = len(self.recorder.frames)
            dropped = self.recorder.dropped_frames
            restore_defaults = self._recording_uses_native_size
            self._recording_uses_native_size = False
            if restore_defaults:
                self.recorder = AsyncMediaRecorder(*self.recording_defaults)
            self.record_button.configure(text="●  INICIAR GRAVAÇÃO")
            if path:
                self._log(f"MP4 e telemetria sincronizada fechados: {path} · {frames} quadros · "
                          f"{dropped} descartados")
        else:
            if self.live_frame_source and self.live_frame is None:
                messagebox.showinfo("Sem quadros ao vivo", "Aguarde por quadros válidos antes de iniciar a gravação.")
                return
            has_recorded_source = bool(self.recorded_video or self.live_frame is not None)
            source_tag = "replay" if has_recorded_source else "sim"
            path = Path(__file__).parent / "resultados" / "control-center" / f"{source_tag}-{time.time_ns()}.mp4"
            try:
                media_source = (self.live_frame_source if self.live_frame is not None else
                                "RECORDED" if self.recorded_video else "SIMULATED")
                if (self.live_frame_source in ("T6_VIDEO", "WEBCAM", "T6_ANDROID_USB") and
                        isinstance(self.live_frame, np.ndarray)):
                    height, width = self.live_frame.shape[:2]
                    fallback_fps = 22 if width == 640 else 15
                    fps = self.live_frame_fps or fallback_fps
                    fps = max(1, min(120, float(fps)))
                    self.recorder = AsyncMediaRecorder(fps, (width - width % 2, height - height % 2))
                    self._recording_uses_native_size = True
                    self._last_recorded_live_sequence = self.live_frame_sequence - 1
                self.recorder.start(path, media_source)
                self.recording_started_wall = time.monotonic()
                self._record_frame()
                self.record_button.configure(text="■  PARAR GRAVAÇÃO")
                self._log(f"Gravação {'de vídeo gravado' if has_recorded_source else 'sintética'} iniciada")
            except (OSError, RuntimeError, ValueError) as exc:
                messagebox.showerror("Gravação indisponível", str(exc))

    def _record_frame(self):
        if not self.recorder.active:
            return
        if self.live_frame_source and self.live_frame is None:
            try:
                self.recorder.stop()
            except RuntimeError:
                pass
            self.record_button.configure(text="●  INICIAR GRAVAÇÃO")
            self._log("Gravação ao vivo parada: nenhum quadro recente disponível.")
            return
        if (self.live_frame_source and
                self.live_frame_sequence == self._last_recorded_live_sequence):
            self.root.after(max(1, round(1000 / self.recorder.fps)), self._record_frame)
            return
        if (self.recorded_video and self.recorded_frame is not None) or self.live_frame is not None:
            frame = (self.recorded_frame if self.recorded_video and self.recorded_frame is not None
                     else self.live_frame)
            telemetry = self.playback_telemetry or {}
        else:
            state = self.runtime.last_state
            position = state.position if state else tuple(self.runtime.simulator.position)
            telemetry = state if state else {}
        timestamp = time.monotonic() - self.recording_started_wall
        if self.live_frame_source and isinstance(telemetry, dict):
            camera_id = self.live_camera_id or "unknown"
            telemetry = dict(telemetry)
            raw_frame_path = None
            raw_frame_sha256 = None
            if isinstance(frame, np.ndarray) and self.recorder.path is not None:
                raw_directory = self.recorder.path.parent / f"{self.recorder.path.stem}_frames"
                raw_directory.mkdir(parents=True, exist_ok=True)
                raw_path = raw_directory / f"frame_{self.live_frame_sequence:08d}.jpg"
                if cv2.imwrite(str(raw_path), frame, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                    raw_frame_path = str(raw_path.relative_to(self.recorder.path.parent))
                    raw_frame_sha256 = hashlib.sha256(raw_path.read_bytes()).hexdigest()
            telemetry["visual_diagnostic"] = {
                "physical_telemetry": False,
                "camera_id": camera_id,
                "camera_changed": camera_id != self._last_recorded_camera_id,
                "source_capture_timestamp": self.live_frame_source_timestamp,
                "arrival_monotonic_s": self.live_frame_arrival,
                "arrival_age_ms": (time.monotonic() - self.live_frame_arrival) * 1000
                if self.live_frame_arrival is not None else None,
                "source_fps_observed": self.live_frame_fps,
                "source_gap_p95_ms": self.live_frame_gap_p95_ms,
                "image_dimensions": list(frame.shape[1::-1]) if isinstance(frame, np.ndarray) else None,
                "raw_frame_path": raw_frame_path,
                "raw_frame_sha256": raw_frame_sha256,
                "source": self.live_frame_source,
            }
            self._last_recorded_camera_id = camera_id
        try:
            if ((self.recorded_video and self.recorded_frame is not None) or
                    self.live_frame is not None):
                self.recorder.write(frame, telemetry, timestamp)
            else:
                self.recorder.write_synthetic(position, self.framing_offset, telemetry, timestamp)
            if self.live_frame_source:
                self._last_recorded_live_sequence = self.live_frame_sequence
        except (OSError, RuntimeError, ValueError) as exc:
            self._log(f"Falha da gravação local: {exc}")
            try:
                self.recorder.stop()
            except RuntimeError:
                pass
            self.record_button.configure(text="●  INICIAR GRAVAÇÃO")
            return
        self.root.after(max(1, round(1000 / self.recorder.fps)), self._record_frame)

    def open_recorded_video(self):
        path = filedialog.askopenfilename(title="Abrir arquivo gravado", filetypes=(
            ("Vídeo", "*.mp4 *.avi *.mov *.mkv"), ("Todos", "*.*")))
        if not path:
            return
        if self.studio_video:
            self.studio_video.close()
            self.studio_video = None
        if self.webcam_source:
            self.webcam_source.close()
            self.webcam_source = None
        self._stop_android_t6_video()
        self.live_frame = None
        self.live_frame_source = None
        self.live_frame_arrival = None
        try:
            capture = LocalPlayback(path)
            first = capture.read()
            if first is None:
                raise ValueError("Arquivo sem quadros")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Vídeo indisponível", str(exc))
            return
        if self.recorded_video:
            self.recorded_video.close()
        self.recorded_video = capture
        self._use_playback_sample(first)
        self.playback_next = capture.read()
        self.playback_start_wall = time.monotonic()
        self.playback_start_timestamp = first.timestamp_s
        self.playback_paused = False
        self.trajectory.clear()
        self.metric_history.clear()
        self.mission = None
        self.playback_button.configure(text="PAUSAR REPLAY")
        self.playback_slider.configure(to=max(1, capture.frame_count - 1))
        self.media_status.configure(text="REPLAY + TELEMETRIA" if first.telemetry else "REPLAY · SEM TELEMETRIA",
                                    fg=AMBER)
        self.telemetry_heading.configure(text=("TELEMETRIA GRAVADA · SIMULADA" if capture.source == "SIMULATED"
                                               else "VÍDEO T6 · SEM TELEMETRIA FÍSICA" if capture.source == "T6_VIDEO"
                                               else "GRAVAÇÃO LEGADA ANDROID · SEM TELEMETRIA FÍSICA" if capture.source == "ANDROID_SCREEN"
                                               else "TELEMETRIA GRAVADA · ARQUIVO" if capture.source == "RECORDED"
                                               else "TELEMETRIA SINTÉTICA · SEM SINCRONIA"))
        self._log(f"Mídia local aberta para análise offline: {Path(path).name}")

    def open_capture_replay(self):
        folder = filedialog.askdirectory(title="Selecionar pasta extraída pelo AERO Studio (PCAP)")
        if not folder:
            return
        if self.studio_video:
            self.studio_video.close()
            self.studio_video = None
        if self.webcam_source:
            self.webcam_source.close()
            self.webcam_source = None
        self._stop_android_t6_video()
        self.live_frame = None
        self.live_frame_source = None
        self.live_frame_arrival = None
        try:
            capture = CapturedJpegPlayback(folder)
            first = capture.read()
            if first is None:
                raise ValueError("A captura não contém quadros decodificados")
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Captura indisponível", str(exc))
            return
        if self.recorded_video:
            self.recorded_video.close()
        self.recorded_video = capture
        self._use_playback_sample(first)
        self.playback_next = capture.read()
        self.playback_start_wall = time.monotonic()
        self.playback_start_timestamp = first.timestamp_s
        self.playback_paused = False
        self.trajectory.clear()
        self.metric_history.clear()
        self.mission = None
        self.playback_button.configure(text="PAUSAR REPLAY")
        self.playback_slider.configure(to=max(1, capture.frame_count - 1))
        self.media_status.configure(text="PCAP · QUADROS GRAVADOS", fg=AMBER)
        self.telemetry_heading.configure(text="CAPTURA OFFLINE · SEM TELEMETRIA DE VOO")
        self._log(f"PCAP extraído reproduzido offline: {capture.frame_count} quadros · "
                  f"{capture.fps:.1f} FPS médio · nenhum pacote enviado")

    def open_t6_video(self):
        if os.name != "nt":
            messagebox.showinfo("Receptor T6 preparado",
                                "O receptor real depende do adaptador Wi-Fi e da sessão Windows. "
                                "Reproduza uma captura PCAP nesta bancada Linux.")
            return
        session = filedialog.askopenfilename(title="Selecionar sessão ativa do AERO Studio",
                                              filetypes=(("Sessão JSON", "*.json"),))
        if not session:
            return
        if not messagebox.askyesno(
                "Vídeo T6, sem voo",
                "Confirme que o launcher AERO Studio está em sessão supervisionada e que o receptor do Studio foi parado, "
                "com as hélices removidas e as regras de isolamento ativas. "
                "O receptor envia somente os pedidos de vídeo Bv/By em UDP 8080; "
                "a porta de controle 8090 permanece bloqueada. Nenhum motor será acionado."):
            return
        try:
            self._stop_android_t6_video()
            if self.studio_video:
                self.studio_video.close()
                self.studio_video = None
            if self.webcam_source:
                self.webcam_source.close()
                self.webcam_source = None
            if self.recorded_video:
                self.recorded_video.close()
                self.recorded_video = None
            self.studio_video = StudioT6VideoAdapter(session)
            self.studio_video.start()
            self.live_frame = None
            self.live_frame_source = "T6_VIDEO"
            self.live_frame_arrival = None
            self.media_status.configure(text="T6 · VÍDEO SOMENTE", fg=AMBER)
            self.telemetry_heading.configure(text="VÍDEO T6 · SEM TELEMETRIA FÍSICA")
            self._log("Receptor AERO Studio iniciado. Canal 8090 bloqueado; nenhum controle de voo disponível.")
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("Receptor T6 indisponível", str(exc))

    def _stop_android_t6_video(self):
        if self.android_t6_video:
            self.android_t6_video.close(wait=False)
            self.android_t6_video = None

    def open_android_t6_video(self):
        adb_path = shutil.which("adb")
        if adb_path is None:
            candidate = Path.home() / "Android" / "Sdk" / "platform-tools" / "adb"
            adb_path = str(candidate) if candidate.is_file() else None
        if adb_path is None:
            adb_path = filedialog.askopenfilename(
                title="Selecionar executável ADB",
                filetypes=(("ADB", "adb"), ("Todos", "*")))
            if not adb_path:
                return
        discovered = ""
        try:
            devices = __import__("subprocess").run(
                [adb_path, "devices"], capture_output=True, text=True, timeout=5, check=False).stdout
            candidates = [line.split()[0] for line in devices.splitlines()[1:]
                          if len(line.split()) >= 2 and line.split()[1] == "device"]
            if len(candidates) == 1:
                discovered = candidates[0]
        except (OSError, __import__("subprocess").TimeoutExpired):
            pass
        serial = simpledialog.askstring(
            "Vídeo T6 via Android USB",
            "Serial do Android em `adb devices` (o Android deve estar conectado ao Wi-Fi do T6):",
            initialvalue=discovered, parent=self.root)
        if not serial:
            return
        if not messagebox.askyesno(
                "Relay de vídeo UDP/8080",
                "Confirme: quatro hélices removidas; Android no Wi-Fi do T6.\n\n"
                "O app auxiliar encaminhará somente Bv/By/Bw e datagramas recebidos de T6:8080, "
                "por ADB reverse USB em loopback. UDP/8090 e comandos de voo não existem nesta ponte.\n"
                "Ethernet do Linux não será modificada.", parent=self.root):
            return
        try:
            if self.studio_video:
                self.studio_video.close()
                self.studio_video = None
            if self.webcam_source:
                self.webcam_source.close()
                self.webcam_source = None
            self._stop_android_t6_video()
            if self.recorded_video:
                self.recorded_video.close()
                self.recorded_video = None
            log_path = (Path(__file__).parent / "resultados" / "studio" /
                        "android-usb-t6-video.jsonl")
            self.android_t6_video = AndroidT6ControlCenterAdapter(
                serial.strip(), adb_path, str(log_path))
            self.android_t6_video.start()
            self.live_frame = None
            self.live_frame_source = "T6_ANDROID_USB"
            self.live_frame_arrival = None
            self.live_frame_source_timestamp = None
            self.live_frame_fps = None
            self.live_frame_gap_p95_ms = None
            self.media_status.configure(text="T6 REAL · ANDROID USB · VÍDEO UDP/8080", fg=AMBER)
            self.connection.configure(text="● ADB REVERSE · SOMENTE VÍDEO", fg=AMBER)
            self.telemetry_heading.configure(text="VÍDEO REAL · SEM TELEMETRIA DE VOO")
            self.camera_sim_label.configure(text="FONTE: T6 UDP/8080 VIA ANDROID USB · SEM CONTROLE DE MOTORES")
            self._log("Relay de vídeo real T6 iniciado. Ethernet preservada; UDP/8090 inacessível.")
        except (OSError, RuntimeError, ValueError) as exc:
            self._stop_android_t6_video()
            messagebox.showerror("Relay Android indisponível", str(exc))

    def switch_t6_camera(self):
        source = self.android_t6_video or self.studio_video
        if not source or not source.running:
            messagebox.showinfo("Câmera T6 indisponível", "Inicie primeiro uma fonte de vídeo real T6.")
            return
        current = ((self.live_frame.shape[1], self.live_frame.shape[0])
                   if isinstance(self.live_frame, np.ndarray) else None)
        target = (240, 320) if current == (640, 480) else (640, 480)
        try:
            source.request_camera(target)
            self._log(f"Solicitada alternância da câmera T6 para alvo {target[0]}×{target[1]}.")
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("Troca de câmera indisponível", str(exc))

    def open_webcam(self):
        device = simpledialog.askinteger("Webcam local",
                                         "Informe o índice OpenCV da câmera local (ex.: 0):",
                                         minvalue=0, parent=self.root)
        if device is None:
            return
        try:
            self._stop_android_t6_video()
            if self.studio_video:
                self.studio_video.close()
                self.studio_video = None
            if self.webcam_source:
                self.webcam_source.close()
            if self.recorded_video:
                self.recorded_video.close()
                self.recorded_video = None
            self.webcam_source = WebcamFrameSource(device)
            self.webcam_source.start()
            self.live_frame = None
            self.live_frame_source = "WEBCAM"
            self.live_frame_arrival = None
            self.media_status.configure(text=f"WEBCAM LOCAL · ÍNDICE {device}", fg=AMBER)
            self.telemetry_heading.configure(text="WEBCAM LOCAL · SEM TELEMETRIA DE VOO")
            self._log(f"Webcam local {device} selecionada explicitamente; nenhum adaptador foi varrido.")
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("Webcam indisponível", str(exc))

    def open_calibration_assistant(self):
        assistant = CalibrationAssistant()
        board_path = filedialog.asksaveasfilename(title="Salvar tabuleiro de calibração imprimível",
                                                   defaultextension=".svg",
                                                   filetypes=(("SVG vetorial", "*.svg"),))
        if not board_path:
            return
        try:
            assistant.save_checkerboard(board_path)
        except OSError as exc:
            messagebox.showerror("Tabuleiro indisponível", str(exc))
            return
        images = filedialog.askopenfilenames(title="Selecionar ao menos três imagens da mesma câmera",
                                              filetypes=(("Imagens", "*.png *.jpg *.jpeg *.bmp"),))
        if not images:
            messagebox.showinfo("Tabuleiro criado", f"Tabuleiro A4 salvo em {board_path}. "
                                "Capture imagens em posições variadas para calibrar.")
            return
        camera_id = simpledialog.askstring("Identificador da câmera",
                                           "Informe um identificador estável (ex.: t6:frontal ou usb:0):",
                                           parent=self.root)
        if not camera_id:
            return
        frames = [cv2.imread(path, cv2.IMREAD_COLOR) for path in images]
        if any(frame is None for frame in frames):
            messagebox.showwarning("Imagem indisponível", "Uma ou mais imagens não puderam ser decodificadas.")
            return
        try:
            qualities = [assistant.inspect_frame(frame) for frame in frames]
        except ValueError as exc:
            messagebox.showwarning("Imagem indisponível", str(exc))
            return
        good = sum(item.found and item.corner_count == item.expected_corners for item in qualities)
        quality_text = ", ".join(f"{Path(path).name}: {'OK' if item.found else 'rejeitada'}"
                                  f" ({item.corner_count}/{item.expected_corners} cantos, "
                                  f"nitidez {item.sharpness:.0f})"
                                  for path, item in zip(images, qualities))
        if good < 3:
            messagebox.showwarning("Qualidade insuficiente", f"Somente {good} vistas utilizáveis.\n{quality_text}")
            return
        try:
            parameters = assistant.calibrate(camera_id, frames)
            store = (Path(__file__).parent / "resultados" / "control-center" /
                     "camera-calibrations.json")
            assistant.save(store, parameters)
        except (OSError, ValueError, cv2.error) as exc:
            messagebox.showerror("Calibração não concluída", str(exc))
            return
        messagebox.showinfo("Calibração salva",
                            f"{camera_id}: {parameters.view_count} vistas válidas · "
                            f"erro de reprojeção {parameters.reprojection_error_px:.3f} px\n"
                            f"Parâmetros: {store}\nEscala de cena: relativa; sem posição absoluta.\n{quality_text}")

    def _use_playback_sample(self, sample):
        self.recorded_frame = sample.frame
        self.playback_telemetry = sample.telemetry
        self.playback_seek_internal = True
        self.playback_slider.set(sample.frame_index)
        self.playback_seek_internal = False
        self.playback_label.configure(text=f"{sample.timestamp_s:.1f}s · {sample.frame_index + 1}/{self.recorded_video.frame_count if self.recorded_video else 0}")

    def toggle_playback(self):
        if not self.recorded_video:
            return
        self.playback_paused = not self.playback_paused
        if self.playback_paused:
            self.playback_pause_wall = time.monotonic()
            self.playback_button.configure(text="RETOMAR REPLAY")
        else:
            self.playback_start_wall += time.monotonic() - self.playback_pause_wall
            self.playback_button.configure(text="PAUSAR REPLAY")

    def seek_playback(self, value):
        if self.playback_seek_internal or not self.recorded_video:
            return
        index = max(0, min(self.recorded_video.frame_count - 1, round(float(value))))
        sample = self.recorded_video.seek(index)
        if sample is None:
            return
        self._use_playback_sample(sample)
        self.playback_next = self.recorded_video.read()
        self.playback_start_wall = time.monotonic()
        self.playback_start_timestamp = sample.timestamp_s
        self.trajectory.clear()
        self.metric_history.clear()

    def _synthetic_front(self, position, width=320, height=180):
        return render_synthetic_front(position, self.framing_offset, (width, height))

    def _poll_live_video_sources(self):
        if self.studio_video:
            incoming = self.studio_video.poll_frame()
            if incoming is not None:
                self.live_frame = incoming[0]
                self.live_frame_sequence += 1
                self.live_frame_arrival = time.monotonic()
                self.live_frame_source_timestamp = incoming[1]
                self.live_frame_fps = incoming[2]
                self.live_frame_gap_p95_ms = incoming[3]
                self.live_camera_id = ("front_640x480" if self.live_frame.shape[1] == 640
                                       else "bottom_240x320")
            while (event := self.studio_video.poll_event()) is not None:
                self._log(str(event))
        if self.android_t6_video:
            incoming = self.android_t6_video.poll_frame()
            if incoming is not None:
                self.live_frame = incoming[0]
                self.live_frame_sequence += 1
                self.live_frame_arrival = time.monotonic()
                self.live_frame_source_timestamp = incoming[1]
                self.live_frame_fps = incoming[2]
                self.live_frame_gap_p95_ms = incoming[3]
                self.live_camera_id = ("t6_android_front" if self.live_frame.shape[1] == 640
                                       else "t6_android_bottom")
            while (event := self.android_t6_video.poll_event()) is not None:
                self._log(str(event))
        if self.webcam_source:
            incoming = self.webcam_source.poll()
            if incoming is not None:
                self.live_frame = incoming[0]
                self.live_frame_sequence += 1
                self.live_frame_arrival = incoming[1]
                self.live_frame_source_timestamp = incoming[1]
                self.live_frame_fps = incoming[2]
                self.live_frame_gap_p95_ms = incoming[3]
                self.live_camera_id = f"webcam_{self.webcam_source.device_index}"
            while (event := self.webcam_source.poll_event()) is not None:
                self._log(str(event))

    def _video_tick(self):
        if not self.root.winfo_exists():
            return
        self._poll_live_video_sources()
        if self.live_frame_source:
            if (self.live_frame is not None and self.live_frame_arrival is not None and
                    time.monotonic() - self.live_frame_arrival <= 2.0):
                frame = cv2.resize(self.live_frame, (320, 180))
            else:
                frame = np.zeros((180, 320, 3), dtype=np.uint8)
                cv2.putText(frame, "T6 VIDEO SEM SINAL", (26, 92), cv2.FONT_HERSHEY_SIMPLEX,
                            .75, (82, 187, 245), 2, cv2.LINE_AA)
            photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)),
                                       master=self.root)
            if not self.camera_photos:
                self.camera_photos = [None, None]
            self.camera_photos[0] = photo
            canvas = self.camera_canvases[0]
            canvas.delete("all")
            canvas.create_image(max(1, canvas.winfo_width()) / 2,
                                max(1, canvas.winfo_height()) / 2, image=photo)
        self._video_after_id = self.root.after(40, self._video_tick)

    def _camera_frames(self, poll_live=True):
        state = self.runtime.last_state
        position = state.position if state else (0, 0, 0.3)
        front = self._synthetic_front(position)
        if poll_live:
            self._poll_live_video_sources()
        if self.live_frame_source:
            if (self.live_frame is not None and self.live_frame_arrival is not None and
                    time.monotonic() - self.live_frame_arrival <= 2.0):
                front = cv2.resize(self.live_frame, (320, 180))
            else:
                self.live_frame = None
                front = np.zeros((180, 320, 3), dtype=np.uint8)
                label = ("T6 VIDEO SEM SINAL" if self.live_frame_source in ("T6_VIDEO", "T6_ANDROID_USB") else
                         "WEBCAM SEM SINAL")
                cv2.putText(front, label, (26, 92), cv2.FONT_HERSHEY_SIMPLEX,
                            .75, (82, 187, 245), 2, cv2.LINE_AA)
        if self.recorded_video:
            if self.playback_next is not None and not self.playback_paused:
                elapsed = time.monotonic() - self.playback_start_wall + self.playback_start_timestamp
                if elapsed >= self.playback_next.timestamp_s:
                    self._use_playback_sample(self.playback_next)
                    self.playback_next = self.recorded_video.read()
            if self.recorded_frame is not None:
                front = cv2.resize(self.recorded_frame, (320, 180))
        bottom = np.zeros((180, 320, 3), dtype=np.uint8)
        bottom[:] = (26, 36, 30)
        cx, cy = 160, 80
        for radius in (24, 48, 72):
            cv2.ellipse(bottom, (cx, cy), (radius, radius // 2), 0, 0, 360, (61, 100, 78), 1)
        cv2.circle(bottom, (cx, cy), 6, (89, 219, 237), -1)
        cv2.putText(bottom, "SINTETICO / CAM INFERIOR", (9, 18), cv2.FONT_HERSHEY_SIMPLEX, .42,
                    (211, 229, 238), 1, cv2.LINE_AA)
        self.camera_stream_frame = None
        if not self.live_frame_source and not self.recorded_video:
            camera = self.camera_channel.camera
            profile = self.camera_channel.profile
            now_s = self.runtime.simulator.time_s
            if now_s - self.camera_capture_time >= 1 / profile.fps:
                source_frame = front if camera == "front" else bottom
                self.camera_pending_frame = self.camera_channel.process(source_frame, now_s)
                self.camera_capture_time = now_s
            pending = self.camera_pending_frame
            if pending is not None and not pending.dropped and now_s >= pending.deliver_at_s:
                self.camera_last_frame = cv2.resize(pending.frame, (320, 180))
                self.camera_pending_frame = None
            if self.camera_last_frame is not None:
                self.camera_stream_frame = self.camera_last_frame.copy()
                if camera == "front":
                    front = self.camera_stream_frame.copy()
                    bottom = np.zeros((180, 320, 3), dtype=np.uint8)
                    bottom[:] = (20, 28, 34)
                    cv2.putText(bottom, "CANAL SERIAL INATIVO", (34, 82), cv2.FONT_HERSHEY_SIMPLEX,
                                .6, (130, 155, 174), 1, cv2.LINE_AA)
                    label = "SIMULADO · FRONTAL 640×480 · 22 FPS NOMINAIS"
                else:
                    bottom = self.camera_stream_frame.copy()
                    front = np.zeros((180, 320, 3), dtype=np.uint8)
                    front[:] = (20, 28, 34)
                    cv2.putText(front, "CANAL SERIAL INATIVO", (34, 82), cv2.FONT_HERSHEY_SIMPLEX,
                                .6, (130, 155, 174), 1, cv2.LINE_AA)
                    label = "SIMULADO · INFERIOR 240×320 · 15 FPS NOMINAIS"
                self.camera_sim_label.configure(text=label)
            elif self.camera_pending_frame is not None and self.camera_pending_frame.dropped:
                local_camera = "FRONTAL" if camera == "front" else "INFERIOR"
                self.camera_sim_label.configure(text=f"SIMULADO · {local_camera} · QUADRO PERDIDO")
        now = time.monotonic()
        if self.ai_enabled and now - self.last_perception_time >= .5:
            source = (self.live_frame_source if self.live_frame_source else
                      "RECORDED" if self.recorded_video else "SIMULATED")
            perception_frame = self.live_frame if self.live_frame_source and self.live_frame is not None else front
            self.perception.submit(perception_frame, source)
            self.last_perception_time = now
        outcome = self.perception.poll()
        if outcome is not None:
            if outcome.error:
                self.ai_status.configure(text="ERRO IA LOCAL", foreground=RED)
                self._log(f"Inferência local: {outcome.error}")
            else:
                self.latest_perception = outcome.result
        report = self.latest_perception
        if report is not None:
            choices = [f"#{item['track_id']} {item['label']} score {item['raw_score']:.2f}"
                       for item in report.detections]
            self.track_selector.configure(values=choices)
            if not choices:
                self.track_var.set("Sem alvo selecionado")
                self.framing_offset = 0.0
            elif self.selected_track_id is not None:
                selected = next((item for item in report.detections
                                 if item["track_id"] == self.selected_track_id), None)
                if selected:
                    self.track_var.set(next((choice for choice in choices
                                             if choice.startswith(f"#{selected['track_id']} ")), choices[0]))
                    self.framing_offset = report.framing_offset_x
                else:
                    self.framing_offset = 0.0
            self.ai_status.configure(text=(f"YOLOX · score bruto · {report.fps:.1f} FPS · {report.latency_ms:.0f} ms"
                                           if report.model_available
                                           else "SEM MODELO LOCAL"),
                                      foreground=GREEN if report.model_available else AMBER)
            for item in report.detections:
                x, y, w, h = item["box"]
                cv2.rectangle(front, (x, y), (x + w, y + h), (70, 220, 150), 2)
                cv2.putText(front, f"{item['label']} #{item['track_id']} raw {item['raw_score']:.2f}",
                            (x, max(12, y - 3)), cv2.FONT_HERSHEY_SIMPLEX, .35, (70, 220, 150), 1)
        vision_frame = self.camera_stream_frame if self.camera_stream_frame is not None else front
        gray = cv2.cvtColor(vision_frame, cv2.COLOR_BGR2GRAY)
        if self.last_gray is not None:
            estimate = self.odometry.optical_flow(self.last_gray, gray)
            self.flow_confidence = estimate.confidence if estimate.valid else 0.0
            self.visual_suggestion = self.visual_advisor.suggest(
                estimate.displacement_px, estimate.confidence) if estimate.valid else None
            self.visual_assist_status.configure(
                text=(f"SUGESTÃO SOMENTE · correção px {self.visual_suggestion['correction_px']} · "
                      f"índice heurístico {self.visual_suggestion['confidence']:.2f} · sem transmissão"
                      if self.visual_suggestion else "ASSISTÊNCIA VISUAL · índice heurístico baixo · nenhuma sugestão/transmissão"),
                foreground=CYAN if self.visual_suggestion else AMBER)
        self.last_gray = gray
        return front, bottom

    def toggle_simulated_camera(self):
        if self.live_frame_source or self.recorded_video:
            self._log("Alternância do canal sintético bloqueada durante vídeo real ou replay")
            return
        target = "bottom" if self.camera_channel.camera == "front" else "front"
        self.camera_channel.switch_camera(target)
        self.camera_pending_frame = None
        self.camera_last_frame = None
        self.camera_capture_time = -math.inf
        local_name = "FRONTAL" if target == "front" else "INFERIOR"
        self.camera_sim_label.configure(text=f"CÂMERA {local_name} ATIVA · TRANSMISSÃO SERIAL SIMULADA")
        self._log(f"Canal de vídeo T6 simulado: {target} · fonte SIMULATED · sem transmissão física")

    @staticmethod
    def _put_latest_message(target, value):
        try:
            target.put_nowait(value)
        except queue.Full:
            try:
                target.get_nowait()
            except queue.Empty:
                pass
            target.put_nowait(value)

    def analyze_visual_video(self):
        if self.visual_map_active:
            self._log("Análise visual gravada já está em execução")
            return
        path = filedialog.askopenfilename(
            title="Analisar vídeo gravado · mapa visual sem escala métrica",
            filetypes=(("Vídeos", "*.mp4 *.avi *.mov *.mkv"), ("Todos", "*.*")))
        if not path:
            return
        self.visual_map_active = True
        self.camera_sim_label.configure(text="MAPEAMENTO VISUAL · processando arquivo gravado em worker")
        calibration = self.odometry.calibration

        def process_video():
            capture = cv2.VideoCapture(path)
            if not capture.isOpened():
                self._put_latest_message(self.visual_map_messages,
                                         ("error", "arquivo de vídeo não pôde ser aberto"))
                self.visual_map_active = False
                return
            fps = capture.get(cv2.CAP_PROP_FPS)
            fps = fps if math.isfinite(fps) and fps >= 1 else 20.0
            stride = max(1, round(fps / 8))
            estimator = VisualOdometry(calibration)
            mapper = IncrementalVisualMapper(estimator, keyframe_distance=.6,
                                             relative_step_units=.08)
            index = processed = 0
            error = None
            try:
                while True:
                    ok, frame = capture.read()
                    if not ok:
                        break
                    if index % stride == 0:
                        frame = cv2.resize(frame, calibration.image_size)
                        mapper.process(frame, index / fps, source="RECORDED")
                        processed += 1
                    index += 1
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            finally:
                capture.release()
            if error:
                self._put_latest_message(self.visual_map_messages, ("error", error))
            else:
                self._put_latest_message(self.visual_map_messages,
                                         ("done", mapper, {"frames": index, "processed": processed,
                                                           "stride": stride, "source": "RECORDED"}))
            self.visual_map_active = False

        threading.Thread(target=process_video, name="aero-visual-map-worker", daemon=True).start()

    def export_visual_map(self):
        if not self.visual_mapper or not self.visual_mapper.trajectory:
            self._log("Nenhum mapa visual gravado disponível")
            return
        path = filedialog.asksaveasfilename(title="Exportar mapa visual relativo",
                                            defaultextension=".json",
                                            filetypes=(("JSON", "*.json"),))
        if path:
            self.visual_mapper.export(path)
            self.visual_mapper.export_csv(Path(path).with_suffix(".csv"))
            self._log(f"Mapa visual relativo exportado em JSON/CSV: {path} · escala desconhecida")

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
        return self.scene_view.project((x, y, z), center, scale)

    def _scene_zoom(self, event, factor=None):
        self.scene_view.zoom_by(factor if factor else (1.12 if event.delta > 0 else 1 / 1.12))
        self._draw_scene()

    def _scene_drag_start(self, event):
        self.scene_drag = (event.x, event.y)

    def _scene_rotate(self, event):
        if self.scene_drag is None:
            return
        x, y = self.scene_drag
        self.scene_view.rotate((event.x - x) * .6)
        self.scene_view.tilt((event.y - y) * .25)
        self.scene_drag = (event.x, event.y)
        self._draw_scene()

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
        if len(self.visual_map_points) > 1:
            inset_x, inset_y, inset_w, inset_h = width - 245, 18, 224, 132
            canvas.create_rectangle(inset_x, inset_y, inset_x + inset_w, inset_y + inset_h,
                                    fill="#101c28", outline="#41556a")
            canvas.create_text(inset_x + 8, inset_y + 6,
                               text="VO RELATIVA · ESCALA DESCONHECIDA", anchor="nw",
                               fill="#ca9bff", font=("DejaVu Sans", 7, "bold"))
            sampled = self.visual_map_points[::max(1, len(self.visual_map_points) // 300)]
            xs, ys = [point[0] for point in sampled], [point[1] for point in sampled]
            low_x, high_x = min(xs), max(xs)
            low_y, high_y = min(ys), max(ys)
            scale = min((inset_w - 24) / max(1e-6, high_x - low_x),
                        (inset_h - 32) / max(1e-6, high_y - low_y))
            coords = []
            for x, y, _ in sampled:
                coords.extend((inset_x + 12 + (x - low_x) * scale,
                               inset_y + 22 + (high_y - y) * scale))
            if len(coords) >= 4:
                canvas.create_line(*coords, fill="#ca9bff", width=2, smooth=True)
            canvas.create_text(inset_x + 8, inset_y + inset_h - 5,
                               text="origem relativa", anchor="sw", fill=MUTED,
                               font=("DejaVu Sans", 7))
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
        for index, point in enumerate(self.route_points):
            px, py = self._project(*point, (cx, cy), scale)
            canvas.create_oval(px - 4, py - 4, px + 4, py + 4, fill=AMBER, outline="")
            canvas.create_text(px + 9, py - 10, text=str(index + 1),
                               fill=AMBER, font=("DejaVu Sans", 8, "bold"))
        if len(self.trajectory) > 1:
            coords = []
            for point in list(self.trajectory)[::max(1, len(self.trajectory) // 500)]:
                coords.extend(self._project(*point, (cx, cy), scale))
            if len(coords) >= 4:
                canvas.create_line(*coords, fill=GREEN, width=2)
        state = self.display_state or self.runtime.last_state
        position = state.position if state else self.runtime.simulator.position
        dx, dy = self._project(*position, (cx, cy), scale)
        yaw = state.orientation_rpy[2] if state else 0
        tip = (dx + 17 * math.cos(yaw), dy - 17 * math.sin(yaw))
        canvas.create_oval(dx - 10, dy - 6, dx + 10, dy + 6, fill="#55d6e5", outline="#d2fbff", width=2)
        canvas.create_line(dx, dy, *tip, fill=INK, width=2, arrow="last")
        canvas.create_text(dx, dy + 17, text="AERO SIM", fill=CYAN, font=("DejaVu Sans", 8, "bold"))
        canvas.create_text(width - 12, 16, text="XYZ / M · SIMULADO", anchor="ne", fill=MUTED,
                           font=("DejaVu Sans Mono", 8))
        canvas.create_text(12, 16, text="— PLANO     — TRAJETÓRIA", anchor="nw", fill=CYAN,
                           font=("DejaVu Sans Mono", 8))

    def _append_metrics(self, state):
        if not self.trajectory or math.dist(self.trajectory[-1], state.position) >= .01:
            self.trajectory.append(tuple(state.position))
        speed = math.sqrt(sum(v * v for v in state.velocity))
        error = 0.0
        if self.mission and not self.recorded_video:
            samples = self.mission.samples
            error = min(math.dist(state.position, (point.x, point.y, point.z))
                        for point in samples[::max(1, len(samples) // 200)])
        self.metric_history.append({"altitude": state.position[2], "speed": speed,
                                    "battery": state.battery * 100, "error": error,
                                    "vision": self.flow_confidence * 100})

    def _draw_graphs(self):
        values = list(self.metric_history)[-240:]
        for key, (canvas, label, color) in self.graph_canvases.items():
            canvas.delete("all")
            width, height = max(160, canvas.winfo_width()), max(70, canvas.winfo_height())
            canvas.create_text(9, 8, text=label, anchor="nw", fill=MUTED,
                               font=("DejaVu Sans", 8, "bold"))
            canvas.create_line(9, height - 16, width - 9, height - 16, fill="#253748")
            if not values:
                continue
            series = [item[key] for item in values]
            lower, upper = min(series), max(series)
            if upper - lower < .1:
                upper = lower + .1
            points = []
            for index, value in enumerate(series):
                points.extend((9 + index * (width - 18) / max(1, len(series) - 1),
                               height - 17 - (value - lower) / (upper - lower) * (height - 42)))
            if len(points) >= 4:
                canvas.create_line(*points, fill=color, width=2)
            canvas.create_text(width - 9, 8, text=f"{series[-1]:.2f}", anchor="ne", fill=color,
                               font=("DejaVu Sans Mono", 9, "bold"))

    def _tick(self):
        if not self.root.winfo_exists():
            return
        while True:
            try:
                map_message = self.visual_map_messages.get_nowait()
            except queue.Empty:
                break
            if map_message[0] == "error":
                self.camera_sim_label.configure(text="MAPA VISUAL · falha no arquivo")
                self._log(f"Mapeamento visual offline: {map_message[1]}")
            else:
                _, self.visual_mapper, stats = map_message
                self.visual_map_points = [sample.pose for sample in self.visual_mapper.trajectory]
                self.camera_sim_label.configure(
                    text=(f"MAPA VISUAL GRAVADO · {stats['processed']}/{stats['frames']} quadros · "
                          f"{len(self.visual_mapper.keyframes)} keyframes · escala desconhecida"))
                self._log("Mapa visual atualizado no inset VO relativa; estimativa sem escala métrica")
                self._draw_scene()
        while True:
            try:
                kind, payload = self.mission_messages.get_nowait()
            except queue.Empty:
                break
            if kind == "state":
                self.runtime.last_state = payload
            elif kind == "done":
                self.mission_active = False
                if not self.runtime.simulator.emergency_latched:
                    self.execute_button.configure(state="normal")
                self._log(f"Missão simulada {'concluída' if payload.completed else 'interrompida'} · "
                          f"colisão={payload.collision} · comunicação={payload.communication_failed}")
            elif kind == "assist_done":
                self.mission_active = False
                if not self.runtime.simulator.emergency_latched:
                    self.execute_button.configure(state="normal")
                self._log(f"Assistência simulada {payload.mode}: {payload.reason} · "
                          f"erro máximo={payload.max_position_error_m:.2f} m · "
                          f"confiança mínima={payload.min_estimate_confidence:.2f}")
            elif kind == "error":
                self.mission_active = False
                if not self.runtime.simulator.emergency_latched:
                    self.execute_button.configure(state="normal")
                self._log(f"Falha da simulação: {payload}")
        state = self.runtime.last_state if self.mission_active else self.runtime.tick()
        front, bottom = self._camera_frames(poll_live=False)
        if state is None:
            state = self.runtime.tick()
        display_state = state
        if self.recorded_video and isinstance(self.playback_telemetry, dict):
            try:
                if all(key in self.playback_telemetry for key in ("time_s", "position", "velocity", "orientation_rpy")):
                    display_state = SimState(**self.playback_telemetry)
            except TypeError:
                pass
        self.display_state = display_state
        self._update_values(display_state)
        self._append_metrics(display_state)
        self._draw_scene()
        if time.monotonic() - self.graph_last_draw >= .3:
            self._draw_graphs()
            self.graph_last_draw = time.monotonic()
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
        self.camera_photos = [ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)),
                                                 master=self.root)
                              for image in (front, bottom)]
        for index, (canvas, photo) in enumerate(zip(self.camera_canvases, self.camera_photos)):
            if index == 0 and self.live_frame_source:
                continue  # Live video is polled/redrawn by the lighter 25 Hz loop.
            canvas.delete("all")
            canvas.create_image(max(1, canvas.winfo_width()) / 2, max(1, canvas.winfo_height()) / 2,
                                image=photo)
        self._tick_after_id = self.root.after(80, self._tick)

    def select_track(self, event=None):
        selected = self.track_var.get()
        if selected.startswith("#"):
            try:
                track_id = int(selected.split()[0][1:])
            except ValueError:
                return
            self.perception.select_track(track_id)
            self.selected_track_id = track_id
            self._log(f"Alvo #{track_id} selecionado para enquadramento cinematográfico simulado")

    def toggle_ai(self):
        """Load/release optional local detection; it is disabled by default."""
        self.ai_enabled = not self.ai_enabled
        self.perception.set_enabled(self.ai_enabled)
        self.latest_perception = None
        if self.ai_enabled:
            self.ai_toggle.configure(text="Desativar IA local")
            self.ai_status.configure(text="CPU · carregando sob demanda", foreground=AMBER)
            self._log("Inferência local ativada pelo operador; nenhum comando físico é enviado.")
        else:
            self.ai_toggle.configure(text="Ativar IA local")
            self.ai_status.configure(text="IA local desligada", foreground=MUTED)
            self.track_var.set("Sem alvo selecionado")
            self._log("Inferência local desativada; modelo será liberado pelo worker.")

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._tick_after_id is not None:
            try:
                self.root.after_cancel(self._tick_after_id)
            except tk.TclError:
                pass
            self._tick_after_id = None
        if self._video_after_id is not None:
            try:
                self.root.after_cancel(self._video_after_id)
            except tk.TclError:
                pass
            self._video_after_id = None
        if self.recorder.active:
            try:
                self.recorder.stop()
            except RuntimeError as exc:
                self._log(f"Falha ao fechar gravação: {exc}")
        if self.studio_video:
            self.studio_video.close(wait=False)
        if self.webcam_source:
            self.webcam_source.close(wait=False)
        if self.android_t6_video:
            self.android_t6_video.close(wait=False)
        if self.recorded_video:
            self.recorded_video.close()
        self.perception.close(wait=True)
        self.runtime.cancel_event.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    AeroControlCenter(root)
    root.mainloop()


if __name__ == "__main__":
    main()
