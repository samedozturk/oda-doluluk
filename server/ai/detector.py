"""Small reusable YOLO detector for the ESP test server."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image
from ultralytics import YOLO
from ultralytics.trackers.byte_tracker import BYTETracker
from ultralytics.utils import IterableSimpleNamespace
from ultralytics.utils.checks import check_yaml
import yaml


def create_tracker() -> BYTETracker:
    config = yaml.safe_load(Path(check_yaml("bytetrack.yaml")).read_text(encoding="utf-8"))
    return BYTETracker(IterableSimpleNamespace(**config))


class PersonDetector:
    def __init__(self, model_path: str | Path, confidence: float = 0.25) -> None:
        self.model = YOLO(str(model_path))
        self.confidence = confidence

    def process(
        self,
        image_bytes: bytes,
        track: bool = False,
        tracker: BYTETracker | None = None,
    ) -> tuple[bytes, dict[str, Any], list[tuple[int, float, float]]]:
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        frame = np.asarray(image)
        if tracker is not None:
            results = self.model.predict(source=frame, classes=[0], conf=self.confidence, verbose=False)
        elif track:
            results = self.model.track(
                source=frame,
                classes=[0],
                conf=self.confidence,
                persist=True,
                verbose=False,
            )
        else:
            results = self.model.predict(source=frame, classes=[0], conf=self.confidence, verbose=False)
        result = results[0]

        detections = []
        tracks: list[tuple[int, float, float]] = []
        if tracker is not None and result.boxes is not None:
            tracked_boxes = tracker.update(result.boxes.cpu(), img=frame)
            for box in tracked_boxes:
                left, top, right, bottom, track_id, confidence, class_id, _ = box
                class_id = int(class_id)
                track_id = int(track_id)
                point_x = float((left + right) / 2 / frame.shape[1])
                point_y = float(bottom / frame.shape[0])
                detections.append({
                    "class_id": class_id,
                    "class_name": result.names[class_id],
                    "confidence": round(float(confidence), 4),
                    "box": [round(float(value), 2) for value in (left, top, right, bottom)],
                    "track_id": track_id,
                    "tracking_point": [round(point_x, 4), round(point_y, 4)],
                })
                tracks.append((track_id, point_x, point_y))
        elif result.boxes is not None:
            for box in result.boxes:
                class_id = int(box.cls[0].item())
                coordinates = box.xyxy[0].tolist()
                track_id = int(box.id[0].item()) if box.id is not None else None
                detections.append(
                    {
                        "class_id": class_id,
                        "class_name": result.names[class_id],
                        "confidence": round(float(box.conf[0].item()), 4),
                        "box": [round(float(value), 2) for value in coordinates],
                        "track_id": track_id,
                    }
                )
                if track_id is not None:
                    left, top, right, bottom = coordinates
                    # The bottom center is a better approximation of the feet/door threshold
                    # than the bounding-box center when the user draws a line on the floor.
                    point_x = (left + right) / 2 / frame.shape[1]
                    point_y = bottom / frame.shape[0]
                    tracks.append((track_id, point_x, point_y))
                    detections[-1]["tracking_point"] = [round(point_x, 4), round(point_y, 4)]

        annotated = result.plot()
        ok, encoded = cv2.imencode(".jpg", annotated)
        if not ok:
            raise ValueError("annotated image could not be encoded")

        return encoded.tobytes(), {
            "detections": detections,
            "count": len(detections),
            "image_width": int(frame.shape[1]),
            "image_height": int(frame.shape[0]),
        }, tracks
