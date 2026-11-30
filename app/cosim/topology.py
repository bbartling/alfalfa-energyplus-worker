"""Topology templates: map layout JSON to EnergyPlus keys and co-sim bindings."""

from __future__ import annotations

from app.cosim.schemas import IoPoint, ValueProvenance

# open-fdd role slugs (subset for functional tests)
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
    "boiler_status": "boiler_operating_status",
    "pump_status": "pump_operating_status",
    "pump_power": "pump_electric_power",
}


def _ahu_prefix(ahu_id: str, topology_id: str) -> str:
    if topology_id == "packaged_vav_hw_reheat":
        return f"{ahu_id} PackagedVAV"
    raise ValueError(f"unsupported topology_id: {topology_id}")


def _vav_terminal_name(zone: str, topology_id: str) -> str:
    if topology_id == "packaged_vav_hw_reheat":
        return f"{zone} VAV Reheat"
    raise ValueError(f"unsupported topology_id: {topology_id}")


def _min_frac_schedule_name(vav_id: str) -> str:
    slug = vav_id.replace("-", "_")
    return f"cosim_minfrac_{slug}"


def build_role_map_points(layout: dict, *, topology_id: str) -> list[IoPoint]:
    """Expand layout + topology into a flat I/O catalog (no instance-specific code paths)."""
    points: list[IoPoint] = []
    for ahu in layout.get("ahus", []):
        prefix = _ahu_prefix(ahu["id"], topology_id)
        ahu_id = ahu["id"]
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
                    energyplus_key=f"{prefix} Mixed Air Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.rat",
                    openfdd_role=OFDD["rat"],
                    equipment_id=ahu_id,
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{prefix} Return Air Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.dat",
                    openfdd_role=OFDD["dat"],
                    equipment_id=ahu_id,
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{prefix} Supply Fan Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.supply_airflow",
                    openfdd_role=OFDD["supply_air_volume_flow_rate"],
                    equipment_id=ahu_id,
                    unit="m³/s",
                    energyplus_variable="System Node Mass Flow Rate",
                    energyplus_key=f"{prefix} Supply Fan Outlet",
                    notes="Converted from mass flow (kg/s) using air density.",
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
                    actuator_key=f"{prefix} OA Controller",
                    notes="Outdoor air mass flow setpoint (OA controller actuator).",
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
                    actuator_key=f"{prefix} Supply Fan",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_speed",
                    openfdd_role=OFDD["supply_fan_speed_command"],
                    equipment_id=ahu_id,
                    unit="fraction",
                    energyplus_variable="Fan Part Load Ratio",
                    energyplus_key=f"{prefix} Supply Fan",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_power",
                    openfdd_role=OFDD["supply_fan_power"],
                    equipment_id=ahu_id,
                    unit="W",
                    energyplus_variable="Fan Electric Power",
                    energyplus_key=f"{prefix} Supply Fan",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.fan_status",
                    openfdd_role=OFDD["supply_fan_status"],
                    equipment_id=ahu_id,
                    unit="boolean",
                    binding_kind="synthetic",
                    default_provenance=ValueProvenance.synthetic,
                    notes="Derived: 1 if Fan Electric Power > 50 W else 0.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.duct_static",
                    openfdd_role=OFDD["duct_static_pressure"],
                    equipment_id=ahu_id,
                    unit="Pa",
                    binding_kind="synthetic",
                    default_provenance=ValueProvenance.synthetic,
                    notes="Derived from fan PLR and rated 600 Pa (affinity); not a controlled loop node.",
                ),
                IoPoint(
                    role_id=f"{ahu_id}.oa_damper_position",
                    openfdd_role=OFDD["oa_damper_sensor"],
                    equipment_id=ahu_id,
                    unit="fraction",
                    energyplus_variable="Air System Outdoor Air Flow Fraction",
                    energyplus_key=prefix,
                    default_provenance=ValueProvenance.energyplus_report,
                ),
            ]
        )
        if any(v.get("reheat") == "hot_water" for v in ahu.get("vavs", [])):
            points.extend(
                [
                    IoPoint(
                        role_id="plant.hw_supply_temp",
                        openfdd_role=OFDD["hw_supply_temp"],
                        equipment_id="HW Loop",
                        unit="°C",
                        energyplus_variable="System Node Temperature",
                        energyplus_key="HW Loop Supply Outlet Node",
                    ),
                    IoPoint(
                        role_id="plant.hw_return_temp",
                        openfdd_role=OFDD["return_hw_temp"],
                        equipment_id="HW Loop",
                        unit="°C",
                        energyplus_variable="System Node Temperature",
                        energyplus_key="HW Loop Supply Inlet Node",
                    ),
                    IoPoint(
                        role_id="plant.pump_power",
                        openfdd_role=OFDD["pump_power"],
                        equipment_id="HW Loop",
                        unit="W",
                        energyplus_variable="Pump Electric Power",
                        energyplus_key="HW LOOP SUPPLY PUMP",
                    ),
                    IoPoint(
                        role_id="plant.boiler_status",
                        openfdd_role=OFDD["boiler_status"],
                        equipment_id="Gas Boiler",
                        unit="boolean",
                        binding_kind="synthetic",
                        default_provenance=ValueProvenance.synthetic,
                        notes="Not wired; placeholder derived output.",
                    ),
                    IoPoint(
                        role_id="plant.pump_status",
                        openfdd_role=OFDD["pump_status"],
                        equipment_id="HW Loop",
                        unit="boolean",
                        binding_kind="synthetic",
                        default_provenance=ValueProvenance.synthetic,
                        notes="Not wired; placeholder derived output.",
                    ),
                ]
            )
        for vav in ahu.get("vavs", []):
            term = _vav_terminal_name(vav["zone"], topology_id)
            sched = _min_frac_schedule_name(vav["id"])
            points.extend(
                [
                    IoPoint(
                        role_id=f"{vav['id']}.zone_temp",
                        openfdd_role=OFDD["zone_air_temperature"],
                        equipment_id=vav["id"],
                        unit="°C",
                        energyplus_variable="Zone Mean Air Temperature",
                        energyplus_key=vav["zone"],
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.airflow",
                        openfdd_role=OFDD["supply_air_volume_flow_rate"],
                        equipment_id=vav["id"],
                        unit="m³/s",
                        energyplus_variable="System Node Mass Flow Rate",
                        energyplus_key=f"{vav['zone']} Supply Inlet",
                        notes="Terminal inlet mass flow converted to volumetric flow.",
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
                        notes=(
                            "Writes the terminal minimum air-flow fraction schedule (0–1). "
                            "Not a volumetric flow rate setpoint."
                        ),
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.damper_position",
                        openfdd_role=OFDD["damper_position"],
                        equipment_id=vav["id"],
                        unit="fraction",
                        energyplus_variable="Air Terminal Damper Position",
                        energyplus_key=term,
                    ),
                ]
            )
    return points