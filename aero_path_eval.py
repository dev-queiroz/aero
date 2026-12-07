"""Seeded stress evaluation for the simulation-only 3D route planner."""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

from aero_path_planning import NoPathError, plan_around_obstacles, validate_path
from aero_simulation import Obstacle


def evaluate_random_routes(count=100, seed=20261207):
    if not isinstance(count, int) or count < 1:
        raise ValueError("count must be a positive integer")
    if not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    valid = no_path = invalid = 0
    lengths, waypoint_counts = [], []
    started = time.perf_counter()
    for index in range(count):
        rng = random.Random(seed + index)
        obstacles = tuple(Obstacle((rng.uniform(.4, 2.6), rng.uniform(-.75, .75),
                                    rng.uniform(.45, 1.8)), rng.uniform(.12, .28))
                          for _ in range(4))
        try:
            path = plan_around_obstacles((0, 0, 1), (3, 0, 1), obstacles,
                                         resolution=.2, clearance=.12)
        except NoPathError:
            no_path += 1
            continue
        if not validate_path(path, obstacles, clearance=.12, resolution=.2):
            invalid += 1
            continue
        valid += 1
        lengths.append(sum(math.dist(a, b) for a, b in zip(path, path[1:])))
        waypoint_counts.append(len(path))
    duration = time.perf_counter() - started
    return {"planner": "3D A* with inflated spheres and line-of-sight smoothing",
            "simulation_only": True, "count": count, "seed_start": seed,
            "seed_policy": "seed_start + scenario_index", "obstacles_per_scenario": 4,
            "valid_paths": valid, "no_path": no_path, "invalid_paths": invalid,
            "mean_path_length_m": (sum(lengths) / len(lengths) if lengths else None),
            "mean_waypoints": (sum(waypoint_counts) / len(waypoint_counts)
                               if waypoint_counts else None),
            "wall_seconds": duration, "scenarios_per_second": count / duration}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261207)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = evaluate_random_routes(args.count, args.seed)
    payload = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
