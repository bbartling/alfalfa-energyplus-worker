"""Patch ACME IDF for 26.1 live co-simulation at 1-minute timesteps."""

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
    text = _patch_version(text, "26.1")
    text = _patch_timestep(text, 60)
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
    exp_text = _patch_version(exp_text, "26.1")
    exp_text = _patch_timestep(exp_text, 60)
    exp_text = _patch_run_period(exp_text, begin_month, begin_day)
    exp_text = _append_cosim_ems(exp_text, layout)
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


def _append_cosim_ems(text: str, layout: dict) -> str:
    """EMS actuators for OA mass flow; other writes use Runtime API actuator handles."""
    lines = ["", "! Live co-sim EMS (OA); client may also set Runtime API actuators", ""]
    program_lines: list[str] = []
    init_lines: list[str] = []
    for ahu in layout.get("ahus", []):
        oa = f"{ahu['id']} PackagedVAV OA Controller"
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