"""Shared project paths and request limits."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MODELS = ROOT / "models"
MAX_BYTES = 10 * 1024 * 1024
