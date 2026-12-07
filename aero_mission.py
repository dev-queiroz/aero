"""Deterministic, exportable cinematic paths for simulation and offline review."""

import json
import math
from dataclasses import asdict, dataclass


MODES = ("orbit", "reveal", "dronie", "follow", "flyover", "waypoint", "panorama", "hover")


@dataclass(frozen=True)
class MissionSample:
    time_s: float
    x: float
    y: float
    z: float
    yaw_rad: float


@dataclass(frozen=True)
class MissionPlan:
    mode: str
    samples: tuple[MissionSample, ...]
    max_speed: float
    requested_duration_s: float
    duration_s: float

    def export_dict(self):
        return {"mode": self.mode, "requested_duration_s": self.requested_duration_s,
                "duration_s": self.duration_s,
                "units": {"position": "local meters", "yaw": "radians"},
                "source": "SIMULATED_PLAN", "samples": [asdict(sample) for sample in self.samples]}

    def to_json(self):
        return json.dumps(self.export_dict(), indent=2)


class CinematicPlanner:
    def __init__(self, max_speed_m_s=3.0, sample_hz=10):
        if not math.isfinite(max_speed_m_s) or max_speed_m_s <= 0:
            raise ValueError("max speed must be positive")
        if not math.isfinite(sample_hz) or sample_hz < 2:
            raise ValueError("sample rate must be at least 2 Hz")
        self.max_speed = max_speed_m_s
        self.sample_hz = sample_hz

    def plan(self, mode, target=(0.0, 0.0, 1.0), duration_s=8.0, radius=4.0,
             waypoints=(), follow_path=()):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        if not math.isfinite(duration_s) or duration_s <= 0:
            raise ValueError("duration must be positive")
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError("radius must be positive")
        x, y, z = map(float, target)
        if not all(math.isfinite(value) for value in (x, y, z)):
            raise ValueError("target coordinates must be finite")
        if not 0.3 <= z <= 30 or max(abs(x), abs(y)) > 1000:
            raise ValueError("target is outside the simulated operating envelope")
        if mode == "waypoint":
            for point in waypoints:
                if len(point) != 3:
                    raise ValueError("waypoint must have three coordinates")
                point = tuple(float(value) for value in point)
                if (not all(math.isfinite(value) for value in point) or not 0.3 <= point[2] <= 30
                        or max(abs(point[0]), abs(point[1])) > 1000):
                    raise ValueError("waypoint outside simulated operating envelope")
        if mode == "follow":
            for point in follow_path:
                if (len(point) != 3 or not all(math.isfinite(float(value)) for value in point)
                        or not 0.3 <= float(point[2]) <= 30
                        or max(abs(float(point[0])), abs(float(point[1]))) > 1000):
                    raise ValueError("follow path point outside simulated operating envelope")
        circle_duration = 2 * math.pi * radius / self.max_speed
        planned_geometry_duration = circle_duration if mode == "orbit" else duration_s
        count = max(2, int(round(max(duration_s, planned_geometry_duration) * self.sample_hz)) + 1)
        raw = []
        for i in range(count):
            t = i / (count - 1)
            smooth = t * t * (3 - 2 * t)
            if mode == "orbit":
                angle = 2 * math.pi * t
                point = (x + radius * math.cos(angle), y + radius * math.sin(angle), z)
                yaw = angle + math.pi / 2
            elif mode == "reveal":
                point = (x - radius * (1 - smooth), y - radius * 0.35 * (1 - smooth), z + 2.0 * smooth)
                yaw = math.atan2(y - point[1], x - point[0])
            elif mode == "dronie":
                point = (x - radius * smooth, y, z + 0.35 * radius * smooth)
                yaw = 0.0
            elif mode == "follow":
                path = tuple(follow_path) or (tuple(target), (x + radius, y, z))
                segment = t * (len(path) - 1)
                j = min(len(path) - 2, int(segment))
                local = segment - j
                local = local * local * (3 - 2 * local)
                a, b = path[j], path[j + 1]
                point = (a[0] + (b[0] - a[0]) * local,
                         a[1] + (b[1] - a[1]) * local - radius * 0.6,
                         a[2] + (b[2] - a[2]) * local + 1.0)
                yaw = math.atan2(b[1] - a[1], b[0] - a[0])
            elif mode == "flyover":
                point = (x - radius + 2 * radius * t, y, z + radius)
                yaw = 0.0
            elif mode == "waypoint":
                path = tuple(waypoints) or (tuple(target),)
                if len(path) == 1:
                    point = tuple(map(float, path[0]))
                else:
                    segment = t * (len(path) - 1)
                    j = min(len(path) - 2, int(segment))
                    local = segment - j
                    local = local * local * (3 - 2 * local)
                    a, b = path[j], path[j + 1]
                    point = tuple(float(a[k]) + (float(b[k]) - float(a[k])) * local for k in range(3))
                yaw = 0.0
            elif mode == "panorama":
                point = (x, y, z)
                yaw = 2 * math.pi * t
            else:
                point, yaw = (x, y, z), 0.0
            if not all(math.isfinite(value) for value in point) or not 0.3 <= point[2] <= 30:
                raise ValueError("planned position outside simulated altitude envelope")
            if max(abs(point[0]), abs(point[1])) > 1000:
                raise ValueError("planned position outside local simulation bounds")
            raw.append((point, yaw))

        max_segment = max((math.dist(a[0], b[0]) for a, b in zip(raw, raw[1:])), default=0.0)
        dt = max(duration_s / (count - 1), max_segment / self.max_speed)
        samples = tuple(MissionSample(i * dt, *raw[i][0], raw[i][1])
                        for i in range(count))
        max_speed = max((math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)) / dt
                         for a, b in zip(samples, samples[1:])), default=0.0)
        return MissionPlan(mode, samples, max_speed, duration_s, dt * (count - 1))
