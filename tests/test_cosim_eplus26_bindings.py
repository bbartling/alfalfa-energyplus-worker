"""EnergyPlus 26 binding names and unresolved-actuator handling (no EnergyPlus)."""

from __future__ import annotations

from pathlib import Path

from app.cosim.actuator_validate import validate_actuator_writes
from app.cosim.binding_resolve import patch_catalog_from_expanded_idf
from app.cosim.bundle import load_bundle
from app.cosim.engine import CosimEngine
from app.cosim.idf_patch import _append_output_requests
from app.cosim.role_map import load_role_map
from app.cosim.schemas import IoPoint

# Output:Variable names EnergyPlus renamed in 9.4 ("Electric Power" -> "Electricity Rate").
RENAMED = (
    "Fan Electric Power",
    "Pump Electric Power",
    "Chiller Electric Power",
    "Cooling Tower Fan Electric Power",
)

WARMEST_FLOW_IDF = (
    "SetpointManager:WarmestTemperatureFlow,\n"
    "  rtu-1 PackagedVAV Cooling Supply Air Temp Manager,       !- Name\n"
    "  Temperature,                                             !- Control Variable\n"
    "  rtu-1 PackagedVAV,                                       !- HVAC Air Loop Name\n"
    "  12.8,                                                    !- Minimum Setpoint Temperature {C}\n"
    "  18,                                                      !- Maximum Setpoint Temperature {C}\n"
    "  TemperatureFirst,                                        !- Strategy\n"
    "  rtu-1 PackagedVAV Supply Fan Outlet,                     !- Setpoint Node or NodeList Name\n"
    "  0.2;                                                     !- Minimum Turndown Ratio\n"
)

WARMEST_IDF = (
    "SetpointManager:Warmest,\n"
    "  ahu-2 Warmest,                          !- Name\n"
    "  Temperature,                            !- Control Variable\n"
    "  ahu-2 PackagedVAV,                      !- HVAC Air Loop Name\n"
    "  12.8,                                   !- Minimum Setpoint Temperature {C}\n"
    "  15.6,                                   !- Maximum Setpoint Temperature {C}\n"
    "  MaximumTemperature,                     !- Strategy\n"
    "  ahu-2 PackagedVAV Supply Outlet Node;   !- Setpoint Node or NodeList Name\n"
)


def _sat_point(equipment_id: str, key: str) -> IoPoint:
    return IoPoint(
        role_id=f"{equipment_id}.supply_air_temp_setpoint",
        equipment_id=equipment_id,
        writable=True,
        unit="°C",
        binding_kind="actuator",
        actuator_component="System Node Setpoint",
        actuator_control="Temperature Setpoint",
        actuator_key=key,
    )


def test_cosim_bundles_use_energyplus_26_variable_names():
    for model_id in ("acme_office_cz6a", "ashrae901_large_office_chw"):
        points = load_role_map(load_bundle(model_id).role_map_path)
        names = {p.energyplus_variable for p in points if p.energyplus_variable}
        assert not names & set(RENAMED), model_id
    acme = {p.role_id: p for p in load_role_map(load_bundle("acme_office_cz6a").role_map_path)}
    assert acme["rtu-1.fan_power"].energyplus_variable == "Fan Electricity Rate"


def test_output_requests_use_energyplus_26_names():
    text = _append_output_requests("", plant=True)
    for old in RENAMED:
        assert f"*,{old}," not in text
    for new in ("Fan Electricity Rate", "Pump Electricity Rate", "Chiller Electricity Rate",
                "Cooling Tower Fan Electricity Rate"):
        assert f"*,{new},timestep;" in text


def test_acme_sat_setpoint_is_node_setpoint_actuator():
    acme = {p.role_id: p for p in load_role_map(load_bundle("acme_office_cz6a").role_map_path)}
    sat = acme["rtu-1.supply_air_temp_setpoint"]
    assert sat.writable and sat.binding_kind == "actuator"
    assert (sat.actuator_component, sat.actuator_control, sat.actuator_key) == (
        "System Node Setpoint",
        "Temperature Setpoint",
        "rtu-1 PackagedVAV Supply Fan Outlet",
    )


def test_sat_node_resolved_from_warmest_temperature_flow_manager():
    points = [_sat_point("rtu-1", "placeholder")]
    out = patch_catalog_from_expanded_idf(WARMEST_FLOW_IDF, points, ahu_ids=["rtu-1"])
    assert out[0].actuator_key == "rtu-1 PackagedVAV Supply Fan Outlet"


def test_sat_node_resolved_from_plain_warmest_manager():
    points = [_sat_point("ahu-2", "placeholder")]
    out = patch_catalog_from_expanded_idf(
        WARMEST_FLOW_IDF + "\n" + WARMEST_IDF, points, ahu_ids=["ahu-2"]
    )
    assert out[0].actuator_key == "ahu-2 PackagedVAV Supply Outlet Node"


def test_writes_to_unresolved_actuators_are_rejected():
    catalog = [_sat_point("rtu-1", "n"), _sat_point("rtu-2", "m")]
    accepted, rejected = validate_actuator_writes(
        {"rtu-1.supply_air_temp_setpoint": 14.0, "rtu-2.supply_air_temp_setpoint": 15.0},
        catalog,
        unresolved={"rtu-2.supply_air_temp_setpoint"},
    )
    assert accepted == {"rtu-1.supply_air_temp_setpoint": 14.0}
    assert [(r.role_id, r.reason) for r in rejected] == [
        ("rtu-2.supply_air_temp_setpoint", "unresolved_actuator")
    ]


def test_unresolved_actuators_not_reported_as_applied():
    engine = CosimEngine(energyplus_root=Path("/tmp"), catalog=[])
    engine.unresolved_actuators.add("rtu-1.supply_air_temp_setpoint")
    engine._actuators_for_timestep = {
        "rtu-1.supply_air_temp_setpoint": 14.0,
        "rtu-1.oa_damper_command": 0.5,
    }
    assert engine._applied_commands() == {"rtu-1.oa_damper_command": 0.5}


def test_generator_has_no_stale_sat_or_fan_power_binding():
    root = Path(__file__).resolve().parents[1]
    src = (root / "tools" / "cosim" / "generic_office_role_map.py").read_text(encoding="utf-8")
    assert "SetpointManager:Warmest" not in src
    assert '"Fan Electric Power"' not in src
    assert 'actuator_component="System Node Setpoint"' in src


MIXED_AIR_IDF = (
    "NodeList,\n"
    "  rtu-1 PackagedVAV Mixed Air Nodes,     !- Name\n"
    "  rtu-1 PackagedVAV Mixed Air Outlet,    !- Node 1 Name\n"
    "  rtu-1 PackagedVAV Cooling Coil Outlet; !- Node 2 Name\n"
    "\n"
    "SetpointManager:MixedAir,\n"
    "  rtu-1 PackagedVAV Cooling Coil Air Temp Manager,  !- Name\n"
    "  Temperature,                                      !- Control Variable\n"
    "  rtu-1 PackagedVAV Supply Fan Outlet,              !- Reference Setpoint Node Name\n"
    "  rtu-1 PackagedVAV Heating Coil Outlet,            !- Fan Inlet Node Name\n"
    "  rtu-1 PackagedVAV Supply Fan Outlet,              !- Fan Outlet Node Name\n"
    "  rtu-1 PackagedVAV Mixed Air Nodes;                !- Setpoint Node or NodeList Name\n"
    "\n"
    "SetpointManager:MixedAir,\n"
    "  rtu-1 PackagedVAV Heating Coil Air Temp Manager,  !- Name\n"
    "  Temperature,                                      !- Control Variable\n"
    "  rtu-1 PackagedVAV Supply Path Inlet,              !- Reference Setpoint Node Name\n"
    "  rtu-1 PackagedVAV Heating Coil Outlet,            !- Fan Inlet Node Name\n"
    "  rtu-1 PackagedVAV Supply Fan Outlet,              !- Fan Outlet Node Name\n"
    "  rtu-1 PackagedVAV Heating Coil Outlet;            !- Setpoint Node or NodeList Name\n"
)


def test_sat_role_picks_up_mixed_air_followers_of_its_node():
    points = [_sat_point("rtu-1", "placeholder")]
    out = patch_catalog_from_expanded_idf(WARMEST_FLOW_IDF + "\n" + MIXED_AIR_IDF, points, ahu_ids=["rtu-1"])
    assert out[0].follower_setpoint_nodes == [
        "rtu-1 PackagedVAV Mixed Air Outlet",
        "rtu-1 PackagedVAV Cooling Coil Outlet",
    ]


class _FakeExchange:
    def __init__(self, values):
        self.values = dict(values)
        self.resets = []

    def get_actuator_value(self, _state, handle):
        return self.values[handle]

    def set_actuator_value(self, _state, handle, value):
        self.values[handle] = value

    def reset_actuator(self, _state, handle):
        self.resets.append(handle)


def test_node_override_shifts_followers_by_the_same_delta():
    engine = CosimEngine(energyplus_root=Path("/tmp"), catalog=[])
    ex = _FakeExchange({1: 15.0, 2: 14.2, 3: 14.2})  # manager wrote 15.0; MixedAir followers 0.8 K below
    engine._api = type("Api", (), {"exchange": ex})()
    engine._actuator_handles["rtu-1.supply_air_temp_setpoint"] = 1
    engine._follower_handles["rtu-1.supply_air_temp_setpoint"] = [2, 3]
    engine._override_node_setpoint(None, "rtu-1.supply_air_temp_setpoint", 13.0)
    assert ex.values == {1: 13.0, 2: 12.2, 3: 12.2}
    engine._reset_followers(None, "rtu-1.supply_air_temp_setpoint")
    assert ex.resets == [2, 3]
