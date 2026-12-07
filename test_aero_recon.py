import unittest

import cv2
import numpy as np

from aero_recon import reconstruct_points


class ReconstructionTests(unittest.TestCase):
    def test_triangulates_synthetic_stereo_points(self):
        intrinsic = np.array([[400, 0, 320], [0, 400, 240], [0, 0, 1]], dtype=float)
        left = intrinsic @ np.column_stack((np.eye(3), np.zeros(3)))
        right = intrinsic @ np.column_stack((np.eye(3), [-0.2, 0, 0]))
        points_3d = np.array([[0.3, 0.1, 4.0], [-0.4, -0.2, 6.0]])

        def project(matrix):
            homogeneous = np.column_stack((points_3d, np.ones(len(points_3d))))
            projected = (matrix @ homogeneous.T).T
            return projected[:, :2] / projected[:, 2:3]

        result = reconstruct_points(project(left), project(right), left, right)
        np.testing.assert_allclose(result.points, points_3d, atol=1e-5)
        self.assertLess(max(result.reprojection_errors_px), 1e-4)

    def test_rejects_mismatched_observation_counts(self):
        projection = np.hstack((np.eye(3), np.zeros((3, 1))))
        with self.assertRaisesRegex(ValueError, "same number"):
            reconstruct_points([[1, 2]], [[1, 2], [3, 4]], projection, projection)


if __name__ == "__main__":
    unittest.main()
