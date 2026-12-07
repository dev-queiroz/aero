"""Deterministic 3D waypoint simulation; it has no connection to flight hardware."""

import argparse
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class Waypoint:
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class Route:
    waypoints: tuple[Waypoint, ...]
    tolerance: float = 0.25

    def __post_init__(self):
        if not self.waypoints:
            raise ValueError("route requires at least one waypoint")
        if not math.isfinite(self.tolerance) or self.tolerance <= 0:
            raise ValueError("tolerance must be positive and finite")
        for point in self.waypoints:
            if not all(math.isfinite(v) for v in (point.x, point.y, point.z)):
                raise ValueError("waypoint coordinates must be finite")
            if not 0.3 <= point.z <= 30:
                raise ValueError("altitude must be between 0.3 and 30 m")
            if abs(point.x) > 1000 or abs(point.y) > 1000:
                raise ValueError("horizontal route bounds are +/-1000 m")


@dataclass
class FlightResult:
    completed: bool
    final_error: float
    elapsed_seconds: float
    wind_correction_count: int
    positions: list[Waypoint]


class FlightSimulator:
    """Point-mass model in local XYZ coordinates with a bounded PD controller."""

    def __init__(self, dt=0.05, wind=(0.0, 0.0, 0.0), max_seconds=180.0):
        if not math.isfinite(dt) or not 0.005 <= dt <= 0.2:
            raise ValueError("dt must be between 0.005 and 0.2 seconds")
        if len(wind) != 3 or not all(math.isfinite(float(v)) for v in wind):
            raise ValueError("wind must contain three finite acceleration components")
        if not math.isfinite(max_seconds) or max_seconds <= 0:
            raise ValueError("max_seconds must be positive and finite")
        self.dt = dt
        self.wind = tuple(float(v) for v in wind)
        self.max_seconds = max_seconds

    def run(self, route):
        position = [0.0, 0.0, 0.3]
        velocity = [0.0, 0.0, 0.0]
        history = [Waypoint(*position)]
        wind_correction_count = 0
        elapsed = 0.0
        target_index = 0
        error_norm = math.inf
        while elapsed < self.max_seconds:
            target = route.waypoints[target_index]
            error = [goal - current for goal, current in zip(asdict(target).values(), position)]
            error_norm = math.sqrt(sum(value * value for value in error))
            if error_norm <= route.tolerance and math.sqrt(sum(v * v for v in velocity)) < 0.35:
                target_index += 1
                if target_index == len(route.waypoints):
                    return FlightResult(True, error_norm, elapsed, wind_correction_count, history)
                continue

            # Wind is a persistent acceleration disturbance. Feedback counters it.
            control = [max(-5.0, min(5.0, 6.0 * e - 4.0 * v))
                       for e, v in zip(error, velocity)]
            if any(abs(w) > 1e-9 for w in self.wind):
                wind_correction_count += 1
            acceleration = [u + w for u, w in zip(control, self.wind)]
            velocity = [v + a * self.dt for v, a in zip(velocity, acceleration)]
            position = [p + v * self.dt for p, v in zip(position, velocity)]
            position[2] = max(0.0, min(30.0, position[2]))
            elapsed += self.dt
            history.append(Waypoint(*position))
        final = route.waypoints[-1]
        error_norm = math.dist(position, (final.x, final.y, final.z))
        return FlightResult(False, error_norm, elapsed, wind_correction_count, history)


class AltitudeEstimator:
    """Simple complementary fusion for simulated/barometer and vision altitude inputs."""

    def __init__(self, vision_weight=0.35):
        if not math.isfinite(vision_weight) or not 0 <= vision_weight <= 1:
            raise ValueError("vision_weight must be between 0 and 1")
        self.vision_weight = vision_weight
        self.altitude = None

    def update(self, barometer_m, vision_m=None):
        if not math.isfinite(barometer_m):
            raise ValueError("barometer altitude must be finite")
        if vision_m is None:
            self.altitude = barometer_m
        elif not math.isfinite(vision_m):
            raise ValueError("vision altitude must be finite")
        elif self.altitude is None:
            self.altitude = (1 - self.vision_weight) * barometer_m + self.vision_weight * vision_m
        else:
            observed = (1 - self.vision_weight) * barometer_m + self.vision_weight * vision_m
            self.altitude = 0.7 * self.altitude + 0.3 * observed
        return self.altitude


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("rota-simulada.json"))
    parser.add_argument("--wind", nargs=3, type=float, default=(0.8, -0.3, 0.0),
                        metavar=("AX", "AY", "AZ"), help="wind acceleration in m/s^2")
    args = parser.parse_args()
    route = Route((Waypoint(0, 0, 1), Waypoint(8, 5, 3), Waypoint(12, 0, 2)))
    result = FlightSimulator(wind=args.wind).run(route)
    report = {"mode": "simulation_only", "completed": result.completed,
              "final_error_m": result.final_error, "elapsed_seconds": result.elapsed_seconds,
              "wind_acceleration_m_s2": args.wind,
              "wind_correction_steps": result.wind_correction_count,
              "positions_xyz_m": [asdict(p) for p in result.positions]}
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "positions_xyz_m"}, indent=2))


if __name__ == "__main__":
    main()
