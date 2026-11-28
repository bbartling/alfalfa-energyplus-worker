#!/usr/bin/env python3
"""Functional-test PoC: ACME building autosize + recirc / max_cool scenario hours."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

MODELS_ROOT = Path(__file__).resolve().parent
if str(MODELS_ROOT) not in sys.path:
    sys.path.insert(0, str(MODELS_ROOT))

from build_generic_office_vav import build_idf  # noqa: E402
from generic_office.extract_sizing import extract_all  # noqa: E402
from generic_office.presets import PRESETS, preset_paths  # noqa: E402
from generic_office.scenario_export import export_scenario_csv, export_vav_max_flow_summary  # noqa: E402
from generic_office.scenario_idf import build_scenario_from_annual_expanded  # noqa: E402
from generic_office.scenarios import SCENARIO_META, scenario_design_overrides  # noqa: E402
from generic_office.sizing_sanity import sizing_sanity_markdown, sizing_sanity_report  # noqa: E402
from generic_office.weather import ensure_madison_ddy  # noqa: E402
from generic_office.zone_sizing_report import write_zone_sizing_report  # noqa: E402
from run_generic_office import _default_weather, _discover_energyplus  # noqa: E402

DEFAULT_PRESET = "acme_office_cz6a"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default=DEFAULT_PRESET, choices=sorted(PRESETS))
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--skip-annual", action="store_true")
    args = parser.parse_args()
    layout_path, design_path, title = preset_paths(args.preset)
    design_path = Path(design_path)
    args.out_dir = args.out_dir or MODELS_ROOT / "generated" / args.preset
    args.out_dir.mkdir(parents=True, exist_ok=True)
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    epw = _default_weather(layout["climate"]["weather_file"])
    ensure_madison_ddy(epw.parent)
    ep_bin = os.environ.get("ENERGYPLUS_BIN", _discover_energyplus())

    annual_idf = args.out_dir / "annual.idf"
    build_idf(layout_path, design_path, annual_idf)
    design_values: dict = {}
    if not args.skip_annual:
        run_dir = args.out_dir / "ep-annual"
        run_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        subprocess.run([ep_bin, "-x", "-w", str(epw), "-d", str(run_dir), "-r", str(annual_idf)], check=True)
        design_values = extract_all(run_dir, layout, args.out_dir / "design_values.json")
        design_values["preset_id"] = args.preset
        design_values["title"] = title
        design_values["annual_runtime_s"] = round(time.perf_counter() - t0, 2)
        _stamp_input_design(design_values, design_path)
        sanity = sizing_sanity_report(design_values, layout, run_dir)
        zone_meta = write_zone_sizing_report(run_dir, args.out_dir / "zone_sizing.md")
        sanity["envelope"] = {
            "total_window_area_m2": zone_meta.get("total_window_area_m2"),
            "glazing_u_w_m2k": design_values.get("_input_glazing_u_value_w_m2k"),
            "glazing_shgc": design_values.get("_input_glazing_shgc"),
            "window_wall_ratio": design_values.get("_input_window_wall_ratio"),
            "design_days_used": zone_meta.get("design_days"),
        }
        design_values["sizing_sanity"] = sanity
        (args.out_dir / "design_values.json").write_text(json.dumps(design_values, indent=2) + "\n", encoding="utf-8")
        (args.out_dir / "sizing_sanity.md").write_text(sizing_sanity_markdown(sanity) + "\n", encoding="utf-8")
    elif (args.out_dir / "design_values.json").is_file():
        design_values = json.loads((args.out_dir / "design_values.json").read_text(encoding="utf-8"))

    scenario_runtimes: dict[str, float] = {}
    for scenario in ("recirc", "max_cool"):
        idf = args.out_dir / f"scenario_{scenario}.idf"
        run_dir = args.out_dir / f"ep-{scenario}"
        annual_exp = args.out_dir / "ep-annual" / "eplusout.expidf"
        annual_eio = args.out_dir / "ep-annual" / "eplusout.eio"
        if annual_exp.is_file() and annual_eio.is_file():
            build_scenario_from_annual_expanded(
                annual_exp,
                layout_path,
                scenario,
                idf,
                sizing_eio=annual_eio,
            )
            ep_cmd = [ep_bin, "-w", str(epw), "-d", str(run_dir), "-r", str(idf)]
        else:
            overrides = scenario_design_overrides(scenario)
            build_idf(layout_path, design_path, idf, design_overrides=overrides)
            ep_cmd = [ep_bin, "-x", "-w", str(epw), "-d", str(run_dir), "-r", str(idf)]
        run_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        try:
            subprocess.run(ep_cmd, check=True)
        except subprocess.CalledProcessError:
            scenario_runtimes[scenario] = round(time.perf_counter() - t0, 2)
            print(f"scenario {scenario} failed; see {run_dir}/eplusout.err", file=sys.stderr)
            continue
        scenario_runtimes[scenario] = round(time.perf_counter() - t0, 2)
        export_scenario_csv(
            run_dir,
            layout,
            scenario,
            args.out_dir / f"scenario_{scenario}_1h.csv",
            design_values=design_values,
        )
        if scenario == "max_cool":
            export_vav_max_flow_summary(
                run_dir,
                layout,
                args.out_dir / "vav_max_flow_summary.json",
                design_values=design_values,
            )

    _write_summary(args.out_dir, title, design_values, scenario_runtimes)
    print(f"{title}: artifacts in {args.out_dir}")


def _write_summary(out_dir: Path, title: str, design_values: dict, runtimes: dict[str, float]) -> None:
    curves = design_values.get("curves", {})
    fans = curves.get("fans", [])
    pumps = curves.get("pumps", [])
    meta = {"title": title, "scenario_runtimes_s": runtimes, "scenario_mechanisms": SCENARIO_META}
    (out_dir / "scenario_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    lines = [
        f"# {title} — functional test proof-of-concept",
        "",
        "Single rooftop packaged VAV RTU: **DX cooling**, **gas heat**, **ERV**, **DCV**, "
        "**differential enthalpy economizer**, **VFD supply fan**, **duct static / SAT reset**, "
        "**36 hot-water VAV terminals** on a **gas boiler / HW pump** plant (2 floors, CZ **6A**).",
        "",
        "## Autosized fan / pump curves (SI)",
        "",
    ]
    if fans:
        fan = fans[0]
        lines.append(
            f"- Supply fan `{fan.get('fan_id', 'fan')}` design ΔP "
            f"**{fan.get('design', {}).get('pressure_pa', {}).get('value')} Pa**, "
            f"flow **{fan.get('design', {}).get('flow_m3_s', {}).get('value')} m³/s**, "
            f"power **{fan.get('design', {}).get('power_w', {}).get('value')} W**"
        )
        if fan.get("part_load_coefficients"):
            lines.append(f"- Fan part-load coefficients: `{fan['part_load_coefficients']}`")
    if pumps:
        pump = pumps[0]
        lines.append(
            f"- HW pump `{pump.get('pump_id')}` head "
            f"**{pump.get('design', {}).get('head_pa', {}).get('value')} Pa**, "
            f"flow **{pump.get('design', {}).get('flow_m3_s', {}).get('value')} m³/s**"
        )
    vav_summary_path = out_dir / "vav_max_flow_summary.json"
    if vav_summary_path.is_file():
        vav_data = json.loads(vav_summary_path.read_text(encoding="utf-8"))
        fan = vav_data.get("fan") or {}
        design_flow = fans[0].get("design", {}).get("flow_m3_s", {}).get("value") if fans else None
        achieved = (fan.get("avg_mass_flow_kg_s") or 0) / 1.2
        lines.extend(
            [
                "",
                "## max_cool — VAV max vs achieved (hour 14)",
                "",
                f"- Fan avg mass flow → **{achieved:.3f} m³/s** vs design **{design_flow} m³/s** "
                f"({100 * achieved / design_flow:.0f}% of design)" if design_flow else "",
                f"- Fan **Fan Pressure Rise** avg: **{fan.get('avg_pressure_rise_pa')} Pa**",
                "",
                "| VAV | Design max (m³/s) | Achieved avg (m³/s) | Fraction of max | Avg damper |",
                "|-----|------------------:|--------------------:|----------------:|-----------:|",
            ]
        )
        for row in vav_data.get("vavs", []):
            frac = row.get("fraction_of_design_max")
            frac_s = f"{frac * 100:.0f}%" if frac is not None else "—"
            dmax = row.get("design_max_airflow_m3_s")
            ach = row.get("achieved_avg_airflow_m3_s")
            lines.append(
                f"| {row['id']} | {dmax:.4f} | {ach:.4f} | {frac_s} | {row.get('avg_damper_position') or '—'} |"
                if dmax is not None and ach is not None
                else f"| {row['id']} | — | — | — | — |"
            )
        if design_flow and (achieved < 0.85 * design_flow or achieved > 2.0 * design_flow):
            lines.extend(
                [
                    "",
                    "_Note_: totals outside 0.85–2.0× design usually mean the **1-day -x fallback** re-autosized the plant "
                    "(min flow 1.0 on all zones inflates design air). Prefer the **expanded-IDF** max_cool path once "
                    "remaining RTU/plant Autosize fields are filled from annual EIO.",
                ]
            )
    if (out_dir / "sizing_sanity.md").is_file():
        lines.extend(["", "## Sizing sanity", "", open(out_dir / "sizing_sanity.md", encoding="utf-8").read().strip()])

    lines.extend(["", "## Scenario forcing (EnergyPlus mechanisms)", ""])
    for name, info in SCENARIO_META.items():
        lines.append(f"### `{name}` — {info['title']}")
        for bullet in info["mechanisms"]:
            lines.append(f"- {bullet}")
        lines.append(f"- Wall-clock run (this VM): **{runtimes.get(name, '?')} s**")
        lines.append(f"- CSV: `scenario_{name}_1h.csv` (hour 14, 1-min timestep)")
        lines.append("")

    lines.extend(["## Plots", ""])
    try:
        import matplotlib.pyplot as plt

        if fans and fans[0].get("curve_points"):
            fan = fans[0]
            flows = [p["flow_m3_s"]["value"] for p in fan["curve_points"]]
            pressures = [p["pressure_pa"]["value"] for p in fan["curve_points"]]
            fig, ax = plt.subplots(figsize=(5, 3.5))
            ax.plot(flows, pressures, label="Fan curve")
            op = _read_operating_point(out_dir / "scenario_max_cool_1h.csv")
            if op and op.get("flow_m3_s"):
                dpr = fan.get("design", {}).get("pressure_pa", {}).get("value") or pressures[-1]
                frac = op.get("flow_fraction") or 0.5
                ax.scatter([op["flow_m3_s"]], [dpr * max(frac**2, 0.05)], color="crimson", label="max_cool op point")
            ax.set_xlabel("Flow (m³/s)")
            ax.set_ylabel("Pressure (Pa)")
            ax.set_title("Supply fan curve vs max_cool operating point")
            ax.legend()
            fig.tight_layout()
            fig.savefig(out_dir / "fan_curve_max_cool.png", dpi=120)
            plt.close(fig)
            lines.append("![Fan curve](fan_curve_max_cool.png)")
        recirc_csv = out_dir / "scenario_recirc_1h.csv"
        if recirc_csv.is_file():
            temps = _series_by_point(recirc_csv, ("return_air_temp", "mixed_air_temp", "discharge_air_temp"))
            if temps:
                fig, ax = plt.subplots(figsize=(5, 3.5))
                for label, series in temps.items():
                    ax.plot(range(len(series)), series, label=label)
                ax.set_xlabel("Minute index (test hour)")
                ax.set_ylabel("Temperature (°C)")
                ax.set_title("Recirculation temperature equalization")
                ax.legend()
                fig.tight_layout()
                fig.savefig(out_dir / "recirc_temperatures.png", dpi=120)
                plt.close(fig)
                lines.append("![Recirc temps](recirc_temperatures.png)")
    except ImportError:
        lines.append("_matplotlib not available; plots skipped._")

    (out_dir / "functional_test_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _read_operating_point(csv_path: Path) -> dict | None:
    import csv

    with csv_path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("point_id") == "fan_operating_point":
                return json.loads(row["value"])
    return None


def _series_by_point(csv_path: Path, point_ids: tuple[str, ...]) -> dict[str, list[float]]:
    import csv
    from collections import defaultdict

    out: dict[str, list[float]] = defaultdict(list)
    with csv_path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            pid = row.get("point_id", "")
            if pid in point_ids:
                out[pid].append(float(row["value"]))
    return dict(out)


def _stamp_input_design(design_values: dict, design_path: Path) -> None:
    if design_path.is_file():
        design = json.loads(design_path.read_text(encoding="utf-8"))
        design_values["_input_lighting_w_per_m2"] = design.get("lighting_w_per_m2")
        design_values["_input_equipment_w_per_m2"] = design.get("equipment_w_per_m2")
        design_values["_input_floor_area_per_person_m2"] = design.get("floor_area_per_person_m2")
        design_values["_input_glazing_u_value_w_m2k"] = design.get("glazing_u_value_w_m2k")
        design_values["_input_glazing_shgc"] = design.get("glazing_shgc")
        design_values["_input_window_wall_ratio"] = design.get("window_wall_ratio")
        design_values["_input_use_madison_ddy"] = design.get("use_madison_ddy")


if __name__ == "__main__":
    main()