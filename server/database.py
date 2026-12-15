"""Persist occupancy statistics to PostgreSQL or a local SQLite database."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from server.config import DATA

logger = logging.getLogger(__name__)

STATS_ZONE = ZoneInfo("Europe/Istanbul")
STATS_PERIODS = {"hourly": ("hour", 24), "daily": ("day", 30)}


def bucket_start(value: datetime, period: str) -> datetime:
    start = value.astimezone(STATS_ZONE).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    return start if period == "hourly" else start.replace(hour=0)


def stats_point(bucket: datetime, period: str, samples=0, average=None, maximum=None, entries=0, exits=0) -> dict:
    return {
        "bucket": bucket.strftime("%Y-%m-%d %H:00" if period == "hourly" else "%Y-%m-%d"),
        "samples": samples,
        "average": round(float(average), 2) if average is not None else None,
        "maximum": maximum,
        "entries": entries,
        "exits": exits,
    }


class OccupancyDatabase:
    def __init__(self, local_path: Path | None = None) -> None:
        self.local_path = local_path if local_path is not None else DATA / "runtime" / "statistics.sqlite3"
        self.local_ready = False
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
        if self.url:
            await self._start_postgres()
            if not self.enabled:
                return
        else:
            try:
                await asyncio.to_thread(self._start_local)
                self.local_ready = True
            except (OSError, sqlite3.Error):
                logger.error("SQLite istatistik dosyası açılamadı: %s", self.local_path)
                return
        self.task = asyncio.create_task(self._worker())

    async def _start_postgres(self) -> None:
        try:
            import asyncpg

            self.pool = await asyncpg.create_pool(self.url, min_size=1, max_size=4, timeout=5)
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
        except Exception as exc:  # Database availability must not stop camera preview.
            logger.error("PostgreSQL açılamadı (%s). İstatistik kaydı durduruldu.", type(exc).__name__)
            if self.pool:
                await self.pool.close()
                self.pool = None

    def _start_local(self) -> None:
        self.local_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.local_path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS stats_buckets (
                    area_id TEXT NOT NULL,
                    period TEXT NOT NULL,
                    bucket TEXT NOT NULL,
                    samples INTEGER NOT NULL,
                    occupancy_sum INTEGER NOT NULL,
                    maximum INTEGER,
                    entries INTEGER NOT NULL,
                    exits INTEGER NOT NULL,
                    last_occupancy INTEGER NOT NULL,
                    last_observed TEXT NOT NULL,
                    PRIMARY KEY (area_id, period, bucket)
                )
            """)

    async def close(self) -> None:
        self.loop = None
        if self.task:
            await asyncio.sleep(0)  # Let scheduled thread-safe queue submissions run before draining.
            try:
                await asyncio.wait_for(self.queue.join(), timeout=5)
            except TimeoutError:
                pass
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.pool:
            await self.pool.close()

    async def _worker(self) -> None:
        while True:
            record = await self.queue.get()
            try:
                await self._write(record)
                self.error = None
            except Exception as exc:
                self.error = str(exc)
            finally:
                self.queue.task_done()

    def enqueue(self, record: dict[str, Any]) -> None:
        loop = self.loop
        if not loop or not self.task:
            return
        queued_record = {**record, "generation": self.generation}
        loop.call_soon_threadsafe(self.queue.put_nowait, queued_record)

    def _write_local(self, record: dict[str, Any]) -> None:
        entries = sum(event["direction"] == "entry" for event in record["events"])
        exits = len(record["events"]) - entries
        observed_at = record["observed_at"]
        observed_key = observed_at.astimezone(STATS_ZONE).isoformat(timespec="microseconds")
        occupancy = record["occupancy"]
        sample = record["sample"]
        periods = [
            (record["area_id"], period, bucket_start(observed_at, period).isoformat(),
             int(sample), occupancy if sample else 0, occupancy if sample else None,
             entries, exits, occupancy, observed_key)
            for period in STATS_PERIODS
        ]
        with closing(sqlite3.connect(self.local_path)) as connection, connection:
            connection.executemany("""
                INSERT INTO stats_buckets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (area_id, period, bucket) DO UPDATE SET
                    samples = stats_buckets.samples + excluded.samples,
                    occupancy_sum = stats_buckets.occupancy_sum + excluded.occupancy_sum,
                    maximum = MAX(COALESCE(stats_buckets.maximum, excluded.maximum),
                                  COALESCE(excluded.maximum, stats_buckets.maximum)),
                    entries = stats_buckets.entries + excluded.entries,
                    exits = stats_buckets.exits + excluded.exits,
                    last_occupancy = CASE WHEN excluded.last_observed >= stats_buckets.last_observed
                                          THEN excluded.last_occupancy ELSE stats_buckets.last_occupancy END,
                    last_observed = MAX(stats_buckets.last_observed, excluded.last_observed)
            """, periods)

    async def _write(self, record: dict[str, Any]) -> None:
        observed_at = record["observed_at"]
        async with self.write_lock:
            if record.get("generation") != self.generation:
                return
            if self.local_ready:
                await asyncio.to_thread(self._write_local, record)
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

    def _latest_local(self, area_id: str) -> int | None:
        with closing(sqlite3.connect(self.local_path)) as connection:
            row = connection.execute(
                """SELECT last_occupancy FROM stats_buckets
                   WHERE area_id=? AND period='hourly' ORDER BY bucket DESC LIMIT 1""",
                (area_id,),
            ).fetchone()
        return row[0] if row else None

    async def latest_occupancy(self, area_id: str) -> int | None:
        if self.local_ready:
            try:
                return await asyncio.to_thread(self._latest_local, area_id)
            except sqlite3.Error as exc:
                self.error = str(exc)
                return None
        if not self.pool:
            return None
        value = await self.pool.fetchval(
            """
            SELECT occupancy FROM (
                (SELECT occupancy, observed_at, 1 AS priority
                 FROM occupancy_samples WHERE area_id=$1 ORDER BY observed_at DESC, id DESC LIMIT 1)
                UNION ALL
                (SELECT occupancy, occurred_at AS observed_at, 0 AS priority
                 FROM occupancy_events WHERE area_id=$1 ORDER BY occurred_at DESC, id DESC LIMIT 1)
            ) AS latest
            ORDER BY observed_at DESC, priority DESC LIMIT 1
            """,
            area_id,
        )
        return int(value) if value is not None else None

    def _read_local(self, period: str, area_id: str, start: datetime, end: datetime) -> dict:
        with closing(sqlite3.connect(self.local_path)) as connection:
            rows = connection.execute("""
                SELECT bucket, samples, occupancy_sum, maximum, entries, exits
                FROM stats_buckets WHERE area_id=? AND period=? AND bucket BETWEEN ? AND ?
            """, (area_id, period, start.isoformat(), end.isoformat())).fetchall()
        return {datetime.fromisoformat(bucket): values for bucket, *values in rows}

    async def stats(self, period: str, area_id: str) -> dict[str, Any]:
        storage = "postgresql" if self.url else "sqlite"
        if not (self.enabled or self.local_ready):
            message = (
                "PostgreSQL bağlantısı kurulamadı. Bağlantıyı düzeltip sunucuyu yeniden başlatın."
                if self.url else "Yerel SQLite istatistik dosyası açılamadı."
            )
            return {"available": False, "period": period, "data": [], "storage": storage, "message": message}
        unit, count = STATS_PERIODS[period]
        end = bucket_start(datetime.now(STATS_ZONE), period)
        step = timedelta(hours=1) if period == "hourly" else timedelta(days=1)
        start = end - step * (count - 1)

        if self.enabled:
            rows = await self.pool.fetch(
                """
                WITH buckets AS (
                    SELECT generate_series($4::timestamp, $5::timestamp, $6::interval) AS bucket
                ), sample_agg AS (
                    SELECT date_trunc($3::text, observed_at AT TIME ZONE $2::text) AS bucket,
                           COUNT(*) AS samples, AVG(occupancy) AS average, MAX(occupancy) AS maximum
                    FROM occupancy_samples
                    WHERE area_id=$1 AND observed_at >= ($4::timestamp AT TIME ZONE $2::text)
                    GROUP BY 1
                ), event_agg AS (
                    SELECT date_trunc($3::text, occurred_at AT TIME ZONE $2::text) AS bucket,
                           COUNT(*) FILTER (WHERE direction='entry') AS entries,
                           COUNT(*) FILTER (WHERE direction='exit') AS exits
                    FROM occupancy_events
                    WHERE area_id=$1 AND occurred_at >= ($4::timestamp AT TIME ZONE $2::text)
                    GROUP BY 1
                )
                SELECT buckets.bucket, COALESCE(sample_agg.samples, 0) AS samples,
                       sample_agg.average, sample_agg.maximum,
                       COALESCE(event_agg.entries, 0) AS entries, COALESCE(event_agg.exits, 0) AS exits
                FROM buckets
                LEFT JOIN sample_agg USING (bucket)
                LEFT JOIN event_agg USING (bucket)
                ORDER BY buckets.bucket
                """,
                area_id, STATS_ZONE.key, unit, start, end, step,
            )
            data = [stats_point(period=period, **dict(row)) for row in rows]
        else:
            rows = await asyncio.to_thread(self._read_local, period, area_id, start, end)
            data = []
            for offset in range(count):
                bucket = start + offset * step
                row = rows.get(bucket)
                if row:
                    samples, occupancy_sum, maximum, entries, exits = row
                    average = occupancy_sum / samples if samples else None
                    data.append(stats_point(bucket, period, samples, average, maximum, entries, exits))
                else:
                    data.append(stats_point(bucket, period))
        return {"available": True, "period": period, "data": data, "storage": storage, "write_error": bool(self.error)}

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

    def _clear_local(self) -> None:
        with closing(sqlite3.connect(self.local_path)) as connection, connection:
            connection.execute("DELETE FROM stats_buckets")

    async def clear_history(self) -> None:
        self.generation += 1
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
                self.queue.task_done()
            except asyncio.QueueEmpty:
                break
        async with self.write_lock:
            if self.pool:
                await self.pool.execute("TRUNCATE occupancy_events, occupancy_samples RESTART IDENTITY")
            if self.local_ready:
                await asyncio.to_thread(self._clear_local)
