"""Map ACME EnergyPlus keys to Open-FDD 5.0.22 role ids with honest provenance."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.schemas import IoPoint, ValueProvenance

# open-fdd v5.0.22 role slugs (subset used by HVAC functional tests)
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


def _ahu_prefix(ahu_id: str) -> str:
    return f"{ahu_id} PackagedVAV"


def build_catalog(layout: dict) -> list[IoPoint]:
    points: list[IoPoint] = []
    for ahu in layout.get("ahus", []):
        prefix = _ahu_prefix(ahu["id"])
        points.extend(
            [
                IoPoint(
                    role_id=f"{ahu['id']}.oat",
                    openfdd_role=OFDD["oat"],
                    equipment_id=ahu["id"],
                    unit="°C",
                    energyplus_variable="Site Outdoor Air Drybulb Temperature",
                    energyplus_key="ENVIRONMENT",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.mat",
                    openfdd_role=OFDD["mat"],
                    equipment_id=ahu["id"],
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{prefix} Mixed Air Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.rat",
                    openfdd_role=OFDD["rat"],
                    equipment_id=ahu["id"],
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{prefix} Return Air Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.dat",
                    openfdd_role=OFDD["dat"],
                    equipment_id=ahu["id"],
                    unit="°C",
                    energyplus_variable="System Node Temperature",
                    energyplus_key=f"{prefix} Supply Fan Outlet",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.supply_airflow",
                    openfdd_role=OFDD["supply_air_volume_flow_rate"],
                    equipment_id=ahu["id"],
                    unit="m³/s",
                    energyplus_variable="System Node Mass Flow Rate",
                    energyplus_key=f"{prefix} Supply Fan Outlet",
                    notes="Converted from mass flow (kg/s) using air density.",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.oa_damper_command",
                    openfdd_role=OFDD["oa_damper_command"],
                    equipment_id=ahu["id"],
                    writable=True,
                    unit="kg/s",
                    energyplus_variable="EMS",
                    energyplus_key="outdoor_air_mass_flow_rate",
                    notes="Runtime API + EMS: Outdoor Air Controller Air Mass Flow Rate.",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.supply_fan_command",
                    openfdd_role=OFDD["supply_fan_command"],
                    equipment_id=ahu["id"],
                    writable=True,
                    unit="fraction",
                    energyplus_variable="EMS",
                    energyplus_key=f"cosim_{ahu['id']}_fan_avail",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.fan_speed",
                    openfdd_role=OFDD["supply_fan_speed_command"],
                    equipment_id=ahu["id"],
                    unit="fraction",
                    energyplus_variable="Fan Part Load Ratio",
                    energyplus_key=f"{prefix} Supply Fan",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.fan_power",
                    openfdd_role=OFDD["supply_fan_power"],
                    equipment_id=ahu["id"],
                    unit="W",
                    energyplus_variable="Fan Electric Power",
                    energyplus_key=f"{prefix} Supply Fan",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.fan_status",
                    openfdd_role=OFDD["supply_fan_status"],
                    equipment_id=ahu["id"],
                    unit="boolean",
                    default_provenance=ValueProvenance.synthetic,
                    notes="Derived: 1 if Fan Electric Power > 50 W else 0 (no BACnet run feedback in model).",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.duct_static",
                    openfdd_role=OFDD["duct_static_pressure"],
                    equipment_id=ahu["id"],
                    unit="Pa",
                    default_provenance=ValueProvenance.synthetic,
                    notes="Derived from fan PLR and rated 600 Pa (affinity); not a controlled loop node.",
                ),
                IoPoint(
                    role_id=f"{ahu['id']}.oa_damper_position",
                    openfdd_role=OFDD["oa_damper_sensor"],
                    equipment_id=ahu["id"],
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
                        role_id="plant.boiler_enable",
                        openfdd_role=OFDD["boiler_status"],
                        equipment_id="Gas Boiler",
                        writable=True,
                        unit="boolean",
                        energyplus_variable="EMS",
                        energyplus_key="cosim_boiler_enable",
                    ),
                    IoPoint(
                        role_id="plant.boiler_status",
                        openfdd_role=OFDD["boiler_status"],
                        equipment_id="Gas Boiler",
                        unit="boolean",
                        default_provenance=ValueProvenance.synthetic,
                        notes="Derived from boiler gas consumption rate > 0.",
                    ),
                    IoPoint(
                        role_id="plant.hw_pump_command",
                        openfdd_role="chilled_water_pump_command",
                        equipment_id="HW Loop",
                        writable=True,
                        unit="fraction",
                        energyplus_variable="EMS",
                        energyplus_key="cosim_hw_pump_plr",
                    ),
                    IoPoint(
                        role_id="plant.pump_status",
                        openfdd_role=OFDD["pump_status"],
                        equipment_id="HW Loop",
                        unit="boolean",
                        default_provenance=ValueProvenance.synthetic,
                        notes="Derived from pump electric power > 10 W.",
                    ),
                    IoPoint(
                        role_id="plant.pump_power",
                        openfdd_role=OFDD["pump_power"],
                        equipment_id="HW Loop",
                        unit="W",
                        energyplus_variable="Pump Electric Power",
                        energyplus_key="HW LOOP SUPPLY PUMP",
                    ),
                ]
            )
        for vav in ahu.get("vavs", [])[:3]:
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
                        role_id=f"{vav['id']}.airflow_sp",
                        openfdd_role="maximum_supply_air_flow_rate_setpoint",
                        equipment_id=vav["id"],
                        writable=True,
                        unit="m³/s",
                        energyplus_variable="EMS",
                        energyplus_key=f"cosim_{vav['id']}_max_flow",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.reheat_valve",
                        openfdd_role="heating_coil_valve_position_command",
                        equipment_id=vav["id"],
                        writable=True,
                        unit="fraction",
                        energyplus_variable="EMS",
                        energyplus_key=f"cosim_{vav['id']}_reheat_frac",
                    ),
                    IoPoint(
                        role_id=f"{vav['id']}.damper_position",
                        openfdd_role=OFDD["damper_position"],
                        equipment_id=vav["id"],
                        unit="fraction",
                        energyplus_variable="Air Terminal Damper Position",
                        energyplus_key=f"{vav['zone']} VAV Reheat",
                    ),
                ]
            )
    return points


def export_catalog_json(layout_path: Path, out_path: Path) -> None:
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    catalog = [p.model_dump() for p in build_catalog(layout)]
    out_path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")