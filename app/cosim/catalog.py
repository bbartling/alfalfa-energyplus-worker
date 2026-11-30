"""Backward-compatible catalog entry points (prefer role_map.load_role_map)."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.role_map import load_role_map, role_map_from_layout
from app.cosim.schemas import IoPoint


def build_catalog(layout: dict, *, topology_id: str = "packaged_vav_hw_reheat") -> list[IoPoint]:
    return role_map_from_layout(layout, topology_id=topology_id)


def catalog_from_role_map(path: Path) -> list[IoPoint]:
    return load_role_map(path)


def export_catalog_json(layout_path: Path, out_path: Path, *, topology_id: str = "packaged_vav_hw_reheat") -> None:
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    role_map_from_layout(layout, topology_id=topology_id, out_path=out_path)