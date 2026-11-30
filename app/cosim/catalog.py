"""Role map loader (bundle data only; no layout expansion at runtime)."""

from __future__ import annotations

from pathlib import Path

from app.cosim.role_map import load_role_map
from app.cosim.schemas import IoPoint


def catalog_from_role_map(path: Path) -> list[IoPoint]:
    return load_role_map(path)