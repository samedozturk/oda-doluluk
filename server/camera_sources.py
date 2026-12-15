"""Connect USB, network and recorded video sources to the camera manager."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import cv2

from server.config import write_json_atomic

logger = logging.getLogger(__name__)


def validate_source(camera_id: str, kind: str, source: str | int) -> None:
    if not isinstance(camera_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        raise ValueError("Kamera kimliği yalnızca harf, rakam, _ ve - içerebilir.")
    if kind == "usb":
        if type(source) is not int or not 0 <= source <= 32:
            raise ValueError("USB kamera numarası 0 ile 32 arasında olmalı.")
    elif kind == "network":
        if not isinstance(source, str) or any(char.isspace() for char in source):
            raise ValueError("Geçerli bir RTSP veya HTTP yayın adresi girin.")
        try:
            url = urlsplit(source)
            if url.scheme not in {"rtsp", "rtsps", "http", "https"} or not url.hostname:
                raise ValueError
            _ = url.port
        except ValueError:
            raise ValueError("Geçerli bir RTSP veya HTTP yayın adresi girin.") from None
    elif kind == "video":
        if not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{32}\.(mp4|mov|avi|mkv)", source):
            raise ValueError("Geçersiz video kaynağı.")
    else:
        raise ValueError("Desteklenen kaynaklar USB, ağ yayını ve videodur.")


def readable_video(path: Path) -> bool:
    capture = cv2.VideoCapture(str(path))
    try:
        return capture.isOpened() and capture.read()[0]
    finally:
        capture.release()


class CameraSources:
    def __init__(self, store, path: Path) -> None:
        self.store = store
        self.path = path
        self.configs: dict[str, dict] = {}
        self.connections: dict[str, tuple[threading.Event, threading.Thread]] = {}
        self.statuses: dict[str, str] = {}
        self.lock = threading.Lock()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.video_dir = path.parent / "videos"
        self.config_blocked = False
        self._load()

    def _load(self) -> None:
        try:
            contents = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except UnicodeError:
            self._quarantine_config()
            return
        except OSError:
            self.config_blocked = True
            logger.error("Kamera kaynakları dosyası okunamadı: %s", self.path)
            return

        try:
            configs = json.loads(contents)
            if not isinstance(configs, dict):
                raise ValueError
            for camera_id, config in configs.items():
                validate_source(camera_id, config["kind"], config["source"])
        except (KeyError, TypeError, ValueError):
            self._quarantine_config()
            return
        self.configs = configs

    def _quarantine_config(self) -> None:
        backup = self.path.with_name(f"{self.path.name}.invalid-{time.time_ns()}")
        try:
            self.path.rename(backup)
        except OSError:
            self.config_blocked = True
            logger.error("Bozuk kamera kaynakları dosyası korunuyor: %s", self.path)
        else:
            logger.warning("Bozuk kamera kaynakları dosyası yedeklendi: %s", backup)

    def _save(self, configs: dict[str, dict]) -> None:
        if self.config_blocked:
            raise OSError("Kamera kaynakları dosyası güvenli biçimde yazılamıyor.")
        write_json_atomic(self.path, configs)

    def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        for camera_id in self.configs:
            self.store.ensure_camera(camera_id)
            self._connect(camera_id)

    def _connect(self, camera_id: str) -> None:
        stop = threading.Event()
        config = self.configs[camera_id]
        thread = threading.Thread(target=self._capture, args=(camera_id, config, stop), daemon=True)
        self.connections[camera_id] = (stop, thread)
        thread.start()

    def _status(self, camera_id: str, status: str, stop: threading.Event) -> None:
        with self.lock:
            if not stop.is_set():
                self.statuses[camera_id] = status

    def _reset_video_tracking(self, camera_id: str, stop: threading.Event) -> None:
        with self.lock:
            if not stop.is_set():
                self.store.reset_tracking(camera_id)

    def _capture(self, camera_id: str, config: dict, stop: threading.Event) -> None:
        while not stop.is_set():
            capture = None
            try:
                self._status(camera_id, "connecting", stop)
                if config["kind"] == "usb":
                    capture = cv2.VideoCapture(config["source"])
                elif config["kind"] == "video":
                    capture = cv2.VideoCapture(str(self.video_dir / config["source"]))
                else:
                    capture = cv2.VideoCapture(config["source"], cv2.CAP_FFMPEG, [
                        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                        cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
                    ])
                if not capture.isOpened():
                    raise RuntimeError("capture unavailable")
                next_frame = 0.0
                video = config["kind"] == "video"
                if video:
                    fps = capture.get(cv2.CAP_PROP_FPS)
                    fps = fps if math.isfinite(fps) and fps > 0 else 25.0
                    deadline = time.monotonic()
                    self._reset_video_tracking(camera_id, stop)
                while not stop.is_set():
                    ok, frame = capture.read()
                    if not ok:
                        if video and capture.set(cv2.CAP_PROP_POS_FRAMES, 0):
                            self._reset_video_tracking(camera_id, stop)
                            deadline = time.monotonic()
                            next_frame = 0.0
                            continue
                        break
                    if video:
                        if stop.wait(max(0, deadline - time.monotonic())):
                            break
                        deadline += 1 / fps
                    now = time.monotonic()
                    if now < next_frame:
                        continue
                    # shortcut: 5 FPS per source, tune after measuring crossing accuracy on real cameras.
                    next_frame = now + 0.2
                    ok, jpeg = cv2.imencode(".jpg", frame)
                    if not ok:
                        continue
                    image = jpeg.tobytes()
                    with self.lock:
                        if stop.is_set():
                            break
                        self.store.accept(camera_id, image)
                    if self.loop:
                        self.loop.call_soon_threadsafe(self._publish, camera_id, image, stop)
                    self._status(camera_id, "connected", stop)
            except (OSError, RuntimeError, cv2.error):
                pass
            finally:
                if capture is not None:
                    capture.release()
            if not stop.is_set():
                self._status(camera_id, "reconnecting", stop)
                stop.wait(3)

    def _publish(self, camera_id: str, image: bytes, stop: threading.Event) -> None:
        if not stop.is_set():
            asyncio.create_task(self.store.publish(camera_id, image))

    def add(self, camera_id: str, kind: str, source: str | int) -> None:
        validate_source(camera_id, kind, source)
        if camera_id in self.configs:
            raise ValueError("Bu kamera kimliği zaten kayıtlı.")
        if any(item == {"kind": kind, "source": source} for item in self.configs.values()):
            raise ValueError("Bu kaynak zaten başka bir kameraya bağlı.")
        if any(item["camera_id"] == camera_id and item["online"] for item in self.store.camera_summaries()):
            raise ValueError("Bu kamera kimliğinden zaten görüntü geliyor.")
        configs = {**self.configs, camera_id: {"kind": kind, "source": source}}
        self._save(configs)
        self.configs = configs
        self.store.ensure_camera(camera_id)
        self._connect(camera_id)

    def remove(self, camera_id: str) -> tuple[threading.Thread, Path] | None:
        if camera_id not in self.configs:
            raise KeyError(camera_id)
        config = self.configs[camera_id]
        configs = {key: value for key, value in self.configs.items() if key != camera_id}
        self._save(configs)
        self.configs = configs
        stop, thread = self.connections.pop(camera_id)
        with self.lock:
            stop.set()
            self.statuses.pop(camera_id, None)
            self.store.forget_camera(camera_id)
        if config["kind"] == "video":
            return thread, self.video_dir / config["source"]
        return None

    def summaries(self) -> list[dict]:
        with self.lock:
            return [
                {"camera_id": camera_id, "kind": config["kind"], "status": self.statuses.get(camera_id, "connecting")}
                for camera_id, config in self.configs.items()
            ]

    async def close(self) -> None:
        threads = []
        for stop, thread in self.connections.values():
            stop.set()
            threads.append(thread)
        await asyncio.gather(*(asyncio.to_thread(thread.join, 6) for thread in threads))
