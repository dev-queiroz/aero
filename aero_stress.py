"""Reproducible randomized stress runs entirely inside AdvancedSimulator."""

import argparse
import json
import math
import random
import time
from dataclasses import replace
from pathlib import Path

from aero_mission import CinematicPlanner, MODES
from aero_simulation import AdvancedSimulator, Obstacle, SimConfig


def run_stress(count=300, seed=20261207):
    if not isinstance(count, int) or count <= 0 or count > 10000:
        raise ValueError("count must be an integer between 1 and 10000")
    rng = random.Random(seed)
    planner = CinematicPlanner(max_speed_m_s=2.0)
    rows = []
    totals = {"attempted": count, "completed": 0, "collision": 0,
              "communication_failure": 0, "incomplete": 0,
              "expected_collision": 0, "unexpected_collision": 0,
              "communication_failures_injected": 0,
              "communication_failures_observed": 0,
              "communication_failures_not_observed": 0,
              "communication_failsafe_landings": 0,
              "communication_failsafe_collisions": 0,
              "communication_failsafe_unresolved": 0}
    for index in range(count):
        mode = rng.choice(MODES)
        mode_radius = round(rng.uniform(.8, 1.8), 4)
        duration = round(rng.uniform(1.5, 3.0), 4)
        failure_time = round(rng.uniform(.2, 2.0), 4) if rng.random() < .08 else None
        obstacle = (Obstacle((round(rng.uniform(-2.5, 2.5), 3),
                              round(rng.uniform(-2.5, 2.5), 3), 1.5), .45),)
        cfg = SimConfig(seed=rng.randrange(1, 2**31), dt=.02,
                        wind_acceleration=(rng.uniform(-.12, .12), rng.uniform(-.12, .12), 0.0),
                        gust_amplitude=rng.uniform(0, .3), sensor_noise_std=rng.uniform(0, .04),
                        drift_m_s=rng.uniform(0, .015),
                        communication_latency_s=rng.uniform(0, .12),
                        packet_loss=rng.uniform(0, .08),
                        communication_failure_after_s=failure_time,
                        obstacles=obstacle)
        mission = planner.plan(mode, target=(0, 0, 1.5), duration_s=duration,
                               radius=mode_radius)
        nominal = AdvancedSimulator(replace(cfg, obstacles=())).execute(
            mission.samples, max_steps=1500)
        nominal_clearance = min(
            (math.dist(state.position, obstacle.center) - obstacle.radius
             for state in nominal.telemetry for obstacle in cfg.obstacles),
            default=float("inf"))
        simulator = AdvancedSimulator(cfg)
        result = simulator.execute(mission.samples, max_steps=1500)
        if result.completed:
            category = "completed"
        elif result.collision:
            category = "collision"
        elif result.communication_failed:
            category = "communication_failure"
        else:
            category = "incomplete"
        totals[category] += 1
        if failure_time is not None:
            totals["communication_failures_injected"] += 1
            if not result.communication_failed:
                totals["communication_failures_not_observed"] += 1
        if result.communication_failed:
            totals["communication_failures_observed"] += 1
            if result.safe_landing:
                totals["communication_failsafe_landings"] += 1
            elif result.collision:
                totals["communication_failsafe_collisions"] += 1
            else:
                totals["communication_failsafe_unresolved"] += 1
        expected_collision = category == "collision" and nominal_clearance <= 0
        if category == "collision":
            totals["expected_collision" if expected_collision else "unexpected_collision"] += 1
        rows.append({"index": index, "mode": mode, "seed": cfg.seed,
                     "source": "SIMULATED", "outcome": category,
                     "collision_expected_from_nominal_path": expected_collision,
                     "nominal_min_obstacle_clearance_m": round(nominal_clearance, 4),
                     "obstacle_centers_m": [list(item.center) for item in cfg.obstacles],
                     "obstacle_radii_m": [item.radius for item in cfg.obstacles],
                     "mission_radius_m": mode_radius,
                     "mission_duration_s": duration,
                     "simulation_config": {
                         "dt_s": cfg.dt, "mass_kg": cfg.mass_kg,
                         "linear_drag": cfg.linear_drag,
                         "angular_drag": cfg.angular_drag,
                         "inertia_kg_m2": list(cfg.inertia_kg_m2),
                         "wind_acceleration_m_s2": list(cfg.wind_acceleration),
                         "gust_amplitude_m_s2": cfg.gust_amplitude,
                         "gust_period_s": cfg.gust_period_s,
                         "sensor_noise_std": cfg.sensor_noise_std,
                         "drift_m_s": cfg.drift_m_s,
                         "latency_s": cfg.communication_latency_s,
                         "packet_loss_probability": cfg.packet_loss,
                         "battery_drain_per_s": cfg.battery_drain_per_s,
                         "max_force_n": cfg.max_force_n,
                         "max_torque_nm": cfg.max_torque_nm,
                         "communication_failure_after_s": cfg.communication_failure_after_s},
                     "steps": len(result.telemetry),
                     "simulated_duration_s": round(len(result.telemetry) * cfg.dt, 4),
                     "final_position_m": [round(x, 4) for x in result.final_position],
                     "final_confidence": round(result.confidence, 4),
                     "packet_loss_probability": round(cfg.packet_loss, 4),
                     "gust_amplitude_m_s2": round(cfg.gust_amplitude, 4),
                     "latency_s": round(cfg.communication_latency_s, 4),
                     "communication_failure_after_s": failure_time,
                     "communication_failure_observed": result.communication_failed,
                     "communication_failure_configured_not_observed":
                         failure_time is not None and not result.communication_failed,
                     "failsafe_active_steps": sum(state.failsafe_active for state in result.telemetry),
                     "safe_landing": result.safe_landing,
                     "failsafe_landing_target_xy": simulator.communication_failsafe_target_xy,
                     "collision_during_failsafe": result.communication_failed and result.collision})
    assert sum(totals[key] for key in ("completed", "collision",
                                       "communication_failure", "incomplete")) == count
    assert totals["collision"] == totals["expected_collision"] + totals["unexpected_collision"]
    return {"seed": seed, "source": "SIMULATED", "settings": {
                "count": count, "dt_s": .02, "mass_kg": .113,
                "linear_drag_estimate": .018,
                "max_steps_per_run": 1500,
                "gust_amplitude_m_s2": [0, .3], "sensor_noise_std_m": [0, .04],
                "drift_m_s": [0, .015], "latency_s": [0, .12],
                "packet_loss_probability": [0, .08],
                "induced_failure_probability": .08,
                "virtual_obstacle_radius_m": .45},
            "summary": totals, "runs": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--seed", type=int, default=20261207)
    parser.add_argument("--output", type=Path,
                        default=Path("resultados/control-center/phase4-stress.json"))
    args = parser.parse_args()
    start = time.perf_counter()
    report = run_stress(args.count, args.seed)
    report["wall_seconds"] = round(time.perf_counter() - start, 4)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(args.output.resolve()), "summary": report["summary"],
                      "wall_seconds": report["wall_seconds"]}))


if __name__ == "__main__":
    main()
