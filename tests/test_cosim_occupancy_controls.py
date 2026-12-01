"""Occupancy controls on the generic office bundle: system availability and the shared thermostat schedules.

A client that plays the building schedule (or an optimal start sequence) needs to turn the air system off and set the
thermostats back when the building is unoccupied. The model itself stays available all day with occupied setpoints, so
nothing changes for a client that never writes these points.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.actuator_validate import validate_actuator_writes
from app.cosim.bundle import load_bundle
from app.cosim.role_map import load_role_map

ROOT = Path(__file__).resolve().parents[1]
CONTROLS = {
    "rtu-1.fan_availability_command": ("operating_mode_command", "Schedule:Constant", "FanAvailSched"),
    "rtu-1.heating_setpoint_command": ("zone_heating_air_temperature_setpoint", "Schedule:Compact", "Thermostat Heating Setpoint"),
    "rtu-1.cooling_setpoint_command": ("zone_cooling_air_temperature_setpoint", "Schedule:Compact", "Thermostat Cooling Setpoint"),
}


def test_acme_bundle_has_writable_occupancy_controls():
    points = {p.role_id: p for p in load_role_map(load_bundle("acme_office_cz6a").role_map_path)}
    for role_id, (role, component, key) in CONTROLS.items():
        p = points[role_id]
        assert p.writable and p.binding_kind == "actuator", role_id
        assert (p.openfdd_role, p.actuator_component, p.actuator_control, p.actuator_key) == (role, component, "Schedule Value", key)
    accepted, rejected = validate_actuator_writes({"rtu-1.fan_availability_command": 0.0, "rtu-1.heating_setpoint_command": None}, list(points.values()))
    assert accepted == {"rtu-1.fan_availability_command": 0.0, "rtu-1.heating_setpoint_command": None}
    assert rejected == []


def test_occupancy_control_names_come_from_the_object_map_and_the_generator_defines_them():
    object_map = json.loads((ROOT / "models" / "cosim_bundles" / "acme_office_cz6a" / "energyplus_object_map.json").read_text(encoding="utf-8"))
    assert object_map["ahu"]["fan_availability_schedule"] == "FanAvailSched"
    assert object_map["ahu"]["heating_setpoint_schedule"] == "Thermostat Heating Setpoint"
    assert object_map["ahu"]["cooling_setpoint_schedule"] == "Thermostat Cooling Setpoint"
    hvac = (ROOT / "models" / "generic_office" / "hvac.py").read_text(encoding="utf-8")
    schedules = (ROOT / "models" / "generic_office" / "schedules.py").read_text(encoding="utf-8")
    assert '"FanAvailSched", "Fraction", 1' in hvac
    assert '"Thermostat Heating Setpoint"' in schedules and '"Thermostat Cooling Setpoint"' in schedules
    src = (ROOT / "tools" / "cosim" / "generic_office_role_map.py").read_text(encoding="utf-8")
    for role_id in CONTROLS:
        assert role_id.split(".", 1)[1] in src
