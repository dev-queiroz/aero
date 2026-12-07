"""Pure scene projection and waypoint editing for the local simulated cockpit."""

import math


class SceneView:
    def __init__(self, yaw_deg=45.0, tilt_deg=28.0, zoom=1.0):
        self.yaw_deg = float(yaw_deg)
        self.tilt_deg = float(tilt_deg)
        self.zoom = float(zoom)

    def rotate(self, delta_deg):
        if not math.isfinite(delta_deg):
            raise ValueError("rotation must be finite")
        self.yaw_deg = (self.yaw_deg + delta_deg) % 360

    def tilt(self, delta_deg):
        if not math.isfinite(delta_deg):
            raise ValueError("tilt must be finite")
        self.tilt_deg = max(12.0, min(72.0, self.tilt_deg + delta_deg))

    def zoom_by(self, factor):
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError("zoom factor must be positive")
        self.zoom = max(.4, min(4.0, self.zoom * factor))

    def project(self, point, center, pixels_per_m=22.0):
        if len(point) != 3 or not all(math.isfinite(v) for v in point):
            raise ValueError("point must be finite XYZ")
        x, y, z = point
        yaw, tilt = math.radians(self.yaw_deg), math.radians(self.tilt_deg)
        horizontal = x * math.cos(yaw) - y * math.sin(yaw)
        depth = x * math.sin(yaw) + y * math.cos(yaw)
        scale = pixels_per_m * self.zoom
        return (center[0] + horizontal * scale,
                center[1] + depth * math.sin(tilt) * scale - z * math.cos(tilt) * scale)

    def unproject_ground(self, pixel, center, z=0.0, pixels_per_m=22.0):
        if (len(pixel) != 2 or len(center) != 2 or
                not all(math.isfinite(v) for v in (*pixel, *center, z, pixels_per_m)) or
                pixels_per_m <= 0):
            raise ValueError("projection values must be finite")
        yaw, tilt = math.radians(self.yaw_deg), math.radians(self.tilt_deg)
        scale = pixels_per_m * self.zoom
        horizontal = (pixel[0] - center[0]) / scale
        depth = ((pixel[1] - center[1]) / scale + z * math.cos(tilt)) / math.sin(tilt)
        return (horizontal * math.cos(yaw) + depth * math.sin(yaw),
                -horizontal * math.sin(yaw) + depth * math.cos(yaw))


class WaypointEditor:
    def __init__(self):
        self.points = []

    @staticmethod
    def _validated(point):
        if len(point) != 3:
            raise ValueError("waypoint needs XYZ coordinates")
        values = tuple(float(value) for value in point)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("waypoint must be finite")
        if max(abs(values[0]), abs(values[1])) > 1000 or not .3 <= values[2] <= 30:
            raise ValueError("waypoint outside simulated bounds")
        return values

    def add(self, point):
        self.points.append(self._validated(point))
        return len(self.points) - 1

    def replace(self, index, point):
        if not 0 <= index < len(self.points):
            raise IndexError("waypoint index out of range")
        self.points[index] = self._validated(point)

    def delete(self, index):
        if not 0 <= index < len(self.points):
            raise IndexError("waypoint index out of range")
        return self.points.pop(index)

    def move(self, index, offset):
        other = index + offset
        if not 0 <= index < len(self.points) or not 0 <= other < len(self.points):
            raise IndexError("waypoint cannot move outside route")
        self.points[index], self.points[other] = self.points[other], self.points[index]
        return other
