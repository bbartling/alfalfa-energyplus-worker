"""Build functional-test scenario IDFs from a hard-sized annual expanded IDF."""

from __future__ import annotations

from pathlib import Path

from .eio_hard_size import autosize_report, hard_size_idf_from_eio
from .layout import load_layout
from .scenarios import _ems_recirc, scenario_design_overrides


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
    if not sizing_eio or not sizing_eio.is_file():
        raise FileNotFoundError(f"missing annual EIO for hard-sizing: {sizing_eio}")
    overrides = scenario_design_overrides(scenario)
    eio = sizing_eio.read_text(encoding="utf-8", errors="replace")
    text = expanded_idf.read_text(encoding="utf-8")
    text = hard_size_idf_from_eio(text, eio)
    meta = autosize_report(text, eio)
    if meta["remaining_autosize_fields"] > 0:
        raise RuntimeError(
            f"hard-size incomplete: {meta['remaining_autosize_fields']} Autosize fields remain "
            f"(applied {meta['eio_sizing_rows']} EIO rows)"
        )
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
    import re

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
    import re

    return re.sub(
        r"(Timestep,\s*\n\s*)\d+",
        rf"\g<1>{steps_per_hour}",
        text,
        count=1,
        flags=re.IGNORECASE,
    )


def _patch_run_period(text: str, run: dict) -> str:
    import re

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
    import re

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


def _append_scenario_outputs(text: str) -> str:
    import re

    extras = [
        "Output:Variable,*,Fan Pressure Rise,timestep;",
        "Output:Variable,*,Fan Electric Power,timestep;",
        "Output:Variable,*,Fan Air Mass Flow Rate,timestep;",
        "Output:Variable,*,Zone Air Terminal VAV Damper Position,timestep;",
        "Output:Variable,*,System Node Mass Flow Rate,timestep;",
    ]
    block = "\n".join(extras) + "\n"
    dict_mark = re.search(r"^Output:VariableDictionary,\s*$", text, flags=re.MULTILINE | re.IGNORECASE)
    if not dict_mark:
        return text + "\n" + block
    prefix = text[: dict_mark.start()]
    tail = text[dict_mark.start() :]
    for line in extras:
        var = line.split(",")[2].strip()
        if not re.search(
            rf"^Output:Variable,\s*\n\s*\*,\s*\n\s*{re.escape(var)},",
            prefix,
            flags=re.MULTILINE | re.IGNORECASE,
        ):
            prefix = prefix.rstrip() + "\n\n" + line + "\n"
    return prefix + tail