"""Resolve EnergyPlus executable paths across platforms."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def resolve_energyplus_executable(eplus_root: Path) -> Path:
    """Return a runnable EnergyPlus launcher under ``eplus_root``."""
    root = Path(eplus_root)
    candidates = [
        root / "energyplus",
        root / "energyplus.exe",
        root / "EnergyPlus",
        root / "EnergyPlus.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"No EnergyPlus executable under {root} (tried {', '.join(p.name for p in candidates)})")


def resolve_idf_version_updater(eplus_root: Path) -> Path | None:
    root = Path(eplus_root)
    for name in (
        "IDFVersionUpdater",
        "IDFVersionUpdater.exe",
        "VersionUpdater",
        "VersionUpdater.exe",
    ):
        path = root / name
        if path.is_file():
            return path
    return None