"""3D grid A* planning around virtual spherical obstacles (simulation only)."""

from __future__ import annotations

import heapq
import itertools
import math


class NoPathError(RuntimeError):
    """No collision-free path exists within the bounded planning grid."""


def _point(value):
    if len(value) != 3:
        raise ValueError("path points must be XYZ triples")
    result = tuple(float(item) for item in value)
    if not all(math.isfinite(item) for item in result):
        raise ValueError("path coordinates must be finite")
    return result


def _blocked(point, obstacles, clearance):
    return any(math.dist(point, obstacle.center) <= obstacle.radius + clearance
               for obstacle in obstacles)


def validate_path(path, obstacles=(), clearance=0.0, resolution=0.1):
    if clearance < 0 or resolution <= 0:
        raise ValueError("clearance must be non-negative and resolution positive")
    points = tuple(_point(item) for item in path)
    if not points or any(_blocked(item, obstacles, clearance) for item in points):
        return False
    for start, end in zip(points, points[1:]):
        count = max(1, math.ceil(math.dist(start, end) / (resolution / 2)))
        for index in range(1, count):
            fraction = index / count
            probe = tuple(a + (b - a) * fraction for a, b in zip(start, end))
            if _blocked(probe, obstacles, clearance):
                return False
    return True


def plan_around_obstacles(start, goal, obstacles=(), *, resolution=0.25,
                          clearance=0.25, max_cells=250_000):
    """Return a smoothed XYZ polyline; output is local coordinates, never commands."""
    start, goal = _point(start), _point(goal)
    obstacles = tuple(obstacles)
    if (not math.isfinite(resolution) or resolution <= 0 or
            not math.isfinite(clearance) or clearance < 0):
        raise ValueError("resolution must be positive and clearance non-negative")
    if start == goal:
        if _blocked(start, obstacles, clearance):
            raise NoPathError("start/goal is inside an inflated obstacle")
        return (start,)
    if _blocked(start, obstacles, clearance) or _blocked(goal, obstacles, clearance):
        raise NoPathError("start or goal is inside an inflated obstacle")

    bounds = []
    for axis in range(3):
        values = [start[axis], goal[axis]]
        values.extend(item.center[axis] - item.radius - clearance for item in obstacles)
        values.extend(item.center[axis] + item.radius + clearance for item in obstacles)
        low = math.floor(min(values) / resolution) - 2
        high = math.ceil(max(values) / resolution) + 2
        if axis == 2:
            low = max(low, math.ceil(0.3 / resolution))
            high = min(high, math.floor(30.0 / resolution))
        bounds.append((low, high))
    cell_count = math.prod(high - low + 1 for low, high in bounds)
    if cell_count > max_cells:
        raise ValueError("planning grid exceeds the configured cell limit")

    def snap(point):
        return tuple(round(value / resolution) for value in point)

    def world(cell):
        return tuple(value * resolution for value in cell)

    def nearest_clear_cell(point):
        base = snap(point)
        options = (tuple(base[axis] + offset[axis] for axis in range(3))
                   for offset in itertools.product((-2, -1, 0, 1, 2), repeat=3))
        candidates = sorted((item for item in options
                             if all(low <= item[axis] <= high
                                    for axis, (low, high) in enumerate(bounds))),
                            key=lambda item: math.dist(point, world(item)))
        for item in candidates:
            if (not _blocked(world(item), obstacles, clearance) and
                    validate_path((point, world(item)), obstacles, clearance, resolution)):
                return item
        raise NoPathError("cannot connect start or goal to a free grid cell")

    start_cell, goal_cell = nearest_clear_cell(start), nearest_clear_cell(goal)
    if start_cell == goal_cell:
        return (start, goal)

    offsets = [item for item in itertools.product((-1, 0, 1), repeat=3) if item != (0, 0, 0)]
    open_heap = [(math.dist(world(start_cell), world(goal_cell)), 0.0, start_cell)]
    came_from = {}
    costs = {start_cell: 0.0}
    closed = set()
    reached = False
    while open_heap:
        _, cost, current = heapq.heappop(open_heap)
        if current in closed or cost != costs.get(current):
            continue
        if current == goal_cell:
            reached = True
            break
        closed.add(current)
        for offset in offsets:
            neighbor = tuple(current[i] + offset[i] for i in range(3))
            if any(not low <= neighbor[i] <= high for i, (low, high) in enumerate(bounds)):
                continue
            position = world(neighbor)
            if _blocked(position, obstacles, clearance):
                continue
            if not validate_path((world(current), position), obstacles, clearance, resolution):
                continue
            step = math.dist(world(current), position)
            next_cost = cost + step
            if next_cost >= costs.get(neighbor, math.inf):
                continue
            costs[neighbor] = next_cost
            came_from[neighbor] = current
            heuristic = math.dist(position, world(goal_cell))
            heapq.heappush(open_heap, (next_cost + heuristic, next_cost, neighbor))
    if not reached:
        raise NoPathError("no path found within the planning grid")

    cells = [goal_cell]
    while cells[-1] != start_cell:
        cells.append(came_from[cells[-1]])
    cells.reverse()
    raw = [start, world(start_cell), *(world(cell) for cell in cells[1:-1]),
           world(goal_cell), goal]
    # Greedily skip intermediate cells only when their connecting segment stays clear.
    smooth = [raw[0]]
    anchor = 0
    while anchor < len(raw) - 1:
        candidate = len(raw) - 1
        while candidate > anchor + 1 and not validate_path(
                (raw[anchor], raw[candidate]), obstacles, clearance, resolution):
            candidate -= 1
        smooth.append(raw[candidate])
        anchor = candidate
    if not validate_path(smooth, obstacles, clearance, resolution):
        raise NoPathError("planned path failed segment collision validation")
    return tuple(smooth)
