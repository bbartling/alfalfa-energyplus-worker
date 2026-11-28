"""Export compact 1-minute scenario CSVs for functional-test demos."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

ZONE_TIMESTEP = "Zone Timestep"
TEST_HOUR = 14  # 1 h window on summer test day (post-warmup)


def export_scenario_csv(
    run_dir: Path,
    layout: dict,
    scenario: str,
    out_csv: Path,
    *,
    design_values: dict | None = None,
) -> int:
    sql = run_dir / "eplusout.sql"
    if not sql.is_file():
        raise FileNotFoundError(f"missing {sql}")
    ahu_id = layout["ahus"][0]["id"]
    prefix = ahu_id.upper()
    if scenario == "recirc":
        variables = _recirc_queries(prefix)
    elif scenario == "max_cool":
        variables = _max_cool_queries(prefix, layout)
    else:
        raise ValueError(scenario)
    rows: list[tuple] = []
    with sqlite3.connect(sql) as conn:
        period = conn.execute(
            "SELECT EnvironmentPeriodIndex FROM EnvironmentPeriods "
            "WHERE EnvironmentType=3 ORDER BY EnvironmentPeriodIndex DESC LIMIT 1"
        ).fetchone()[0]
        for point_id, var, key_fragment in variables:
            sql_rows = conn.execute(
                """
                SELECT t.Hour, t.Minute, d.KeyValue, r.Value
                FROM ReportData r
                JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
                JOIN Time t ON r.TimeIndex = t.TimeIndex
                WHERE t.EnvironmentPeriodIndex = ?
                  AND COALESCE(t.WarmupFlag,0)=0
                  AND t.Hour = ?
                  AND d.ReportingFrequency = ?
                  AND d.Name = ?
                  AND UPPER(d.KeyValue) LIKE ?
                ORDER BY t.Minute
                """,
                (period, TEST_HOUR, ZONE_TIMESTEP, var, f"%{key_fragment.upper()}%"),
            ).fetchall()
            for hour, minute, key, value in sql_rows:
                rows.append((scenario, hour, minute, point_id, var, key, value))
        if scenario == "max_cool" and design_values:
            fan_curve = design_values.get("curves", {}).get("fans", [{}])[0]
            op = _fan_operating_point(conn, period, prefix, fan_curve)
            if op:
                rows.append(("max_cool", TEST_HOUR, 0, "fan_operating_point", "derived", "fan", json.dumps(op)))
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["scenario", "hour", "minute", "point_id", "variable", "key", "value"])
        writer.writerows(rows)
    return len(rows)


def _recirc_queries(prefix: str) -> list[tuple[str, str, str]]:
    return [
        ("return_air_temp", "System Node Temperature", "RETURN AIR"),
        ("mixed_air_temp", "System Node Temperature", "MIXED AIR"),
        ("discharge_air_temp", "System Node Temperature", "SUPPLY FAN OUTLET"),
        ("fan_power", "Fan Electric Power", "SUPPLY FAN"),
        ("fan_speed", "Fan Part Load Ratio", "SUPPLY FAN"),
        ("duct_static", "System Node Pressure", "SUPPLY FAN OUTLET"),
        ("oa_fraction", "Air System Outdoor Air Flow Fraction", prefix),
    ]


def _max_cool_queries(prefix: str, layout: dict) -> list[tuple[str, str, str]]:
    queries = [
        ("ahu_supply_flow", "Fan Air Mass Flow Rate", "SUPPLY FAN"),
        ("fan_speed", "Fan Part Load Ratio", "SUPPLY FAN"),
        ("fan_power", "Fan Electric Power", "SUPPLY FAN"),
        ("duct_static", "System Node Pressure", "SUPPLY FAN OUTLET"),
        ("oa_fraction", "Air System Outdoor Air Flow Fraction", prefix),
    ]
    sample_vavs = layout["ahus"][0]["vavs"][:3]
    for vav in sample_vavs:
        queries.append((f"{vav['id']}.airflow", "System Node Mass Flow Rate", vav["zone"].upper()))
        queries.append((f"{vav['id']}.damper", "Air Terminal Damper Position", vav["zone"].upper()))
    return queries


def _fan_operating_point(conn: sqlite3.Connection, period: int, prefix: str, fan_curve: dict) -> dict | None:
    flow = conn.execute(
        """
        SELECT AVG(r.Value) FROM ReportData r
        JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
        JOIN Time t ON r.TimeIndex = t.TimeIndex
        WHERE t.EnvironmentPeriodIndex=? AND COALESCE(t.WarmupFlag,0)=0 AND t.Hour=?
          AND d.Name='Fan Air Mass Flow Rate' AND UPPER(d.KeyValue) LIKE '%SUPPLY FAN%'
          AND d.ReportingFrequency=?
        """,
        (period, TEST_HOUR, ZONE_TIMESTEP),
    ).fetchone()
    power = conn.execute(
        """
        SELECT AVG(r.Value) FROM ReportData r
        JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
        JOIN Time t ON r.TimeIndex = t.TimeIndex
        WHERE t.EnvironmentPeriodIndex=? AND COALESCE(t.WarmupFlag,0)=0 AND t.Hour=?
          AND d.Name='Fan Electric Power' AND UPPER(d.KeyValue) LIKE '%SUPPLY FAN%'
          AND d.ReportingFrequency=?
        """,
        (period, TEST_HOUR, ZONE_TIMESTEP),
    ).fetchone()
    if not flow or flow[0] is None:
        return None
    design_flow = fan_curve.get("design", {}).get("flow_m3_s", {}).get("value")
    design_pressure = fan_curve.get("design", {}).get("pressure_pa", {}).get("value")
    flow_m3_s = float(flow[0])
    power_w = float(power[0] or 0)
    frac = flow_m3_s / design_flow if design_flow else None
    return {
        "flow_m3_s": flow_m3_s,
        "power_w": power_w,
        "flow_fraction": frac,
        "design_flow_m3_s": design_flow,
        "design_pressure_pa": design_pressure,
    }