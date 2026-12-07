"""Incremental experimental monocular mapping; map units remain arbitrary."""

from __future__ import annotations

import csv
import json
import math
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class MappingSample:
    frame_index: int
    timestamp_s: float
    pose: tuple[float, float, float]
    confidence: float
    source: str
    keyframe: bool
    reference_available: bool
    reference_recovered: bool = False
    relocalized_to: int | None = None
    drift_correction: tuple[float, float, float] = (0.0, 0.0, 0.0)
    reason: str = ""


@dataclass(frozen=True)
class BottomDisplacement:
    dx_m: float | None
    dy_m: float | None
    scale_metric: bool
    displacement_px: tuple[float, float]
    reason: str = ""
    rotation_compensated: bool = False


@dataclass(frozen=True)
class TriangulationResult:
    valid: bool
    points: np.ndarray
    inliers: int
    scale_metric: bool = False
    reason: str = ""


class RelocalizationConfirmer:
    """Confirm one place candidate in at least 2 of the most recent 3 frames."""

    def __init__(self, window=3, required=2):
        if window < 1 or required < 1 or required > window:
            raise ValueError("confirmation count must fit its positive window")
        self.window, self.required = window, required
        self.history = deque(maxlen=window)

    def observe(self, candidate_id):
        self.history.append(candidate_id)
        if candidate_id is None:
            return False
        return sum(item == candidate_id for item in self.history) >= self.required


class IncrementalVisualMapper:
    """Integrate relative camera motion, keyframes and tentative visual relocalization.

    Each recoverPose translation is unit length; ``relative_step_units`` gives it
    a visualization-only arbitrary size. It must not be interpreted as meters.
    A visual place match can snap the map estimate to a stored keyframe, so loop
    closure is explicitly experimental and may introduce false corrections.
    """

    def __init__(self, odometry, *, keyframe_distance=0.75, relative_step_units=1.0,
                 place_min_inliers=20, place_min_frame_gap=10, max_keyframes=1000):
        if keyframe_distance <= 0 or relative_step_units <= 0:
            raise ValueError("keyframe threshold and relative step size must be positive")
        if not isinstance(max_keyframes, int) or max_keyframes < 2:
            raise ValueError("at least two keyframes must be retained")
        self.odometry = odometry
        self.keyframe_distance = float(keyframe_distance)
        self.relative_step_units = float(relative_step_units)
        self.place_min_inliers = int(place_min_inliers)
        self.place_min_frame_gap = int(place_min_frame_gap)
        self.max_keyframes = max_keyframes
        self.orb = cv2.ORB_create(nfeatures=1000)
        self.matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
        self.trajectory: list[MappingSample] = []
        self.keyframes: list[dict] = []
        self._previous = None
        self._last_timestamp = -math.inf
        self._last_keyframe_pose = (0.0, 0.0, 0.0)
        self._reference_lost = False
        self._place_confirmation = RelocalizationConfirmer()
        self.pose = np.zeros(3, dtype=np.float64)
        self.rotation_world_camera = np.eye(3, dtype=np.float64)
        self.source = None

    @property
    def scale_metric(self):
        return False

    @staticmethod
    def _gray(frame):
        if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or
                frame.ndim not in (2, 3) or frame.size == 0):
            raise ValueError("mapping frame must be a non-empty uint8 image")
        return frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    def _place_match(self, frame_index, descriptors):
        if descriptors is None or not self.keyframes:
            return None
        candidates = []
        for item in self.keyframes:
            if item["descriptors"] is None:
                continue
            if frame_index - item["frame_index"] < self.place_min_frame_gap:
                continue
            pairs = self.matcher.knnMatch(item["descriptors"], descriptors, k=2)
            matches = [first for pair in pairs if len(pair) == 2
                       for first, second in [pair] if first.distance < .72 * second.distance]
            if len(matches) < self.place_min_inliers:
                continue
            old_points = np.float32([item["keypoints"][match.queryIdx].pt for match in matches])
            new_points = np.float32([self._current_keypoints[match.trainIdx].pt for match in matches])
            _, inlier_mask = cv2.findHomography(old_points, new_points, cv2.RANSAC, 3.0)
            inliers = int(inlier_mask.sum()) if inlier_mask is not None else 0
            if (inliers >= self.place_min_inliers and
                    inliers / max(1, len(matches)) >= .55):
                candidates.append((inliers, item))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if not candidates:
            return None
        # Repeated indoor textures often match several keyframes equally well;
        # ambiguous retrieval is rejected instead of snapping the map arbitrarily.
        if len(candidates) > 1 and candidates[0][0] < candidates[1][0] * 1.15:
            return None
        return candidates[0][1]

    def process(self, frame, timestamp_s, source="RECORDED"):
        if source not in ("RECORDED", "SIMULATED"):
            raise ValueError("visual mapping accepts simulated or recorded frames only")
        if not math.isfinite(timestamp_s) or timestamp_s <= self._last_timestamp:
            raise ValueError("mapping timestamps must be finite and strictly increasing")
        gray = self._gray(frame)
        if self._previous is not None and gray.shape != self._previous.shape:
            raise ValueError("mapping frame dimensions changed; start a new map")
        self.source = source if self.source is None else self.source
        if source != self.source:
            raise ValueError("one visual map cannot mix media sources")
        frame_index = len(self.trajectory)
        keypoints, descriptors = self.orb.detectAndCompute(gray, None)
        self._current_keypoints = keypoints or []
        if self._previous is None:
            self._store_keyframe(frame_index, timestamp_s, self.pose, gray, self._current_keypoints,
                                 descriptors, 1.0)
            sample = MappingSample(frame_index, timestamp_s, tuple(self.pose), 1.0, source,
                                   True, True)
        else:
            estimate = self.odometry.estimate(self._previous, gray, source=source,
                                              frame_interval_s=timestamp_s - self._last_timestamp)
            recovered = self._reference_lost and estimate.valid
            if not estimate.valid:
                self._reference_lost = True
                sample = MappingSample(frame_index, timestamp_s, tuple(self.pose), 0.0, source,
                                       False, False, reason=estimate.reason or "low_confidence")
            else:
                direction = np.asarray(estimate.translation_direction, dtype=np.float64)
                norm = float(np.linalg.norm(direction))
                if not np.isfinite(norm) or norm < 1e-8:
                    self._reference_lost = True
                    sample = MappingSample(frame_index, timestamp_s, tuple(self.pose), 0.0, source,
                                           False, False, reason="invalid_translation_direction")
                else:
                    direction /= norm
                    rotation, _ = cv2.Rodrigues(np.asarray(estimate.rotation_rvec, dtype=np.float64))
                    # recoverPose describes x_new = R*x_old + t; camera-center
                    # movement is -R.T*t, rotated into the current map frame.
                    world_delta = -self.rotation_world_camera @ rotation.T @ direction
                    self.pose += world_delta * self.relative_step_units
                    self.rotation_world_camera = self.rotation_world_camera @ rotation.T
                    candidate = self._place_match(frame_index, descriptors)
                    if not self._place_confirmation.observe(
                            candidate["frame_index"] if candidate is not None else None):
                        candidate = None
                    correction = np.zeros(3, dtype=np.float64)
                    relocalized_to = None
                    if candidate is not None:
                        relocalized_to = candidate["frame_index"]
                        correction = np.asarray(candidate["pose"]) - self.pose
                        self.pose += correction
                    keyframe = bool(np.linalg.norm(self.pose - self._last_keyframe_pose) >=
                                    self.keyframe_distance or candidate is not None)
                    if keyframe:
                        self._store_keyframe(frame_index, timestamp_s, self.pose, gray,
                                             self._current_keypoints, descriptors, estimate.confidence)
                    self._reference_lost = False
                    sample = MappingSample(frame_index, timestamp_s, tuple(float(v) for v in self.pose),
                                           float(estimate.confidence), source, keyframe, True,
                                           reference_recovered=recovered,
                                           relocalized_to=relocalized_to,
                                           drift_correction=tuple(float(v) for v in correction),
                                           reason="loop_closure_snapped" if candidate is not None else "")
        self._previous = gray.copy()
        self._last_timestamp = float(timestamp_s)
        self.trajectory.append(sample)
        return sample

    def _store_keyframe(self, frame_index, timestamp_s, pose, gray, keypoints, descriptors, confidence):
        if descriptors is None or len(keypoints) < 4:
            descriptors = None
        else:
            descriptors = descriptors.copy()
        if len(self.keyframes) >= self.max_keyframes:
            # Keep both map coverage and bounded descriptor memory on long videos.
            self.keyframes = self.keyframes[::2]
        self.keyframes.append({"frame_index": frame_index, "timestamp_s": timestamp_s,
                               "pose": tuple(float(v) for v in pose),
                               "keypoints": keypoints, "descriptors": descriptors,
                               "confidence": float(confidence)})
        self._last_keyframe_pose = tuple(float(v) for v in pose)

    def export_dict(self):
        return {"schema": "aero-visual-map-v1", "source": self.source or "RECORDED",
                "map_coordinates": "local relative arbitrary units",
                "scale": "unknown", "scale_metric": False,
                "absolute_position": False,
                "trajectory": [{"frame_index": item.frame_index,
                                "timestamp_s": item.timestamp_s,
                                "pose": list(item.pose), "confidence": item.confidence,
                                "keyframe": item.keyframe,
                                "reference_available": item.reference_available,
                                "reference_recovered": item.reference_recovered,
                                "relocalized_to": item.relocalized_to,
                                "drift_correction": list(item.drift_correction),
                                "reason": item.reason, "source": item.source}
                               for item in self.trajectory],
                "keyframes": [item["frame_index"] for item in self.keyframes]}

    def export(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.export_dict(), indent=2) + "\n", encoding="utf-8")
        return path

    def export_csv(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(("frame_index", "timestamp_s", "x_relative", "y_relative",
                             "z_relative", "confidence", "keyframe", "reference_available",
                             "reference_recovered", "source"))
            for item in self.trajectory:
                writer.writerow((item.frame_index, item.timestamp_s, *item.pose, item.confidence,
                                 item.keyframe, item.reference_available,
                                 item.reference_recovered, item.source))
        return path


def bottom_camera_displacement(displacement_px, *, fx, fy, height_m=None,
                              rotation_rvec=None, point_px=None, principal_point=None):
    """Convert planar nadir flow, optionally removing observed rotation flow."""
    dx, dy = map(float, displacement_px)
    if not all(math.isfinite(value) and value > 0 for value in (fx, fy)):
        raise ValueError("camera focal lengths must be finite and positive")
    if not math.isfinite(dx) or not math.isfinite(dy):
        raise ValueError("pixel displacement must be finite")
    rotation_compensated = False
    if rotation_rvec is not None:
        vector = np.asarray(rotation_rvec, dtype=np.float64).reshape(3)
        center = np.asarray(principal_point if principal_point is not None else (0., 0.),
                            dtype=np.float64).reshape(2)
        point = np.asarray(point_px if point_px is not None else center, dtype=np.float64).reshape(2)
        if not np.isfinite(vector).all() or not np.isfinite(center).all() or not np.isfinite(point).all():
            raise ValueError("rotation and image coordinates must be finite")
        intrinsic = np.array([[fx, 0., center[0]], [0., fy, center[1]], [0., 0., 1.]])
        rotation, _ = cv2.Rodrigues(vector)
        ray = np.linalg.inv(intrinsic) @ np.array([point[0], point[1], 1.])
        projected = intrinsic @ (rotation @ ray)
        rotated_point = projected[:2] / max(abs(projected[2]), 1e-12)
        dx -= float(rotated_point[0] - point[0])
        dy -= float(rotated_point[1] - point[1])
        rotation_compensated = True
    if height_m is None:
        return BottomDisplacement(None, None, False, (dx, dy), "height_reference_required",
                                  rotation_compensated)
    if not math.isfinite(height_m) or height_m <= 0:
        raise ValueError("known camera height must be positive")
    # Static ground moves opposite to the camera: d_ground = -height * d_pixel / focal.
    return BottomDisplacement(-height_m * dx / fx, -height_m * dy / fy, True,
                              (dx, dy), "planar_ground_and_nadir_camera_assumed",
                              rotation_compensated)


def triangulate_relative(points_a, points_b, intrinsic, min_points=12):
    """Triangulate an image pair at unit baseline; output has no metric scale."""
    points_a = np.asarray(points_a, dtype=np.float64).reshape(-1, 2)
    points_b = np.asarray(points_b, dtype=np.float64).reshape(-1, 2)
    intrinsic = np.asarray(intrinsic, dtype=np.float64)
    if points_a.shape != points_b.shape or intrinsic.shape != (3, 3):
        raise ValueError("paired 2D points and 3x3 intrinsics are required")
    if len(points_a) < min_points:
        return TriangulationResult(False, np.empty((0, 3)), 0, reason="insufficient_points")
    if not np.isfinite(points_a).all() or not np.isfinite(points_b).all() or not np.isfinite(intrinsic).all():
        raise ValueError("triangulation inputs must be finite")
    try:
        essential, mask = cv2.findEssentialMat(points_a, points_b, intrinsic, method=cv2.RANSAC,
                                               prob=.999, threshold=1.0)
        if essential is None or mask is None:
            return TriangulationResult(False, np.empty((0, 3)), 0, reason="essential_matrix_failed")
        _, rotation, translation, pose_mask = cv2.recoverPose(
            essential[:3, :3], points_a, points_b, intrinsic, mask=mask)
        inliers = pose_mask.ravel().astype(bool)
        p1 = intrinsic @ np.hstack((np.eye(3), np.zeros((3, 1))))
        p2 = intrinsic @ np.hstack((rotation, translation))
        homogeneous = cv2.triangulatePoints(p1, p2, points_a[inliers].T, points_b[inliers].T)
        points = (homogeneous[:3] / homogeneous[3]).T
        positive = np.isfinite(points).all(axis=1) & (points[:, 2] > 0)
        points = points[positive]
    except cv2.error:
        return TriangulationResult(False, np.empty((0, 3)), 0, reason="triangulation_failed")
    valid = len(points) >= min_points
    return TriangulationResult(valid, points, int(inliers.sum()), False,
                               "" if valid else "insufficient_positive_depth_points")


class VisualAssistAdvisor:
    """Return display-only image-centering suggestions; it has no transport API."""

    def __init__(self, min_confidence=.55, max_correction_px=40):
        if not 0 <= min_confidence <= 1 or max_correction_px <= 0:
            raise ValueError("assist confidence and correction bound are invalid")
        self.min_confidence = min_confidence
        self.max_correction_px = max_correction_px

    def suggest(self, displacement_px, confidence):
        dx, dy = map(float, displacement_px)
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be between zero and one")
        if not math.isfinite(dx) or not math.isfinite(dy):
            raise ValueError("visual displacement must be finite")
        if confidence < self.min_confidence:
            return None
        correction = tuple(round(max(-self.max_correction_px,
                                     min(self.max_correction_px, -value)), 3)
                           for value in (dx, dy))
        return {"action": "suggest_only", "correction_px": correction,
                "confidence": float(confidence), "source": "VISUAL_ESTIMATE",
                "transmitted": False, "scale_metric": False}
