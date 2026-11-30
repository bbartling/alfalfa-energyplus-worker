"""Load or build role maps for live co-simulation."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.schemas import IoPoint
from app.cosim.topology import build_role_map_points


def load_role_map(path: Path) -> list[IoPoint]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_points = data.get("points", data) if isinstance(data, dict) else data
    return [IoPoint.model_validate(p) for p in raw_points]


def save_role_map(points: list[IoPoint], path: Path, *, model_id: str, topology_id: str) -> None:
    payload = {
        "model_id": model_id,
        "topology_id": topology_id,
        "points": [p.model_dump() for p in points],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def role_map_from_layout(layout: dict, *, topology_id: str, out_path: Path | None = None) -> list[IoPoint]:
    points = build_role_map_points(layout, topology_id=topology_id)
    if out_path is not None:
        model_id = layout.get("preset_id", "unknown")
        save_role_map(points, out_path, model_id=model_id, topology_id=topology_id)
    return points