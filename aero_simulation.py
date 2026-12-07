"""Higher-fidelity synthetic 6-DoF world; never opens a hardware transport."""

import math
import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Obstacle:
    center: tuple[float, float, float]
    radius: float


@dataclass(frozen=True)
class SimConfig:
    dt: float = 0.02
    mass_kg: float = 1.2
    inertia_kg_m2: tuple[float, float, float] = (0.025, 0.025, 0.045)
    linear_drag: float = 0.18
    angular_drag: float = 0.04
    wind_acceleration: tuple[float, float, float] = (0.0, 0.0, 0.0)
    gust_amplitude: float = 0.0
    gust_period_s: float = 1.5
    sensor_noise_std: float = 0.0
    drift_m_s: float = 0.0
    communication_latency_s: float = 0.0
    packet_loss: float = 0.0
    communication_failure_after_s: float | None = None
    battery_drain_per_s: float = 0.001
    max_force_n: float = 18.0
    max_torque_nm: float = 0.8
    obstacles: tuple[Obstacle, ...] = ()
    seed: int = 1

    def __post_init__(self):
        numeric = (self.dt, self.mass_kg, *self.inertia_kg_m2, self.linear_drag,
                   self.angular_drag, *self.wind_acceleration, self.gust_amplitude,
                   self.gust_period_s, self.sensor_noise_std, self.drift_m_s,
                   self.communication_latency_s, self.packet_loss,
                   self.battery_drain_per_s, self.max_force_n, self.max_torque_nm)
        if not all(math.isfinite(value) for value in numeric):
            raise ValueError("simulation settings must be finite")
        if not 0.005 <= self.dt <= 0.1:
            raise ValueError("dt outside supported simulation bounds")
        if self.mass_kg <= 0 or any(value <= 0 for value in self.inertia_kg_m2):
            raise ValueError("mass and inertia must be positive")
        if any(value < 0 for value in (self.linear_drag, self.angular_drag, self.gust_amplitude,
                                       self.sensor_noise_std, self.drift_m_s,
                                       self.communication_latency_s, self.battery_drain_per_s)):
            raise ValueError("drag, disturbance, and latency values must be non-negative")
        if self.gust_period_s <= 0 or self.max_force_n <= 0 or self.max_torque_nm <= 0:
            raise ValueError("gust period and command limits must be positive")
        if not 0 <= self.packet_loss <= 1:
            raise ValueError("packet_loss must be between 0 and 1")
        if (self.communication_failure_after_s is not None and
                (not math.isfinite(self.communication_failure_after_s) or self.communication_failure_after_s < 0)):
            raise ValueError("communication failure time must be finite and non-negative")
        for obstacle in self.obstacles:
            if (len(obstacle.center) != 3 or not all(math.isfinite(value) for value in obstacle.center)
                    or not math.isfinite(obstacle.radius) or obstacle.radius <= 0):
                raise ValueError("virtual obstacles need finite XYZ centers and positive radii")


@dataclass(frozen=True)
class SimCommand:
    force: tuple[float, float, float]
    torque: tuple[float, float, float]


@dataclass(frozen=True)
class SimState:
    time_s: float
    position: tuple[float, float, float]
    velocity: tuple[float, float, float]
    orientation_rpy: tuple[float, float, float]
    angular_velocity: tuple[float, float, float]
    sensor_position: tuple[float, float, float]
    battery: float
    confidence: float
    communication_failed: bool
    packet_dropped: bool
    collision: bool
    applied_force_norm: float
    source: str = "SIMULATED"


class AdvancedSimulator:
    """World-frame point dynamics plus Euler rigid-body rotation approximation."""

    def __init__(self, config=SimConfig()):
        self.config = config
        self.rng = random.Random(config.seed)
        self.time_s = 0.0
        self.position = [0.0, 0.0, 0.3]
        self.velocity = [0.0, 0.0, 0.0]
        self.rpy = [0.0, 0.0, 0.0]
        self.angular_velocity = [0.0, 0.0, 0.0]
        self.battery = 1.0
        self.drift = [0.0, 0.0, 0.0]
        self.queue = []
        self.last_command = SimCommand((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        self.collision = False
        self.emergency_latched = False

    @staticmethod
    def _clamp_vector(vector, magnitude):
        norm = math.sqrt(sum(value * value for value in vector))
        factor = min(1.0, magnitude / norm) if norm else 1.0
        return [value * factor for value in vector]

    def _rotate(self, vector, inverse=False):
        roll, pitch, yaw = self.rpy
        cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
        matrix = ((cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr),
                  (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr),
                  (-sp, cp * sr, cp * cr))
        if inverse:
            return [sum(matrix[row][column] * vector[row] for row in range(3)) for column in range(3)]
        return [sum(matrix[row][column] * vector[column] for column in range(3)) for row in range(3)]

    def step(self, command):
        cfg, dt = self.config, self.config.dt
        if (len(command.force) != 3 or len(command.torque) != 3 or
                not all(math.isfinite(value) for value in (*command.force, *command.torque))):
            raise ValueError("force and torque commands must be finite 3-vectors")
        dropped = self.rng.random() < cfg.packet_loss
        failed = (cfg.communication_failure_after_s is not None and
                  self.time_s >= cfg.communication_failure_after_s)
        if failed or self.emergency_latched:
            self.queue.clear()
            self.last_command = SimCommand((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        elif not dropped:
            self.queue.append((self.time_s + cfg.communication_latency_s, command))
        while self.queue and self.queue[0][0] <= self.time_s:
            _, self.last_command = self.queue.pop(0)
        force = self._clamp_vector(self.last_command.force, cfg.max_force_n) if self.battery > 0 else [0.0] * 3
        torque = self._clamp_vector(self.last_command.torque, cfg.max_torque_nm) if self.battery > 0 else [0.0] * 3
        world_force = self._rotate(force)
        phase = 2 * math.pi * self.time_s / max(cfg.gust_period_s, 0.01)
        gust = (cfg.gust_amplitude * math.sin(phase),
                cfg.gust_amplitude * math.sin(phase * 0.73 + 0.8),
                cfg.gust_amplitude * math.sin(phase * 1.19 + 1.3))
        acceleration = [world_force[i] / cfg.mass_kg + cfg.wind_acceleration[i] + gust[i]
                        - cfg.linear_drag * self.velocity[i] / cfg.mass_kg
                        - (9.81 if i == 2 else 0.0) for i in range(3)]
        self.velocity = [self.velocity[i] + acceleration[i] * dt for i in range(3)]
        self.position = [self.position[i] + self.velocity[i] * dt for i in range(3)]

        angular_accel = [torque[i] / cfg.inertia_kg_m2[i] - cfg.angular_drag * self.angular_velocity[i]
                         for i in range(3)]
        self.angular_velocity = [self.angular_velocity[i] + angular_accel[i] * dt for i in range(3)]
        self.rpy = [self.rpy[i] + self.angular_velocity[i] * dt for i in range(3)]
        self.rpy[0] = (self.rpy[0] + math.pi) % (2 * math.pi) - math.pi
        self.rpy[1] = (self.rpy[1] + math.pi) % (2 * math.pi) - math.pi
        self.rpy[2] = (self.rpy[2] + math.pi) % (2 * math.pi) - math.pi

        self.position[2] = max(0.0, self.position[2])
        if self.position[2] == 0.0:
            self.velocity[2] = max(0.0, self.velocity[2])
        for obstacle in cfg.obstacles:
            if math.dist(self.position, obstacle.center) <= obstacle.radius:
                self.collision = True
                self.velocity = [0.0, 0.0, 0.0]
                break
        self.battery = max(0.0, self.battery - cfg.battery_drain_per_s *
                           (0.2 + math.sqrt(sum(value * value for value in force)) / cfg.max_force_n) * dt)
        self.drift = [value + self.rng.gauss(0, cfg.drift_m_s * math.sqrt(dt)) for value in self.drift]
        noise = [self.rng.gauss(0, cfg.sensor_noise_std) for _ in range(3)]
        sensor_position = tuple(self.position[i] + self.drift[i] + noise[i] for i in range(3))
        self.time_s += dt
        conf = max(0.0, min(1.0, 1.0 - 2 * cfg.sensor_noise_std - 2 * cfg.drift_m_s
                             - (0.55 if dropped else 0) - (0.8 if failed else 0)))
        return SimState(self.time_s, tuple(self.position), tuple(self.velocity), tuple(self.rpy),
                        tuple(self.angular_velocity), sensor_position, self.battery, conf,
                        failed, dropped, self.collision, math.sqrt(sum(value * value for value in force)))

    def execute(self, samples, kp=3.0, kd=2.5, max_steps=30000, progress=None, cancel_event=None):
        """Execute sampled position/yaw setpoints and return synthetic telemetry history."""
        history = []
        sample_index = 0
        substeps = 0
        previous_yaw = self.rpy[2]
        while sample_index < len(samples) and substeps < max_steps:
            if self.emergency_latched:
                state = history[-1] if history else self.step(SimCommand((0, 0, 0), (0, 0, 0)))
                return SimulationRun(False, state.collision, state.communication_failed,
                                     state.position, state.confidence, tuple(history))
            if cancel_event is not None and cancel_event.is_set():
                state = history[-1]
                return SimulationRun(False, state.collision, state.communication_failed,
                                     state.position, state.confidence, tuple(history))
            sample = samples[sample_index]
            target = (sample.x, sample.y, sample.z)
            error = [target[i] - self.position[i] for i in range(3)]
            force = [self.config.mass_kg * ((kp * error[i]) - kd * self.velocity[i])
                     + (self.config.mass_kg * 9.81 if i == 2 else 0.0) for i in range(3)]
            yaw_error = (sample.yaw_rad - self.rpy[2] + math.pi) % (2 * math.pi) - math.pi
            torque = (0.0, 0.0, max(-self.config.max_torque_nm,
                                    min(self.config.max_torque_nm, 0.35 * yaw_error - 0.12 * self.angular_velocity[2])))
            body_force = self._rotate(force, inverse=True)
            state = self.step(SimCommand(tuple(body_force), torque))
            history.append(state)
            if progress is not None:
                progress(state)
            substeps += 1
            if state.collision or state.communication_failed or state.battery <= 0:
                return SimulationRun(False, state.collision, state.communication_failed,
                                     state.position, state.confidence, tuple(history))
            if self.time_s >= sample.time_s and math.dist(self.position, target) < 0.35:
                sample_index += 1
            elif sample_index == len(samples) - 1 and math.dist(self.position, target) < 0.35:
                previous_yaw = sample.yaw_rad
                sample_index += 1
            if sample_index == 0 and sample.time_s == 0:
                sample_index = min(1, len(samples) - 1)
        state = history[-1] if history else self.step(SimCommand((0, 0, 0), (0, 0, 0)))
        completed = sample_index >= len(samples)
        return SimulationRun(completed, state.collision, state.communication_failed,
                             state.position, state.confidence, tuple(history))


@dataclass(frozen=True)
class SimulationRun:
    completed: bool
    collision: bool
    communication_failed: bool
    final_position: tuple[float, float, float]
    confidence: float
    telemetry: tuple[SimState, ...] = field(default_factory=tuple)
