"""Start the local camera occupancy server."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from aiohttp import web

from server.ai.occupancy_tracker import Line
from server.config import DATA, MODELS
from server.database import OccupancyDatabase
from server.camera_manager import CameraManager
from server.video_test import VideoTestRunner
from server.web import create_app

async def run_server(args: argparse.Namespace) -> None:
    database = OccupancyDatabase()
    await database.start()
    initial_occupancy = args.initial_occupancy
    if database.enabled:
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
    parser.add_argument("--model", type=Path, default=MODELS / "yolo26n.pt")
    parser.add_argument("--dir", type=Path, default=DATA / "captures_ai")
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--line", default="0.5,0.05,0.5,0.95", help="normalized x1,y1,x2,y2")
    parser.add_argument("--inside-side", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--initial-occupancy", type=int, default=0)
    parser.add_argument("--camera-id", default="cam-01")
    parser.add_argument("--area-id", default="main")
    args = parser.parse_args()
    if not args.model.exists():
        parser.error(f"model not found: {args.model}")
    try:
        values = [float(value) for value in args.line.split(",")]
        if len(values) != 4:
            raise ValueError
    except (TypeError, ValueError) as exc:
        parser.error(f"--line biçimi x1,y1,x2,y2 olmalı: {exc}")
    asyncio.run(run_server(args))


if __name__ == "__main__":
    main()
