"""Quality-aware feature tracking and two-view model diagnostics.

All translations are directions/relative values. Homography alone does not
identify camera translation without plane geometry or an external scale.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class PairEstimate:
    accepted: bool
    method: str
    geometry: str
    matches: int
    inliers: int
    inlier_ratio: float
    spatial_coverage: float
    reprojection_rmse_px: float | None
    median_parallax_px: float
    blur_score: float
    rotation_rvec: tuple[float, float, float] | None
    translation_direction: tuple[float, float, float] | None
    rotation_valid: bool
    translation_valid: bool
    scale_metric: bool
    latency_ms: float
    reason: str
    selection_reason: str = "fixed_method"
    rotation_only: bool = False
    homography_singular_ratio: float | None = None
    required_parallax_px: float = 0.0
    rotation_projection_ratio: float = 1.0


def available_methods():
    methods = ["lk", "orb"]
    if hasattr(cv2, "AKAZE_create"):
        methods.append("akaze")
    if hasattr(cv2, "SIFT_create"):
        methods.append("sift")
    return tuple(methods)


def _gray(frame):
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or
            frame.ndim not in (2, 3) or frame.size == 0):
        raise ValueError("VO frames must be nonempty uint8 grayscale/BGR images")
    return frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def _features(method, old, new):
    if method == "lk":
        p1 = cv2.goodFeaturesToTrack(old, maxCorners=700, qualityLevel=.008,
                                     minDistance=6, blockSize=7)
        if p1 is None or len(p1) < 8:
            return np.empty((0, 2)), np.empty((0, 2))
        p2, forward, _ = cv2.calcOpticalFlowPyrLK(old, new, p1, None)
        if p2 is None or forward is None:
            return np.empty((0, 2)), np.empty((0, 2))
        back, backward, _ = cv2.calcOpticalFlowPyrLK(new, old, p2, None)
        if back is None or backward is None:
            return np.empty((0, 2)), np.empty((0, 2))
        start, end = p1.reshape(-1, 2), p2.reshape(-1, 2)
        roundtrip = np.linalg.norm(start - back.reshape(-1, 2), axis=1)
        valid = ((forward.ravel() == 1) & (backward.ravel() == 1) &
                 np.isfinite(roundtrip) & (roundtrip <= 1.5))
        return start[valid], end[valid]
    if method == "orb":
        extractor, norm, ratio = cv2.ORB_create(nfeatures=1600), cv2.NORM_HAMMING, .75
    elif method == "akaze" and hasattr(cv2, "AKAZE_create"):
        extractor, norm, ratio = cv2.AKAZE_create(), cv2.NORM_HAMMING, .8
    elif method == "sift" and hasattr(cv2, "SIFT_create"):
        extractor, norm, ratio = cv2.SIFT_create(nfeatures=1600), cv2.NORM_L2, .75
    else:
        raise ValueError(f"feature method is unavailable: {method}")
    kp1, desc1 = extractor.detectAndCompute(old, None)
    kp2, desc2 = extractor.detectAndCompute(new, None)
    if desc1 is None or desc2 is None:
        return np.empty((0, 2)), np.empty((0, 2))
    matches = cv2.BFMatcher(norm).knnMatch(desc1, desc2, k=2)
    good = [pair[0] for pair in matches if len(pair) == 2 and
            pair[0].distance < ratio * pair[1].distance]
    return (np.float64([kp1[item.queryIdx].pt for item in good]).reshape(-1, 2),
            np.float64([kp2[item.trainIdx].pt for item in good]).reshape(-1, 2))


def _coverage(points, image_shape):
    if len(points) == 0:
        return 0.0
    height, width = image_shape
    cells = set()
    for x, y in points:
        cells.add((min(3, max(0, int(4 * x / width))),
                   min(2, max(0, int(3 * y / height)))))
    return len(cells) / 12


def _rotation_homography(points1, points2, intrinsic, image_shape, max_ratio=1.05):
    """Detect a homography consistent with camera rotation alone (no translation)."""
    try:
        homography, mask = cv2.findHomography(points1, points2, cv2.RANSAC, 2.5,
                                              maxIters=2000, confidence=.999)
    except cv2.error:
        return None
    if homography is None or mask is None:
        return None
    inliers = mask.ravel().astype(bool)
    count = int(inliers.sum())
    ratio = count / max(1, len(points1))
    coverage = _coverage(points1[inliers], image_shape)
    if count < 12 or ratio < .35 or coverage < .15:
        return None
    normalized = np.linalg.inv(intrinsic) @ homography @ intrinsic
    scale = np.cbrt(np.linalg.det(normalized))
    if not np.isfinite(scale) or abs(scale) < 1e-9:
        return None
    normalized /= scale
    u, singular, vt = np.linalg.svd(normalized)
    singular_ratio = float(singular.max() / max(singular.min(), 1e-12))
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    vector, _ = cv2.Rodrigues(rotation)
    return (tuple(float(value) for value in vector.ravel()), singular_ratio, count,
            ratio, coverage, singular_ratio <= max_ratio)


def estimate_pair(previous, current, calibration, method="orb", geometry="essential",
                  min_parallax_px=2.4, frame_interval_s=1 / 22,
                  max_rotation_homography_ratio=1.05):
    method, geometry = method.lower(), geometry.lower()
    if method not in available_methods():
        raise ValueError(f"feature method is unavailable: {method}")
    if geometry not in ("essential", "homography"):
        raise ValueError("geometry must be essential or homography")
    if not np.isfinite(frame_interval_s) or frame_interval_s <= 0:
        raise ValueError("frame interval must be finite and positive")
    old, new = _gray(previous), _gray(current)
    if old.shape != new.shape or (old.shape[1], old.shape[0]) != tuple(calibration.image_size):
        raise ValueError("frame dimensions must match each other and camera calibration")
    start = time.perf_counter()
    required_parallax_px = (float(min_parallax_px) * old.shape[1] / 640.0 *
                            frame_interval_s * 22.0)
    blur_score = float((cv2.Laplacian(old, cv2.CV_32F).var() +
                        cv2.Laplacian(new, cv2.CV_32F).var()) / 2)
    points1, points2 = _features(method, old, new)
    count = len(points1)

    def result(accepted, *, inliers=0, ratio=0.0, coverage=0.0, rmse=None,
               parallax=0.0, rotation=None, direction=None, rotation_valid=False,
               translation_valid=False, reason="", rotation_only=False,
               homography_singular_ratio=None, projection_ratio=1.0):
        return PairEstimate(bool(accepted), method, geometry, count, int(inliers),
                            float(ratio), float(coverage), rmse, float(parallax), blur_score,
                            rotation, direction, rotation_valid, translation_valid, False,
                            (time.perf_counter() - start) * 1000, reason,
                            rotation_only=rotation_only,
                            homography_singular_ratio=homography_singular_ratio,
                            required_parallax_px=required_parallax_px,
                            rotation_projection_ratio=projection_ratio)

    if count < 12:
        return result(False, reason="low_texture" if blur_score < 20 or count < 8
                      else "insufficient_matches")
    if geometry == "homography":
        try:
            model, mask = cv2.findHomography(points1, points2, cv2.RANSAC, 3.0,
                                             maxIters=3000, confidence=.999)
        except cv2.error:
            return result(False, reason="homography_ransac_failed")
        if model is None or mask is None:
            return result(False, reason="homography_ransac_failed")
        valid = mask.ravel().astype(bool)
        inliers = int(valid.sum())
        projected = cv2.perspectiveTransform(points1[valid].astype(np.float32).reshape(-1, 1, 2),
                                             model).reshape(-1, 2)
        residual = np.linalg.norm(projected - points2[valid], axis=1)
        rmse = float(np.sqrt(np.mean(residual ** 2))) if len(residual) else None
        ratio = inliers / count
        coverage = _coverage(points1[valid], old.shape)
        accepted = inliers >= 12 and ratio >= .25 and coverage >= .15
        return result(accepted, inliers=inliers, ratio=ratio, coverage=coverage, rmse=rmse,
                      parallax=float(np.median(np.linalg.norm(points2[valid] - points1[valid],
                                                               axis=1))) if inliers else 0,
                      reason="homography_translation_ambiguous" if accepted else
                      "low_geometric_support")

    pure_rotation = _rotation_homography(points1, points2, calibration.intrinsic, old.shape,
                                         max_rotation_homography_ratio)
    homography_singular_ratio = None
    if pure_rotation is not None:
        rotation_vector, singular_ratio, inliers, ratio, coverage, is_rotation_only = pure_rotation
        homography_singular_ratio = singular_ratio
    else:
        is_rotation_only = False
    if is_rotation_only:
        return result(True, inliers=inliers, ratio=ratio, coverage=coverage,
                      rotation=rotation_vector, rotation_valid=True,
                      reason="rotation_only_or_near_rotation", rotation_only=True,
                      homography_singular_ratio=singular_ratio)

    try:
        essential, mask = cv2.findEssentialMat(points1, points2, calibration.intrinsic,
                                               method=cv2.RANSAC, prob=.999, threshold=1.0)
    except cv2.error:
        return result(False, reason="degenerate_geometry")
    if essential is None or mask is None:
        return result(False, reason="essential_ransac_failed")
    candidates = np.asarray(essential, dtype=np.float64).reshape(-1, 3, 3)
    best = None
    for candidate in candidates:
        try:
            n, rotation, translation, pose_mask = cv2.recoverPose(
                candidate, points1, points2, calibration.intrinsic, mask=mask.copy())
        except cv2.error:
            continue
        if best is None or n > best[0]:
            best = (int(n), rotation, translation, pose_mask)
    if best is None:
        return result(False, reason="pose_recovery_failed")
    inliers, rotation, translation, pose_mask = best
    valid = pose_mask.ravel().astype(bool)
    ratio = inliers / count
    coverage = _coverage(points1[valid], old.shape)
    # Translation observability is approximated by residual flow after removing
    # the recovered rotation. Raw optical-flow magnitude falsely counts pure
    # camera rotation as translation parallax.
    if inliers:
        selected1, selected2 = points1[valid], points2[valid]
        rays = (np.linalg.inv(calibration.intrinsic) @
                np.column_stack((selected1, np.ones(len(selected1)))).T).T
        rotated = (rotation @ rays.T).T
        projected = (calibration.intrinsic @ rotated.T).T
        projectable = np.isfinite(projected).all(axis=1) & (projected[:, 2] > .05)
        projection_ratio = float(np.mean(projectable))
        projected_xy = projected[projectable, :2] / projected[projectable, 2:3]
        parallax = (float(np.median(np.linalg.norm(selected2[projectable] - projected_xy, axis=1)))
                    if np.any(projectable) else 0.0)
    else:
        parallax = 0.0
        projection_ratio = 0.0
    rotation_rvec, _ = cv2.Rodrigues(rotation)
    direction = translation.reshape(3)
    direction /= max(1e-12, np.linalg.norm(direction))
    support = inliers >= 12 and ratio >= .25 and coverage >= .15
    translation_valid = support and projection_ratio >= .75 and parallax >= required_parallax_px
    reason = "" if translation_valid else (
        "rotational_projection_degenerate" if support and projection_ratio < .75 else
        "low_parallax_translation_unobservable" if support else "low_geometric_support")
    return result(support, inliers=inliers, ratio=ratio, coverage=coverage, parallax=parallax,
                  rotation=tuple(float(value) for value in rotation_rvec.ravel()),
                  direction=tuple(float(value) for value in direction), rotation_valid=support,
                  translation_valid=translation_valid, reason=reason,
                  homography_singular_ratio=homography_singular_ratio,
                  projection_ratio=projection_ratio)


def estimate_adaptive(previous, current, calibration, min_parallax_px=2.4,
                      frame_interval_s=1 / 22, max_rotation_homography_ratio=1.05):
    """Use low-cost LK first; escalate descriptors only if tracks lack coverage."""
    available = available_methods()
    attempts = []
    ambiguous = []
    for method in ("lk", "orb", "akaze", "sift"):
        if method not in available:
            continue
        essential = estimate_pair(previous, current, calibration, method, "essential",
                                  min_parallax_px, frame_interval_s,
                                  max_rotation_homography_ratio)
        attempts.append(essential)
        if essential.rotation_only:
            return PairEstimate(**{**essential.__dict__,
                                   "selection_reason": "geometry_degenerate"})
        if essential.accepted and essential.translation_valid and essential.spatial_coverage >= .25:
            return PairEstimate(**{**essential.__dict__, "selection_reason":
                                   "lk_quality" if method == "lk" else "descriptor_fallback"})
        # A strong planar fit is useful as an image-registration result, but it
        # cannot resolve translation direction by itself. Keep it explicitly
        # ambiguous instead of reporting the essential-model direction.
        planar = estimate_pair(previous, current, calibration, method, "homography")
        attempts.append(planar)
        if planar.accepted:
            ambiguous.append(PairEstimate(**{**planar.__dict__, "rotation_rvec":
                                              essential.rotation_rvec,
                                              "rotation_valid": essential.rotation_valid,
                                              "translation_valid": False,
                                              "reason": "homography_translation_ambiguous",
                                              "selection_reason": "geometry_degenerate"}))
        if method == "lk" and essential.accepted and not essential.translation_valid:
            if ambiguous:
                return max(ambiguous, key=lambda item: (item.spatial_coverage, item.inliers,
                                                       -item.latency_ms))
            return PairEstimate(**{**essential.__dict__,
                                   "reason": "low_parallax_translation_unobservable",
                                   "selection_reason": "lk_low_parallax_rejection"})
    if not attempts:
        raise RuntimeError("no visual tracking method is available")
    if ambiguous:
        return max(ambiguous, key=lambda item: (item.spatial_coverage, item.inliers,
                                               -item.latency_ms))
    best = max(attempts, key=lambda item: (item.accepted, item.inlier_ratio,
                                           item.spatial_coverage, item.inliers))
    return PairEstimate(**{**best.__dict__, "selection_reason": "rejected_quality"})
