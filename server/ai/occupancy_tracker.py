"""Line-crossing occupancy counter for tracked person detections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Line:
    """A line expressed in normalized image coordinates (0..1)."""

    x1: float
    y1: float
    x2: float
    y2: float

    def scaled(self, width: int, height: int) -> tuple[tuple[int, int], tuple[int, int]]:
        return (
            (round(self.x1 * width), round(self.y1 * height)),
            (round(self.x2 * width), round(self.y2 * height)),
        )


class LineCrossingCounter:
    """Maintain occupancy from stable tracker IDs crossing a configured line."""

    def __init__(
        self,
        line: Line,
        initial_occupancy: int = 0,
        inside_side: int = 1,
        line_tolerance: float = 0.02,
        confirmation_frames: int = 2,
    ) -> None:
        if inside_side not in (-1, 1):
            raise ValueError("inside_side must be -1 or 1")
        if initial_occupancy < 0:
            raise ValueError("initial_occupancy cannot be negative")
        if line_tolerance < 0 or confirmation_frames < 1:
            raise ValueError("invalid line crossing settings")
        self.line = line
        self.occupancy = initial_occupancy
        self.inside_side = inside_side
        self.line_tolerance = line_tolerance
        self.confirmation_frames = confirmation_frames
        self.previous_sides: dict[int, int] = {}
        self.pending_sides: dict[int, tuple[int, int]] = {}
        self.total_entries = 0
        self.total_exits = 0
        self.last_event: dict[str, Any] | None = None

    def _side(self, x: float, y: float) -> int:
        value = (self.line.x2 - self.line.x1) * (y - self.line.y1) - (
            self.line.y2 - self.line.y1
        ) * (x - self.line.x1)
        line_length = ((self.line.x2 - self.line.x1) ** 2 + (self.line.y2 - self.line.y1) ** 2) ** 0.5
        if line_length == 0 or abs(value) / line_length < self.line_tolerance:
            return 0
        return 1 if value > 0 else -1

    def update(self, tracks: list[tuple[int, float, float]]) -> list[dict[str, Any]]:
        """Update tracked centers and return entry/exit events for this frame."""
        events: list[dict[str, Any]] = []
        active_ids = set()
        for track_id, center_x, center_y in tracks:
            active_ids.add(track_id)
            current_side = self._side(center_x, center_y)
            previous_side = self.previous_sides.get(track_id)

            # Do not let jitter on the drawn line change the remembered side.
            if current_side == 0:
                continue
            if previous_side is None:
                self.previous_sides[track_id] = current_side
                continue
            if previous_side == current_side:
                self.pending_sides.pop(track_id, None)
                continue

            pending_side, seen_frames = self.pending_sides.get(track_id, (current_side, 0))
            seen_frames = seen_frames + 1 if pending_side == current_side else 1
            self.pending_sides[track_id] = (current_side, seen_frames)
            if seen_frames < self.confirmation_frames:
                continue

            self.previous_sides[track_id] = current_side
            self.pending_sides.pop(track_id, None)

            entered = current_side == self.inside_side
            if entered:
                self.occupancy += 1
                self.total_entries += 1
                direction = "entry"
            else:
                # Never expose a negative room occupancy when an exit is seen first.
                if self.occupancy > 0:
                    self.occupancy -= 1
                self.total_exits += 1
                direction = "exit"

            event = {"track_id": track_id, "direction": direction, "occupancy": self.occupancy}
            events.append(event)
            self.last_event = event

        # Forget IDs that have disappeared, preventing unbounded memory growth.
        self.previous_sides = {
            track_id: side for track_id, side in self.previous_sides.items() if track_id in active_ids
        }
        self.pending_sides = {
            track_id: state for track_id, state in self.pending_sides.items() if track_id in active_ids
        }
        return events

    def snapshot(self) -> dict[str, Any]:
        return {
            "occupancy": self.occupancy,
            "total_entries": self.total_entries,
            "total_exits": self.total_exits,
            "last_event": self.last_event,
            "line": {
                "x1": self.line.x1,
                "y1": self.line.y1,
                "x2": self.line.x2,
                "y2": self.line.y2,
                "inside_side": self.inside_side,
            },
        }
