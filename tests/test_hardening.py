import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import uuid4

import asyncpg
import cv2
import numpy as np
from aiohttp.test_utils import TestClient, TestServer

from server.ai.occupancy_tracker import Line
from server.camera_manager import CameraManager
from server.camera_sources import CameraSources
from server.database import OccupancyDatabase
from server.web import create_app


class ConfigRecoveryTest(unittest.TestCase):
    def test_corrupt_source_file_is_preserved_and_replaced_only_when_saving(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "camera_sources.json"
            path.write_text('{"broken":', encoding="utf-8")
            store = Mock()
            store.camera_summaries.return_value = []
            with self.assertLogs("server.camera_sources", "WARNING"):
                sources = CameraSources(store, path)
            self.assertEqual(sources.summaries(), [])
            backup, = path.parent.glob("camera_sources.json.invalid-*")
            self.assertEqual(backup.read_text(), '{"broken":')
            with patch.object(sources, "_connect"):
                sources.add("new-camera", "usb", 0)
            self.assertEqual(set(json.loads(path.read_text())), {"new-camera"})

    def test_failed_line_replacement_keeps_disk_and_active_line(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "line_config.json"
            with patch("server.camera_manager.PersonDetector"), patch("server.camera_manager.threading.Thread"):
                store = CameraManager(root / "frames", Path("model.pt"), 0.25, Line(0.5, 0, 0.5, 1), 0, 1,
                                      line_config_path=path)
            saved = Line(0.4, 0, 0.4, 1)
            store.configure_line("test-camera", saved, -1)
            original = path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
                store.configure_line("test-camera", Line(0.3, 0, 0.3, 1), 1)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(store.line_config("test-camera")["inside_side"], -1)
            self.assertEqual(sorted(child.name for child in root.iterdir()), ["frames", "line_config.json"])


class ApiValidationTest(unittest.IsolatedAsyncioTestCase):
    async def test_limit_validation_and_exact_frame_lookup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = Mock(directory=root, recent_events=[])
            database = Mock(enabled=False)
            frame = "20261215_120000_123456_kamera-1"
            (root / f"{frame}.jpg").write_bytes(b"raw")
            (root / f"{frame}_annotated.jpg").write_bytes(b"annotated")
            with patch("server.web.DATA", root):
                app = create_app(store, database, Mock())
            async with TestClient(TestServer(app)) as client:
                self.assertEqual((await client.get("/api/events?limit=abc")).status, 400)
                self.assertEqual((await client.get("/api/events?limit=200")).status, 200)
                for kind, content in [("image", b"raw"), ("annotated", b"annotated")]:
                    response = await client.get(f"/api/frames/{frame}/{kind}")
                    self.assertEqual(response.status, 200)
                    self.assertEqual(await response.read(), content)
                self.assertEqual((await client.get(f"/api/frames/{frame[:-2]}/image")).status, 404)
                self.assertEqual((await client.get("/api/frames/invalid/image")).status, 404)

    async def test_configured_postgres_failure_does_not_switch_to_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "statistics.sqlite3"
            with patch.dict(os.environ, {"DATABASE_URL": "postgresql://example.invalid/test"}):
                database = OccupancyDatabase(path)
            with patch.object(asyncpg, "create_pool", AsyncMock(side_effect=OSError)), self.assertLogs(
                "server.database", "ERROR"
            ):
                await database.start()
            try:
                result = await database.stats("hourly", "main")
                self.assertFalse(result["available"])
                self.assertEqual(result["storage"], "postgresql")
                self.assertFalse(path.exists())
            finally:
                await database.close()


class StatisticsStorageTest(unittest.IsolatedAsyncioTestCase):
    async def _exercise_storage(self, url, storage):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "statistics.sqlite3"
            jpeg = cv2.imencode(".jpg", np.zeros((32, 32, 3), dtype=np.uint8))[1].tobytes()
            # Keep the detector deterministic while exercising frame intake and the real crossing counter.
            detector = Mock()
            detector.process.side_effect = [
                (jpeg, {"count": 1, "detections": []}, [(1, x, 0.5)]) for x in [0.75, 0.25, 0.25]
            ]
            with patch.dict(os.environ, {"DATABASE_URL": url}):
                database = OccupancyDatabase(path)
                await database.start()
                self.addAsyncCleanup(database.close)
                with patch("server.camera_manager.PersonDetector", return_value=detector):
                    store = CameraManager(root / "frames", Path("model.pt"), 0.25,
                                          Line(0.5, 0, 0.5, 1), 0, 1, database.enqueue)
                with patch("server.web.DATA", root):
                    app = create_app(store, database, Mock())
                async with TestClient(TestServer(app)) as client:
                    for _ in range(3):
                        response = await client.post("/api/cameras/demo/frames", data=jpeg)
                        self.assertEqual(response.status, 202)
                        frame_id = (await response.json())["id"]
                        for _ in range(100):
                            latest = store.latest_result_for("demo")
                            if latest and latest["id"] == frame_id:
                                break
                            await asyncio.sleep(0.01)
                        else:
                            self.fail("Frame was not processed")
                    for _ in range(100):
                        hourly = await (await client.get("/api/stats?period=hourly")).json()
                        if sum(row["entries"] for row in hourly["data"]) == 1:
                            break
                        await asyncio.sleep(0.01)
                    else:
                        self.fail(f"Crossing was not written to {storage}")
                    self.assertEqual(hourly["storage"], storage)
                    self.assertEqual((await (await client.get("/api/events")).json())[0]["camera_id"], "demo")
                    self.assertEqual((await (await client.get("/api/occupancy")).json())["occupancy"], 1)

                await database.close()
                reopened = OccupancyDatabase(path)
                await reopened.start()
                try:
                    self.assertEqual(await reopened.latest_occupancy("main"), 1)
                    daily = await reopened.stats("daily", "main")
                    self.assertEqual(sum(row["entries"] for row in daily["data"]), 1)
                    await reopened.clear_history()
                    self.assertIsNone(await reopened.latest_occupancy("main"))
                finally:
                    await reopened.close()
            self.assertEqual(path.exists(), storage == "sqlite")

    async def test_sqlite_frame_to_persisted_statistics(self):
        await self._exercise_storage("", "sqlite")

    @unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not set")
    async def test_postgres_frame_to_persisted_statistics(self):
        url = os.environ["TEST_DATABASE_URL"]
        schema = f"occupancy_test_{uuid4().hex}"
        connection = await asyncpg.connect(url)
        try:
            await connection.execute(f'CREATE SCHEMA "{schema}"')
            parts = urlsplit(url)
            query = dict(parse_qsl(parts.query))
            query["search_path"] = schema
            url = parts._replace(query=urlencode(query)).geturl()
            await self._exercise_storage(url, "postgresql")
        finally:
            await connection.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await connection.close()
