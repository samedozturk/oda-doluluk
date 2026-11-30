"""Optional PostgreSQL persistence for occupancy events and time-series samples."""

from __future__ import annotations

import asyncio
import os
from typing import Any


class OccupancyDatabase:
    def __init__(self) -> None:
        self.url = os.getenv("DATABASE_URL", "")
        self.pool: Any = None
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.task: asyncio.Task[None] | None = None
        self.enabled = False
        self.error: str | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.write_lock = asyncio.Lock()
        self.generation = 0

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        if not self.url:
            self.error = "DATABASE_URL tanımlı değil"
            return
        try:
            import asyncpg

            self.pool = await asyncpg.create_pool(self.url, min_size=1, max_size=4)
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS occupancy_events (
                    id BIGSERIAL PRIMARY KEY,
                    area_id TEXT NOT NULL DEFAULT 'main',
                    camera_id TEXT NOT NULL,
                    occurred_at TIMESTAMPTZ NOT NULL,
                    direction TEXT NOT NULL CHECK (direction IN ('entry', 'exit')),
                    track_id INTEGER NOT NULL,
                    occupancy INTEGER NOT NULL CHECK (occupancy >= 0)
                );
                CREATE INDEX IF NOT EXISTS occupancy_events_time_idx
                    ON occupancy_events (occurred_at);
                ALTER TABLE occupancy_events
                    ADD COLUMN IF NOT EXISTS area_id TEXT NOT NULL DEFAULT 'main';
                CREATE INDEX IF NOT EXISTS occupancy_events_area_time_idx
                    ON occupancy_events (area_id, occurred_at);
                CREATE TABLE IF NOT EXISTS occupancy_samples (
                    id BIGSERIAL PRIMARY KEY,
                    area_id TEXT NOT NULL DEFAULT 'main',
                    camera_id TEXT NOT NULL,
                    observed_at TIMESTAMPTZ NOT NULL,
                    occupancy INTEGER NOT NULL CHECK (occupancy >= 0)
                );
                CREATE INDEX IF NOT EXISTS occupancy_samples_time_idx
                    ON occupancy_samples (observed_at);
                ALTER TABLE occupancy_samples
                    ADD COLUMN IF NOT EXISTS area_id TEXT NOT NULL DEFAULT 'main';
                CREATE INDEX IF NOT EXISTS occupancy_samples_area_time_idx
                    ON occupancy_samples (area_id, observed_at);
                """
            )
            self.enabled = True
            self.task = asyncio.create_task(self._worker())
        except Exception as exc:  # Database availability must not stop camera preview.
            self.error = str(exc)

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.pool:
            await self.pool.close()

    async def _worker(self) -> None:
        while True:
            record = await self.queue.get()
            try:
                await self._write(record)
            except Exception as exc:
                self.error = str(exc)
            finally:
                self.queue.task_done()

    def enqueue(self, record: dict[str, Any]) -> None:
        if not self.enabled or not self.loop:
            return
        queued_record = {**record, "generation": self.generation}
        self.loop.call_soon_threadsafe(self.queue.put_nowait, queued_record)

    async def _write(self, record: dict[str, Any]) -> None:
        if not self.pool:
            return
        if record.get("generation") != self.generation:
            return
        observed_at = record["observed_at"]
        async with self.write_lock:
            if record.get("generation") != self.generation:
                return
            async with self.pool.acquire() as connection:
                async with connection.transaction():
                    for event in record["events"]:
                        await connection.execute(
                            """
                            INSERT INTO occupancy_events
                                (area_id, camera_id, occurred_at, direction, track_id, occupancy)
                            VALUES ($1, $2, $3, $4, $5, $6)
                            """,
                            record["area_id"], record["camera_id"], observed_at,
                            event["direction"], event["track_id"], event["occupancy"],
                        )
                    if record["sample"]:
                        await connection.execute(
                            """
                            INSERT INTO occupancy_samples (area_id, camera_id, observed_at, occupancy)
                            VALUES ($1, $2, $3, $4)
                            """,
                            record["area_id"], record["camera_id"], observed_at, record["occupancy"],
                        )

    async def latest_occupancy(self, area_id: str) -> int | None:
        if not self.pool:
            return None
        value = await self.pool.fetchval(
            "SELECT occupancy FROM occupancy_samples WHERE area_id=$1 ORDER BY observed_at DESC LIMIT 1",
            area_id,
        )
        return int(value) if value is not None else None

    async def stats(self, period: str, area_id: str) -> dict[str, Any]:
        if not self.pool:
            return {"available": False, "period": period, "data": [], "message": self.error}
        if period == "daily":
            rows = await self.pool.fetch(
                """
                WITH days AS (
                    SELECT generate_series(
                        (CURRENT_DATE - INTERVAL '29 days')::date,
                        CURRENT_DATE,
                        INTERVAL '1 day'
                    )::date AS bucket
                ), sample_agg AS (
                    SELECT observed_at::date AS bucket, AVG(occupancy) AS average, MAX(occupancy) AS maximum
                    FROM occupancy_samples WHERE area_id=$1 GROUP BY observed_at::date
                ), event_agg AS (
                    SELECT occurred_at::date AS bucket,
                           COUNT(*) FILTER (WHERE direction='entry') AS entries,
                           COUNT(*) FILTER (WHERE direction='exit') AS exits
                    FROM occupancy_events WHERE area_id=$1 GROUP BY occurred_at::date
                )
                SELECT days.bucket::text AS bucket,
                       COALESCE(ROUND(sample_agg.average::numeric, 2), 0) AS average,
                       COALESCE(sample_agg.maximum, 0) AS maximum,
                       COALESCE(event_agg.entries, 0) AS entries,
                       COALESCE(event_agg.exits, 0) AS exits
                FROM days
                LEFT JOIN sample_agg ON sample_agg.bucket=days.bucket
                LEFT JOIN event_agg ON event_agg.bucket=days.bucket
                ORDER BY days.bucket
                """,
                area_id,
            )
        else:
            rows = await self.pool.fetch(
                """
                WITH hours AS (
                    SELECT generate_series(
                        date_trunc('hour', NOW()) - INTERVAL '23 hours',
                        date_trunc('hour', NOW()), INTERVAL '1 hour'
                    ) AS bucket
                ), sample_agg AS (
                    SELECT date_trunc('hour', observed_at) AS bucket, AVG(occupancy) AS average, MAX(occupancy) AS maximum
                    FROM occupancy_samples WHERE area_id=$1 GROUP BY date_trunc('hour', observed_at)
                ), event_agg AS (
                    SELECT date_trunc('hour', occurred_at) AS bucket,
                           COUNT(*) FILTER (WHERE direction='entry') AS entries,
                           COUNT(*) FILTER (WHERE direction='exit') AS exits
                    FROM occupancy_events WHERE area_id=$1 GROUP BY date_trunc('hour', occurred_at)
                )
                SELECT to_char(hours.bucket, 'YYYY-MM-DD HH24:00') AS bucket,
                       COALESCE(ROUND(sample_agg.average::numeric, 2), 0) AS average,
                       COALESCE(sample_agg.maximum, 0) AS maximum,
                       COALESCE(event_agg.entries, 0) AS entries,
                       COALESCE(event_agg.exits, 0) AS exits
                FROM hours
                LEFT JOIN sample_agg ON sample_agg.bucket=hours.bucket
                LEFT JOIN event_agg ON event_agg.bucket=hours.bucket
                ORDER BY hours.bucket
                """,
                area_id,
            )
        data = []
        for row in rows:
            data.append({
                "bucket": row["bucket"],
                "average": float(row["average"]),
                "maximum": int(row["maximum"]),
                "entries": int(row["entries"]),
                "exits": int(row["exits"]),
            })
        return {"available": True, "period": period, "data": data}

    async def recent_events(self, area_id: str, limit: int) -> list[dict[str, Any]]:
        if not self.pool:
            return []
        rows = await self.pool.fetch(
            """
            SELECT area_id, camera_id, occurred_at, direction, track_id, occupancy
            FROM occupancy_events
            WHERE area_id=$1
            ORDER BY occurred_at DESC
            LIMIT $2
            """,
            area_id, limit,
        )
        return [
            {
                "camera_id": row["camera_id"],
                "area_id": row["area_id"],
                "occurred_at": row["occurred_at"].isoformat(),
                "direction": row["direction"],
                "track_id": row["track_id"],
                "occupancy": row["occupancy"],
            }
            for row in rows
        ]

    async def clear_history(self) -> None:
        self.generation += 1
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
                self.queue.task_done()
            except asyncio.QueueEmpty:
                break
        if self.pool:
            async with self.write_lock:
                await self.pool.execute("TRUNCATE occupancy_events, occupancy_samples RESTART IDENTITY")
