"""Build functional-test scenario IDFs from an expanded annual run (no re-autosize)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .layout import load_layout
from .scenarios import _ems_recirc, _add_scenario_output_requests, scenario_design_overrides

MODELS = Path(__file__).resolve().parent.parent


def build_scenario_from_annual_expanded(
    expanded_idf: Path,
    layout_path: Path,
    scenario: str,
    out_path: Path,
    *,
    sizing_eio: Path | None = None,
) -> Path:
    if not expanded_idf.is_file():
        raise FileNotFoundError(f"missing expanded annual IDF: {expanded_idf}")
    overrides = scenario_design_overrides(scenario)
    text = expanded_idf.read_text(encoding="utf-8")
    if sizing_eio and sizing_eio.is_file():
        eio = sizing_eio.read_text(encoding="utf-8", errors="replace")
        text = _patch_vav_autosize_from_eio(text, eio)
        text = _patch_reheat_coils_from_eio(text, eio)
        text = _patch_sized_equipment_from_eio(text, eio)
    text = _patch_simulation_control(text)
    text = _patch_timestep(text, int(overrides["timesteps_per_hour"]))
    text = _patch_run_period(text, overrides["run_period"])
    if scenario == "max_cool":
        text = _patch_max_cool_demand(text, overrides)
    elif scenario == "recirc":
        text = _append_recirc_ems(text, layout_path)
    text = _append_scenario_outputs(text)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    return out_path


def _patch_simulation_control(text: str) -> str:
    return re.sub(
        r"SimulationControl,\s*\n(?:\s*[^\n]+\n)*?(?=\n\s*[A-Za-z0-9_:])",
        "SimulationControl,\n"
        "  No,                      !- Do Zone Sizing Calculation\n"
        "  No,                      !- Do System Sizing Calculation\n"
        "  No,                      !- Do Plant Sizing Calculation\n"
        "  No,                      !- Run Simulation for Sizing Periods\n"
        "  Yes;                     !- Run Simulation for Weather File Run Periods\n",
        text,
        count=1,
        flags=re.IGNORECASE,
    )


def _patch_timestep(text: str, steps_per_hour: int) -> str:
    return re.sub(
        r"(Timestep,\s*\n\s*)\d+",
        rf"\g<1>{steps_per_hour}",
        text,
        count=1,
        flags=re.IGNORECASE,
    )


def _patch_run_period(text: str, run: dict) -> str:
    em = run.get("end_month", run["begin_month"])
    ed = run.get("end_day", run["begin_day"])
    dow = run.get("start_day_of_week", "Tuesday")
    block = (
        f"RunPeriod,\n"
        f"  {run.get('name', 'FunctionalTestDay')},\n"
        f"  {run['begin_month']},                       !- Begin Month\n"
        f"  {run['begin_day']},                         !- Begin Day of Month\n"
        f"  ,                                           !- Begin Year\n"
        f"  {em},                                       !- End Month\n"
        f"  {ed},                                       !- End Day of Month\n"
        f"  ,                                           !- End Year\n"
        f"  {dow},                                      !- Day of Week for Start Day\n"
        f"  Yes,                                        !- Use Weather File Holidays and Special Days\n"
        f"  Yes,                                        !- Use Weather File DaylightSaving Period\n"
        f"  No,                                         !- Apply Weekend Holiday Rule\n"
        f"  Yes,                                        !- Use Weather File Rain Indicators\n"
        f"  Yes;                                        !- Use Weather File Snow Indicators\n"
    )
    return re.sub(
        r"RunPeriod,\s*\n[\s\S]*?Yes;\s*!-[^\n]*\n",
        block,
        text,
        count=1,
        flags=re.IGNORECASE,
    )


def _patch_max_cool_demand(text: str, overrides: dict) -> str:
    cooling_sp = overrides.get("max_cool_cooling_setpoint_c", 12.0)
    heating_sp = overrides.get("max_cool_heating_setpoint_c", 10.0)
    text = re.sub(
        r"(Schedule:Compact,\s*\n\s*Thermostat Cooling Setpoint,[\s\S]*?Until: 24:00,[^\n]*\n\s*)[\d.]+",
        rf"\g<1>{cooling_sp}",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"(Schedule:Compact,\s*\n\s*Thermostat Heating Setpoint,[\s\S]*?Until: 24:00,[^\n]*\n\s*)[\d.]+",
        rf"\g<1>{heating_sp}",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"(\n\s*)0\.2,(\s*!- Constant Minimum Air Flow Fraction)",
        r"\g<1>1.0,\2",
        text,
        flags=re.IGNORECASE,
    )
    return text


def _append_recirc_ems(text: str, layout_path: Path) -> str:
    layout = load_layout(layout_path)
    ahu = layout.ahus[0]
    prefix = f"{ahu.id} PackagedVAV"
    lines = ["", "! Functional test EMS: recirc", ""]
    for obj in _ems_recirc(f"{prefix} OA Controller"):
        lines.extend(obj.lines())
    return text + "\n".join(lines) + "\n"


def _patch_vav_autosize_from_eio(text: str, eio: str) -> str:
    """Replace lingering Autosize in expanded functional-test IDF using annual EIO component sizing."""
    flows: dict[str, str] = {}
    hw_flows: dict[str, str] = {}
    for line in eio.splitlines():
        if "AirTerminal:SingleDuct:VAV:Reheat" not in line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        name = parts[2]
        key = re.sub(r"\s+", " ", name.strip()).lower()
        val = parts[-1]
        metric = parts[3]
        if "Maximum Air Flow Rate" in metric:
            flows[key] = val
        elif "Maximum Reheat Water Flow Rate" in metric or "Maximum Hot Water Flow Rate" in metric:
            hw_flows[key] = val
    for terminal_key, flow in flows.items():
        idf_key = _eio_terminal_to_idf_name(terminal_key)
        pattern = (
            rf"(AirTerminal:SingleDuct:VAV:Reheat,\s*\n\s*{re.escape(idf_key)},[\s\S]*?"
            rf"Zone Equip Inlet,[^\n]+\n\s*)[Aa]utosize,"
        )
        text, _ = re.subn(pattern, rf"\g<1>{flow},", text, count=1, flags=re.IGNORECASE)
        hw = hw_flows.get(terminal_key)
        if hw:
            pattern_hw = (
                rf"(AirTerminal:SingleDuct:VAV:Reheat,\s*\n\s*{re.escape(idf_key)},[\s\S]*?)"
                rf"[Aa]utosize,(\s*!- Maximum Hot Water)"
            )
            text, _ = re.subn(pattern_hw, rf"\g<1>{hw},\g<2>", text, count=1, flags=re.IGNORECASE)
    return text


def _patch_reheat_coils_from_eio(text: str, eio: str) -> str:
    coils: dict[str, dict[str, str]] = {}
    for line in eio.splitlines():
        if "Coil:Heating:Water" not in line or "REHEAT COIL" not in line.upper():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        idf_name = _eio_coil_to_idf_name(parts[2])
        metric = parts[3]
        coils.setdefault(idf_name, {})[metric] = parts[-1]
    for coil_name, metrics in coils.items():
        ua = metrics.get("Design Size U-Factor Times Area Value [W/K]")
        flow = metrics.get("Design Size Maximum Water Flow Rate [m3/s]")
        cap = metrics.get("Design Size Rated Capacity [W]")
        if not (ua and flow and cap):
            continue
        pattern = rf"(Coil:Heating:Water,\s*\n\s*{re.escape(coil_name)},)([\s\S]*?)(\n\s*\n|\nBranch,|\nZoneHVAC:)"
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if not match:
            continue
        body = match.group(2)
        body = re.sub(r"autosize,", f"{ua},", body, count=1, flags=re.IGNORECASE)
        body = re.sub(r"autosize,", f"{flow},", body, count=1, flags=re.IGNORECASE)
        body = re.sub(r"autosize,", f"{cap},", body, count=1, flags=re.IGNORECASE)
        text = text[: match.start()] + match.group(1) + body + match.group(3) + text[match.end() :]
    return text


def _eio_coil_to_idf_name(eio_name: str) -> str:
    m = re.match(r"([A-Z0-9-]+)\s+REHEAT\s+COIL", eio_name.strip(), re.IGNORECASE)
    if not m:
        return eio_name.strip().lower()
    return f"{m.group(1).lower()} Reheat Coil"


def _patch_sized_equipment_from_eio(text: str, eio: str) -> str:
    prefix = "RTU-1 PACKAGEDVAV"
    flow = _eio_metric(eio, "AirLoopHVAC", prefix, "Design Supply Air Flow Rate") or _eio_metric(
        eio, "AirLoopHVAC", prefix, "Adjusted Main Design Air Flow Rate"
    )
    if flow:
        text = _sub_autosize(
            text,
            r"(AirLoopHVAC,\s*\n\s*rtu-1 PackagedVAV,[\s\S]*?)[Aa]utosize,(\s*!- Design Supply Air Flow Rate)",
            rf"\g<1>{flow},\g<2>",
        )
        text = _sub_autosize(
            text,
            r"(Fan:VariableVolume,\s*\n\s*rtu-1 PackagedVAV Supply Fan,[\s\S]*?)[Aa]utosize,(\s*!- Maximum Flow Rate)",
            rf"\g<1>{flow},\g<2>",
        )
    oa_max = _eio_metric(eio, "Controller:OutdoorAir", f"{prefix} OA CONTROLLER", "Maximum Outdoor Air Flow Rate")
    cool_cap = _eio_system_sensible(eio, "Cooling")
    heat_cap = _eio_system_sensible(eio, "Heating")
    if oa_max:
        text = _sub_autosize(text, r"(Sizing:System,\s*\n\s*rtu-1 PackagedVAV,[^\n]+\n[^\n]+\n\s*)autosize,", rf"\g<1>{oa_max},")
    if cool_cap:
        text = _sub_autosize(
            text,
            r"(Sizing:System,\s*\n\s*rtu-1 PackagedVAV,[\s\S]*?CoolingDesignCapacity,[^\n]+\n\s*)autosize,",
            rf"\g<1>{cool_cap},",
        )
    if heat_cap:
        text = _sub_autosize(
            text,
            r"(Sizing:System,\s*\n\s*rtu-1 PackagedVAV,[\s\S]*?HeatingDesignCapacity,[^\n]+\n\s*)autosize,",
            rf"\g<1>{heat_cap},",
        )
    gas_heat = _eio_metric(eio, "Coil:Heating:Fuel", f"{prefix} HEATING COIL", "Design Size Nominal Capacity")
    if gas_heat:
        text = _sub_autosize(
            text,
            r"(Coil:Heating:Fuel,\s*\n\s*rtu-1 PackagedVAV Heating Coil,[\s\S]*?)[Aa]utosize,(\s*!- Nominal Capacity)",
            rf"\g<1>{gas_heat},\g<2>",
        )
    oa_min = _eio_metric(eio, "Controller:OutdoorAir", f"{prefix} OA CONTROLLER", "Minimum Outdoor Air Flow Rate")
    oa_max = _eio_metric(eio, "Controller:OutdoorAir", f"{prefix} OA CONTROLLER", "Maximum Outdoor Air Flow Rate")
    if oa_min:
        text = _sub_autosize(
            text,
            r"(Controller:OutdoorAir,\s*\n\s*rtu-1 PackagedVAV OA Controller,[\s\S]*?)[Aa]utosize,(\s*!- Minimum Outdoor Air Flow Rate)",
            rf"\g<1>{oa_min},\g<2>",
        )
    if oa_max:
        text = _sub_autosize(
            text,
            r"(Controller:OutdoorAir,\s*\n\s*rtu-1 PackagedVAV OA Controller,[\s\S]*?)[Aa]utosize,(\s*!- Maximum Outdoor Air Flow Rate)",
            rf"\g<1>{oa_max},\g<2>",
        )
    erv_flow = _eio_metric(
        eio, "HeatExchanger:AirToAir:SensibleAndLatent", f"{prefix} HEAT RECOVERY", "Nominal Supply Air Flow Rate"
    )
    if erv_flow:
        text = _sub_autosize(
            text,
            r"(HeatExchanger:AirToAir:SensibleAndLatent,\s*\n\s*rtu-1 PackagedVAV Heat Recovery,[\s\S]*?)[Aa]utosize,",
            rf"\g<1>{erv_flow},",
        )
    return text


def _sub_autosize(text: str, pattern: str, replacement: str) -> str:
    return re.sub(pattern, replacement, text, count=1, flags=re.IGNORECASE)


def _eio_system_sensible(eio: str, mode: str) -> str | None:
    for line in eio.splitlines():
        if "System Sizing Information" not in line or f", {mode}," not in line:
            continue
        m = re.search(r",\s*Sensible,\s*([\d.E+-]+)", line)
        if m:
            return m.group(1)
    return None


def _eio_metric(eio: str, obj_type: str, obj_name: str, metric_sub: str) -> str | None:
    for line in eio.splitlines():
        if obj_type not in line or obj_name.upper() not in line.upper():
            continue
        if metric_sub in line:
            return line.split(",")[-1].strip()
    return None


def _eio_terminal_to_idf_name(eio_name: str) -> str:
    m = re.match(r"([A-Z0-9-]+)\s+VAV\s+REHEAT", eio_name.strip(), re.IGNORECASE)
    if not m:
        return eio_name.strip()
    return f"{m.group(1).lower()} VAV Reheat"


def _append_scenario_outputs(text: str) -> str:
    if "Fan Pressure Rise" in text and "timestep" in text.lower():
        return text
    extras = [
        "Output:Variable,*,Fan Pressure Rise,timestep;",
        "Output:Variable,*,Fan Electric Power,timestep;",
        "Output:Variable,*,Fan Air Mass Flow Rate,timestep;",
        "Output:Variable,*,Zone Air Terminal VAV Damper Position,timestep;",
        "Output:Variable,*,System Node Mass Flow Rate,timestep;",
    ]
    return text + "\n" + "\n".join(extras) + "\n"