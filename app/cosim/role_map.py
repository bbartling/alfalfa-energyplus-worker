"""Load role maps from model bundles (runtime)."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.schemas import IoPoint


def load_role_map(path: Path) -> list[IoPoint]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_points = data.get("points", data) if isinstance(data, dict) else data
    return [IoPoint.model_validate(p) for p in raw_points]


def save_role_map(points: list[IoPoint], path: Path, *, model_id: str, topology_id: str | None = None) -> None:
    payload: dict = {
        "model_id": model_id,
        "points": [p.model_dump() for p in points],
    }
    if topology_id is not None:
        payload["topology_id"] = topology_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")