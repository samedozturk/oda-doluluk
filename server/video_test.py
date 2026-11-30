"""Background video runner used by the frontend test area."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import threading
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from server.ai.detector import PersonDetector
from server.ai.occupancy_tracker import Line, LineCrossingCounter


@dataclass
class VideoTestRun:
    run_id: str
    status: str = "ready"
    processed_frames: int = 0
    total_frames: int = 0
    result: dict | None = None
    error: str | None = None
    output: Path | None = field(default=None, repr=False)
    preview: Path | None = field(default=None, repr=False)
    source: Path | None = field(default=None, repr=False)
    latest: Path | None = field(default=None, repr=False)
    events: list[dict] = field(default_factory=list, repr=False)
    fps: float = 5.0
    line: Line | None = field(default=None, repr=False)
    inside_side: int = 1
    line_revision: int = 0


class VideoTestRunner:
    def __init__(self, model: Path, confidence: float, output_dir: Path) -> None:
        self.model = model
        self.confidence = confidence
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.current: VideoTestRun | None = None
        self.subscribers: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[bytes]]]] = {}

    def prepare(self, source: Path) -> VideoTestRun:
        with self.lock:
            if self.current and self.current.status in {"queued", "running"}:
                raise RuntimeError("başka bir video testi devam ediyor")
            if self.current and self.current.source:
                self.current.source.unlink(missing_ok=True)
            run = VideoTestRun(uuid4().hex)
            for pattern in ("*.mp4", "*_preview.jpg", "*_latest.jpg", "*_raw.avi"):
                for old_file in self.output_dir.glob(pattern):
                    old_file.unlink(missing_ok=True)
            run.output = self.output_dir / f"{run.run_id}.mp4"
            run.preview = self.output_dir / f"{run.run_id}_preview.jpg"
            run.latest = self.output_dir / f"{run.run_id}_latest.jpg"
            run.source = source
            capture = cv2.VideoCapture(str(source))
            if not capture.isOpened():
                raise RuntimeError("video açılamadı")
            run.total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            ok, frame = capture.read()
            capture.release()
            if not ok:
                source.unlink(missing_ok=True)
                raise RuntimeError("videodan önizleme karesi alınamadı")
            encoded, preview = cv2.imencode(".jpg", frame)
            if not encoded:
                source.unlink(missing_ok=True)
                raise RuntimeError("video önizlemesi oluşturulamadı")
            run.preview.write_bytes(preview.tobytes())
            self.current = run
            return run

    def start(self, run_id: str, line: Line, inside_side: int, initial_occupancy: int = 0, fps: float = 5.0) -> VideoTestRun:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id or run.status != "ready" or run.source is None:
                raise RuntimeError("video testi başlatılamıyor")
            if not 0.5 <= fps <= 30:
                raise ValueError("FPS 0.5 ile 30 arasında olmalı")
            run.fps = fps
            run.line = line
            run.inside_side = inside_side
            run.status = "queued"
            thread = threading.Thread(
                target=self._run,
                args=(run, initial_occupancy),
                daemon=True,
            )
            thread.start()
            return run

    def status(self, run_id: str) -> dict:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id:
                raise KeyError(run_id)
            progress = round(run.processed_frames / run.total_frames * 100, 1) if run.total_frames else None
            return {
                "id": run.run_id,
                "status": run.status,
                "processed_frames": run.processed_frames,
                "total_frames": run.total_frames,
                "progress": progress,
                "fps": run.fps,
                "line": {
                    "x1": run.line.x1,
                    "y1": run.line.y1,
                    "x2": run.line.x2,
                    "y2": run.line.y2,
                    "inside_side": run.inside_side,
                } if run.line else None,
                "result": run.result,
                "events": list(run.events),
                "error": run.error,
                "preview": f"/api/video-tests/{run.run_id}/preview" if run.preview else None,
                "source": f"/api/video-tests/{run.run_id}/source" if run.source and run.source.exists() else None,
                "latest": f"/api/video-tests/{run.run_id}/latest" if run.latest and run.latest.exists() else None,
                "video": f"/api/video-tests/{run.run_id}/video" if run.status == "completed" else None,
            }

    def preview_path(self, run_id: str) -> Path:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id or not run.preview:
                raise KeyError(run_id)
            return run.preview

    def source_path(self, run_id: str) -> Path:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id or not run.source or not run.source.exists():
                raise KeyError(run_id)
            return run.source

    def video_path(self, run_id: str) -> Path:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id or run.status != "completed" or not run.output:
                raise KeyError(run_id)
            return run.output

    def latest_path(self, run_id: str) -> Path:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id or not run.latest or not run.latest.exists():
                raise KeyError(run_id)
            return run.latest

    def subscribe(self, run_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[bytes]:
        with self.lock:
            if not self.current or self.current.run_id != run_id:
                raise KeyError(run_id)
            queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=3)
            self.subscribers.setdefault(run_id, set()).add((loop, queue))
            return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[bytes]) -> None:
        with self.lock:
            entries = self.subscribers.get(run_id, set())
            entries = {(loop, item) for loop, item in entries if item is not queue}
            if entries:
                self.subscribers[run_id] = entries
            else:
                self.subscribers.pop(run_id, None)

    def publish(self, run_id: str, image: bytes) -> None:
        with self.lock:
            subscribers = tuple(self.subscribers.get(run_id, set()))

        def enqueue(queue: asyncio.Queue[bytes]) -> None:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(image)
            except asyncio.QueueFull:
                pass

        for loop, queue in subscribers:
            loop.call_soon_threadsafe(enqueue, queue)

    def update_line(self, run_id: str, line: Line, inside_side: int) -> VideoTestRun:
        with self.lock:
            run = self.current
            if run is None or run.run_id != run_id or run.status not in {"queued", "running"}:
                raise RuntimeError("çizgi yalnızca çalışan testte güncellenebilir")
            run.line = line
            run.inside_side = inside_side
            run.line_revision += 1
            return run

    def _run(self, run: VideoTestRun, initial_occupancy: int) -> None:
        source = run.source
        if source is None:
            return
        capture = cv2.VideoCapture(str(source))
        writer = None
        raw_output = self.output_dir / f"{run.run_id}_raw.avi"
        try:
            if not capture.isOpened():
                raise RuntimeError("video açılamadı")
            total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            source_fps = capture.get(cv2.CAP_PROP_FPS)
            source_fps = source_fps if source_fps and source_fps > 0 else run.fps
            output_fps = min(run.fps, source_fps)
            detector = PersonDetector(self.model, self.confidence)
            with self.lock:
                line = run.line
                inside_side = run.inside_side
                line_revision = run.line_revision
            if line is None:
                raise RuntimeError("test çizgisi bulunamadı")
            counter = LineCrossingCounter(line, initial_occupancy, inside_side)
            with self.lock:
                run.status = "running"
                run.total_frames = round(total_frames * output_fps / source_fps) if total_frames else 0

            started = time.perf_counter()
            events = 0
            source_frame = 0
            next_sample_time = 0.0
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                source_time = source_frame / source_fps
                source_frame += 1
                if source_time + 1e-9 < next_sample_time:
                    continue
                next_sample_time += 1 / output_fps
                with self.lock:
                    if run.line_revision != line_revision and run.line is not None:
                        line = run.line
                        inside_side = run.inside_side
                        line_revision = run.line_revision
                        counter.line = line
                        counter.inside_side = inside_side
                        counter.previous_sides.clear()
                        counter.pending_sides.clear()
                encoded, jpeg = cv2.imencode(".jpg", frame)
                if not encoded:
                    continue
                annotated, _, tracks = detector.process(jpeg.tobytes(), track=True)
                frame_events = counter.update(tracks)
                events += len(frame_events)
                annotated_frame = cv2.imdecode(np.frombuffer(annotated, dtype=np.uint8), cv2.IMREAD_COLOR)
                if annotated_frame is None:
                    continue
                (x1, y1), (x2, y2) = line.scaled(annotated_frame.shape[1], annotated_frame.shape[0])
                cv2.line(annotated_frame, (x1, y1), (x2, y2), (0, 255, 255), 3)
                encoded_annotated, latest_jpeg = cv2.imencode(".jpg", annotated_frame)
                if encoded_annotated and run.latest:
                    live_jpeg = latest_jpeg.tobytes()
                    run.latest.write_bytes(live_jpeg)
                    self.publish(run.run_id, live_jpeg)
                if writer is None:
                    height, width = annotated_frame.shape[:2]
                    writer = cv2.VideoWriter(
                        str(raw_output), cv2.VideoWriter_fourcc(*"MJPG"), output_fps, (width, height)
                    )
                    if not writer.isOpened():
                        raise RuntimeError("işlenmiş video oluşturulamadı")
                writer.write(annotated_frame)
                with self.lock:
                    run.processed_frames += 1
                    for event in frame_events:
                        run.events.append({**event, "frame": run.processed_frames})
                    run.events = run.events[-100:]
                    run.result = {
                        "occupancy": counter.occupancy,
                        "total_entries": counter.total_entries,
                        "total_exits": counter.total_exits,
                        "events": events,
                        "processing_ms": round((time.perf_counter() - started) * 1000, 2),
                        "processing_fps": round(run.processed_frames / max(time.perf_counter() - started, 0.001), 2),
                    }
                    target_elapsed = run.processed_frames / output_fps
                delay = target_elapsed - (time.perf_counter() - started)
                if delay > 0:
                    time.sleep(delay)

            if writer is None:
                raise RuntimeError("videoda işlenebilir kare bulunamadı")
            writer.release()
            writer = None
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_output),
                 "-c:v", "libopenh264", "-pix_fmt", "yuv420p", str(run.output)],
                check=True,
                timeout=300,
            )
            with self.lock:
                run.result = {
                    "occupancy": counter.occupancy,
                    "total_entries": counter.total_entries,
                    "total_exits": counter.total_exits,
                    "events": events,
                    "processing_ms": round((time.perf_counter() - started) * 1000, 2),
                    "processing_fps": round(run.processed_frames / max(time.perf_counter() - started, 0.001), 2),
                }
                run.status = "completed"
        except Exception as exc:
            with self.lock:
                run.status = "failed"
                run.error = str(exc)
        finally:
            capture.release()
            if writer is not None:
                writer.release()
            try:
                source.unlink()
            except FileNotFoundError:
                pass
            raw_output.unlink(missing_ok=True)
