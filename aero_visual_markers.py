"""OpenCV ArUco/AprilTag-family markers for experimental metric references."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from aero_visual_odometry import CameraCalibration


_DICTIONARIES = {
    "ARUCO_4X4_50": "DICT_4X4_50",
    "ARUCO_5X5_100": "DICT_5X5_100",
    "APRILTAG_16H5": "DICT_APRILTAG_16h5",
    "APRILTAG_25H9": "DICT_APRILTAG_25h9",
    "APRILTAG_36H10": "DICT_APRILTAG_36h10",
    "APRILTAG_36H11": "DICT_APRILTAG_36h11",
}


@dataclass(frozen=True)
class MarkerObservation:
    marker_id: int
    center_px: tuple[float, float]
    camera_distance_m: float | None
    height_over_marker_m: float | None
    scale_metric: bool
    is_landing_pad: bool
    corners_px: tuple[tuple[float, float], ...]
    family: str


class VisualMarkerDetector:
    def __init__(self, calibration: CameraCalibration | None = None, marker_size_m=None,
                 dictionary="APRILTAG_36H11", landing_pad_ids=()):
        if not hasattr(cv2, "aruco"):
            raise RuntimeError("this OpenCV build does not include aruco/AprilTag markers")
        if dictionary not in _DICTIONARIES:
            raise ValueError("unsupported ArUco or AprilTag dictionary")
        if marker_size_m is not None and marker_size_m <= 0:
            raise ValueError("known marker size must be positive")
        self.calibration = calibration
        self.marker_size_m = marker_size_m
        self.dictionary_name = dictionary
        self.landing_pad_ids = frozenset(int(item) for item in landing_pad_ids)
        code = getattr(cv2.aruco, _DICTIONARIES[dictionary], None)
        if code is None:
            raise RuntimeError(f"OpenCV does not provide {dictionary}")
        self.dictionary = cv2.aruco.getPredefinedDictionary(code)
        self.parameters = cv2.aruco.DetectorParameters()
        self.detector = cv2.aruco.ArucoDetector(self.dictionary, self.parameters)

    def detect(self, frame):
        if not isinstance(frame, np.ndarray) or not frame.size:
            raise ValueError("marker image is empty")
        gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = self.detector.detectMarkers(gray)
        if ids is None:
            return ()
        height, width = gray.shape
        can_solve_pose = self.calibration is not None and self.marker_size_m is not None
        if can_solve_pose and self.calibration.image_size != (width, height):
            raise ValueError("frame size differs from marker camera calibration")
        observations = []
        size = float(self.marker_size_m or 0)
        half = size / 2
        object_points = np.array([[-half, half, 0], [half, half, 0],
                                  [half, -half, 0], [-half, -half, 0]], np.float32)
        for image_corners, marker_id in zip(corners, ids.ravel()):
            quad = image_corners.reshape(4, 2).astype(np.float64)
            center = tuple(float(item) for item in quad.mean(axis=0))
            distance = height_m = None
            if can_solve_pose:
                ok, rvec, tvec = cv2.solvePnP(object_points, quad, self.calibration.intrinsic,
                                               self.calibration.distortion,
                                               flags=cv2.SOLVEPNP_IPPE_SQUARE)
                if ok and np.isfinite(tvec).all():
                    distance = float(np.linalg.norm(tvec))
                    # Vertical height is only asserted when marker normal is nearly optical-axis aligned.
                    rotation, _ = cv2.Rodrigues(rvec)
                    normal = rotation[:, 2]
                    if abs(float(normal[2])) >= .95:
                        height_m = float(abs(tvec.reshape(3)[2]))
            observations.append(MarkerObservation(
                int(marker_id), center, distance, height_m,
                bool(distance is not None), int(marker_id) in self.landing_pad_ids,
                tuple(tuple(float(coord) for coord in point) for point in quad),
                self.dictionary_name))
        return tuple(observations)

    def recognize_landing_pad(self, frame):
        return tuple(item for item in self.detect(frame) if item.is_landing_pad)
