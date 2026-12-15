"""Start the local camera occupancy server."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

from aiohttp import web

from server.ai.occupancy_tracker import Line
from server.config import DATA, MODELS
from server.database import OccupancyDatabase
from server.camera_manager import CameraManager
from server.video_test import VideoTestRunner
from server.web import create_app

DEFAULT_MODEL = MODELS / "yolo26n.pt"
MODEL_URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt"
MODEL_SHA256 = "9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef"


def download_default_model() -> None:
    DEFAULT_MODEL.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    print("YOLO26n ağırlıkları Ultralytics’ten indiriliyor…", flush=True)
    try:
        with urlopen(MODEL_URL, timeout=30) as response:
            with tempfile.NamedTemporaryFile(dir=DEFAULT_MODEL.parent, delete=False) as file:
                temporary = Path(file.name)
                shutil.copyfileobj(response, file)
        with temporary.open("rb") as file:
            checksum = hashlib.file_digest(file, "sha256").hexdigest()
        if checksum != MODEL_SHA256:
            raise ValueError("İndirilen modelin SHA-256 özeti eşleşmedi.")
        temporary.replace(DEFAULT_MODEL)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


async def run_server(args: argparse.Namespace) -> None:
    database = OccupancyDatabase()
    await database.start()
    if database.enabled:
        print("İstatistik depolama: PostgreSQL", flush=True)
    elif database.local_ready:
        print(f"İstatistik depolama: SQLite ({database.local_path})", flush=True)
    initial_occupancy = args.initial_occupancy
    stored_occupancy = await database.latest_occupancy(args.area_id)
    if stored_occupancy is not None:
        initial_occupancy = stored_occupancy

    values = [float(value) for value in args.line.split(",")]
    line = Line(*values)
    print(f"YOLO modeli yükleniyor: {args.model}", flush=True)
    store = CameraManager(
        args.dir,
        args.model,
        args.confidence,
        line,
        initial_occupancy,
        args.inside_side,
        database.enqueue,
        area_id=args.area_id,
        camera_id=args.camera_id,
        line_config_path=DATA / "line_config.json",
    )
    video_tests = VideoTestRunner(args.model, args.confidence, DATA / "test_runs")
    app = create_app(store, database, video_tests)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, args.addr, args.port)
    await site.start()
    print(f"AI test server: http://{args.addr}:{args.port}", flush=True)
    print(f"Web arayüzü: http://<PC_IP>:{args.port}/", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await database.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--addr", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--model", type=Path, help="Yerel model dosyasının yolu")
    parser.add_argument("--dir", type=Path, default=DATA / "captures_ai")
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--line", default="0.5,0.05,0.5,0.95", help="normalized x1,y1,x2,y2")
    parser.add_argument("--inside-side", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--initial-occupancy", type=int, default=0)
    parser.add_argument("--camera-id", default="cam-01")
    parser.add_argument("--area-id", default="main")
    args = parser.parse_args()
    try:
        values = [float(value) for value in args.line.split(",")]
        if len(values) != 4:
            raise ValueError
    except (TypeError, ValueError) as exc:
        parser.error(f"--line biçimi x1,y1,x2,y2 olmalı: {exc}")
    if args.model is None:
        args.model = DEFAULT_MODEL
        if not args.model.is_file():
            try:
                download_default_model()
            except (OSError, ValueError) as exc:
                parser.error(f"Varsayılan model indirilemedi: {exc}. Yerel dosya için --model kullanın.")
    elif not args.model.is_file():
        parser.error(f"Model bulunamadı: {args.model}")
    asyncio.run(run_server(args))


if __name__ == "__main__":
    main()
