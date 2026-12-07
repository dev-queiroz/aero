import unittest

from aero_scene import SceneView, WaypointEditor


class SceneTests(unittest.TestCase):
    def test_projection_changes_with_zoom_and_rotation(self):
        view = SceneView()
        base = view.project((2, 1, 1), (400, 250))
        view.zoom_by(1.5)
        zoomed = view.project((2, 1, 1), (400, 250))
        self.assertGreater(abs(zoomed[0] - 400), abs(base[0] - 400))
        view.rotate(45)
        rotated = view.project((2, 1, 1), (400, 250))
        self.assertNotEqual(zoomed, rotated)
        ground = view.unproject_ground(rotated, (400, 250), z=1)
        self.assertAlmostEqual(ground[0], 2)
        self.assertAlmostEqual(ground[1], 1)
        view.zoom_by(.001)
        self.assertGreaterEqual(view.zoom, .4)

    def test_waypoint_editor_supports_replace_delete_and_reorder(self):
        editor = WaypointEditor()
        editor.add((0, 0, 1))
        editor.add((1, 0, 2))
        editor.add((2, 0, 3))
        editor.replace(1, (1.5, -.2, 2.5))
        self.assertEqual(editor.points[1], (1.5, -.2, 2.5))
        editor.move(2, -1)
        self.assertEqual(editor.points[1], (2.0, 0.0, 3.0))
        editor.delete(0)
        self.assertEqual(len(editor.points), 2)
        with self.assertRaises(ValueError):
            editor.add((0, 0, 100))
        with self.assertRaises(IndexError):
            editor.replace(99, (0, 0, 1))


if __name__ == "__main__":
    unittest.main()
