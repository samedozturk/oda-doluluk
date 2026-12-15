"""HTTP and WebSocket routes for the web panel and camera inputs."""

from __future__ import annotations

import asyncio
import re
import tempfile
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

from server.ai.occupancy_tracker import Line
from server.config import DATA, MAX_BYTES, ROOT
from server.database import OccupancyDatabase
from server.camera_manager import CameraManager
from server.camera_sources import CameraSources, readable_video, validate_source
from server.video_test import VideoTestRunner


async def index(_: web.Request) -> web.FileResponse:
    return web.FileResponse(ROOT / "frontend" / "index.html")


async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok\n")


async def upload_video_test(request: web.Request) -> web.Response:
    runner = request.app["video_tests"]
    reader = await request.multipart()
    upload_dir = DATA / "test_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    initial_occupancy = 0
    field = await reader.next()
    while field is not None:
        if field.name == "video" and field.filename:
            suffix = Path(field.filename).suffix.lower()
            if suffix not in {".mp4", ".mov", ".avi", ".mkv"}:
                raise web.HTTPUnsupportedMediaType(text="desteklenen video biçimleri: mp4, mov, avi, mkv")
            with tempfile.NamedTemporaryFile(dir=upload_dir, suffix=suffix, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                while chunk := await field.read_chunk():
                    temporary.write(chunk)
        elif field.name == "initial_occupancy":
            try:
                initial_occupancy = max(0, int((await field.text()).strip() or "0"))
            except ValueError:
                raise web.HTTPBadRequest(text="başlangıç doluluğu sayı olmalı")
        field = await reader.next()
    if temporary_path is None:
        raise web.HTTPBadRequest(text="video alanı gerekli")
    try:
        run = runner.prepare(temporary_path)
    except RuntimeError as exc:
        temporary_path.unlink(missing_ok=True)
        raise web.HTTPConflict(text=str(exc))
    return web.json_response(runner.status(run.run_id), status=201)


async def start_video_test(request: web.Request) -> web.Response:
    runner = request.app["video_tests"]
    try:
        data = await request.json()
        values = [float(data[key]) for key in ("x1", "y1", "x2", "y2")]
        inside_side = int(data["inside_side"])
        initial_occupancy = int(data.get("initial_occupancy", 0))
        fps = float(data.get("fps", 5))
        if inside_side not in (-1, 1) or initial_occupancy < 0 or not 0.5 <= fps <= 30 or not all(0 <= value <= 1 for value in values):
            raise ValueError
        run = runner.start(
            request.match_info["run_id"],
            Line(*values),
            inside_side,
            initial_occupancy,
            fps,
        )
        return web.json_response(runner.status(run.run_id), status=202)
    except (KeyError, TypeError, ValueError):
        raise web.HTTPBadRequest(text="geçersiz video testi ayarı")
    except RuntimeError as exc:
        raise web.HTTPConflict(text=str(exc))


async def update_video_test_line(request: web.Request) -> web.Response:
    try:
        data = await request.json()
        values = [float(data[key]) for key in ("x1", "y1", "x2", "y2")]
        inside_side = int(data["inside_side"])
        if inside_side not in (-1, 1) or not all(0 <= value <= 1 for value in values):
            raise ValueError
        run = request.app["video_tests"].update_line(
            request.match_info["run_id"], Line(*values), inside_side
        )
        return web.json_response(request.app["video_tests"].status(run.run_id))
    except (KeyError, TypeError, ValueError):
        raise web.HTTPBadRequest(text="geçersiz çizgi ayarı")
    except RuntimeError as exc:
        raise web.HTTPConflict(text=str(exc))


async def video_test_status(request: web.Request) -> web.Response:
    try:
        return web.json_response(request.app["video_tests"].status(request.match_info["run_id"]))
    except KeyError:
        raise web.HTTPNotFound(text="video testi bulunamadı")


async def video_test_output(request: web.Request) -> web.FileResponse:
    try:
        return web.FileResponse(request.app["video_tests"].video_path(request.match_info["run_id"]))
    except KeyError:
        raise web.HTTPNotFound(text="işlenmiş video bulunamadı")


async def video_test_latest(request: web.Request) -> web.FileResponse:
    try:
        return web.FileResponse(request.app["video_tests"].latest_path(request.match_info["run_id"]))
    except KeyError:
        raise web.HTTPNotFound(text="henüz AI karesi bulunamadı")


async def video_test_stream(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(max_msg_size=MAX_BYTES)
    await ws.prepare(request)
    runner = request.app["video_tests"]
    run_id = request.match_info["run_id"]
    try:
        queue = runner.subscribe(run_id, asyncio.get_running_loop())
        while not ws.closed:
            try:
                image = await asyncio.wait_for(queue.get(), timeout=1)
            except asyncio.TimeoutError:
                continue
            await ws.send_bytes(image)
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    except KeyError:
        await ws.close(code=1008, message=b"video testi bulunamadi")
    finally:
        if "queue" in locals():
            runner.unsubscribe(run_id, queue)
    return ws


async def video_test_preview(request: web.Request) -> web.FileResponse:
    try:
        return web.FileResponse(request.app["video_tests"].preview_path(request.match_info["run_id"]))
    except KeyError:
        raise web.HTTPNotFound(text="video önizlemesi bulunamadı")


async def video_test_source(request: web.Request) -> web.FileResponse:
    try:
        return web.FileResponse(request.app["video_tests"].source_path(request.match_info["run_id"]))
    except KeyError:
        raise web.HTTPNotFound(text="test videosu bulunamadı")


async def latest(request: web.Request) -> web.Response:
    camera_id = request.query.get("camera_id", "cam-01")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        raise web.HTTPBadRequest(text="geçersiz kamera kimliği")
    result = request.app["store"].latest_result_for(camera_id)
    if result is None:
        raise web.HTTPNotFound(text="no AI result yet")
    return web.json_response(result)


async def occupancy(request: web.Request) -> web.Response:
    return web.json_response(request.app["store"].snapshot())


async def cameras(request: web.Request) -> web.Response:
    return web.json_response(request.app["store"].camera_summaries())


async def sources(request: web.Request) -> web.Response:
    return web.json_response(request.app["sources"].summaries())


async def add_source(request: web.Request) -> web.Response:
    try:
        data = await request.json()
        if data["kind"] == "video":
            raise ValueError("Video için dosya yükleyin.")
        request.app["sources"].add(data["camera_id"], data["kind"], data["source"])
    except (KeyError, TypeError, ValueError) as exc:
        raise web.HTTPBadRequest(text=str(exc)) from None
    except OSError:
        raise web.HTTPServiceUnavailable(text="Kamera kaynakları dosyasına yazılamadı.") from None
    return web.json_response({"status": "connecting"}, status=201)


async def add_video_source(request: web.Request) -> web.Response:
    sources = request.app["sources"]
    sources.video_dir.mkdir(parents=True, exist_ok=True)
    temporary = final = None
    camera_id = None
    added = False
    try:
        reader = await request.multipart()
        async for field in reader:
            if field.name == "camera_id":
                value = await field.read_chunk(1024)
                if not field.at_eof():
                    raise ValueError("Kamera kimliği çok uzun.")
                camera_id = value.decode("utf-8")
            elif field.name == "video" and field.filename:
                suffix = Path(field.filename).suffix.lower()
                if temporary or suffix not in {".mp4", ".mov", ".avi", ".mkv"}:
                    raise ValueError("MP4, MOV, AVI veya MKV dosyası seçin.")
                final = sources.video_dir / f"{uuid.uuid4().hex}{suffix}"
                with tempfile.NamedTemporaryFile(dir=sources.video_dir, suffix=suffix, delete=False) as file:
                    temporary = Path(file.name)
                    size = 0
                    while chunk := await field.read_chunk():
                        size += len(chunk)
                        if size > 500 * 1024 * 1024:
                            raise ValueError("Video 500 MB sınırını aşıyor.")
                        file.write(chunk)
        if not camera_id or not temporary or not final:
            raise ValueError("Kamera kimliği ve video gerekli.")
        validate_source(camera_id, "video", final.name)
        if not await asyncio.to_thread(readable_video, temporary):
            raise ValueError("Video açılamadı.")
        temporary.replace(final)
        sources.add(camera_id, "video", final.name)
        added = True
    except (TypeError, ValueError, UnicodeError) as exc:
        raise web.HTTPBadRequest(text=str(exc)) from None
    except OSError:
        raise web.HTTPServiceUnavailable(text="Video kaynağı diske kaydedilemedi.") from None
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
        if final and not added:
            final.unlink(missing_ok=True)
    return web.json_response({"status": "connecting"}, status=201)


async def remove_source(request: web.Request) -> web.Response:
    camera_id = request.match_info["camera_id"]
    try:
        removed = request.app["sources"].remove(camera_id)
    except KeyError:
        try:
            request.app["store"].forget_camera(camera_id, offline_only=True)
        except ValueError as exc:
            raise web.HTTPConflict(text=str(exc)) from None
        removed = None
    except OSError:
        raise web.HTTPServiceUnavailable(text="Kamera kaynakları dosyasına yazılamadı.") from None
    if removed:
        thread, path = removed
        await asyncio.to_thread(thread.join, 6)
        if not thread.is_alive():
            path.unlink(missing_ok=True)
    return web.json_response({"status": "removed"})


async def start_sources(app: web.Application) -> None:
    app["sources"].start()


async def close_sources(app: web.Application) -> None:
    await app["sources"].close()


async def stats(request: web.Request) -> web.Response:
    period = request.query.get("period", "hourly")
    if period not in {"hourly", "daily"}:
        raise web.HTTPBadRequest(text="period hourly veya daily olmalı")
    result = await request.app["database"].stats(period, request.app["store"].area_id)
    return web.json_response(result)


async def events(request: web.Request) -> web.Response:
    try:
        limit = min(max(int(request.query.get("limit", "20")), 1), 100)
    except ValueError:
        raise web.HTTPBadRequest(text="limit bir tam sayı olmalı.") from None
    database = request.app["database"]
    area_id = request.app["store"].area_id
    if database.enabled:
        result = await database.recent_events(area_id, limit)
    else:
        result = list(request.app["store"].recent_events)[:limit]
    return web.json_response(result)


async def line_config(request: web.Request) -> web.Response:
    store = request.app["store"]
    camera_id = request.match_info.get("camera_id", request.query.get("camera_id", "cam-01"))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        raise web.HTTPBadRequest(text="geçersiz kamera kimliği")
    return web.json_response(store.line_config(camera_id))


async def update_line(request: web.Request) -> web.Response:
    store = request.app["store"]
    try:
        data = await request.json()
        values = [float(data[key]) for key in ("x1", "y1", "x2", "y2")]
        inside_side = int(data["inside_side"])
        if inside_side not in (-1, 1) or not all(0 <= value <= 1 for value in values):
            raise ValueError
        line = Line(*values)
    except (KeyError, TypeError, ValueError):
        raise web.HTTPBadRequest(text="geçersiz çizgi ayarı")
    camera_id = request.match_info.get("camera_id", request.query.get("camera_id", "cam-01"))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        raise web.HTTPBadRequest(text="geçersiz kamera kimliği")
    try:
        store.configure_line(camera_id, line, inside_side)
    except OSError:
        raise web.HTTPServiceUnavailable(text="Çizgi ayarı diske kaydedilemedi.") from None
    return await line_config(request)


async def reset_occupancy(request: web.Request) -> web.Response:
    store = request.app["store"]
    store.reset_occupancy()
    return await occupancy(request)


async def reset_logs(request: web.Request) -> web.Response:
    store = request.app["store"]
    store.reset_logs()
    await request.app["database"].clear_history()
    return web.json_response({"status": "cleared"})


async def accept_frame(request: web.Request, camera_id: str, image: bytes) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        raise web.HTTPBadRequest(text="geçersiz kamera kimliği")
    if not image or len(image) > MAX_BYTES:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_BYTES, actual_size=len(image))
    if image[:2] != b"\xff\xd8":
        raise web.HTTPUnsupportedMediaType(text="body must be a JPEG")
    store = request.app["store"]
    item = store.accept(camera_id, image)
    await store.publish(camera_id, image)
    return item


async def post_frame(request: web.Request) -> web.Response:
    parts = request.path.strip("/").split("/")
    if len(parts) != 4 or parts[:2] != ["api", "cameras"] or parts[3] != "frames":
        raise web.HTTPNotFound()
    item = await accept_frame(request, parts[2], await request.read())
    return web.json_response(item, status=202)


async def camera_websocket(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(max_msg_size=MAX_BYTES)
    await ws.prepare(request)
    camera_id = request.match_info["camera_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        await ws.close(code=1008, message=b"invalid camera id")
        return ws
    request.app["store"].ensure_camera(camera_id)
    print(f"[WS] camera connected id={camera_id}", flush=True)
    try:
        async for message in ws:
            if message.type == WSMsgType.BINARY:
                item = await accept_frame(request, camera_id, message.data)
                await ws.send_json(item)
            elif message.type == WSMsgType.ERROR:
                break
    finally:
        print(f"[WS] camera disconnected id={camera_id}", flush=True)
    return ws


async def browser_websocket(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_BYTES)
    await ws.prepare(request)
    store = request.app["store"]
    camera_id = request.query.get("camera_id", "cam-01")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", camera_id):
        await ws.close(code=1008, message=b"invalid camera id")
        return ws
    queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=1)
    store.stream_queues.setdefault(camera_id, set()).add(queue)

    async def send_frames() -> None:
        try:
            while True:
                await ws.send_bytes(await queue.get())
        except ConnectionResetError:
            await ws.close()

    sender = asyncio.create_task(send_frames())
    try:
        async for _ in ws:
            pass
    finally:
        store.stream_queues[camera_id].discard(queue)
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
    return ws


async def saved_frame(request: web.Request) -> web.Response:
    frame_id = request.match_info["frame_id"]
    kind = request.match_info["kind"]
    if kind not in {"image", "annotated"} or not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9]{6}_[A-Za-z0-9_-]{1,64}", frame_id):
        raise web.HTTPNotFound(text="frame not found")
    suffix = "_annotated" if kind == "annotated" else ""
    path = request.app["store"].directory / f"{frame_id}{suffix}.jpg"
    try:
        image = path.read_bytes()
    except (FileNotFoundError, IsADirectoryError):
        raise web.HTTPNotFound(text="frame not found") from None
    return web.Response(body=image, content_type="image/jpeg")

async def legacy_mjpeg(request: web.Request) -> web.StreamResponse:
    response = web.StreamResponse(headers={"Content-Type": "multipart/x-mixed-replace; boundary=frame"})
    await response.prepare(request)
    store = request.app["store"]
    camera_id = request.query.get("camera_id", "cam-01")
    queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=1)
    store.stream_queues.setdefault(camera_id, set()).add(queue)
    try:
        while True:
            image = await queue.get()
            await response.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(image)).encode() + b"\r\n\r\n" + image + b"\r\n")
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        store.stream_queues.get(camera_id, set()).discard(queue)
    return response


def create_app(store: CameraManager, database: OccupancyDatabase, video_tests: VideoTestRunner) -> web.Application:
    app = web.Application(client_max_size=500 * 1024 * 1024)
    app["store"] = store
    app["database"] = database
    app["video_tests"] = video_tests
    app["sources"] = CameraSources(store, DATA / "runtime" / "camera_sources.json")
    app.on_startup.append(start_sources)
    app.on_cleanup.append(close_sources)
    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_post("/api/video-tests", upload_video_test)
    app.router.add_post("/api/video-tests/{run_id}/start", start_video_test)
    app.router.add_post("/api/video-tests/{run_id}/line", update_video_test_line)
    app.router.add_get("/api/video-tests/{run_id}", video_test_status)
    app.router.add_get("/api/video-tests/{run_id}/preview", video_test_preview)
    app.router.add_get("/api/video-tests/{run_id}/source", video_test_source)
    app.router.add_get("/api/video-tests/{run_id}/latest", video_test_latest)
    app.router.add_get("/ws/video-tests/{run_id}/stream", video_test_stream)
    app.router.add_get("/api/video-tests/{run_id}/video", video_test_output)
    app.router.add_get("/api/frames/latest", latest)
    app.router.add_get("/api/cameras", cameras)
    app.router.add_get("/api/sources", sources)
    app.router.add_post("/api/sources", add_source)
    app.router.add_post("/api/sources/video", add_video_source)
    app.router.add_delete("/api/sources/{camera_id}", remove_source)
    app.router.add_get("/api/occupancy", occupancy)
    app.router.add_get("/api/stats", stats)
    app.router.add_get("/api/events", events)
    app.router.add_get("/api/config/line", line_config)
    app.router.add_post("/api/config/line", update_line)
    app.router.add_get("/api/cameras/{camera_id}/line", line_config)
    app.router.add_post("/api/cameras/{camera_id}/line", update_line)
    app.router.add_post("/api/occupancy/reset", reset_occupancy)
    app.router.add_post("/api/logs/reset", reset_logs)
    app.router.add_post("/api/cameras/{camera_id}/frames", post_frame)
    app.router.add_get("/ws/cameras/{camera_id}/frames", camera_websocket)
    app.router.add_get("/ws/stream", browser_websocket)
    app.router.add_get("/stream", legacy_mjpeg)
    app.router.add_get("/api/frames/{frame_id}/{kind}", saved_frame)
    app.router.add_static("/static", ROOT / "frontend")
    return app
