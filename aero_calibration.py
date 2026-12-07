"""Local checkerboard calibration helpers for recorded or explicitly selected cameras.

Calibration intrinsics are metric only in the checkerboard plane (whose square size
is supplied by the operator). Monocular visual odometry still has no absolute scene
scale without an independent distance/reference.
"""

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import tempfile

import cv2
import numpy as np


@dataclass(frozen=True)
class CalibrationViewQuality:
    found: bool
    corner_count: int
    expected_corners: int
    image_size: tuple[int, int]
    coverage: float | None
    sharpness: float
    reason: str = ""


@dataclass(frozen=True, eq=False)
class CameraParameters:
    camera_id: str
    image_size: tuple[int, int]
    intrinsic: np.ndarray
    distortion: np.ndarray
    reprojection_error_px: float
    view_count: int
    scale_metric: bool = False
    scale_note: str = "Monocular scene displacement remains relative; no absolute scale is inferred."

    def __post_init__(self):
        if not isinstance(self.camera_id, str) or not self.camera_id.strip():
            raise ValueError("camera identifier must be nonempty")
        size = tuple(int(value) for value in self.image_size)
        if len(size) != 2 or min(size) <= 0:
            raise ValueError("camera image size must be positive")
        matrix = np.asarray(self.intrinsic, dtype=np.float64)
        distortion = np.asarray(self.distortion, dtype=np.float64).reshape(-1, 1)
        if matrix.shape != (3, 3) or not np.isfinite(matrix).all() or matrix[0, 0] <= 0 or matrix[1, 1] <= 0:
            raise ValueError("camera intrinsic matrix is invalid")
        if distortion.size < 4 or not np.isfinite(distortion).all():
            raise ValueError("camera distortion coefficients are invalid")
        if not math.isfinite(self.reprojection_error_px) or self.reprojection_error_px < 0:
            raise ValueError("reprojection error is invalid")
        if self.view_count < 3:
            raise ValueError("at least three calibration views are required")
        object.__setattr__(self, "camera_id", self.camera_id.strip())
        object.__setattr__(self, "image_size", size)
        object.__setattr__(self, "intrinsic", matrix)
        object.__setattr__(self, "distortion", distortion)

    def __eq__(self, other):
        return (isinstance(other, CameraParameters)
                and self.camera_id == other.camera_id
                and self.image_size == other.image_size
                and np.array_equal(self.intrinsic, other.intrinsic)
                and np.array_equal(self.distortion, other.distortion)
                and self.reprojection_error_px == other.reprojection_error_px
                and self.view_count == other.view_count
                and self.scale_metric == other.scale_metric
                and self.scale_note == other.scale_note)


class CalibrationAssistant:
    """Generate printable boards, score views, calibrate, and persist per-camera data."""

    SCHEMA_VERSION = 1

    def __init__(self, inner_corners=(9, 6), square_mm=25.0):
        if len(inner_corners) != 2 or min(inner_corners) < 2:
            raise ValueError("checkerboard needs at least two inner corners per side")
        if not math.isfinite(square_mm) or square_mm <= 0:
            raise ValueError("checkerboard square size must be positive")
        self.inner_corners = tuple(int(n) for n in inner_corners)
        self.square_mm = float(square_mm)

    def checkerboard_svg(self):
        """Return a 300-DPI-style vector checkerboard with physical page dimensions."""
        columns, rows = self.inner_corners
        squares_x, squares_y = columns + 1, rows + 1
        width_mm, height_mm = squares_x * self.square_mm, squares_y * self.square_mm
        unit = 4  # 4 SVG units per mm; vector output remains resolution independent.
        width, height = round(width_mm * unit), round(height_mm * unit)
        squares = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="white"/>']
        side = self.square_mm * unit
        for y in range(squares_y):
            for x in range(squares_x):
                if (x + y) % 2 == 0:
                    squares.append(f'<rect x="{x * side:g}" y="{y * side:g}" '
                                   f'width="{side:g}" height="{side:g}" fill="black"/>')
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm:g}mm" '
                f'height="{height_mm:g}mm" viewBox="0 0 {width} {height}">'
                + ''.join(squares) + '</svg>\n')

    def save_checkerboard(self, path):
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(self.checkerboard_svg(), encoding="utf-8")
        return destination

    @staticmethod
    def _gray(frame):
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            raise ValueError("calibration frame is empty")
        if frame.ndim == 2:
            return frame
        if frame.ndim == 3 and frame.shape[2] in (3, 4):
            return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY if frame.shape[2] == 4 else cv2.COLOR_BGR2GRAY)
        raise ValueError("calibration frame must be grayscale, BGR, or BGRA")

    def _find_corners(self, gray):
        flags = getattr(cv2, "CALIB_CB_EXHAUSTIVE", 0) | getattr(cv2, "CALIB_CB_ACCURACY", 0)
        found, corners = cv2.findChessboardCornersSB(gray, self.inner_corners, flags=flags)
        if not found:
            found, corners = cv2.findChessboardCorners(gray, self.inner_corners,
                                                         cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE)
            if found and corners is not None:
                corners = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1),
                                           (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, .001))
        return found, corners

    def inspect_frame(self, frame):
        gray = self._gray(frame)
        height, width = gray.shape[:2]
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        found, corners = self._find_corners(gray)
        expected = self.inner_corners[0] * self.inner_corners[1]
        coverage = None
        count = 0
        reason = "checkerboard_not_found"
        if found and corners is not None:
            count = len(corners)
            xs, ys = corners.reshape(-1, 2).T
            coverage = float(((xs.max() - xs.min()) * (ys.max() - ys.min())) / (width * height))
            reason = "" if count == expected else "incomplete_corner_set"
        return CalibrationViewQuality(bool(found), count, expected, (width, height), coverage, sharpness, reason)

    def calibrate(self, camera_id, frames):
        if not camera_id or not str(camera_id).strip():
            raise ValueError("camera identifier must be nonempty")
        if len(frames) < 3:
            raise ValueError("at least three calibration views are required")
        object_template = np.zeros((self.inner_corners[0] * self.inner_corners[1], 3), np.float32)
        object_template[:, :2] = np.mgrid[0:self.inner_corners[0], 0:self.inner_corners[1]].T.reshape(-1, 2)
        object_template[:, :2] *= self.square_mm
        image_points, object_points, used_frames = [], [], []
        image_size = None
        for frame in frames:
            gray = self._gray(frame)
            current_size = (gray.shape[1], gray.shape[0])
            if image_size is None:
                image_size = current_size
            elif image_size != current_size:
                raise ValueError("all calibration views must have the same image size")
            found, corners = self._find_corners(gray)
            if found and corners is not None and len(corners) == len(object_template):
                image_points.append(corners.astype(np.float32))
                object_points.append(object_template.copy())
                used_frames.append(gray)
        if len(object_points) < 3:
            raise ValueError(f"at least three valid checkerboard views required; found {len(object_points)}")
        rms, matrix, distortion, rotations, translations = cv2.calibrateCamera(
            object_points, image_points, image_size, None, None)
        errors = []
        for obj, img, rotation, translation in zip(object_points, image_points, rotations, translations):
            projected, _ = cv2.projectPoints(obj, rotation, translation, matrix, distortion)
            errors.append(float(np.sqrt(np.mean(np.sum((img.reshape(-1, 2) - projected.reshape(-1, 2)) ** 2, axis=1)))))
        mean_error = float(np.mean(errors))
        if not np.isfinite(rms) or not np.isfinite(matrix).all() or not np.isfinite(mean_error):
            raise ValueError("calibration returned invalid estimates")
        return CameraParameters(str(camera_id), image_size, matrix, distortion, mean_error, len(object_points))

    @staticmethod
    def save(path, parameters):
        if not isinstance(parameters, CameraParameters):
            raise TypeError("parameters must be CameraParameters")
        destination = Path(path)
        existing = {"schema_version": CalibrationAssistant.SCHEMA_VERSION, "cameras": {}}
        if destination.exists():
            try:
                existing = json.loads(destination.read_text(encoding="utf-8"))
                if existing.get("schema_version") != CalibrationAssistant.SCHEMA_VERSION:
                    raise ValueError("unsupported calibration store schema")
                if not isinstance(existing.get("cameras"), dict):
                    raise ValueError("invalid calibration store")
            except (json.JSONDecodeError, OSError) as error:
                raise ValueError("cannot read calibration store") from error
        existing["cameras"][parameters.camera_id] = {
            "image_size": list(parameters.image_size),
            "intrinsic": parameters.intrinsic.tolist(),
            "distortion": parameters.distortion.reshape(-1).tolist(),
            "reprojection_error_px": parameters.reprojection_error_px,
            "view_count": parameters.view_count,
            "scale_metric": False,
            "scale_note": parameters.scale_note,
        }
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=destination.name + ".", suffix=".tmp", dir=destination.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(existing, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def load(path, camera_id):
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            raise ValueError("cannot read calibration store") from error
        if payload.get("schema_version") != CalibrationAssistant.SCHEMA_VERSION:
            raise ValueError("unsupported calibration store schema")
        try:
            item = payload["cameras"][camera_id]
            if item.get("scale_metric") is not False:
                raise ValueError("stored calibration cannot claim monocular scene scale")
            return CameraParameters(camera_id, tuple(item["image_size"]), np.array(item["intrinsic"]),
                                    np.array(item["distortion"]), float(item["reprojection_error_px"]),
                                    int(item["view_count"]), False, item["scale_note"])
        except KeyError as error:
            raise KeyError(f"no calibration for camera {camera_id!r}") from error
