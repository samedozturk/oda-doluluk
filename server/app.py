"""Start the local camera occupancy server."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from server.ai.occupancy_tracker import Line
from server.config import DATA, MODELS
from server.database import OccupancyDatabase
from server.frame_store import FrameStore
from server.video_test import VideoTestRunner
from server.web import create_app

async def run_server(args: argparse.Namespace) -> None:
    database = OccupancyDatabase()
    await database.start()
    initial_occupancy = args.initial_occupancy
    if database.enabled:
        stored_occupancy = await database.latest_occupancy(args.camera_id)
        if stored_occupancy is not None:
            initial_occupancy = stored_occupancy

    values = [float(value) for value in args.line.split(",")]
    line_values = {"x1": values[0], "y1": values[1], "x2": values[2], "y2": values[3], "inside_side": args.inside_side}
    line_path = DATA / "line_config.json"
    if line_path.exists():
        try:
            line_values.update(json.loads(line_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    line = Line(line_values["x1"], line_values["y1"], line_values["x2"], line_values["y2"])
    print(f"YOLO modeli yükleniyor: {args.model}", flush=True)
    store = FrameStore(args.dir, args.model, args.confidence, line, initial_occupancy, line_values["inside_side"], database.enqueue)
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
