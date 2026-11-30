"""Live frame storage and background AI processing."""

from __future__ import annotations

from collections import deque
import asyncio
import json
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from server.ai.detector import PersonDetector
from server.ai.occupancy_tracker import Line, LineCrossingCounter

MAX_SAVED_FRAMES = 100


class FrameStore:
    """Keeps only the newest live frame; slow AI never blocks the stream."""

    def __init__(self, directory: Path, model: Path, confidence: float, line: Line, initial_occupancy: int, inside_side: int, persist=None) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.detector = PersonDetector(model, confidence)
        self.counter = LineCrossingCounter(line, initial_occupancy, inside_side)
        self.condition = threading.Condition()
        self.sequence = 0
        self.latest_raw: tuple[int, bytes] | None = None
        self.pending: tuple[str, bytes, str] | None = None
        self.latest_result: dict | None = None
        self.stream_queues: set[asyncio.Queue[bytes]] = set()
        self.persist = persist
        self.last_persist_sample = 0.0
        self.last_camera_id = "cam-01"
        self.recent_events: deque[dict] = deque(maxlen=100)
        self._cleanup_saved_frames()
        self.worker = threading.Thread(target=self._ai_worker, daemon=True)
        self.worker.start()

    def _cleanup_saved_frames(self) -> None:
        """Keep a bounded frame history instead of filling the disk forever."""
        originals = sorted(
            (path for path in self.directory.glob("*.jpg") if not path.name.endswith("_annotated.jpg")),
            key=lambda path: path.name,
        )
        for original in originals[:-MAX_SAVED_FRAMES]:
            frame_prefix = original.stem
            frame_id = "_".join(frame_prefix.split("_")[:3])
            for path in (
                original,
                self.directory / f"{frame_prefix}_annotated.jpg",
                self.directory / f"{frame_id}.json",
            ):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass

    def accept(self, camera_id: str, image: bytes) -> dict:
        self.last_camera_id = camera_id
        created = datetime.now(timezone.utc)
        frame_id = created.strftime("%Y%m%d_%H%M%S_%f")
        original_name = f"{frame_id}_{camera_id}.jpg"
        (self.directory / original_name).write_bytes(image)

        with self.condition:
            self.sequence += 1
            self.latest_raw = (self.sequence, image)
            # Drop an old pending frame instead of building an AI queue.
            self.pending = (frame_id, image, camera_id)
            self.condition.notify_all()

        return {
            "status": "accepted",
            "id": frame_id,
            "camera_id": camera_id,
            "received_at": created.isoformat(),
            "image": f"/api/frames/{frame_id}/image",
        }

    async def publish(self, image: bytes) -> None:
        """Publish only the newest frame to each browser stream."""
        for queue in tuple(self.stream_queues):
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
                while self.pending is None:
                    self.condition.wait()
                frame_id, image, camera_id = self.pending
                self.pending = None

            started = time.perf_counter()
            try:
                annotated, detection, tracks = self.detector.process(image, track=True)
                events = self.counter.update(tracks)
                event_time = datetime.now(timezone.utc)
                for event in events:
                    self.recent_events.appendleft({
                        **event,
                        "camera_id": camera_id,
                        "occurred_at": event_time.isoformat(),
                    })
                annotated_image = cv2.imdecode(np.frombuffer(annotated, dtype=np.uint8), cv2.IMREAD_COLOR)
                if annotated_image is not None:
                    height, width = annotated_image.shape[:2]
                    (x1, y1), (x2, y2) = self.counter.line.scaled(width, height)
                    cv2.line(annotated_image, (x1, y1), (x2, y2), (0, 255, 255), 3)
                    encoded_ok, encoded_image = cv2.imencode(".jpg", annotated_image)
                    if encoded_ok:
                        annotated = encoded_image.tobytes()
                annotated_name = f"{frame_id}_{camera_id}_annotated.jpg"
                (self.directory / annotated_name).write_bytes(annotated)
                result = {
                    "status": "processed",
                    "id": frame_id,
                    "camera_id": camera_id,
                    "processing_ms": round((time.perf_counter() - started) * 1000, 2),
                    "original": f"/api/frames/{frame_id}/image",
                    "annotated": f"/api/frames/{frame_id}/annotated",
                    **detection,
                    "events": events,
                    "occupancy": self.counter.snapshot(),
                }
                (self.directory / f"{frame_id}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                self._cleanup_saved_frames()
                with self.condition:
                    self.latest_result = result
                    self.condition.notify_all()
                now = time.monotonic()
                if self.persist and (events or now - self.last_persist_sample >= 10):
                    self.last_persist_sample = now
                    self.persist({
                        "camera_id": camera_id,
                        "observed_at": datetime.now(timezone.utc),
                        "occupancy": self.counter.occupancy,
                        "events": events,
                        "sample": True,
                    })
                print(
                    f"[{camera_id}] AI işlendi: {result['count']} insan, "
                    f"{result['processing_ms']} ms",
                    flush=True,
                )
            except Exception as exc:
                print(f"AI işleme hatası: {exc}", file=sys.stderr, flush=True)

    def wait_for_frame(self, last_sequence: int) -> tuple[int, bytes] | None:
        with self.condition:
            self.condition.wait_for(lambda: self.sequence > last_sequence)
            return self.latest_raw

    def configure_line(self, line: Line, inside_side: int) -> None:
        with self.condition:
            self.counter.line = line
            self.counter.inside_side = inside_side
            self.counter.previous_sides.clear()
            self.counter.pending_sides.clear()

    def reset_occupancy(self) -> None:
        with self.condition:
            self.counter.occupancy = 0
            self.counter.total_entries = 0
            self.counter.total_exits = 0
            self.counter.last_event = None
            self.counter.previous_sides.clear()
            self.counter.pending_sides.clear()
