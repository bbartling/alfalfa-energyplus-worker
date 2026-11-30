"""Fetch verified TMY3 EPW files for functional-test presets."""

from __future__ import annotations

import re
import urllib.request
from pathlib import Path

MADISON_TMY3 = "USA_WI_Madison-Dane.County.Rgnl.AP.726410_TMY3.epw"
MADISON_DDY = "USA_WI_Madison-Dane.County.Rgnl.AP.726410_TMY3.ddy"
MADISON_S3_BASE = (
    "https://energyplus-weather.s3.amazonaws.com/north_and_central_america_wmo_region_4/"
    "USA/WI/USA_WI_Madison-Dane.County.Rgnl.AP.726410_TMY3/"
)
MADISON_S3 = f"{MADISON_S3_BASE}{MADISON_TMY3}"
MADISON_DDY_S3 = f"{MADISON_S3_BASE}{MADISON_DDY}"

# ASHRAE design conditions used for ACME CZ6A functional tests
MADISON_DDY_DESIGN_DAY_KEYS = (
    "Ann Clg .4% Condns DB=>MWB",
    "Ann Htg 99.6% Condns DB",
)


def _epw_location_line(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[0]


def _madison_epw_valid(path: Path) -> bool:
    if not path.is_file():
        return False
    line = _epw_location_line(path)
    return "726410" in line and "Madison" in line and "Chicago" not in line


def ensure_madison_ddy(weather_dir: Path) -> Path:
    out = weather_dir / MADISON_DDY
    if out.is_file() and out.stat().st_size > 1000:
        return out
    weather_dir.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(MADISON_DDY_S3, timeout=120) as response:
        out.write_bytes(response.read())
    return out


def _read_ddy(path: Path) -> str:
    return path.read_text(encoding="latin-1")


def inject_madison_design_days(idf_path: Path, ddy_path: Path) -> None:
    text = idf_path.read_text(encoding="utf-8")
    text = re.sub(r"\nSizingPeriod:DesignDay,[\s\S]*?;\s*", "\n", text)
    block = madison_design_day_objects(ddy_path)
    text = re.sub(r"(Site:Location,[\s\S]*?;\s*\n)", rf"\1{block}", text, count=1)
    idf_path.write_text(text, encoding="utf-8")


def madison_design_day_objects(ddy_path: Path) -> str:
    text = _read_ddy(ddy_path)
    blocks: list[str] = []
    for chunk in text.split("SizingPeriod:DesignDay,")[1:]:
        block = "SizingPeriod:DesignDay," + chunk
        next_sp = block.find("\nSizingPeriod:DesignDay,")
        if next_sp > 0:
            block = block[:next_sp]
        if ";" not in block:
            continue
        block = block[: block.rindex(";") + 1]
        if any(k in block for k in MADISON_DDY_DESIGN_DAY_KEYS):
            blocks.append(block.strip())
    if len(blocks) < 2:
        raise RuntimeError(f"expected ASHRAE design days in {ddy_path}, found {len(blocks)}")
    return "\n\n".join(blocks) + "\n"


DENVER_EPW = "USA_CO_Denver.Intl.AP.725650_TMY3.epw"
DENVER_S3 = (
    "https://energyplus-weather.s3.amazonaws.com/north_and_central_america_wmo_region_4/"
    "USA/CO/USA_CO_Denver.Intl.AP.725650_TMY3/USA_CO_Denver.Intl.AP.725650_TMY3.epw"
)


def _denver_epw_valid(path: Path) -> bool:
    if not path.is_file():
        return False
    line = _epw_location_line(path)
    return "725650" in line and "Denver" in line


def ensure_denver_intl_tmy3(weather_dir: Path) -> Path:
    out = weather_dir / DENVER_EPW
    if _denver_epw_valid(out):
        return out
    weather_dir.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(DENVER_S3, timeout=120) as response:
        out.write_bytes(response.read())
    if not _denver_epw_valid(out):
        raise RuntimeError(f"downloaded EPW failed Denver validation: {out}")
    return out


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