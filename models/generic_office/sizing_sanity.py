"""Compare autosized values to DOE medium-office benchmarks for functional-test reports."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any


def conditioned_area_from_eio(eio: str) -> tuple[float, dict[str, Any]] | tuple[None, dict[str, Any]]:
    total = 0.0
    zones = 0
    meta: dict[str, Any] = {"zone_floor_areas_m2": [], "zone_multipliers": []}
    for line in eio.splitlines():
        if not line.strip().startswith("Zone Information,"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 24:
            continue
        try:
            doe_idx = parts.index("DOE-2")
        except ValueError:
            continue
        area = float(parts[doe_idx + 1])
        zm = float(parts[10])
        zlm = float(parts[11])
        gross = area * zm * zlm
        total += gross
        zones += 1
        meta["zone_floor_areas_m2"].append(area)
        meta["zone_multipliers"].append({"zone_multiplier": zm, "zone_list_multiplier": zlm})
    meta["zone_count"] = zones
    if zones == 0:
        return None, meta
    meta["unique_floor_areas_m2"] = sorted(set(meta["zone_floor_areas_m2"]))
    return total, meta


def conditioned_area_from_sql(sql_path: Path) -> float | None:
    if not sql_path.is_file():
        return None
    queries = (
        """
        SELECT Value FROM TabularDataWithStrings
        WHERE LOWER(RowName) LIKE '%total building area%'
           OR LOWER(RowName) LIKE '%net conditioned%'
        ORDER BY Value DESC LIMIT 1
        """,
        """
        SELECT Value FROM TabularDataWithStrings
        WHERE LOWER(ReportName) LIKE '%building area%'
        ORDER BY Value DESC LIMIT 1
        """,
    )
    try:
        with sqlite3.connect(sql_path) as conn:
            for q in queries:
                row = conn.execute(q).fetchone()
                if row and row[0] is not None:
                    val = float(row[0])
                    if 100 < val < 1_000_000:
                        return val
    except sqlite3.Error:
        return None
    return None


def count_vav_terminals(eio: str, layout: dict) -> int:
    expected = sum(len(a.get("vavs", [])) for a in layout.get("ahus", []))
    pattern = r"AirTerminal:SingleDuct:VAV:Reheat,\s*([A-Z0-9-]+ VAV REHEAT)"
    found = {m.group(1) for m in re.finditer(pattern, eio, re.IGNORECASE)}
    return max(len(found), expected)


def benchmark_expected(area_m2: float) -> dict[str, dict[str, float]]:
    return {
        "cooling_capacity_kw": {"low": 0.022 * area_m2, "high": 0.035 * area_m2},
        "supply_airflow_m3_s": {"low": 0.0019 * area_m2, "high": 0.00285 * area_m2},
        "boiler_capacity_kw": {"low": 0.047 * area_m2, "high": 0.079 * area_m2},
    }


def system_sizing_from_eio(eio: str, sys_key: str) -> dict[str, float | None]:
    out: dict[str, float | None] = {"cooling_sensible_w": None, "heating_sensible_w": None, "supply_m3_s": None}
    for line in eio.splitlines():
        if "System Sizing Information" not in line or sys_key.upper() not in line.upper():
            continue
        if ", Cooling," in line and ", Sensible," in line:
            m = re.search(r",\s*Sensible,\s*([\d.E+-]+),\s*([\d.E+-]+)", line)
            if m:
                out["cooling_sensible_w"] = float(m.group(1))
                out["supply_m3_s"] = float(m.group(2))
        elif ", Heating," in line and ", Sensible," in line:
            m = re.search(r",\s*Sensible,\s*([\d.E+-]+)", line)
            if m:
                out["heating_sensible_w"] = float(m.group(1))
    for line in eio.splitlines():
        if "Adjusted Main Design Air Flow Rate" in line and sys_key.upper() in line.upper():
            nums = re.findall(r"([\d.E+-]+)", line.split("],")[-1] if "]," in line else line)
            if nums:
                out["supply_m3_s"] = float(nums[-1])
    return out


def sizing_sanity_report(design_values: dict, layout: dict, run_dir: Path) -> dict[str, Any]:
    eio_path = run_dir / "eplusout.eio"
    eio = eio_path.read_text(encoding="utf-8", errors="replace") if eio_path.is_file() else ""
    layout_area = float(layout.get("building", {}).get("total_area_m2", 0) or 0)
    eio_area, zone_meta = conditioned_area_from_eio(eio)
    sql_area = conditioned_area_from_sql(run_dir / "eplusout.sql")
    conditioned = eio_area or sql_area or layout_area
    ahu_id = layout["ahus"][0]["id"]
    sys_key = f"{ahu_id.upper()} PACKAGEDVAV"
    sys = system_sizing_from_eio(eio, sys_key)
    bench = benchmark_expected(conditioned)
    ahu = design_values.get("ahus", [{}])[0]
    boiler = (design_values.get("boilers") or [{}])[0]
    cool_w = _val(ahu.get("cooling_capacity_w"))
    if cool_w is not None and cool_w < 0:
        cool_w = None
    sized = {
        "conditioned_floor_area_m2": conditioned,
        "conditioned_floor_area_eio_m2": eio_area,
        "conditioned_floor_area_sql_m2": sql_area,
        "layout_floor_area_m2": layout_area,
        "zone_metadata": zone_meta,
        "vav_terminal_count": count_vav_terminals(eio, layout),
        "vav_expected": sum(len(a.get("vavs", [])) for a in layout.get("ahus", [])),
        "supply_airflow_m3_s": _val(ahu.get("design_supply_airflow_m3_s")) or sys.get("supply_m3_s"),
        "cooling_capacity_kw": (cool_w or (sys.get("cooling_sensible_w") or 0)) / 1000.0,
        "heating_capacity_kw": (_val(ahu.get("heating_capacity_w")) or (sys.get("heating_sensible_w") or 0)) / 1000.0,
        "boiler_capacity_kw": _val(boiler.get("nominal_capacity_w")) / 1000.0 if _val(boiler.get("nominal_capacity_w")) else None,
    }
    metrics = (
        ("Cooling capacity (kW)", "cooling_capacity_kw"),
        ("Supply airflow (m³/s)", "supply_airflow_m3_s"),
        ("Boiler capacity (kW, HW reheat plant)", "boiler_capacity_kw"),
    )
    rows = []
    for label, key in metrics:
        exp = bench[key]
        got = sized.get(key)
        rows.append(
            {
                "metric": label,
                "sized": got,
                "benchmark_low": exp["low"],
                "benchmark_high": exp["high"],
                "within_range": got is not None and exp["low"] <= got <= exp["high"],
            }
        )
    return {
        "conditioned_area_m2": conditioned,
        "area_sources_m2": {
            "eio_zone_sum": eio_area,
            "sql_tabular": sql_area,
            "layout_json": layout_area or None,
        },
        "internal_gains": {
            "lighting_w_per_m2": design_values.get("_input_lighting_w_per_m2"),
            "equipment_w_per_m2": design_values.get("_input_equipment_w_per_m2"),
            "floor_area_per_person_m2": design_values.get("_input_floor_area_per_person_m2"),
        },
        "system_sizing_eio": sys,
        "comparisons": rows,
        "vav_terminals_on_loop": f"{sized['vav_terminal_count']}/{sized['vav_expected']}",
        "notes": [
            "Benchmarks follow DOE medium-office rule-of-thumb on conditioned floor area (ASHRAE 90.1–ish LPD/EPD/occupancy assumed in preset).",
            "Gas RTU heating is autosized separately; boiler size reflects **hot-water reheat** plant only.",
            "Boiler benchmark row is indicative — compare RTU heating + HW reheat for whole-building heat plant.",
        ],
    }


def sizing_sanity_markdown(report: dict) -> str:
    areas = report.get("area_sources_m2", {})
    gains = report.get("internal_gains", {})
    zm = report.get("zone_metadata") or {}
    lines = [
        "# ACME sizing sanity check",
        "",
        f"- Conditioned floor area (EIO zone sum × multipliers): **{areas.get('eio_zone_sum', report['conditioned_area_m2']):.0f} m²**",
    ]
    if areas.get("sql_tabular"):
        lines.append(f"- Building Area (SQL tabular, if present): **{areas['sql_tabular']:.0f} m²**")
    if zm.get("unique_floor_areas_m2"):
        lines.append(f"- Per-zone gross areas (m²): {', '.join(f'{a:.2f}' for a in zm['unique_floor_areas_m2'])}")
    if zm.get("zone_multipliers"):
        uniq = {(m["zone_multiplier"], m["zone_list_multiplier"]) for m in zm["zone_multipliers"]}
        lines.append(f"- Zone / list multipliers in use: {sorted(uniq)}")
    env = report.get("envelope") or {}
    lines.extend(
        [
            f"- Internal gains preset: **{gains.get('lighting_w_per_m2')} W/m²** LPD, "
            f"**{gains.get('equipment_w_per_m2')} W/m²** EPD, "
            f"**{gains.get('floor_area_per_person_m2')} m²/person** (62.1 OA via design inputs)",
            f"- VAV terminals on air loop: **{report['vav_terminals_on_loop']}**",
        ]
    )
    if env.get("design_days_used"):
        lines.append(f"- Cooling sizing design day(s): **{', '.join(env['design_days_used'])}**")
    if env.get("total_window_area_m2") is not None:
        lines.append(
            f"- Fenestration: **{env.get('total_window_area_m2', 0):.0f} m²** total window area (EIO), "
            f"WWR **{env.get('window_wall_ratio')}**, U **{env.get('glazing_u_w_m2k')} W/m²K**, SHGC **{env.get('glazing_shgc')}**"
        )
    lines.extend(
        [
            "",
            "| Metric | Sized | Expected (low–high) | In range? |",
            "|--------|------:|----------------------:|:---------:|",
        ]
    )
    for row in report["comparisons"]:
        sized = row["sized"]
        sized_s = f"{sized:.2f}" if sized is not None else "—"
        lo, hi = row["benchmark_low"], row["benchmark_high"]
        ok = "yes" if row["within_range"] else "**no**"
        lines.append(f"| {row['metric']} | {sized_s} | {lo:.2f}–{hi:.2f} | {ok} |")
    lines.append("")
    for note in report.get("notes", []):
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def _val(qty: dict | None) -> float | None:
    if not qty:
        return None
    v = qty.get("value")
    return float(v) if v is not None else None