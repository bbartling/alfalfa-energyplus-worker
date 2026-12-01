"""Build-time role map for generic_office layout → EnergyPlus bindings (not imported at runtime)."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.schemas import IoPoint, ValueProvenance

OFDD = {
    "oat": "outside_air_temperature",
    "mat": "mixed_air_temperature",
    "rat": "return_air_temperature",
    "dat": "discharge_air_temperature",
    "zone_air_temperature": "zone_air_temperature",
    "oa_damper_command": "outdoor_air_intake_damper_position_command",
    "oa_damper_sensor": "outdoor_air_intake_damper_position",
    "supply_fan_command": "supply_fan_command",
    "supply_fan_status": "supply_fan_operating_status",
    "supply_fan_power": "supply_fan_electric_power",
    "supply_fan_speed_command": "supply_fan_speed_command",
    "supply_air_volume_flow_rate": "discharge_air_volume_flow_rate",
    "duct_static_pressure": "discharge_air_static_pressure",
    "damper_position": "damper_position",
    "return_hw_temp": "return_hot_water_temperature",
    "hw_supply_temp": "hot_water_loop_supply_temperature",
    "pump_power": "pump_electric_power",
    "pump_status": "pump_operating_status",
}


def load_object_map(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_role_map_points(layout: dict, object_map: dict) -> list[IoPoint]:
    """Expand layout + committed object-name map into role map points (all VAVs)."""
    points: list[IoPoint] = []
    ahu_naming = object_map.get("ahu", {})
    vav_naming = object_map.get("vav", {})
    plant = object_map.get("plant", {})
    system_suffix = ahu_naming.get("system_name_suffix", " PackagedVAV")
    fan_suffix = ahu_naming.get("supply_fan_suffix", " Supply Fan")
    oa_controller_suffix = ahu_naming.get("oa_controller_suffix", " OA Controller")
    term_suffix = vav_naming.get("terminal_name_suffix", " VAV Reheat")
    supply_inlet_suffix = vav_naming.get("supply_inlet_suffix", " Supply Inlet")
    sched_prefix = vav_naming.get("min_flow_schedule_prefix", "cosim_minfrac_")

    for ahu in layout.get("ahus", []):
        ahu_id = ahu["id"]
        sys = f"{ahu_id}{system_suffix}"
        points.extend(
            [
                IoPoint(
                    role_id=f"{ahu_id}.oat",
                    openfdd_role=OFDD["oat"],
                    equipment_id=ahu_id,
                    unit="°C",
                    energyplus_variable="Site Outdoor Air Drybulb Temperature",
                    energyplus_key="ENVIRONMENT",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.mat",
                    openfdd_role=OFDD["mat"],
                    equipment_id=ahu_id,
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{sys} Mixed Air Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.rat",
                    openfdd_role=OFDD["rat"],
                    equipment_id=ahu_id,
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{sys} Return Air Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.dat",
                    openfdd_role=OFDD["dat"],
                    equipment_id=ahu_id,
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{sys} Supply Fan Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.supply_airflow",
                    openfdd_role=OFDD["supply_air_volume_flow_rate"],
                    equipment_id=ahu_id,
                    unit="m³/s",
                    energyplus_variable="System Node Standard Density Volume Flow Rate",
                    energyplus_key=f"{sys} Supply Fan Outlet",
                    notes="Standard-density volumetric flow at the supply fan outlet node.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.supply_air_temp_setpoint",
                    openfdd_role="supply_air_temperature_setpoint",
                    equipment_id=ahu_id,
                    writable=True,
                    unit="°C",
                    binding_kind="actuator",
                    actuator_component="System Node Setpoint",
                    actuator_control="Temperature Setpoint",
                    actuator_key=f"{sys} Supply Fan Outlet",
                    notes=(
                        "Supply air temperature setpoint at the supply fan outlet node (EMS System Node "
                        "Setpoint). A write overrides the air loop's warmest-zone SAT reset manager for "
                        "that step; null releases it back to the manager."
                    ),
                ),
                IoPoint(
                    role_id=f"{ahu_id}.oa_damper_command",
                    openfdd_role=OFDD["oa_damper_command"],
                    equipment_id=ahu_id,
                    writable=True,
                    unit="kg/s",
                    binding_kind="actuator",
                    actuator_component="Outdoor Air Controller",
                    actuator_control="Air Mass Flow Rate",
                    actuator_key=f"{sys}{oa_controller_suffix}",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.supply_fan_command",
                    openfdd_role=OFDD["supply_fan_command"],
                    equipment_id=ahu_id,
                    writable=True,
                    unit="kg/s",
                    binding_kind="actuator",
                    actuator_component="Fan",
                    actuator_control="Fan Air Mass Flow Rate",
                    actuator_key=f"{sys}{fan_suffix}",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.cooling_availability_command",
                    openfdd_role="cooling_coil_availability_command",
                    equipment_id=ahu_id,
                    writable=True,
                    unit="fraction",
                    binding_kind="actuator",
                    actuator_component="Schedule:Constant",
                    actuator_control="Schedule Value",
                    actuator_key=object_map.get("ahu", {}).get(
                        "cooling_availability_schedule", "cosim_dx_cooling_avail"
                    ),
                    notes="0 disables DX cooling while supply fan may remain available.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.heating_availability_command",
                    openfdd_role="heating_coil_availability_command",
                    equipment_id=ahu_id,
                    writable=True,
                    unit="fraction",
                    binding_kind="actuator",
                    actuator_component="Schedule:Constant",
                    actuator_control="Schedule Value",
                    actuator_key=object_map.get("ahu", {}).get(
                        "heating_availability_schedule", "cosim_fuel_heating_avail"
                    ),
                    notes="0 disables fuel heating while supply fan may remain available.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_availability_command",
                    openfdd_role="operating_mode_command",
                    equipment_id=ahu_id,
                    writable=True,
                    unit="fraction",
                    binding_kind="actuator",
                    actuator_component="Schedule:Constant",
                    actuator_control="Schedule Value",
                    actuator_key=object_map.get("ahu", {}).get("fan_availability_schedule", "FanAvailSched"),
                    notes=(
                        "System availability (1 on, 0 off; the night cycle manager can still cycle the system on "
                        "when a zone leaves its thermostat band). The model is available all the time by default; "
                        "a client that plays the building schedule writes 0 when unoccupied. Null releases it."
                    ),
                ),
                IoPoint(
                    role_id=f"{ahu_id}.heating_setpoint_command",
                    openfdd_role="zone_heating_air_temperature_setpoint",
                    equipment_id=ahu_id,
                    writable=True,
                    unit="°C",
                    binding_kind="actuator",
                    actuator_component="Schedule:Compact",
                    actuator_control="Schedule Value",
                    actuator_key=object_map.get("ahu", {}).get("heating_setpoint_schedule", "Thermostat Heating Setpoint"),
                    notes="Heating setpoint schedule shared by every zone thermostat this model has (setback when unoccupied). Null releases it.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.cooling_setpoint_command",
                    openfdd_role="zone_cooling_air_temperature_setpoint",
                    equipment_id=ahu_id,
                    writable=True,
                    unit="°C",
                    binding_kind="actuator",
                    actuator_component="Schedule:Compact",
                    actuator_control="Schedule Value",
                    actuator_key=object_map.get("ahu", {}).get("cooling_setpoint_schedule", "Thermostat Cooling Setpoint"),
                    notes="Cooling setpoint schedule shared by every zone thermostat this model has (setup when unoccupied). Null releases it.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_speed",
                    openfdd_role=OFDD["supply_fan_speed_command"],
                    equipment_id=ahu_id,
                    unit="fraction",
                    energyplus_variable="Fan Air Mass Flow Rate",
                    energyplus_key=f"{sys}{fan_suffix}",
                    notes="Fan Air Mass Flow Rate / Fan Maximum Mass Flow Rate (EnergyPlus reports no part load ratio for Fan:VariableVolume).",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_power",
                    openfdd_role=OFDD["supply_fan_power"],
                    equipment_id=ahu_id,
                    unit="W",
                    energyplus_variable="Fan Electricity Rate",
                    energyplus_key=f"{sys}{fan_suffix}",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_status",
                    openfdd_role=OFDD["supply_fan_status"],
                    equipment_id=ahu_id,
                    unit="boolean",
                    binding_kind="synthetic",
                    default_provenance=ValueProvenance.synthetic,
                    notes="Derived: 1 if Fan Electricity Rate > 50 W else 0.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.duct_static",
                    openfdd_role=OFDD["duct_static_pressure"],
                    equipment_id=ahu_id,
                    unit="Pa",
                    binding_kind="synthetic",
                    default_provenance=ValueProvenance.synthetic,
                    notes="Derived from fan PLR; not a live pressure sensor.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.oa_damper_position",
                    openfdd_role=OFDD["oa_damper_sensor"],
                    equipment_id=ahu_id,
                    unit="fraction",
                    energyplus_variable="Air System Outdoor Air Flow Fraction",
                    energyplus_key=sys,
                    default_provenance=ValueProvenance.energyplus_report,
                ),
            ]
        )
        if plant and any(v.get("reheat") == "hot_water" for v in ahu.get("vavs", [])):
            points.extend(
                [
                    IoPoint(
                        role_id="plant.hw_supply_temp",
                        openfdd_role=OFDD["hw_supply_temp"],
                        equipment_id=plant.get("hw_loop_equipment_id", "HW Loop"),
                        unit="°C",
                        energyplus_variable="System Node Temperature",
                        energyplus_key=plant["hw_supply_node"],
                    ),
                    IoPoint(
                        role_id="plant.hw_return_temp",
                        openfdd_role=OFDD["return_hw_temp"],
                        equipment_id=plant.get("hw_loop_equipment_id", "HW Loop"),
                        unit="°C",
                        energyplus_variable="System Node Temperature",
                        energyplus_key=plant["hw_return_node"],
                    ),
                    IoPoint(
                        role_id="plant.pump_power",
                        openfdd_role=OFDD["pump_power"],
                        equipment_id=plant.get("hw_loop_equipment_id", "HW Loop"),
                        unit="W",
                        energyplus_variable="Pump Electricity Rate",
                        energyplus_key=plant["hw_pump_key"],
                    ),
                    IoPoint(
                        role_id="plant.pump_status",
                        openfdd_role=OFDD["pump_status"],
                        equipment_id=plant.get("hw_loop_equipment_id", "HW Loop"),
                        unit="boolean",
                        binding_kind="synthetic",
                        default_provenance=ValueProvenance.synthetic,
                        notes="Synthetic placeholder (not a live actuator test).",
                    ),
                ]
            )
        for vav in ahu.get("vavs", []):
            zone = vav["zone"]
            term = f"{zone}{term_suffix}"
            sched = f"{sched_prefix}{vav['id'].replace('-', '_')}"
            points.extend(
                [
                    IoPoint(
                        role_id=f"{vav['id']}.zone_temp",
                        openfdd_role=OFDD["zone_air_temperature"],
                        equipment_id=vav["id"],
                        unit="°C",
                        energyplus_variable="Zone Mean Air Temperature",
                        energyplus_key=zone,
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.airflow",
                        openfdd_role=OFDD["supply_air_volume_flow_rate"],
                        equipment_id=vav["id"],
                        unit="m³/s",
                        energyplus_variable="System Node Standard Density Volume Flow Rate",
                        energyplus_key=f"{zone}{supply_inlet_suffix}",
                        notes="Standard-density volumetric flow at the terminal supply inlet node.",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.min_flow_fraction",
                        openfdd_role="minimum_supply_air_flow_fraction",
                        equipment_id=vav["id"],
                        writable=True,
                        unit="fraction",
                        binding_kind="actuator",
                        actuator_component="Schedule:Constant",
                        actuator_control="Schedule Value",
                        actuator_key=sched,
                        idf_terminal_name=term,
                        notes="Min air-flow fraction schedule (0–1); not volumetric max-flow SP.",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.damper_position",
                        openfdd_role=OFDD["damper_position"],
                        equipment_id=vav["id"],
                        unit="fraction",
                        energyplus_variable="Zone Air Terminal VAV Damper Position",
                        energyplus_key=term,
                        notes="Zone Air Terminal VAV Damper Position (EnergyPlus 26 name; the old Air Terminal Damper Position is not reported).",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.cooling_setpoint",
                        openfdd_role="zone_air_temperature_setpoint",
                        equipment_id=vav["id"],
                        unit="°C",
                        energyplus_variable="Zone Thermostat Cooling Setpoint Temperature",
                        energyplus_key=zone,
                        notes="The zone thermostat's cooling setpoint (the setpoint Guideline 36 zone cooling requests compare against).",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.cooling_load",
                        equipment_id=vav["id"],
                        unit="W",
                        energyplus_variable="Zone Predicted Sensible Load to Cooling Setpoint Heat Transfer Rate",
                        energyplus_key=zone,
                        notes="Negative when the zone needs cooling to reach its cooling setpoint. Input to cooling_loop.",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.cooling_loop",
                        openfdd_role="zone_cooling_loop_output",
                        equipment_id=vav["id"],
                        unit="%",
                        binding_kind="synthetic",
                        default_provenance=ValueProvenance.synthetic,
                        notes=(
                            "Derived: 100 x Zone Air Terminal VAV Damper Position while the zone needs cooling "
                            "(cooling_load < 0), else 0. The box damper is what the cooling loop drives on a VAV "
                            "reheat box; it reads the minimum fraction, not 0, at low cooling demand."
                        ),
                    ),
                ]
            )
    return points


def build_idf_prep_entries(role_map: list[IoPoint]) -> list[dict]:
    return [
        {"terminal_name": p.idf_terminal_name, "schedule_name": p.actuator_key}
        for p in role_map
        if p.idf_terminal_name and p.actuator_key and p.role_id.endswith(".min_flow_fraction")
    ]