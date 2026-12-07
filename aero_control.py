"""Application core separating simulated control, telemetry, storage, and transports."""

import json
import math
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

import cv2

from aero_mission import CinematicPlanner
from aero_path_planning import plan_around_obstacles
from aero_flight_intelligence import FlightIntelligence
from aero_simulation import AdvancedSimulator, SimCommand, SimConfig
from aero_transport import LoopbackTransport, PhysicalTransport


@dataclass(frozen=True)
class ReplannedMissionResult:
    completed: bool
    final_position: tuple[float, float, float]
    replan_count: int
    planned_paths: tuple[tuple[tuple[float, float, float], ...], ...]
    segment_results: tuple
    source: str = "SIMULATED"


class SafetyBoundary:
    OPERATING_MODES = ("SIMULATION", "PHYSICAL_DISABLED")

    @classmethod
    def validate_mode(cls, mode):
        if mode not in cls.OPERATING_MODES:
            raise RuntimeError("physical operation is disabled")
        return mode

    @staticmethod
    def validate_mission(mission):
        for point in mission.samples:
            if not 0.3 <= point.z <= 30:
                raise ValueError("mission altitude outside simulated safety envelope")
            if max(abs(point.x), abs(point.y)) > 1000:
                raise ValueError("mission position outside local simulation bounds")


class EventLog:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.events = []
        self.lock = threading.Lock()

    def emit(self, event, details=None, source="SIMULATED"):
        record = {"unix_time": time.time(), "event": event, "details": details or {}, "source": source}
        with self.lock:
            self.events.append(record)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(record) + "\n")
        return record


class MissionRepository:
    def __init__(self, path):
        self.path = Path(path)

    def save(self, mission):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        history = self.load()
        record = {**mission.export_dict(), "saved_unix": time.time()}
        history.append(record)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(history, indent=2), encoding="utf-8")
        temporary.replace(self.path)
        return record

    def load(self):
        if not self.path.exists():
            return []
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("mission history is unreadable") from exc
        if not isinstance(value, list):
            raise ValueError("mission history must be a list")
        return value


class SyntheticVideoRecorder:
    def __init__(self, fps=15):
        self.fps = fps
        self.writer = None
        self.size = None
        self.path = None
        self.frames = 0

    @property
    def active(self):
        return self.writer is not None

    def start(self, path, frame):
        if self.active:
            raise RuntimeError("recording is already active")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        height, width = frame.shape[:2]
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (width, height))
        if not writer.isOpened():
            writer.release()
            raise OSError("MP4V codec is unavailable")
        self.path, self.size, self.writer, self.frames = path, (width, height), writer, 0
        return path

    def write(self, frame):
        if not self.active:
            return
        if frame.shape[:2][::-1] != self.size:
            raise ValueError("recording frame size changed")
        self.writer.write(frame)
        self.frames += 1

    def stop(self):
        if not self.active:
            return None
        self.writer.release()
        path, self.writer = self.path, None
        return path


class ControlRuntime:
    """In-process simulator façade. It never opens sockets or a camera device."""

    def __init__(self, config=SimConfig(), data_dir=None):
        root = Path(data_dir) if data_dir else Path(__file__).parent / "resultados" / "control-center"
        self.simulator = AdvancedSimulator(config)
        self.intelligence = FlightIntelligence(self.simulator)
        self.planner = CinematicPlanner(max_speed_m_s=3.0)
        self.transport = LoopbackTransport()
        self.physical_transport = PhysicalTransport()
        self.events = EventLog(root / "eventos.jsonl")
        self.missions = MissionRepository(root / "missoes.json")
        self.mode = "SIMULATION"
        self.manual_target = [0.0, 0.0, 1.0]
        self.last_state = None
        self.cancel_event = threading.Event()

    def set_mode(self, mode):
        self.mode = SafetyBoundary.validate_mode(mode)
        self.events.emit("mode_selected", {"mode": self.mode})

    def plan(self, mode, target=(0, 0, 1), duration_s=6, radius=3, waypoints=()):
        mission = self.planner.plan(mode, target, duration_s, radius, waypoints)
        SafetyBoundary.validate_mission(mission)
        self.missions.save(mission)
        self.events.emit("mission_planned", {"mode": mode, "samples": len(mission.samples)})
        return mission

    def execute(self, mission, progress=None):
        SafetyBoundary.validate_mode(self.mode)
        if self.simulator.emergency_latched:
            raise RuntimeError("simulated emergency stop is latched")
        SafetyBoundary.validate_mission(mission)
        self.events.emit("mission_started", {"mode": mission.mode})
        result = self.simulator.execute(mission.samples, progress=progress,
                                        cancel_event=self.cancel_event)
        self.last_state = result.telemetry[-1] if result.telemetry else None
        self.events.emit("mission_finished", {"completed": result.completed,
                                               "collision": result.collision,
                                               "communication_failed": result.communication_failed})
        return result

    def execute_replanned(self, goals, *, obstacle_provider=None, progress=None,
                          resolution=0.2, clearance=0.35):
        """Plan each remaining leg from current simulator state around current virtual obstacles."""
        SafetyBoundary.validate_mode(self.mode)
        if self.simulator.emergency_latched:
            raise RuntimeError("simulated emergency stop is latched")
        goals = tuple(tuple(float(value) for value in point) for point in goals)
        if not goals:
            raise ValueError("at least one simulated goal is required")
        paths, results = [], []
        self.cancel_event.clear()
        for target in goals:
            for _ in range(1000):
                start = tuple(self.simulator.position)
                if math.dist(start, target) <= .3:
                    break
                if obstacle_provider is None:
                    obstacles = self.simulator.config.obstacles
                else:
                    obstacles = tuple(obstacle_provider(self.simulator.time_s, start, target))
                    self.simulator.config = replace(self.simulator.config, obstacles=obstacles)
                path = plan_around_obstacles(start, target, obstacles,
                                             resolution=resolution, clearance=clearance)
                paths.append(path)
                # Stop at one validated polyline waypoint, then ask for the current
                # obstacle set again. This creates receding-horizon re-planning.
                next_goal = path[1] if len(path) > 2 else target
                leg = (start, next_goal)
                distance = math.dist(*leg)
                mission = self.planner.plan("waypoint", target=next_goal,
                                            duration_s=max(1.0, distance / self.planner.max_speed * 2),
                                            waypoints=leg)
                SafetyBoundary.validate_mission(mission)
                self.events.emit("simulated_route_replanned", {"goal": target,
                                                                "next_waypoint": next_goal,
                                                                "waypoints": len(path),
                                                                "time_s": self.simulator.time_s})
                segment = self.simulator.execute(mission.samples, progress=progress,
                                                  cancel_event=self.cancel_event)
                results.append(segment)
                self.last_state = segment.telemetry[-1] if segment.telemetry else self.last_state
                if not segment.completed:
                    break
            else:
                raise RuntimeError("simulated receding-horizon planner exceeded 1000 replans")
            if results and not results[-1].completed:
                break
        completed = (len(results) > 0 and all(item.completed for item in results) and
                     math.dist(tuple(self.simulator.position), goals[-1]) <= .35)
        final_position = tuple(self.simulator.position)
        self.events.emit("simulated_replan_finished", {"completed": completed,
                                                         "replans": len(paths)})
        return ReplannedMissionResult(completed, final_position, len(paths), tuple(paths),
                                      tuple(results))

    def begin_mission(self):
        if self.simulator.emergency_latched:
            raise RuntimeError("simulated emergency stop is latched")
        self.cancel_event.clear()

    def configure_simulation(self, config):
        if not isinstance(config, SimConfig):
            raise ValueError("simulation configuration is required")
        self.cancel_event.set()
        self.simulator = AdvancedSimulator(config)
        self.intelligence = FlightIntelligence(self.simulator)
        self.last_state = None
        self.manual_target = [0.0, 0.0, 1.0]
        self.cancel_event.clear()
        self.events.emit("simulation_configured", {"seed": config.seed})

    def run_assisted(self, action, duration_s=6.0, visual_dropout=None, progress=None):
        if self.simulator.emergency_latched:
            raise RuntimeError("simulated emergency stop is latched")
        self.events.emit("assisted_started", {"action": action})
        if action == "hold":
            target = tuple(self.simulator.position)
            result = self.intelligence.hold(target, duration_s, visual_dropout,
                                            progress=progress, cancel_event=self.cancel_event)
        elif action == "return_home":
            result = self.intelligence.return_home(duration_s, progress=progress,
                                                   cancel_event=self.cancel_event)
        elif action == "land":
            result = self.intelligence.land(duration_s, progress=progress,
                                            cancel_event=self.cancel_event)
        else:
            raise ValueError("unknown simulated assisted action")
        self.last_state = result.telemetry[-1] if result.telemetry else self.last_state
        self.events.emit("assisted_finished", {"action": action, "completed": result.completed,
                                               "reason": result.reason})
        return result

    def emergency_stop(self):
        self.cancel_event.set()
        result = self.intelligence.emergency_stop()
        self.events.emit("emergency_stop", {"mode": "SIMULATION"})
        return result

    def cancel(self):
        self.cancel_event.set()
        self.events.emit("mission_cancel_requested", {})

    def nudge(self, dx=0, dy=0, dz=0):
        self.manual_target[0] = max(-100, min(100, self.manual_target[0] + dx))
        self.manual_target[1] = max(-100, min(100, self.manual_target[1] + dy))
        self.manual_target[2] = max(0.3, min(30, self.manual_target[2] + dz))
        self.events.emit("manual_simulated_target", {"target_xyz_m": self.manual_target})

    def tick(self):
        if self.mode != "SIMULATION":
            raise RuntimeError("only simulated ticks are available")
        if self.simulator.emergency_latched:
            self.last_state = self.simulator.step(SimCommand((0, 0, 0), (0, 0, 0)))
            return self.last_state
        error = [self.manual_target[i] - self.simulator.position[i] for i in range(3)]
        cfg = self.simulator.config
        force = tuple(cfg.mass_kg * (2.5 * error[i] - 2.1 * self.simulator.velocity[i])
                      + (cfg.mass_kg * 9.81 if i == 2 else 0) for i in range(3))
        payload = json.dumps({"force": force, "target": self.manual_target}).encode()
        self.transport.send(payload)
        self.last_state = self.simulator.step(SimCommand(force, (0, 0, 0)))
        return self.last_state
