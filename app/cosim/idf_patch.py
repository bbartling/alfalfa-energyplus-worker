"""Patch layout-derived IDFs for live co-simulation (timestep + EMS + VAV min-flow schedules)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


def prepare_cosim_idf(
    layout_path: Path,
    design_path: Path,
    out_dir: Path,
    *,
    epw: Path,
    energyplus_exe: Path,
    begin_month: int,
    begin_day: int,
    timesteps_per_hour: int = 60,
    energyplus_version: str = "26.1",
    topology_id: str = "packaged_vav_hw_reheat",
) -> tuple[Path, Path]:
    """Build, EMS-patch, expand, and return (expanded_idf, weather)."""
    import sys

    models_root = Path(__file__).resolve().parents[2] / "models"
    if str(models_root) not in sys.path:
        sys.path.insert(0, str(models_root))
    from build_generic_office_vav import build_idf  # noqa: WPS433

    out_dir.mkdir(parents=True, exist_ok=True)
    template_idf = out_dir / "cosim_template.idf"
    build_idf(layout_path, design_path, template_idf)
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    text = template_idf.read_text(encoding="utf-8")
    text = _patch_version(text, energyplus_version)
    text = _patch_timestep(text, timesteps_per_hour)
    text = _patch_run_period(text, begin_month, begin_day)
    text = _append_output_requests(text)
    patched = out_dir / "cosim_patched.idf"
    patched.write_text(text, encoding="utf-8")

    expand_dir = out_dir / "expand"
    expand_dir.mkdir(exist_ok=True)
    subprocess.run(
        [str(energyplus_exe), "-x", "-w", str(epw), "-d", str(expand_dir), str(patched)],
        check=True,
        capture_output=True,
        text=True,
    )
    expanded = expand_dir / "eplusout.expidf"
    if not expanded.is_file():
        raise RuntimeError(f"ExpandObjects failed; see {expand_dir / 'eplusout.err'}")
    exp_text = expanded.read_text(encoding="utf-8")
    exp_text = _patch_version(exp_text, energyplus_version)
    exp_text = _patch_timestep(exp_text, timesteps_per_hour)
    exp_text = _patch_run_period(exp_text, begin_month, begin_day)
    exp_text = _append_cosim_ems(exp_text, layout, topology_id=topology_id)
    exp_text = _wire_vav_min_fraction_schedules(exp_text, layout, topology_id=topology_id)
    final = out_dir / "cosim_expanded.idf"
    final.write_text(exp_text, encoding="utf-8")
    return final, epw


def _patch_version(text: str, version: str) -> str:
    if re.search(r"(?im)^\s*Version\s*,", text):
        return re.sub(
            r"(?im)^(Version,\s*\n\s*)[0-9.]+",
            rf"\g<1>{version}",
            text,
            count=1,
        )
    return f"Version,\n  {version};\n\n" + text


def _patch_timestep(text: str, steps_per_hour: int) -> str:
    return re.sub(
        r"(?im)^(Timestep,\s*\n\s*)\d+",
        rf"\g<1>{steps_per_hour}",
        text,
        count=1,
    )


def _patch_simulation_control(text: str) -> str:
    block = (
        "SimulationControl,\n"
        "  No,                      !- Do Zone Sizing Calculation\n"
        "  No,                      !- Do System Sizing Calculation\n"
        "  No,                      !- Do Plant Sizing Calculation\n"
        "  No,                      !- Run Simulation for Sizing Periods\n"
        "  Yes;                     !- Run Simulation for Weather File Run Periods\n"
    )
    if re.search(r"(?im)^SimulationControl\s*,", text):
        return re.sub(
            r"(?im)SimulationControl,\s*\n(?:\s*[^\n]+\n)*?(?=\n\S)",
            block,
            text,
            count=1,
        )
    return block + "\n" + text


def _patch_run_period(text: str, begin_month: int, begin_day: int) -> str:
    block = (
        f"RunPeriod,\n"
        f"  CosimDay,\n"
        f"  {begin_month},                       !- Begin Month\n"
        f"  {begin_day},                         !- Begin Day\n"
        f"  ,                                      !- Begin Year\n"
        f"  {begin_month},                       !- End Month\n"
        f"  {begin_day},                         !- End Day\n"
        f"  ,                                      !- End Year\n"
        f"  Tuesday,                              !- Day of Week for Start Day\n"
        f"  Yes,                                   !- Use Weather File Holidays and Special Days\n"
        f"  Yes,                                   !- Use Weather File DaylightSaving Period\n"
        f"  No,                                    !- Apply Weekend Holiday Rule\n"
        f"  Yes,                                   !- Use Weather File Rain Indicators\n"
        f"  Yes;                                   !- Use Weather File Snow Indicators\n"
    )
    return re.sub(
        r"(?im)RunPeriod,\s*\n[\s\S]*?Yes;\s*!-[^\n]*\n",
        block,
        text,
        count=1,
    )


def _append_output_requests(text: str) -> str:
    extras = [
        "Output:Variable,*,Fan Electric Power,timestep;",
        "Output:Variable,*,Fan Part Load Ratio,timestep;",
        "Output:Variable,*,Fan Air Mass Flow Rate,timestep;",
        "Output:Variable,*,Air System Outdoor Air Flow Fraction,timestep;",
        "Output:Variable,*,Air Terminal Damper Position,timestep;",
        "Output:Variable,*,System Node Mass Flow Rate,timestep;",
        "Output:Variable,*,System Node Temperature,timestep;",
        "Output:Variable,*,Zone Mean Air Temperature,timestep;",
        "Output:Variable,*,Pump Electric Power,timestep;",
        "Output:Variable,*,Boiler NaturalGas Rate,timestep;",
    ]
    return text.rstrip() + "\n\n! Co-sim outputs\n" + "\n".join(extras) + "\n"


def _append_cosim_ems(text: str, layout: dict, *, topology_id: str) -> str:
    """EMS actuators for OA mass flow (optional path alongside Runtime API OA actuator)."""
    from app.cosim.topology import _ahu_prefix

    lines = ["", "! Live co-sim EMS (OA)", ""]
    program_lines: list[str] = []
    init_lines: list[str] = []
    for ahu in layout.get("ahus", []):
        prefix = _ahu_prefix(ahu["id"], topology_id)
        oa = f"{prefix} OA Controller"
        slug = ahu["id"].replace("-", "_")
        gvar = f"cosim_{slug}_oa_mdot"
        ems_act = f"EMS_{slug}_OA_Mdot"
        lines.extend(
            [
                "EnergyManagementSystem:Actuator,",
                f"  {ems_act},",
                f"  {oa},",
                "  Outdoor Air Controller,",
                "  Air Mass Flow Rate;",
                "",
                "EnergyManagementSystem:GlobalVariable,",
                f"  {gvar};",
                "",
            ]
        )
        init_lines.append(f"SET {gvar} = -1.0,")
        program_lines.extend(
            [
                f"IF {gvar} >= 0.0,",
                f"SET {ems_act} = {gvar},",
                "ENDIF,",
            ]
        )
    lines.extend(
        [
            "EnergyManagementSystem:ProgramCallingManager,",
            "  Cosim_EMS_Init_Manager,",
            "  BeginNewEnvironment,",
            "  Cosim_EMS_Init_Program;",
            "",
            "EnergyManagementSystem:Program,",
            "  Cosim_EMS_Init_Program,",
            *init_lines[:-1],
            init_lines[-1].rstrip(",") + ";",
            "",
            "EnergyManagementSystem:ProgramCallingManager,",
            "  Cosim_EMS_Manager,",
            "  BeginZoneTimestepBeforeSetCurrentWeather,",
            "  Cosim_EMS_Program;",
            "",
            "EnergyManagementSystem:Program,",
            "  Cosim_EMS_Program,",
            *program_lines[:-1],
            program_lines[-1].rstrip(",") + ";",
            "",
        ]
    )
    return text + "\n".join(lines)


def _wire_vav_min_fraction_schedules(text: str, layout: dict, *, topology_id: str) -> str:
    """Attach Schedule:Constant actuators for each VAV minimum-air-flow fraction."""
    from app.cosim.topology import _min_frac_schedule_name, _vav_terminal_name

    schedules: list[str] = []
    vavs: list[dict] = []
    for ahu in layout.get("ahus", []):
        vavs.extend(ahu.get("vavs", []))
    for vav in vavs:
        sched = _min_frac_schedule_name(vav["id"])
        schedules.append(f"Schedule:Constant,\n  {sched},\n  Fraction,\n  0.2;")
    if schedules:
        text = text.rstrip() + "\n\n! Co-sim VAV minimum air flow fraction schedules\n" + "\n\n".join(schedules) + "\n"
    for vav in vavs:
        term = _vav_terminal_name(vav["zone"], topology_id)
        sched = _min_frac_schedule_name(vav["id"])
        text = _retarget_vav_min_flow_terminal(text, term, sched)
    return text


def _retarget_vav_min_flow_terminal(text: str, terminal_name: str, schedule_name: str) -> str:
    """Switch one VAV terminal from constant 0.2 min fraction to a named schedule."""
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