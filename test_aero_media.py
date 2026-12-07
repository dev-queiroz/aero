"""Contract tests for local, simulated or recorded media processing."""

import json
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

from aero_media import AsyncMediaRecorder, AsyncPerception, LocalMediaRecorder, LocalPlayback


class SlowPipeline:
    def select_track(self, track_id):
        self.track_id = track_id

    def process(self, frame, source):
        time.sleep(0.08)
        return {"pixel": int(frame[0, 0, 0]), "source": source,
                "selected_track_id": getattr(self, "track_id", None)}


class LocalMediaTests(unittest.TestCase):
    def test_async_perception_keeps_ui_submit_nonblocking_and_latest_frame(self):
        worker = AsyncPerception(pipeline_factory=SlowPipeline)
        try:
            start = time.monotonic()
            for value in range(20):
                frame = np.full((16, 16, 3), value, np.uint8)
                last_sequence = worker.submit(frame, "SIMULATED")
            self.assertLess(time.monotonic() - start, 0.05)
            deadline = time.monotonic() + 2
            latest = None
            while time.monotonic() < deadline:
                report = worker.poll()
                if report is not None:
                    latest = report
                    if report.sequence == last_sequence:
                        break
                time.sleep(0.01)
            self.assertIsNotNone(latest)
            self.assertEqual(latest.sequence, last_sequence)
            self.assertEqual(latest.result, {"pixel": 19, "source": "SIMULATED",
                                             "selected_track_id": None})
            self.assertIsNone(latest.error)
            self.assertGreater(worker.dropped_frames, 0)
            worker.select_track(8)
            selected_sequence = worker.submit(frame, "RECORDED")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                report = worker.poll()
                if report is not None and report.sequence == selected_sequence:
                    self.assertEqual(report.result["selected_track_id"], 8)
                    break
                time.sleep(0.01)
            else:
                self.fail("selected track was not processed")
            with self.assertRaisesRegex(ValueError, "SIMULATED or RECORDED"):
                worker.submit(frame, "LIVE")
        finally:
            worker.close(wait=True)

    def test_recording_and_replay_align_telemetry_by_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "flight.mp4"
            recorder = LocalMediaRecorder(fps=10, resolution=(160, 96))
            recorder.start(path, source="SIMULATED")
            for index in range(3):
                frame = np.full((48, 80, 3), 20 + index * 40, np.uint8)
                recorder.write(frame, {"altitude_m": 1 + index}, timestamp_s=index / 10)
            self.assertEqual(recorder.stop(), path)
            sidecar = path.with_suffix(".telemetry.json")
            manifest = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(manifest["source"], "SIMULATED")
            self.assertEqual(manifest["resolution"], [160, 96])
            self.assertEqual([item["frame_index"] for item in manifest["frames"]], [0, 1, 2])
            with LocalPlayback(path) as replay:
                self.assertEqual(replay.frame_count, 3)
                self.assertEqual(replay.fps, 10)
                samples = [replay.read() for _ in range(3)]
                self.assertEqual([sample.telemetry["altitude_m"] for sample in samples], [1, 2, 3])
                self.assertEqual([sample.timestamp_s for sample in samples], [0, 0.1, 0.2])
                self.assertTrue(all(sample.frame.shape[:2] == (96, 160) for sample in samples))
                self.assertIsNone(replay.read())
                sample = replay.seek(1)
                self.assertEqual(sample.telemetry["altitude_m"], 2)

    def test_recording_rejects_live_source_and_remote_urls_before_opening_video(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = LocalMediaRecorder(fps=15, resolution=(96, 64))
            with self.assertRaisesRegex(ValueError, "SIMULATED or RECORDED"):
                recorder.start(Path(folder) / "bad.mp4", source="LIVE")
            with self.assertRaisesRegex(ValueError, "local"):
                recorder.start("rtsp://example.invalid/live", source="SIMULATED")
            with self.assertRaisesRegex(ValueError, "local"):
                LocalPlayback("https://example.invalid/flight.mp4")
            self.assertFalse((Path(folder) / "bad.mp4").exists())

    def test_recording_settings_and_frame_validation(self):
        with self.assertRaises(ValueError):
            LocalMediaRecorder(fps=0)
        with self.assertRaises(ValueError):
            LocalMediaRecorder(resolution=(1, 720))
        with tempfile.TemporaryDirectory() as folder:
            recorder = LocalMediaRecorder(fps=24, resolution=(128, 72))
            recorder.start(Path(folder) / "sample.mp4")
            with self.assertRaises(ValueError):
                recorder.write(np.zeros((48, 80), np.uint8), {}, 0)
            with self.assertRaises(ValueError):
                recorder.write(np.zeros((48, 80, 3), np.uint8), {}, float("nan"))
            recorder.write(np.zeros((48, 80, 3), np.uint8), {}, 0)
            recorder.stop()
            cap = cv2.VideoCapture(str(Path(folder) / "sample.mp4"))
            self.assertEqual(round(cap.get(cv2.CAP_PROP_FPS)), 24)
            cap.release()

    def test_async_encoder_writes_aligned_local_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "async.mp4"
            recorder = AsyncMediaRecorder(fps=24, resolution=(160, 96))
            recorder.start(path, "SIMULATED")
            for index in range(5):
                recorder.write(np.full((96, 160, 3), index * 20, np.uint8),
                               {"frame": index}, index / 24)
            recorder.stop()
            self.assertEqual(recorder.dropped_frames, 0)
            with LocalPlayback(path) as playback:
                self.assertEqual(playback.frame_count, 5)
                self.assertEqual([playback.read().telemetry["frame"] for _ in range(5)], list(range(5)))

    def test_async_synthetic_renderer_uses_native_output_resolution(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.mp4"
            recorder = AsyncMediaRecorder(fps=30, resolution=(640, 360))
            recorder.start(path, "SIMULATED")
            recorder.write_synthetic((1.0, 0.0, 1.5), telemetry={"source": "SIMULATED"}, timestamp_s=0)
            recorder.stop()
            with LocalPlayback(path) as playback:
                sample = playback.read()
                self.assertEqual(sample.frame.shape[:2], (360, 640))
                self.assertEqual(sample.telemetry["source"], "SIMULATED")


if __name__ == "__main__":
    unittest.main()
