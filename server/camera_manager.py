"""Shared AI inference with independent tracking and crossing state per camera."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import asyncio
import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
from ultralytics.trackers.byte_tracker import BYTETracker

from server.ai.detector import PersonDetector, create_tracker
from server.ai.occupancy_tracker import Line, LineCrossingCounter
from server.config import write_json_atomic

MAX_SAVED_FRAMES = 100
CAMERA_ONLINE_SECONDS = 5


@dataclass
class CameraState:
    counter: LineCrossingCounter
    tracker: BYTETracker
    registered: bool = False
    sequence: int = 0
    generation: int = 0
    latest_raw: tuple[int, bytes] | None = None
    latest_result: dict | None = None
    last_received_at: datetime | None = None


class CameraManager:
    """Keep one latest pending frame per camera and share a single detector."""

    def __init__(
        self,
        directory: Path,
        model: Path,
        confidence: float,
        line: Line,
        initial_occupancy: int,
        inside_side: int,
        persist=None,
        area_id: str = "main",
        camera_id: str = "cam-01",
        line_config_path: Path | None = None,
    ) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.detector = PersonDetector(model, confidence)
        self.default_line = line
        self.default_inside_side = inside_side
        self.line_config_path = line_config_path
        self.line_configs: dict[str, dict] = {}
        self._load_line_configs(camera_id)
        self.area_id = area_id
        self.occupancy = initial_occupancy
        self.total_entries = 0
        self.total_exits = 0
        self.last_event: dict | None = None
        self.cameras: dict[str, CameraState] = {}
        self.pending: dict[str, tuple[str, bytes]] = {}
        self.condition = threading.Condition()
        self.stream_queues: dict[str, set[asyncio.Queue[bytes]]] = {}
        self.persist = persist
        self.last_persist_sample = 0.0
        self.recent_events: deque[dict] = deque(maxlen=100)
        self._ensure_camera(camera_id)
        self._cleanup_saved_frames()
        self.worker = threading.Thread(target=self._ai_worker, daemon=True)
        self.worker.start()

    def _load_line_configs(self, default_camera_id: str) -> None:
        if not self.line_config_path or not self.line_config_path.exists():
            return
        try:
            saved = json.loads(self.line_config_path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                return
            if isinstance(saved.get("cameras"), dict):
                self.line_configs = saved["cameras"]
            elif all(key in saved for key in ("x1", "y1", "x2", "y2")):
                # Read the original single-camera settings format.
                self.line_configs[default_camera_id] = saved
        except (OSError, ValueError, TypeError):
            pass

    def _ensure_camera(self, camera_id: str) -> CameraState:
        camera = self.cameras.get(camera_id)
        if camera is not None:
            return camera
        config = self.line_configs.get(camera_id, {})
        try:
            line = Line(*(float(config[key]) for key in ("x1", "y1", "x2", "y2")))
            inside_side = int(config.get("inside_side", self.default_inside_side))
            if inside_side not in (-1, 1):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            line = self.default_line
            inside_side = self.default_inside_side
        camera = CameraState(
            counter=LineCrossingCounter(line, inside_side=inside_side),
            tracker=create_tracker(),
        )
        self.cameras[camera_id] = camera
        return camera

    def ensure_camera(self, camera_id: str) -> None:
        with self.condition:
            self._ensure_camera(camera_id).registered = True

    def forget_camera(self, camera_id: str, *, offline_only: bool = False) -> None:
        with self.condition:
            camera = self.cameras.get(camera_id)
            if camera is None or not camera.registered:
                return
            if offline_only and self._online(camera, datetime.now(timezone.utc)):
                raise ValueError("Harici yayın devam ediyor. Kaynağından durdurup tekrar deneyin.")
            camera.generation += 1
            self.pending.pop(camera_id, None)
            del self.cameras[camera_id]

    def _cleanup_saved_frames(self) -> None:
        with self.condition:
            camera_ids = tuple(self.cameras)
        for camera_id in camera_ids:
            originals = sorted(self.directory.glob(f"*_{camera_id}.jpg"), key=lambda path: path.name)
            for original in originals[:-MAX_SAVED_FRAMES]:
                stem = original.stem
                for path in (original, self.directory / f"{stem}_annotated.jpg", self.directory / f"{stem}.json"):
                    path.unlink(missing_ok=True)

    def accept(self, camera_id: str, image: bytes) -> dict:
        created = datetime.now(timezone.utc)
        frame_id = f"{created.strftime('%Y%m%d_%H%M%S_%f')}_{camera_id}"
        (self.directory / f"{frame_id}.jpg").write_bytes(image)
        with self.condition:
            camera = self._ensure_camera(camera_id)
            camera.registered = True
            camera.sequence += 1
            camera.latest_raw = (camera.sequence, image)
            camera.last_received_at = created
            # Replacing this camera's pending frame keeps latency bounded without dropping other cameras.
            self.pending[camera_id] = (frame_id, image)
            self.condition.notify_all()
        return {
            "status": "accepted",
            "id": frame_id,
            "camera_id": camera_id,
            "area_id": self.area_id,
            "received_at": created.isoformat(),
            "image": f"/api/frames/{frame_id}/image",
        }

    async def publish(self, camera_id: str, image: bytes) -> None:
        for queue in tuple(self.stream_queues.get(camera_id, ())):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(image)
            except asyncio.QueueFull:
                pass

    def _ai_worker(self) -> None:
        while True:
            with self.condition:
                while not self.pending:
                    self.condition.wait()
                camera_id = next(iter(self.pending))
                frame_id, image = self.pending.pop(camera_id)
                camera = self.cameras[camera_id]
                tracker, generation = camera.tracker, camera.generation

            started = time.perf_counter()
            try:
                annotated, detection, tracks = self.detector.process(image, tracker=tracker)
                event_time = datetime.now(timezone.utc)
                with self.condition:
                    if generation != camera.generation:
                        continue
                    events = camera.counter.update(tracks)
                    global_events = []
                    for event in events:
                        if event["direction"] == "entry":
                            self.occupancy += 1
                            self.total_entries += 1
                        else:
                            self.occupancy = max(0, self.occupancy - 1)
                            self.total_exits += 1
                        global_event = {
                            **event,
                            "camera_id": camera_id,
                            "area_id": self.area_id,
                            "occupancy": self.occupancy,
                            "occurred_at": event_time.isoformat(),
                        }
                        self.last_event = global_event
                        self.recent_events.appendleft(global_event)
                        global_events.append(global_event)
                    line = camera.counter.line
                    area_occupancy = self.occupancy
                    snapshot = self._snapshot()

                annotated_image = cv2.imdecode(np.frombuffer(annotated, dtype=np.uint8), cv2.IMREAD_COLOR)
                if annotated_image is not None:
                    height, width = annotated_image.shape[:2]
                    (x1, y1), (x2, y2) = line.scaled(width, height)
                    cv2.line(annotated_image, (x1, y1), (x2, y2), (0, 255, 255), 3)
                    for item in detection["detections"]:
                        if item["track_id"] is not None:
                            left, top = map(int, item["box"][:2])
                            cv2.putText(annotated_image, f"#{item['track_id']}", (left, max(18, top - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                    encoded_ok, encoded_image = cv2.imencode(".jpg", annotated_image)
                    if encoded_ok:
                        annotated = encoded_image.tobytes()

                annotated_name = f"{frame_id}_annotated.jpg"
                (self.directory / annotated_name).write_bytes(annotated)
                result = {
                    "status": "processed",
                    "id": frame_id,
                    "camera_id": camera_id,
                    "area_id": self.area_id,
                    "processing_ms": round((time.perf_counter() - started) * 1000, 2),
                    "original": f"/api/frames/{frame_id}/image",
                    "annotated": f"/api/frames/{frame_id}/annotated",
                    **detection,
                    "events": global_events,
                    "occupancy": area_occupancy,
                    "area": snapshot,
                }
                (self.directory / f"{frame_id}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                self._cleanup_saved_frames()
                with self.condition:
                    camera.latest_result = result
                    self.condition.notify_all()
                now = time.monotonic()
                sample = now - self.last_persist_sample >= 10
                if self.persist and (global_events or sample):
                    if sample:
                        self.last_persist_sample = now
                    self.persist({
                        "area_id": self.area_id,
                        "camera_id": camera_id,
                        "observed_at": event_time,
                        "occupancy": area_occupancy,
                        "events": global_events,
                        "sample": sample,
                    })
                print(
                    f"[{camera_id}] AI işlendi: {result['count']} insan, "
                    f"doluluk={area_occupancy}, {result['processing_ms']} ms",
                    flush=True,
                )
            except Exception as exc:
                print(f"[{camera_id}] AI işleme hatası: {exc}", file=sys.stderr, flush=True)

    def _snapshot(self) -> dict:
        return {
            "area_id": self.area_id,
            "occupancy": self.occupancy,
            "total_entries": self.total_entries,
            "total_exits": self.total_exits,
            "last_event": self.last_event,
        }

    def snapshot(self) -> dict:
        with self.condition:
            return self._snapshot()

    @staticmethod
    def _online(camera: CameraState, now: datetime) -> bool:
        return bool(camera.last_received_at and now - camera.last_received_at <= timedelta(seconds=CAMERA_ONLINE_SECONDS))

    def camera_summaries(self) -> list[dict]:
        now = datetime.now(timezone.utc)
        with self.condition:
            return [
                {
                    "camera_id": camera_id,
                    "online": self._online(camera, now),
                    "last_frame_at": camera.last_received_at.isoformat() if camera.last_received_at else None,
                    "line": self._line_config(camera.counter),
                    "total_entries": camera.counter.total_entries,
                    "total_exits": camera.counter.total_exits,
                }
                for camera_id, camera in self.cameras.items()
                if camera.registered
            ]

    @staticmethod
    def _line_config(counter: LineCrossingCounter) -> dict:
        return {
            "x1": counter.line.x1,
            "y1": counter.line.y1,
            "x2": counter.line.x2,
            "y2": counter.line.y2,
            "inside_side": counter.inside_side,
        }

    def latest_result_for(self, camera_id: str) -> dict | None:
        with self.condition:
            camera = self.cameras.get(camera_id)
            return camera.latest_result if camera else None

    def reset_tracking(self, camera_id: str) -> None:
        with self.condition:
            camera = self._ensure_camera(camera_id)
            camera.tracker = create_tracker()
            camera.generation += 1
            camera.counter.previous_sides.clear()
            camera.counter.pending_sides.clear()
            self.pending.pop(camera_id, None)

    def configure_line(self, camera_id: str, line: Line, inside_side: int) -> None:
        with self.condition:
            configs = {**self.line_configs, camera_id: {**asdict(line), "inside_side": inside_side}}
            if self.line_config_path:
                write_json_atomic(self.line_config_path, {"cameras": configs})
            self.line_configs = configs
            camera = self._ensure_camera(camera_id)
            camera.counter.line = line
            camera.counter.inside_side = inside_side
            camera.counter.previous_sides.clear()
            camera.counter.pending_sides.clear()

    def line_config(self, camera_id: str) -> dict:
        with self.condition:
            camera = self._ensure_camera(camera_id)
            return self._line_config(camera.counter)

    def reset_occupancy(self) -> None:
        with self.condition:
            self.occupancy = 0
            self.total_entries = 0
            self.total_exits = 0
            self.last_event = None
            for camera in self.cameras.values():
                camera.counter.occupancy = 0
                camera.counter.total_entries = 0
                camera.counter.total_exits = 0
                camera.counter.last_event = None
                camera.counter.previous_sides.clear()
                camera.counter.pending_sides.clear()
            if self.persist:
                self.persist({
                    "area_id": self.area_id,
                    "camera_id": "system",
                    "observed_at": datetime.now(timezone.utc),
                    "occupancy": 0,
                    "events": [],
                    "sample": True,
                })

    def reset_logs(self) -> None:
        with self.condition:
            self.recent_events.clear()
            self.total_entries = 0
            self.total_exits = 0
            self.last_event = None
            for camera in self.cameras.values():
                camera.counter.total_entries = 0
                camera.counter.total_exits = 0
                camera.counter.last_event = None
