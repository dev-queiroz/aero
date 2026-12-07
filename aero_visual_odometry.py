"""Experimental ORB/RANSAC monocular visual odometry for recorded image pairs."""

from dataclasses import dataclass

import cv2
import numpy as np
from aero_vo_methods import estimate_adaptive


@dataclass(frozen=True)
class CameraCalibration:
    intrinsic: np.ndarray
    distortion: np.ndarray
    image_size: tuple[int, int]

    def __post_init__(self):
        matrix = np.asarray(self.intrinsic, dtype=np.float64)
        distortion = np.asarray(self.distortion, dtype=np.float64)
        if matrix.shape != (3, 3) or not np.isfinite(matrix).all() or matrix[0, 0] <= 0 or matrix[1, 1] <= 0:
            raise ValueError("camera intrinsic matrix is invalid")
        if distortion.size < 4 or not np.isfinite(distortion).all():
            raise ValueError("camera distortion coefficients are invalid")
        if len(self.image_size) != 2 or min(self.image_size) <= 0:
            raise ValueError("image size is invalid")
        object.__setattr__(self, "intrinsic", matrix)
        object.__setattr__(self, "distortion", distortion.reshape(-1, 1))

    @classmethod
    def calibrate(cls, object_points, image_points, image_size):
        if len(object_points) < 3 or len(object_points) != len(image_points):
            raise ValueError("at least three paired calibration views are required")
        rms, matrix, distortion, _, _ = cv2.calibrateCamera(
            [np.asarray(item, np.float32) for item in object_points],
            [np.asarray(item, np.float32) for item in image_points], image_size, None, None)
        if not np.isfinite(rms) or not np.isfinite(matrix).all():
            raise ValueError("calibration returned invalid estimates")
        return cls(matrix, distortion, tuple(image_size)), float(rms)

    def undistort(self, frame):
        height, width = frame.shape[:2]
        if (width, height) != tuple(self.image_size):
            raise ValueError("frame size differs from calibrated image size")
        return cv2.undistort(frame, self.intrinsic, self.distortion)


@dataclass(frozen=True)
class FlowEstimate:
    valid: bool
    displacement_px: tuple[float, float]
    confidence: float
    tracks: int
    inliers: int


@dataclass(frozen=True)
class MotionEstimate:
    valid: bool
    rotation_rvec: tuple[float, float, float]
    translation_direction: tuple[float, float, float]
    inliers: int
    matches: int
    confidence: float
    scale_metric: bool = False
    source: str = "RECORDED"
    reason: str = ""
    method: str = "orb"
    geometry: str = "essential"
    spatial_coverage: float = 0.0
    parallax_px: float = 0.0
    latency_ms: float = 0.0


class VisualOdometry:
    def __init__(self, calibration, min_inliers=12, method="adaptive"):
        if method not in ("adaptive", "orb"):
            raise ValueError("VO method must be adaptive or orb")
        self.calibration = calibration
        self.min_inliers = min_inliers
        self.method = method
        self.orb = cv2.ORB_create(nfeatures=1400, scaleFactor=1.2, nlevels=8)
        self.matcher = cv2.BFMatcher(cv2.NORM_HAMMING)

    @staticmethod
    def _gray(frame):
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            raise ValueError("frame is empty")
        return frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    def optical_flow(self, previous, current):
        old, new = self._gray(previous), self._gray(current)
        if old.shape != new.shape:
            raise ValueError("frame sizes differ")
        if not np.allclose(self.calibration.distortion, 0):
            old = self.calibration.undistort(old)
            new = self.calibration.undistort(new)
        points = cv2.goodFeaturesToTrack(old, 300, 0.01, 8)
        if points is None or len(points) < 8:
            return FlowEstimate(False, (0.0, 0.0), 0.0, 0, 0)
        moved, status, _ = cv2.calcOpticalFlowPyrLK(old, new, points, None)
        if moved is None or status is None:
            return FlowEstimate(False, (0.0, 0.0), 0.0, len(points), 0)
        returned, returned_status, _ = cv2.calcOpticalFlowPyrLK(new, old, moved, None)
        if returned is None or returned_status is None:
            return FlowEstimate(False, (0.0, 0.0), 0.0, len(points), 0)
        round_trip = np.linalg.norm(points.reshape(-1, 2) - returned.reshape(-1, 2), axis=1)
        mask = ((status.ravel() == 1) & (returned_status.ravel() == 1) &
                np.isfinite(round_trip) & (round_trip <= 1.5))
        source, target = points[mask], moved[mask]
        if len(source) < 8:
            return FlowEstimate(False, (0.0, 0.0), len(source) / 300, len(points), len(source))
        transform, inlier_mask = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC,
                                                              ransacReprojThreshold=2.0)
        if transform is None or inlier_mask is None:
            return FlowEstimate(False, (0.0, 0.0), 0.0, len(points), 0)
        inliers = int(inlier_mask.sum())
        confidence = min(1.0, inliers / 30) * (inliers / max(1, len(source)))
        return FlowEstimate(inliers >= 8, (float(transform[0, 2]), float(transform[1, 2])),
                            confidence, len(source), inliers)

    def estimate(self, previous, current, source="RECORDED", frame_interval_s=1 / 22):
        if source not in ("RECORDED", "SIMULATED"):
            raise ValueError("visual odometry accepts simulated or recorded frames only")
        old, new = self._gray(previous), self._gray(current)
        if old.shape != new.shape:
            raise ValueError("frame sizes differ")
        if not np.allclose(self.calibration.distortion, 0):
            old = self.calibration.undistort(old)
            new = self.calibration.undistort(new)
        if self.method == "adaptive":
            started = cv2.getTickCount()
            estimate = estimate_adaptive(old, new, self.calibration,
                                         frame_interval_s=frame_interval_s)
            adaptive_latency_ms = (cv2.getTickCount() - started) * 1000 / cv2.getTickFrequency()
            confidence = float(min(1., estimate.inlier_ratio * estimate.spatial_coverage))
            valid = estimate.accepted and estimate.translation_valid
            reason = estimate.reason or ("" if valid else "translation_unobservable")
            rotation = estimate.rotation_rvec or (0., 0., 0.)
            direction = estimate.translation_direction or (0., 0., 0.)
            return MotionEstimate(valid, rotation, direction, estimate.inliers,
                                  estimate.matches, confidence, False, source, reason,
                                  estimate.method, estimate.geometry,
                                  estimate.spatial_coverage, estimate.median_parallax_px,
                                  adaptive_latency_ms)
        key_a, desc_a = self.orb.detectAndCompute(old, None)
        key_b, desc_b = self.orb.detectAndCompute(new, None)
        if desc_a is None or desc_b is None:
            return self._invalid("insufficient_features", source=source)
        pairs = self.matcher.knnMatch(desc_a, desc_b, k=2)
        matches = [pair[0] for pair in pairs if len(pair) == 2 and
                   pair[0].distance < 0.75 * pair[1].distance]
        if len(matches) < self.min_inliers:
            return self._invalid("insufficient_matches", len(matches), source)
        points_a = np.float64([key_a[item.queryIdx].pt for item in matches])
        points_b = np.float64([key_b[item.trainIdx].pt for item in matches])
        try:
            essential, mask = cv2.findEssentialMat(points_a, points_b, self.calibration.intrinsic,
                                                   method=cv2.RANSAC, prob=0.999, threshold=1.0)
            if essential is None or mask is None:
                return self._invalid("ransac_failed", len(matches), source)
            _, rotation, translation, pose_mask = cv2.recoverPose(
                essential[:3, :3], points_a, points_b, self.calibration.intrinsic, mask=mask)
        except cv2.error:
            return self._invalid("pose_recovery_failed", len(matches), source)
        inliers = int(pose_mask.sum())
        confidence = min(1.0, inliers / 40) * inliers / max(1, len(matches))
        valid = inliers >= self.min_inliers and confidence >= 0.15
        rotation_rvec, _ = cv2.Rodrigues(rotation)
        direction = translation.reshape(3)
        direction /= max(1e-12, np.linalg.norm(direction))
        return MotionEstimate(valid, tuple(float(v) for v in rotation_rvec.ravel()),
                              tuple(float(v) for v in direction), inliers, len(matches),
                              float(confidence), False, source=source,
                              reason="" if valid else "low_confidence")

    @staticmethod
    def _invalid(reason, matches=0, source="RECORDED"):
        return MotionEstimate(False, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 0,
                              matches, 0.0, False, source=source, reason=reason)
