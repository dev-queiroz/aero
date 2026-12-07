"""Local Tk integration checks; automatically skipped without a display."""

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aero_control_center import AeroControlCenter
from aero_media import LocalPlayback


class ControlCenterIntegrationTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"X11 display unavailable: {exc}")
        self.app = AeroControlCenter(self.root)
        self.root.update()

    def test_t6_camera_simulation_alternates_single_stream_without_hardware(self):
        app = self.app
        self.assertEqual(app.camera_channel.camera, "front")
        app.toggle_simulated_camera()
        self.assertEqual(app.camera_channel.camera, "bottom")
        self.assertFalse(app.camera_channel.simultaneous)
        front, bottom = app._camera_frames()
        self.assertIn("CÂMERA INFERIOR", str(app.camera_sim_label.cget("text")))
        self.assertEqual(front.shape[:2], (180, 320))
        self.assertEqual(bottom.shape[:2], (180, 320))

    def test_local_ai_is_opt_in_and_can_be_released_without_inference(self):
        app = self.app
        self.assertFalse(app.ai_enabled)
        self.assertFalse(app.perception.model_loaded)
        app.toggle_ai()
        self.assertTrue(app.perception.enabled)
        app.toggle_ai()
        self.assertFalse(app.perception.enabled)
        self.assertFalse(app.perception.model_loaded)

    def test_android_udp_video_source_requires_explicit_confirmation_and_is_labeled(self):
        app = self.app
        with patch("aero_control_center.simpledialog.askstring", return_value="usb-serial"), \
             patch("aero_control_center.messagebox.askyesno", return_value=True), \
             patch("aero_control_center.shutil.which", return_value="/usr/bin/adb"), \
             patch("aero_control_center.AndroidT6ControlCenterAdapter") as source_factory:
            app.open_android_t6_video()
        source_factory.assert_called_once()
        self.assertEqual(source_factory.call_args.args[:2], ("usb-serial", "/usr/bin/adb"))
        source_factory.return_value.start.assert_called_once_with()
        self.assertEqual(app.live_frame_source, "T6_ANDROID_USB")
        self.assertIn("UDP/8080", app.media_status.cget("text"))
        self.assertIn("SOMENTE VÍDEO", app.connection.cget("text"))

    def test_android_udp_video_source_does_not_start_without_confirmation(self):
        with patch("aero_control_center.simpledialog.askstring", return_value="usb-serial"), \
             patch("aero_control_center.messagebox.askyesno", return_value=False), \
             patch("aero_control_center.AndroidT6ControlCenterAdapter") as source_factory:
            self.app.open_android_t6_video()
        source_factory.assert_not_called()
        self.assertIsNone(self.app.android_t6_video)

    def test_android_video_switch_uses_current_real_frame_profile(self):
        import numpy as np
        from types import SimpleNamespace
        app = self.app
        source = SimpleNamespace(running=True, request_camera=Mock(), close=Mock())
        app.android_t6_video = source
        app.live_frame = np.zeros((240, 320, 3), dtype=np.uint8)
        app.switch_t6_camera()
        source.request_camera.assert_called_once_with((640, 480))

    def test_close_cancels_pending_gui_tick(self):
        app = self.app
        timer_ids = (app._tick_after_id, app._video_after_id)
        with patch.object(app.root, "after_cancel", wraps=app.root.after_cancel) as cancel:
            app.close()
        self.assertCountEqual([item.args[0] for item in cancel.call_args_list], timer_ids)

    def tearDown(self):
        if hasattr(self, "app"):
            self.app.close()

    def test_waypoint_editor_scene_graphs_and_emergency_boundary(self):
        app = self.app
        app.add_waypoint()
        self.assertEqual(len(app.route_points), 1)
        app.route_tree.selection_set("0")
        app.node_entries[0].delete(0, "end")
        app.node_entries[0].insert(0, "2.5")
        app.edit_waypoint()
        self.assertEqual(app.route_points[0][0], 2.5)
        app.add_waypoint()
        app.move_waypoint(-1)
        app.delete_waypoint()
        self.assertEqual(len(app.route_points), 1)
        app.scene_view.zoom_by(1.2)
        app.scene_view.rotate(20)
        app._draw_scene()
        app._tick()
        app.scene_tabs.select(1)
        self.root.update()
        app._draw_graphs()
        self.assertTrue(app.graph_canvases["altitude"][0].find_all())
        app.emergency_stop()
        self.assertTrue(app.runtime.simulator.emergency_latched)
        self.assertIn("disabled", app.execute_button.state())

    def test_recording_and_replay_keep_frame_telemetry_alignment(self):
        app = self.app
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.mp4"
            app.recorder.start(path, "SIMULATED")
            app.recording_started_wall = __import__("time").monotonic()
            app._record_frame()
            app.recorder.stop()
            self.assertTrue(path.with_suffix(".telemetry.json").is_file())
            with LocalPlayback(path) as playback:
                sample = playback.read()
                self.assertEqual(sample.frame_index, 0)
                self.assertEqual(sample.source, "RECORDED")
            with patch("aero_control_center.filedialog.askopenfilename", return_value=str(path)):
                app.open_recorded_video()
            self.assertIsNotNone(app.recorded_frame)
            self.assertIsNotNone(app.playback_telemetry)
            app.toggle_playback()
            self.assertTrue(app.playback_paused)
            app.seek_playback("0")
            self.assertEqual(app.playback_label.cget("text").split(" · ")[1], "1/1")

    def test_simulation_settings_change_only_local_runtime(self):
        app = self.app
        app.open_simulation_settings()
        self.root.update()
        window = next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))
        rows = [child for child in window.winfo_children() if child.winfo_class() == "TFrame"]
        entries = [child for row in rows for child in row.winfo_children()
                   if child.winfo_class() == "TEntry"]
        entries[0].delete(0, "end")
        entries[0].insert(0, "0.2")
        entries[10].delete(0, "end")
        entries[10].insert(0, "30")
        entries[11].delete(0, "end")
        entries[11].insert(0, "1280x720")
        next(child for child in window.winfo_children() if child.winfo_class() == "TButton").invoke()
        self.assertEqual(app.runtime.simulator.config.wind_acceleration, (0.2, 0.0, 0.0))
        self.assertEqual(app.recorder.resolution, (1280, 720))
        self.assertEqual(app.recorder.fps, 30)
        self.assertEqual(app.runtime.mode, "SIMULATION")

    def test_minimum_window_keeps_media_visible_and_controls_scrollable(self):
        self.root.geometry("1220x780")
        self.root.update()
        self.assertTrue(self.app.playback_button.winfo_ismapped())
        start, end = self.app.right_canvas.yview()
        self.assertLess(end, 1.0)
        self.app.right_canvas.yview_moveto(1.0)
        self.root.update()
        self.assertEqual(self.app.right_canvas.yview()[1], 1.0)


if __name__ == "__main__":
    unittest.main()
