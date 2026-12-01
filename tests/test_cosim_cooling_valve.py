"""Chilled water coil valve position on the large office plant bundle: advanced report variables in the patched
IDF, the synthetic valve point (coil water flow over the coil water inlet node maximum limit flow), and the
generator."""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.cosim.engine import NODE_MAX_LIMIT_FLOW, _is_valve_from_node_flow
from app.cosim.idf_patch import _append_output_requests, _ensure_advanced_report_variables
from app.cosim.schemas import IoPoint
from tools.cosim.chiller_plant_role_map import build_role_map_points

BUNDLE = Path(__file__).resolve().parents[1] / "models" / "cosim_bundles" / "ashrae901_large_office_chw"


def test_advanced_report_variables_added_once_and_merged_into_an_existing_object() -> None:
    added = _ensure_advanced_report_variables("Version,26.1;\n")
    assert added.count("Output:Diagnostics") == 1
    assert "DisplayAdvancedReportVariables;" in added
    assert _ensure_advanced_report_variables(added) == added
    merged = _ensure_advanced_report_variables("Output:Diagnostics,\n  DisplayExtraWarnings;    !- Key 1\n")
    assert merged.count("Output:Diagnostics") == 1
    assert re.search(r"DisplayExtraWarnings,\s*DisplayAdvancedReportVariables;", merged)


def test_plant_output_requests_include_the_node_limit_flow_and_diagnostics() -> None:
    text = _append_output_requests("Version,26.1;\n", plant=True)
    assert f"Output:Variable,*,{NODE_MAX_LIMIT_FLOW},timestep;" in text
    assert "DisplayAdvancedReportVariables" in text
    assert "DisplayAdvancedReportVariables" not in _append_output_requests("Version,26.1;\n", plant=False)


def _controller_actuator_nodes() -> dict[str, str]:
    src = next((BUNDLE / "source").glob("*.idf")).read_text(encoding="latin-1")
    src = re.sub(r"!.*", "", src)
    out = {}
    for obj in src.split(";"):
        f = [x.strip() for x in obj.split(",")]
        if f[0].lower() == "controller:watercoil" and "CoolC" in f[1]:
            out[f[1]] = f[6]
    return out


def test_bundle_cooling_valve_points_bind_the_cooling_coil_controller_nodes() -> None:
    points = json.loads((BUNDLE / "role_map.json").read_text(encoding="utf-8"))["points"]
    valves = [p for p in points if p["role_id"].endswith(".cooling_valve")]
    assert [p["equipment_id"] for p in valves] == ["cav-bas", "vav-bot-with-reheat", "vav-mid-with-reheat", "vav-top-with-reheat"]
    nodes = set(_controller_actuator_nodes().values())
    for p in valves:
        assert p["openfdd_role"] == "cooling_valve_position"
        assert p["unit"] == "%"
        assert p["energyplus_variable"] == "System Node Mass Flow Rate"
        assert p["energyplus_key"] in nodes
        assert _is_valve_from_node_flow(IoPoint.model_validate(p))


def test_generator_matches_the_bundle_and_uses_energyplus_26_names() -> None:
    om = json.loads((BUNDLE / "energyplus_object_map.json").read_text(encoding="utf-8"))
    gen = build_role_map_points(om)
    committed = {p["role_id"]: p for p in json.loads((BUNDLE / "role_map.json").read_text(encoding="utf-8"))["points"]}
    for p in gen:
        if p.role_id.endswith(".cooling_valve"):
            assert committed[p.role_id]["energyplus_key"] == p.energyplus_key
        # EnergyPlus 26 names (the 9.x "Electric Power" names are not reported any more).
        assert "Electric Power" not in (p.energyplus_variable or ""), p.role_id
        if p.energyplus_variable and p.role_id in committed:
            assert committed[p.role_id]["energyplus_variable"] == p.energyplus_variable, p.role_id
