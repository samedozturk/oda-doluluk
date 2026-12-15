#!/usr/bin/env python3
"""Send a recorded video to the AI server as if it were an ESP camera."""

from __future__ import annotations

import argparse
import asyncio
import time
from pathlib import Path

import aiohttp
import cv2


async def drain_acknowledgements(ws: aiohttp.ClientWebSocketResponse) -> None:
    try:
        async for message in ws:
            if message.type == aiohttp.WSMsgType.ERROR:
                return
    except (aiohttp.ClientConnectionError, asyncio.CancelledError):
        return


async def send_video(args: argparse.Namespace) -> None:
    capture = cv2.VideoCapture(str(args.video))
    if not capture.isOpened():
        raise RuntimeError(f"video açılamadı: {args.video}")
    source_fps = capture.get(cv2.CAP_PROP_FPS)
    fps = args.fps or (source_fps if source_fps and source_fps > 0 else 5.0)
    interval = 1.0 / fps
    frame_number = 0
    url = f"{args.server.rstrip('/')}/ws/cameras/{args.camera_id}/frames"
    print(f"Video gönderiliyor: {args.video}")
    print(f"WebSocket: {url} | FPS: {fps:.2f} | boyut: {args.width}px")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(url, max_msg_size=10 * 1024 * 1024) as ws:
                ack_task = asyncio.create_task(drain_acknowledgements(ws))
                started = time.monotonic()
                try:
                    while True:
                        ok, frame = capture.read()
                        if not ok:
                            if not args.loop:
                                break
                            capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            continue
                        height, width = frame.shape[:2]
                        if width > args.width:
                            new_height = round(height * args.width / width)
                            frame = cv2.resize(frame, (args.width, new_height), interpolation=cv2.INTER_AREA)
                        encoded, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, args.quality])
                        if not encoded:
                            continue
                        await ws.send_bytes(jpeg.tobytes())
                        frame_number += 1
                        delay = started + frame_number * interval - time.monotonic()
                        if delay > 0:
                            await asyncio.sleep(delay)
                finally:
                    ack_task.cancel()
                    await asyncio.gather(ack_task, return_exceptions=True)
    finally:
        capture.release()
    print(f"Video tamamlandı: {frame_number} kare gönderildi")


def main() -> None:
    parser = argparse.ArgumentParser(description="MP4 videosunu ESP32-CAM gibi AI sunucusuna gönderir")
    parser.add_argument("video", type=Path, help="MP4/AVI/MOV video dosyası")
    parser.add_argument("--server", default="ws://127.0.0.1:8080")
    parser.add_argument("--camera-id", default="video-test")
    parser.add_argument("--fps", type=float, default=0, help="0 ise videonun FPS değerini kullanır")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--quality", type=int, default=80, choices=range(30, 101))
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    if not args.video.exists():
        parser.error(f"video bulunamadı: {args.video}")
    asyncio.run(send_video(args))


if __name__ == "__main__":
    main()
