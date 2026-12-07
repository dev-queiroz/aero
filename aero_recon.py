"""Experimental calibrated two-view triangulation for offline image points."""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Reconstruction:
    points: np.ndarray
    reprojection_errors_px: tuple[float, ...]


def reconstruct_points(points_left, points_right, projection_left, projection_right,
                       max_reprojection_error_px=2.0):
    """Triangulate corresponding pixels in the left-camera coordinate frame.

    Projection matrices must be calibrated 3x4 matrices for the same rectified stereo
    pair. This utility does not estimate camera calibration, feature matches, or scale.
    """
    left = np.asarray(points_left, dtype=np.float64)
    right = np.asarray(points_right, dtype=np.float64)
    p_left = np.asarray(projection_left, dtype=np.float64)
    p_right = np.asarray(projection_right, dtype=np.float64)
    if left.ndim != 2 or left.shape[1:] != (2,) or right.ndim != 2 or right.shape[1:] != (2,):
        raise ValueError("image observations must have shape Nx2")
    if len(left) == 0 or len(left) != len(right):
        raise ValueError("both views must contain the same number of points")
    if p_left.shape != (3, 4) or p_right.shape != (3, 4):
        raise ValueError("projection matrices must have shape 3x4")
    if not all(np.isfinite(value).all() for value in (left, right, p_left, p_right)):
        raise ValueError("observations and projections must be finite")
    if max_reprojection_error_px <= 0 or not np.isfinite(max_reprojection_error_px):
        raise ValueError("maximum reprojection error must be positive and finite")

    homogeneous = cv2.triangulatePoints(p_left, p_right, left.T, right.T)
    scale = homogeneous[3]
    if np.any(np.abs(scale) < 1e-12):
        raise ValueError("triangulation produced points at infinity")
    points = (homogeneous[:3] / scale).T
    points_h = np.column_stack((points, np.ones(len(points))))
    errors = []
    for observed, projection in ((left, p_left), (right, p_right)):
        projected_h = (projection @ points_h.T).T
        if np.any(projected_h[:, 2] <= 0):
            raise ValueError("triangulated point is behind a camera")
        projected = projected_h[:, :2] / projected_h[:, 2:3]
        errors.extend(np.linalg.norm(projected - observed, axis=1).tolist())
    per_point = tuple(max(errors[i], errors[i + len(points)]) for i in range(len(points)))
    if max(per_point) > max_reprojection_error_px:
        raise ValueError("reprojection error exceeds configured limit")
    return Reconstruction(points, per_point)
