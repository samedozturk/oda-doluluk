import json
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from server.camera_sources import CameraSources, validate_source


class CameraSourcesTest(unittest.TestCase):
    def test_validation_and_private_persistence(self):
        validate_source("ana-giris", "usb", 0)
        validate_source("telefon", "network", "rtsp://user:secret@192.168.1.2/live")
        for args in [("../bad", "usb", 0), ("cam", "usb", -1), ("cam", "network", "file:///etc/passwd")]:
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


if __name__ == "__main__":
    unittest.main()
