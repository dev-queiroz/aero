"""Experimental position control for the in-process flight simulator only."""

import math
from dataclasses import dataclass, field

from aero_simulation import SimCommand


@dataclass(frozen=True)
class FlightReport:
    mode: str
    completed: bool
    final_position: tuple[float, float, float]
    max_position_error_m: float
    min_estimate_confidence: float
    invalid_visual_steps: int
    reason: str
    telemetry: tuple = field(default_factory=tuple)
    source: str = "SIMULATED"


class AdaptivePID:
    """Bounded world-frame correction with gain reduction under uncertain position."""

    def __init__(self, kp=3.0, ki=0.12, kd=2.4, adaptation=0.35,
                 max_correction_n=7.0, integral_limit=2.0):
        values = (kp, ki, kd, adaptation, max_correction_n, integral_limit)
        if not all(math.isfinite(value) for value in values) or any(value < 0 for value in values):
            raise ValueError("PID settings must be finite and non-negative")
        if max_correction_n == 0 or integral_limit == 0:
            raise ValueError("PID limits must be positive")
        self.kp, self.ki, self.kd = kp, ki, kd
        self.adaptation = adaptation
        self.max_correction_n = max_correction_n
        self.integral_limit = integral_limit
        self.integral = [0.0, 0.0, 0.0]

    def update(self, target, estimated_position, estimated_velocity, dt, confidence):
        if not math.isfinite(dt) or dt <= 0 or not 0 <= confidence <= 1:
            raise ValueError("PID requires a positive dt and confidence in [0,1]")
        vectors = (target, estimated_position, estimated_velocity)
        if any(len(vector) != 3 or not all(math.isfinite(value) for value in vector)
               for vector in vectors):
            raise ValueError("PID vectors must be finite XYZ tuples")
        error = [target[i] - estimated_position[i] for i in range(3)]
        magnitude = math.sqrt(sum(value * value for value in error))
        scale = (0.35 + 0.65 * confidence) * (1 + self.adaptation * min(2.0, magnitude))
        for i in range(3):
            self.integral[i] = max(-self.integral_limit,
                                   min(self.integral_limit, self.integral[i] + error[i] * dt * confidence))
        correction = [scale * (self.kp * error[i] + self.ki * self.integral[i])
                      - self.kd * estimated_velocity[i] for i in range(3)]
        norm = math.sqrt(sum(value * value for value in correction))
        if norm > self.max_correction_n:
            correction = [value * self.max_correction_n / norm for value in correction]
        return tuple(correction)


class FlightIntelligence:
    """Runs hold, return, landing and an emergency command latch on AdvancedSimulator."""

    def __init__(self, simulator):
        self.simulator = simulator
        self.emergency_latched = False

    def _drive(self, mode, target, duration_s, visual_dropout=None, stop_at=None,
               progress=None, cancel_event=None):
        if self.emergency_latched:
            raise RuntimeError("simulated emergency stop is latched")
        if not math.isfinite(duration_s) or duration_s <= 0:
            raise ValueError("duration must be positive")
        if len(target) != 3 or not all(math.isfinite(value) for value in target):
            raise ValueError("target must be finite XYZ")
        if visual_dropout is not None:
            if (len(visual_dropout) != 2 or not all(math.isfinite(v) for v in visual_dropout)
                    or not 0 <= visual_dropout[0] <= visual_dropout[1] <= duration_s):
                raise ValueError("visual dropout must be within the simulated run")
        cfg = self.simulator.config
        pid = AdaptivePID(max_correction_n=min(7.0, cfg.max_force_n))
        estimate = tuple(self.simulator.position)
        estimate_confidence = 1.0
        min_confidence = 1.0
        history = []
        invalid_visual_steps = 0
        max_error = 0.0
        prior = None
        initial_time = self.simulator.time_s
        reason = "duration_elapsed"
        for _ in range(math.ceil(duration_s / cfg.dt)):
            if self.emergency_latched or self.simulator.emergency_latched:
                reason = "emergency_stop"
                break
            if cancel_event is not None and cancel_event.is_set():
                reason = "cancelled"
                break
            elapsed = self.simulator.time_s - initial_time
            visual_valid = visual_dropout is None or not (visual_dropout[0] <= elapsed < visual_dropout[1])
            if visual_valid and prior is not None:
                # Sensor XYZ is synthetic. The blend is an experimental estimator, not VO scale recovery.
                estimate = tuple(.35 * prior.sensor_position[i] + .65 * estimate[i]
                                 for i in range(3))
                estimate_confidence = min(1.0, estimate_confidence + .06)
            elif not visual_valid:
                invalid_visual_steps += 1
                # Inertial velocity here is ideal simulator telemetry; model limitations are documented.
                velocity = prior.velocity if prior is not None else self.simulator.velocity
                estimate = tuple(estimate[i] + velocity[i] * cfg.dt for i in range(3))
                estimate_confidence = max(.05, estimate_confidence * .98)
            min_confidence = min(min_confidence, estimate_confidence)
            velocity = prior.velocity if prior is not None else self.simulator.velocity
            correction = pid.update(target, estimate, velocity, cfg.dt, estimate_confidence)
            world_force = (correction[0], correction[1], correction[2] + cfg.mass_kg * 9.81)
            body_force = self.simulator._rotate(world_force, inverse=True)
            state = self.simulator.step(SimCommand(tuple(body_force), (0.0, 0.0, 0.0)))
            history.append(state)
            prior = state
            if progress is not None:
                progress(state)
            error = math.dist(state.position, target)
            max_error = max(max_error, error)
            if state.collision or state.communication_failed or state.battery <= 0:
                reason = ("collision" if state.collision else "communication_failure"
                          if state.communication_failed else "battery_empty")
                break
            if stop_at is not None and stop_at(state, target):
                reason = "target_reached"
                break
        final = tuple(self.simulator.position)
        completed = reason in ("target_reached", "duration_elapsed") and (
            stop_at is None or reason == "target_reached")
        if mode == "hold" and math.dist(final, target) > .5:
            completed, reason = False, "hold_error_exceeded"
        return FlightReport(mode, completed, final, max_error, min_confidence,
                            invalid_visual_steps, reason, tuple(history))

    def hold(self, target, duration_s=6.0, visual_dropout=None, progress=None,
             cancel_event=None):
        return self._drive("hold", tuple(target), duration_s, visual_dropout,
                           progress=progress, cancel_event=cancel_event)

    def return_home(self, max_duration_s=15.0, progress=None, cancel_event=None):
        target = (0.0, 0.0, max(1.0, self.simulator.position[2]))
        return self._drive("return_home", target, max_duration_s,
                           stop_at=lambda state, point: math.dist(state.position, point) <= .25
                           and math.sqrt(sum(value * value for value in state.velocity)) <= .4,
                           progress=progress, cancel_event=cancel_event)

    def land(self, max_duration_s=12.0, progress=None, cancel_event=None):
        target = (self.simulator.position[0], self.simulator.position[1], 0.0)
        return self._drive("land", target, max_duration_s,
                           stop_at=lambda state, point: state.position[2] <= .12
                           and abs(state.velocity[2]) <= .35,
                           progress=progress, cancel_event=cancel_event)

    def emergency_stop(self):
        self.emergency_latched = True
        self.simulator.emergency_latched = True
        self.simulator.queue.clear()
        self.simulator.last_command = SimCommand((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        return FlightReport("emergency_stop", True, tuple(self.simulator.position), 0.0,
                            0.0, 0, "simulated_command_latched")
