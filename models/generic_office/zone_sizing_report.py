"""Per-zone peak cooling from EIO Zone Sizing Information."""

from __future__ import annotations

import re
from pathlib import Path


def zone_sizing_table(eio: str) -> list[dict]:
    rows: list[dict] = []
    for line in eio.splitlines():
        if "Zone Sizing Information" not in line or ", Cooling," not in line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 12:
            continue
        zone = parts[1]
        sensible_w = float(parts[3])
        airflow_m3_s = float(parts[5])
        design_day = parts[7]
        area_m2 = float(parts[11])
        if area_m2 <= 0:
            continue
        w_m2 = sensible_w / area_m2
        l_s_m2 = (airflow_m3_s * 1000.0) / area_m2
        rows.append(
            {
                "zone": zone,
                "peak_sensible_w": sensible_w,
                "floor_area_m2": area_m2,
                "peak_sensible_w_per_m2": w_m2,
                "design_airflow_m3_s": airflow_m3_s,
                "design_airflow_l_s_per_m2": l_s_m2,
                "design_day": design_day,
            }
        )
    rows.sort(key=lambda r: r["zone"])
    return rows


def zone_sizing_markdown(rows: list[dict], design_day_note: str = "") -> str:
    lines = [
        "# Zone sizing (cooling, design day)",
        "",
    ]
    if design_day_note:
        lines.append(design_day_note)
        lines.append("")
    lines.extend(
        [
            "| Zone | Area (m²) | Peak sensible (W) | W/m² | Design air (L/s·m²) | Design day |",
            "|------|----------:|------------------:|-----:|--------------------:|------------|",
        ]
    )
    for r in rows:
        lines.append(
            f"| {r['zone']} | {r['floor_area_m2']:.1f} | {r['peak_sensible_w']:.0f} | "
            f"{r['peak_sensible_w_per_m2']:.1f} | {r['design_airflow_l_s_per_m2']:.2f} | {r['design_day']} |"
        )
    if rows:
        avg_w = sum(r["peak_sensible_w_per_m2"] for r in rows) / len(rows)
        lines.extend(["", f"- Area-weighted mean peak sensible: **{avg_w:.1f} W/m²**"])
    lines.append("")
    return "\n".join(lines)


def design_day_names(eio: str) -> list[str]:
    names: set[str] = set()
    for line in eio.splitlines():
        if "Zone Sizing Information" in line and ", Cooling," in line:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) > 7:
                names.add(parts[7])
    return sorted(names)


def window_area_from_eio(eio: str) -> float:
    total = 0.0
    for line in eio.splitlines():
        if not line.strip().startswith("Zone Information,"):
            continue
        parts = [p.strip() for p in line.split(",")]
        try:
            idx = parts.index("DOE-2")
            win = float(parts[idx + 4])
            total += win
        except (ValueError, IndexError):
            continue
    return total


def write_zone_sizing_report(run_dir: Path, out_md: Path) -> dict:
    eio = (run_dir / "eplusout.eio").read_text(encoding="utf-8", errors="replace")
    rows = zone_sizing_table(eio)
    days = design_day_names(eio)
    win_m2 = window_area_from_eio(eio)
    note = f"- Design day(s) used for zone cooling sizing: **{', '.join(days)}**"
    md = zone_sizing_markdown(rows, note)
    out_md.write_text(md, encoding="utf-8")
    return {"design_days": days, "total_window_area_m2": win_m2, "zones": len(rows)}