"""Patch layout-derived IDFs for live co-simulation (timestep + VAV min-flow schedules)."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

from app.cosim.idf_version import read_idf_version, transition_idf_to_version
from app.cosim.schemas import IoPoint

# Longest co-sim run period a session may ask for (run_days); the default is one day.
MAX_RUN_DAYS = 14


def prepare_cosim_idf_from_source(
    source_idf: Path,
    object_map_path: Path | None,
    out_dir: Path,
    *,
    epw: Path,
    energyplus_exe: Path,
    eplus_root: Path,
    begin_month: int,
    begin_day: int,
    run_days: int = 1,
    timesteps_per_hour: int = 60,
    energyplus_version: str = "26.1",
) -> tuple[Path, Path]:
    """Patch a committed example IDF for live plant co-simulation (no HVACTemplate expand)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    template_idf = out_dir / "cosim_template.idf"
    template_idf.write_bytes(source_idf.read_bytes())
    version_dir = out_dir / "version_transition"
    upgraded_template, version_log = transition_idf_to_version(
        template_idf,
        version_dir,
        target_version=energyplus_version,
        energyplus_exe=energyplus_exe,
        eplus_root=eplus_root,
    )
    if upgraded_template != template_idf:
        template_idf = upgraded_template
    text = template_idf.read_text(encoding="utf-8")
    if read_idf_version(template_idf) != energyplus_version:
        raise RuntimeError(
            f"IDF version after transition is {read_idf_version(template_idf)!r}, expected {energyplus_version!r}; "
            f"log={version_log}"
        )
    text = _patch_timestep(text, timesteps_per_hour)
    text = _patch_run_period(text, begin_month, begin_day, run_days)
    text = _patch_zone_heat_balance(text)
    text = _append_output_requests(text, plant=True)
    text = _wire_plant_cosim_schedules(text, object_map_path)
    final = out_dir / "cosim_patched.idf"
    final.write_text(text, encoding="utf-8")
    return final, epw


def prepare_cosim_idf(
    layout_path: Path,
    design_path: Path,
    out_dir: Path,
    *,
    epw: Path,
    energyplus_exe: Path,
    eplus_root: Path,
    begin_month: int,
    begin_day: int,
    role_map: list[IoPoint],
    run_days: int = 1,
    timesteps_per_hour: int = 60,
    energyplus_version: str = "26.1",
) -> tuple[Path, Path]:
    """One-time batch: build, expand+sizing, wire bundle schedules → live-ready IDF."""
    import sys

    models_root = Path(__file__).resolve().parents[2] / "models"
    if str(models_root) not in sys.path:
        sys.path.insert(0, str(models_root))
    from build_generic_office_vav import build_idf  # noqa: WPS433

    out_dir.mkdir(parents=True, exist_ok=True)
    template_idf = out_dir / "cosim_template.idf"
    build_idf(layout_path, design_path, template_idf)
    version_dir = out_dir / "version_transition"
    upgraded_template, version_log = transition_idf_to_version(
        template_idf,
        version_dir,
        target_version=energyplus_version,
        energyplus_exe=energyplus_exe,
        eplus_root=eplus_root,
    )
    if upgraded_template != template_idf:
        template_idf = upgraded_template
    text = template_idf.read_text(encoding="utf-8")
    if read_idf_version(template_idf) != energyplus_version:
        raise RuntimeError(
            f"IDF version after transition is {read_idf_version(template_idf)!r}, expected {energyplus_version!r}; "
            f"log={version_log}"
        )
    text = _patch_timestep(text, timesteps_per_hour)
    text = _patch_run_period(text, begin_month, begin_day, run_days)
    text = _append_output_requests(text, plant=False)
    patched = out_dir / "cosim_patched.idf"
    patched.write_text(text, encoding="utf-8")

    expand_dir = out_dir / "expand"
    expanded = _expand_objects(energyplus_exe, epw, expand_dir, patched)
    exp_text = expanded.read_text(encoding="utf-8")
    if read_idf_version(expanded) != energyplus_version:
        raise RuntimeError(
            f"Expanded IDF version {read_idf_version(expanded)!r} != bundle {energyplus_version!r} (no relabel)"
        )
    exp_text = _patch_timestep(exp_text, timesteps_per_hour)
    exp_text = _patch_run_period(exp_text, begin_month, begin_day, run_days)
    exp_text = _patch_zone_heat_balance(exp_text)
    exp_text = _wire_vav_min_fraction_schedules(exp_text, role_map)
    ahu_ids = {p.equipment_id for p in role_map if p.equipment_id and p.equipment_id.startswith("rtu")}
    for ahu_id in sorted(ahu_ids):
        exp_text = _wire_coil_availability_schedules(exp_text, f"{ahu_id} PackagedVAV")
    final = out_dir / "cosim_expanded.idf"
    final.write_text(exp_text, encoding="utf-8")
    return final, epw


def _expand_objects(energyplus_exe: Path, epw: Path, expand_dir: Path, patched: Path) -> Path:
    """Run ExpandObjects (energyplus -x) in the session's own expand directory.

    ExpandObjects works in the current directory (in.idf, expanded.idf); two sessions created at once from the same
    working directory overwrite each other's files and one EnergyPlus aborts (SIGABRT).
    """
    expand_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(energyplus_exe), "-x", "-w", str(epw), "-d", str(expand_dir), str(patched)],
        check=True,
        capture_output=True,
        text=True,
        cwd=str(expand_dir),
    )
    expanded = expand_dir / "eplusout.expidf"
    if not expanded.is_file():
        raise RuntimeError(f"ExpandObjects failed; see {expand_dir / 'eplusout.err'}")
    return expanded


def _patch_timestep(text: str, steps_per_hour: int) -> str:
    # Matches the multi-line form and the one-line form (``Timestep,4;``) EnergyPlus examples use.
    return re.sub(
        r"(?im)^(\s*Timestep,\s*)\d+",
        rf"\g<1>{steps_per_hour}",
        text,
        count=1,
    )


def _object_spans(text: str, class_name: str) -> list[tuple[int, int]]:
    """(start, end) offsets of every ``class_name`` object; the end is just past its terminating ``;`` line."""
    spans: list[tuple[int, int]] = []
    for match in re.finditer(rf"(?im)^[ \t]*{re.escape(class_name)}\s*,", text):
        pos = match.start()
        offset = pos
        for line in text[pos:].splitlines(keepends=True):
            offset += len(line)
            if ";" in line.split("!")[0]:
                break
        spans.append((pos, offset))
    return spans


def _patch_zone_heat_balance(text: str) -> str:
    """Use the analytical zone air heat balance.

    With one-minute timesteps the default ThirdOrderBackwardDifference algorithm settles into a two-timestep limit
    cycle (in the office bundle the supply fan air flow alternates by 2 to 3.5 kg/s every minute while occupied);
    AnalyticalSolution gives the same mean flow without it. Any ZoneAirHeatBalanceAlgorithm in the source is replaced.
    """
    block = "ZoneAirHeatBalanceAlgorithm,\n  AnalyticalSolution;                    !- Algorithm\n"
    spans = _object_spans(text, "ZoneAirHeatBalanceAlgorithm")
    for start, end in reversed(spans):
        text = text[:start] + text[end:]
    return text.rstrip() + "\n\n" + block


def _run_period_end(begin_month: int, begin_day: int, run_days: int) -> tuple[int, int]:
    """End month/day of a ``run_days`` run period (non-leap calendar; the period may not wrap past Dec 31)."""
    if not 1 <= run_days <= MAX_RUN_DAYS:
        raise ValueError(f"run_days must be 1..{MAX_RUN_DAYS}, got {run_days}")
    end = date(2015, begin_month, begin_day) + timedelta(days=run_days - 1)
    if end.year != 2015:
        raise ValueError("run period may not wrap past December 31")
    return end.month, end.day


def _patch_run_period(text: str, begin_month: int, begin_day: int, run_days: int = 1) -> str:
    end_month, end_day = _run_period_end(begin_month, begin_day, run_days)
    block = (
        f"RunPeriod,\n"
        f"  CosimDay,\n"
        f"  {begin_month},                       !- Begin Month\n"
        f"  {begin_day},                         !- Begin Day\n"
        f"  ,                                      !- Begin Year\n"
        f"  {end_month},                       !- End Month\n"
        f"  {end_day},                         !- End Day\n"
        f"  ,                                      !- End Year\n"
        f"  Tuesday,                              !- Day of Week for Start Day\n"
        f"  Yes,                                   !- Use Weather File Holidays and Special Days\n"
        f"  Yes,                                   !- Use Weather File DaylightSaving Period\n"
        f"  No,                                    !- Apply Weekend Holiday Rule\n"
        f"  Yes,                                   !- Use Weather File Rain Indicators\n"
        f"  Yes;                                   !- Use Weather File Snow Indicators\n"
    )
    # Replace every RunPeriod with the co-sim period (one day unless run_days says otherwise). Example IDFs often carry several run periods; leaving
    # the others in makes EnergyPlus continue into them after the co-sim day (the clock jumps to another date).
    spans = _object_spans(text, "RunPeriod")
    if not spans:
        return text.rstrip() + "\n\n" + block
    out = []
    last = 0
    for i, (start, end) in enumerate(spans):
        out.append(text[last:start])
        if i == 0:
            out.append(block)
        last = end
    out.append(text[last:])
    return "".join(out)


def _ensure_advanced_report_variables(text: str) -> str:
    """Turn on EnergyPlus advanced report variables (Output:Diagnostics, DisplayAdvancedReportVariables).

    They add the node flow limits (System Node Maximum Limit Mass Flow Rate) the cooling valve position is derived
    from; reporting only, no effect on the simulation. Output:Diagnostics is a unique object: an existing one gets the
    key appended.
    """
    key = "DisplayAdvancedReportVariables"
    spans = _object_spans(text, "Output:Diagnostics")
    if not spans:
        return text.rstrip() + "\n\nOutput:Diagnostics,\n  " + key + ";                  !- Key 1\n"
    start, end = spans[0]
    obj = text[start:end]
    if key.lower() in obj.lower():
        return text
    code, _, comment = obj.partition(";")
    return text[:start] + code.rstrip() + ",\n  " + key + ";" + comment + text[end:]


def _append_output_requests(text: str, *, plant: bool) -> str:
    extras = [
        "Output:Variable,*,Fan Electricity Rate,timestep;",
        "Output:Variable,*,Fan Part Load Ratio,timestep;",
        "Output:Variable,*,Fan Air Mass Flow Rate,timestep;",
        "Output:Variable,*,Air System Outdoor Air Flow Fraction,timestep;",
        "Output:Variable,*,Zone Air Terminal VAV Damper Position,timestep;",
        "Output:Variable,*,System Node Mass Flow Rate,timestep;",
        "Output:Variable,*,System Node Standard Density Volume Flow Rate,timestep;",
        "Output:Variable,*,System Node Temperature,timestep;",
        "Output:Variable,*,Zone Mean Air Temperature,timestep;",
        "Output:Variable,*,Pump Electricity Rate,timestep;",
    ]
    if plant:
        extras.extend(
            [
                "Output:Variable,*,Chiller Electricity Rate,timestep;",
                "Output:Variable,*,Chiller Part Load Ratio,timestep;",
                "Output:Variable,*,Chiller Evaporator Cooling Rate,timestep;",
                "Output:Variable,*,Cooling Tower Fan Electricity Rate,timestep;",
                "Output:Variable,*,Cooling Tower Fan Ratio,timestep;",
                "Output:Variable,*,Pump Part Load Ratio,timestep;",
                "Output:Variable,*,Site Outdoor Air Wetbulb Temperature,timestep;",
                "Output:Variable,*,System Node Maximum Limit Mass Flow Rate,timestep;",
            ]
        )
        text = _ensure_advanced_report_variables(text)
    return text.rstrip() + "\n\n! Co-sim outputs\n" + "\n".join(extras) + "\n"


def _wire_plant_cosim_schedules(text: str, object_map_path: Path | None) -> str:
    if object_map_path is None or not object_map_path.is_file():
        return text
    object_map = json.loads(object_map_path.read_text(encoding="utf-8"))
    chw = object_map.get("chilled_water_plant") or {}
    chw_sched = chw.get("cosim_chw_supply_sp_schedule", "cosim_chw_supply_sp")
    cw_sched = chw.get("cosim_cw_supply_sp_schedule", "cosim_cw_supply_sp")
    legacy_chw = chw.get("legacy_schedule_name") or "CW-Loop-Temp-Schedule"
    legacy_cw = "Tower-Loop-Temp-Schedule"
    extra = (
        f"\n\n! Co-sim plant setpoint schedules\n"
        f"Schedule:Constant,\n  {chw_sched},\n  Temperature,\n  6.7;\n"
        f"Schedule:Constant,\n  {cw_sched},\n  Temperature,\n  21.1;\n"
    )
    if chw_sched not in text:
        text = text.rstrip() + extra
    text = _retarget_setpoint_manager_schedule(
        text, "CoolSys1 Loop Setpoint Manager", chw_sched, legacy_chw
    )
    text = _retarget_setpoint_manager_schedule(
        text, "TowerWaterSystem Loop Setpoint Manager", cw_sched, legacy_cw
    )
    text = _retarget_setpoint_manager_schedule(
        text, "CoolSys1 Loop Plant Demand Inlet Setpoint Manager", chw_sched, legacy_chw
    )
    return text


def _retarget_setpoint_manager_schedule(
    text: str, manager_name: str, new_schedule: str, legacy_schedule: str
) -> str:
    """Point one SetpointManager:Scheduled at ``new_schedule``.

    Matches the object by name whatever its indentation and field comments (EnergyPlus example files indent
    with four spaces and comment every field). Returns the text unchanged when the manager is absent.
    """
    for start, end in _object_spans(text, "SetpointManager:Scheduled"):
        block = text[start:end]
        fields = [line.split("!")[0].strip().rstrip(",;").strip() for line in block.splitlines()[1:]]
        if not fields or fields[0].lower() != manager_name.lower():
            continue
        updated = re.sub(
            rf"(?im)^(\s*){re.escape(legacy_schedule)}(\s*[,;])",
            lambda m: f"{m.group(1)}{new_schedule}{m.group(2)}",
            block,
            count=1,
        )
        return text[:start] + updated + text[end:]
    return text


def _wire_vav_min_fraction_schedules(text: str, role_map: list[IoPoint]) -> str:
    entries = [
        (p.idf_terminal_name, p.actuator_key)
        for p in role_map
        if p.idf_terminal_name and p.actuator_key and p.writable
    ]
    schedules = [
        f"Schedule:Constant,\n  {sched},\n  Fraction,\n  0.2;"
        for _term, sched in entries
    ]
    if schedules:
        text = text.rstrip() + "\n\n! Co-sim VAV minimum air flow fraction schedules\n" + "\n\n".join(schedules) + "\n"
    for term, sched in entries:
        text = _retarget_vav_min_flow_terminal(text, term, sched)
    return text


def _retarget_vav_min_flow_terminal(text: str, terminal_name: str, schedule_name: str) -> str:
    marker = f"AirTerminal:SingleDuct:VAV:Reheat,\n  {terminal_name},"
    idx = text.find(marker)
    if idx < 0:
        raise RuntimeError(f"Could not find VAV terminal block for {terminal_name}")
    block = text[idx : idx + 5000]
    lines = block.splitlines(keepends=True)
    out: list[str] = []
    replaced = False
    consumed = 0
    for line in lines:
        consumed += len(line)
        if "!- Zone Minimum Air Flow Input Method" in line and "Constant" in line:
            out.append("  Scheduled,                                                !- Zone Minimum Air Flow Input Method\n")
            replaced = True
            continue
        if "!- Constant Minimum Air Flow Fraction" in line:
            out.append("  ,                                                        !- Constant Minimum Air Flow Fraction\n")
            continue
        if "!- Minimum Air Flow Fraction Schedule Name" in line:
            out.append(f"  {schedule_name},                                        !- Minimum Air Flow Fraction Schedule Name\n")
            break
        out.append(line)
    if not replaced:
        raise RuntimeError(f"Could not wire min-flow schedule for VAV terminal {terminal_name}")
    return text[:idx] + "".join(out) + text[idx + consumed :]


_COOLING_COIL_TYPES = (
    "Coil:Cooling:DX:SingleSpeed",
    "Coil:Cooling:DX:TwoSpeed",
    "Coil:Cooling:DX:TwoSpeedWithHumidityControl",
    "Coil:Cooling:DX:VariableSpeed",
    "CoilSystem:Cooling:DX",
)

_HEATING_COIL_TYPES = (
    "Coil:Heating:Fuel",
    "Coil:Heating:Electric",
    "Coil:Heating:Steam",
)


def _wire_coil_availability_schedules(text: str, airloop_name: str) -> str:
    """Dedicated cooling/heating availability schedules (default on) for coils-off recirc tests."""
    dx_sched = "cosim_dx_cooling_avail"
    htg_sched = "cosim_fuel_heating_avail"
    extra = (
        f"\n\n! Co-sim coil availability — {airloop_name}\n"
        f"Schedule:Constant,\n  {dx_sched},\n  Fraction,\n  1;\n"
        f"Schedule:Constant,\n  {htg_sched},\n  Fraction,\n  1;\n"
    )
    if dx_sched not in text:
        text = text.rstrip() + extra
    for object_type in _COOLING_COIL_TYPES:
        text = _set_all_coil_availability_schedules(text, object_type, airloop_name, dx_sched)
    for object_type in _HEATING_COIL_TYPES:
        text = _set_all_coil_availability_schedules(text, object_type, airloop_name, htg_sched)
    text = _wire_coil_system_child_availability(text, airloop_name, dx_sched, htg_sched)
    token = _ahu_token(airloop_name)
    text = _retarget_fan_avail_schedules(text, token, dx_sched, _COOLING_COIL_TYPES)
    text = _retarget_fan_avail_schedules(text, token, htg_sched, _HEATING_COIL_TYPES)
    return text


def _retarget_fan_avail_schedules(
    text: str, ahu_token: str, schedule_name: str, object_types: tuple[str, ...]
) -> str:
    """Catch coils still wired to FanAvailSched after ExpandObjects.

    The match stays inside one object (``[^;]``): a coil already on the co-sim schedule must not let the
    pattern run on into the next object, which retargeted the supply fan and stopped it with the coils.
    """
    for object_type in object_types:
        pattern = rf"(?is)({re.escape(object_type)},\s*\n\s*([^,;\n]+),[^;]*?)(\s*FanAvailSched)\s*,\s*!-\s*Availability Schedule Name"
        offset = 0
        for match in list(re.finditer(pattern, text)):
            coil_name = match.group(2).strip()
            if ahu_token not in coil_name:
                continue
            replacement = match.group(1) + f"\n  {schedule_name},                              !- Availability Schedule Name"
            start = match.start() + offset
            end = match.end() + offset
            text = text[:start] + replacement + text[end:]
            offset += len(replacement) - (end - start)
    return text


def _ahu_token(airloop_name: str) -> str:
    return airloop_name.split()[0]


def _set_all_coil_availability_schedules(
    text: str, object_type: str, name_contains: str, schedule_name: str
) -> str:
    pattern = rf"(?is)({re.escape(object_type)},\s*\n\s*([^,;\n]+),[^;]*?)(\s*[^,;\n]+),\s*!-\s*Availability Schedule Name"
    offset = 0
    for match in list(re.finditer(pattern, text)):
        coil_name = match.group(2).strip()
        token = _ahu_token(name_contains)
        if token not in coil_name and name_contains not in coil_name:
            continue
        replacement = match.group(1) + f"\n  {schedule_name},                              !- Availability Schedule Name"
        start = match.start() + offset
        end = match.end() + offset
        text = text[:start] + replacement + text[end:]
        offset += len(replacement) - (end - start)
    return text


def _wire_coil_system_child_availability(
    text: str, airloop_name: str, cooling_sched: str, heating_sched: str
) -> str:
    """CoilSystem wrappers reference child coils by name; retarget any child still on FanAvailSched."""
    for object_type, sched in (
        ("Coil:Cooling:DX:SingleSpeed", cooling_sched),
        ("Coil:Cooling:DX:TwoSpeed", cooling_sched),
        ("Coil:Heating:Fuel", heating_sched),
    ):
        text = _set_all_coil_availability_schedules(text, object_type, airloop_name, sched)
    return text