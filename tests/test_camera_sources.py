import json
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import cv2
import numpy as np
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer

from server.camera_sources import CameraSources, validate_source
from server.web import create_app


class CameraSourcesTest(unittest.TestCase):
    def test_validation_and_private_persistence(self):
        validate_source("ana-giris", "usb", 0)
        validate_source("telefon", "network", "rtsp://user:secret@192.168.1.2/live")
        for args in [("../bad", "usb", 0), ("cam", "usb", -1), ("cam", "network", "file:///etc/passwd"), ("cam", "video", "../video.mp4")]:
            with self.assertRaises(ValueError):
                validate_source(*args)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sources.json"
            store = Mock()
            store.camera_summaries.return_value = []
            sources = CameraSources(store, path)
            with patch.object(sources, "_connect") as connect:
                sources.add("telefon", "network", "rtsp://user:secret@192.168.1.2/live")
                connect.assert_called_once_with("telefon")
                self.assertNotIn("secret", json.dumps(sources.summaries()))
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                with self.assertRaises(ValueError):
                    sources.add("telefon", "usb", 0)
            restored = CameraSources(store, path)
            self.assertIn("telefon", restored.configs)
            restored.connections["telefon"] = (threading.Event(), Mock())
            restored.remove("telefon")
            self.assertEqual(json.loads(path.read_text()), {})

    def test_capture_delivers_jpeg_to_camera_manager(self):
        stop = threading.Event()
        store = Mock()
        store.accept.side_effect = lambda *_: stop.set()
        capture = Mock()
        capture.isOpened.return_value = True
        capture.read.return_value = (True, np.zeros((8, 8, 3), dtype=np.uint8))
        sources = CameraSources(store, Path("/nonexistent/camera-sources-test.json"))
        with patch("server.camera_sources.cv2.VideoCapture", return_value=capture):
            sources._capture("cam", {"kind": "usb", "source": 0}, stop)
        camera_id, image = store.accept.call_args.args
        self.assertEqual(camera_id, "cam")
        self.assertTrue(image.startswith(b"\xff\xd8"))
        capture.release.assert_called_once()


class VideoSourceTest(unittest.IsolatedAsyncioTestCase):
    async def test_upload_play_and_remove_video(self):
        import asyncio

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "sample.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (32, 32))
            if not writer.isOpened():
                self.skipTest("MJPG video encoder unavailable")
            for _ in range(4):
                writer.write(np.zeros((32, 32, 3), dtype=np.uint8))
            writer.release()
            store = Mock()
            store.camera_summaries.return_value = []
            store.publish = AsyncMock()
            with patch("server.web.DATA", root):
                app = create_app(store, Mock(), Mock())
            async with TestClient(TestServer(app)) as client:
                for camera_id in ("video-01", "video-02"):
                    form = FormData()
                    form.add_field("camera_id", camera_id)
                    form.add_field("video", video.read_bytes(), filename="sample.avi", content_type="video/x-msvideo")
                    response = await client.post("/api/sources/video", data=form)
                    self.assertEqual(response.status, 201, await response.text())
                for _ in range(40):
                    if store.reset_tracking.call_count >= 3:
                        break
                    await asyncio.sleep(0.05)
                self.assertEqual({call.args[0] for call in store.accept.call_args_list}, {"video-01", "video-02"})
                self.assertGreaterEqual(store.reset_tracking.call_count, 3)
                for camera_id in ("video-01", "video-02"):
                    response = await client.delete(f"/api/sources/{camera_id}")
                    self.assertEqual(response.status, 200)
                self.assertEqual(list((root / "runtime" / "videos").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
