"""Fetch verified TMY3 EPW files for functional-test presets."""

from __future__ import annotations

import urllib.request
from pathlib import Path

MADISON_TMY3 = "USA_WI_Madison-Dane.County.Rgnl.AP.726410_TMY3.epw"
MADISON_S3 = (
    "https://energyplus-weather.s3.amazonaws.com/north_and_central_america_wmo_region_4/"
    "USA/WI/USA_WI_Madison-Dane.County.Rgnl.AP.726410_TMY3/"
    "USA_WI_Madison-Dane.County.Rgnl.AP.726410_TMY3.epw"
)


def _epw_location_line(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[0]


def _madison_epw_valid(path: Path) -> bool:
    if not path.is_file():
        return False
    line = _epw_location_line(path)
    return "726410" in line and "Madison" in line and "Chicago" not in line


def ensure_madison_tmy3(weather_dir: Path) -> Path:
    """Install the real Madison TMY3 EPW under the EnergyPlus WeatherData directory."""
    out = weather_dir / MADISON_TMY3
    if _madison_epw_valid(out):
        return out
    weather_dir.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(MADISON_S3, timeout=120) as response:
        data = response.read()
    out.write_bytes(data)
    if not _madison_epw_valid(out):
        raise RuntimeError(f"downloaded EPW failed Madison/WMO validation: {out}")
    return out