import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, PropertyMock, patch

from aero_studio_adapter import StudioT6VideoAdapter


class StudioAdapterTests(unittest.TestCase):
    def test_live_source_refuses_non_windows_host(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder) / "session.json"
            session.write_text("{}", encoding="utf-8")
            adapter = StudioT6VideoAdapter(session, platform="Linux")
            with self.assertRaisesRegex(RuntimeError, "Windows"):
                adapter.start()

    def test_session_path_must_be_an_existing_file(self):
        adapter = StudioT6VideoAdapter("/missing/session.json", platform="Windows")
        with self.assertRaisesRegex(ValueError, "session"):
            adapter.start()

    def test_camera_selection_is_only_a_validated_video_profile_request(self):
        adapter = StudioT6VideoAdapter("session.json", platform="Windows")
        adapter.source = Mock()
        adapter.source.camera.put_nowait = Mock()
        with patch.object(StudioT6VideoAdapter, "running", new_callable=PropertyMock, return_value=True):
            adapter.request_camera((640, 480))
            adapter.source.camera.put_nowait.assert_called_once_with((640, 480))
            with self.assertRaises(ValueError):
                adapter.request_camera((1920, 1080))


if __name__ == "__main__":
    unittest.main()
