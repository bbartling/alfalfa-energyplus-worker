"""Build role_map points from energyplus_object_map.json (plant + airside)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.cosim.schemas import IoPoint, ValueProvenance

WATER_DENSITY = 1000.0  # kg/m³
KW_PER_TON = 3.5168528420666667  # kW per refrigeration ton (SI)

OFDD = {
    "chw_supply_temp": "chilled_water_loop_supply_temperature",
    "chw_return_temp": "chilled_water_loop_return_temperature",
    "oat": "outside_air_temperature",
    "mat": "mixed_air_temperature",
    "rat": "return_air_temperature",
    "dat": "discharge_air_temperature",
    "zone_air_temperature": "zone_air_temperature",
    "oa_damper_sensor": "outdoor_air_intake_damper_position",
}


def load_object_map(path: Path) -> dict[str, Any]:
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def build_role_map_points(object_map: dict[str, Any]) -> list[IoPoint]:
    points: list[IoPoint] = []
    chw = object_map.get("chilled_water_plant") or {}
    plant_loop_id = "chw-plant-1"

    if chw.get("supply_outlet_node"):
        points.append(
            IoPoint(
                role_id="plant.chw_supply_temp",
                openfdd_role=OFDD["chw_supply_temp"],
                equipment_id=plant_loop_id,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=chw["supply_outlet_node"],
            )
        )
    if chw.get("demand_return_node"):
        points.append(
            IoPoint(
                role_id="plant.chw_return_temp",
                openfdd_role=OFDD["chw_return_temp"],
                equipment_id=plant_loop_id,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=chw["demand_return_node"],
            )
        )
    if chw.get("supply_outlet_node"):
        points.append(
            IoPoint(
                role_id="plant.chw_flow",
                equipment_id=plant_loop_id,
                unit="m³/s",
                energyplus_variable="System Node Mass Flow Rate",
                energyplus_key=chw["supply_outlet_node"],
                notes="Converted from water mass flow (kg/s) using 1000 kg/m³.",
            )
        )
    points.append(
        IoPoint(
            role_id="plant.chw_differential_pressure",
            equipment_id=plant_loop_id,
            unit="Pa",
            binding_kind="synthetic",
            default_provenance=ValueProvenance.synthetic,
            notes="EnergyPlus has no hydraulic pressure network; unsupported.",
        )
    )
    if chw.get("cosim_chw_supply_sp_schedule"):
        points.append(
            IoPoint(
                role_id="plant.chw_supply_temp_sp",
                openfdd_role="chilled_water_loop_supply_temperature_setpoint",
                equipment_id=plant_loop_id,
                writable=True,
                unit="°C",
                binding_kind="actuator",
                actuator_component="Schedule:Constant",
                actuator_control="Schedule Value",
                actuator_key=chw["cosim_chw_supply_sp_schedule"],
            )
        )
    if chw.get("cosim_cw_supply_sp_schedule"):
        points.append(
            IoPoint(
                role_id="plant.cw_supply_temp_sp",
                openfdd_role="condenser_water_loop_supply_temperature_setpoint",
                equipment_id=plant_loop_id,
                writable=True,
                unit="°C",
                binding_kind="actuator",
                actuator_component="Schedule:Constant",
                actuator_control="Schedule Value",
                actuator_key=chw["cosim_cw_supply_sp_schedule"],
            )
        )

    points.append(
        IoPoint(
            role_id="plant.outdoor_wet_bulb",
            equipment_id=plant_loop_id,
            unit="°C",
            energyplus_variable="Site Outdoor Air Wetbulb Temperature",
            energyplus_key="ENVIRONMENT",
        )
    )
    points.append(
        IoPoint(
            role_id="plant.total_kw",
            equipment_id=plant_loop_id,
            unit="kW",
            binding_kind="synthetic",
            default_provenance=ValueProvenance.synthetic,
            notes="Sum of chiller, pump, and tower fan electric power at step.",
        )
    )
    points.append(
        IoPoint(
            role_id="plant.total_tons",
            equipment_id=plant_loop_id,
            unit="tons",
            binding_kind="synthetic",
            default_provenance=ValueProvenance.synthetic,
            notes=f"Sum chiller evaporator load / {KW_PER_TON:.4f} kW/ton.",
        )
    )

    for ch in object_map.get("chillers") or []:
        eid = ch["equipment_id"]
        points.extend(_chiller_points(ch, eid))
    for tw in object_map.get("towers") or []:
        points.extend(_tower_points(tw))
    for pu in object_map.get("pumps") or []:
        points.extend(_pump_points(pu))
    for ahu in object_map.get("air_loops") or []:
        if not ahu.get("oa_controller_name"):
            continue
        points.extend(_air_loop_points(ahu))
    for vav in object_map.get("vav_terminals") or []:
        points.extend(_vav_points(vav, object_map))
    return points


def _chiller_points(ch: dict, eid: str) -> list[IoPoint]:
    idf_name = ch["idf_name"]
    chw_out = ch.get("chw_outlet_node") or ""
    chw_in = ch.get("chw_inlet_node") or ""
    cw_in = ch.get("cw_inlet_node") or ""
    cw_out = ch.get("cw_outlet_node") or ""
    points = [
        IoPoint(
            role_id=f"{eid}.electric_power",
            equipment_id=eid,
            unit="W",
            energyplus_variable="Chiller Electricity Rate",
            energyplus_key=idf_name,
        ),
        IoPoint(
            role_id=f"{eid}.evaporator_load",
            equipment_id=eid,
            unit="W",
            energyplus_variable="Chiller Evaporator Cooling Rate",
            energyplus_key=idf_name,
        ),
        IoPoint(
            role_id=f"{eid}.part_load_ratio",
            equipment_id=eid,
            unit="fraction",
            energyplus_variable="Chiller Part Load Ratio",
            energyplus_key=idf_name,
        ),
        IoPoint(
            role_id=f"{eid}.on_command",
            equipment_id=eid,
            writable=True,
            unit="fraction",
            binding_kind="actuator",
            actuator_component="Plant Component Chiller:Electric:ReformulatedEIR",
            actuator_control="On/Off Supervisory",
            actuator_key=idf_name,
            notes="EMS-style plant supervisory; 0 forces off, 1 on.",
        ),
    ]
    if chw_out:
        points.append(
            IoPoint(
                role_id=f"{eid}.chw_supply_temp",
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=chw_out,
            )
        )
    if chw_in:
        points.append(
            IoPoint(
                role_id=f"{eid}.chw_return_temp",
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=chw_in,
            )
        )
    if cw_in:
        points.append(
            IoPoint(
                role_id=f"{eid}.cw_entering_temp",
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=cw_in,
            )
        )
    if cw_out:
        points.append(
            IoPoint(
                role_id=f"{eid}.cw_leaving_temp",
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=cw_out,
            )
        )
    flow_key = cw_in or cw_out
    if flow_key:
        points.append(
            IoPoint(
                role_id=f"{eid}.condenser_flow",
                equipment_id=eid,
                unit="m³/s",
                energyplus_variable="System Node Mass Flow Rate",
                energyplus_key=flow_key,
                notes="Water mass flow converted with 1000 kg/m³.",
            )
        )
    return points


def _tower_points(tw: dict) -> list[IoPoint]:
    eid = tw["equipment_id"]
    name = tw["idf_name"]
    out_node = tw.get("outlet_node") or ""
    points = [
        IoPoint(
            role_id=f"{eid}.fan_power",
            equipment_id=eid,
            unit="W",
            energyplus_variable="Cooling Tower Fan Electricity Rate",
            energyplus_key=name,
        ),
        IoPoint(
            role_id=f"{eid}.fan_fraction",
            equipment_id=eid,
            unit="fraction",
            energyplus_variable="Cooling Tower Fan Ratio",
            energyplus_key=name,
            default_provenance=ValueProvenance.energyplus_report,
        ),
        IoPoint(
            role_id=f"{eid}.fan_command",
            equipment_id=eid,
            writable=True,
            unit="fraction",
            binding_kind="actuator",
            actuator_component="Cooling Tower",
            actuator_control="Fan Ratio",
            actuator_key=name,
        ),
    ]
    if out_node:
        points.append(
            IoPoint(
                role_id=f"{eid}.leaving_temp",
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=out_node,
            )
        )
    return points


def _pump_points(pu: dict) -> list[IoPoint]:
    eid = pu["equipment_id"]
    name = pu["idf_name"]
    ems_key = pu.get("ems_actuator_key", name.upper())
    return [
        IoPoint(
            role_id=f"{eid}.electric_power",
            equipment_id=eid,
            unit="W",
            energyplus_variable="Pump Electricity Rate",
            energyplus_key=name,
        ),
        IoPoint(
            role_id=f"{eid}.part_load_ratio",
            equipment_id=eid,
            unit="fraction",
            energyplus_variable="Pump Part Load Ratio",
            energyplus_key=name,
            default_provenance=ValueProvenance.energyplus_report,
        ),
        IoPoint(
            role_id=f"{eid}.mass_flow_command",
            equipment_id=eid,
            writable=True,
            unit="kg/s",
            binding_kind="actuator",
            actuator_component="Pump",
            actuator_control="Pump Mass Flow Rate",
            actuator_key=ems_key,
            notes="May be missing for intermittent/constant-speed branch pumps.",
        ),
    ]


def _air_loop_points(ahu: dict) -> list[IoPoint]:
    eid = ahu["equipment_id"]
    sys = ahu["idf_name"]
    mixed = ahu.get("mixed_air_node") or ""
    ret = ahu.get("return_air_node") or ""
    out = ahu.get("supply_outlet_node") or ""
    oa_ctrl = ahu["oa_controller_name"]
    fan_key = ahu.get("supply_fan_name") or _guess_supply_fan_name(sys)
    pts = [
        IoPoint(
            role_id=f"{eid}.oat",
            openfdd_role=OFDD["oat"],
            equipment_id=eid,
            unit="°C",
            energyplus_variable="Site Outdoor Air Drybulb Temperature",
            energyplus_key="ENVIRONMENT",
        ),
        IoPoint(
            role_id=f"{eid}.oa_damper_command",
            openfdd_role="outdoor_air_intake_damper_position_command",
            equipment_id=eid,
            writable=True,
            unit="kg/s",
            binding_kind="actuator",
            actuator_component="Outdoor Air Controller",
            actuator_control="Air Mass Flow Rate",
            actuator_key=oa_ctrl,
        ),
        IoPoint(
            role_id=f"{eid}.oa_damper_position",
            openfdd_role=OFDD["oa_damper_sensor"],
            equipment_id=eid,
            unit="fraction",
            energyplus_variable="Air System Outdoor Air Flow Fraction",
            energyplus_key=sys,
            default_provenance=ValueProvenance.energyplus_report,
        ),
    ]
    if mixed:
        pts.append(
            IoPoint(
                role_id=f"{eid}.mat",
                openfdd_role=OFDD["mat"],
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=mixed,
            )
        )
    if ret:
        pts.append(
            IoPoint(
                role_id=f"{eid}.rat",
                openfdd_role=OFDD["rat"],
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=ret,
            )
        )
    if out:
        pts.append(
            IoPoint(
                role_id=f"{eid}.dat",
                openfdd_role=OFDD["dat"],
                equipment_id=eid,
                unit="°C",
                energyplus_variable="System Node Temperature",
                energyplus_key=out,
            )
        )
        pts.append(
            IoPoint(
                role_id=f"{eid}.supply_airflow",
                openfdd_role="discharge_air_volume_flow_rate",
                equipment_id=eid,
                unit="m³/s",
                energyplus_variable="System Node Mass Flow Rate",
                energyplus_key=out,
                notes="Air mass flow converted with ~1.2 kg/m³ when air loop.",
            )
        )
    if fan_key:
        pts.extend(
            [
                IoPoint(
                    role_id=f"{eid}.fan_speed",
                    equipment_id=eid,
                    unit="fraction",
                    energyplus_variable="Fan Air Mass Flow Rate",
                    energyplus_key=fan_key,
                    notes="Fan Air Mass Flow Rate / Fan Maximum Mass Flow Rate (EnergyPlus reports no part load ratio for Fan:VariableVolume).",
                ),
                IoPoint(
                    role_id=f"{eid}.fan_power",
                    equipment_id=eid,
                    unit="W",
                    energyplus_variable="Fan Electricity Rate",
                    energyplus_key=fan_key,
                ),
            ]
        )
    valve_node = ahu.get("cooling_coil_water_inlet_node")
    if valve_node:
        pts.append(
            IoPoint(
                role_id=f"{eid}.cooling_valve",
                openfdd_role="cooling_valve_position",
                equipment_id=eid,
                unit="%",
                energyplus_variable="System Node Mass Flow Rate",
                energyplus_key=valve_node,
                notes=(
                    "100 x chilled water coil flow / the coil water inlet node maximum limit flow (coil design flow); "
                    "the Controller:WaterCoil actuated node. Needs Output:Diagnostics DisplayAdvancedReportVariables."
                ),
            )
        )
    return pts


def _guess_supply_fan_name(airloop_name: str) -> str | None:
    """Heuristic: many reference models name the supply fan after the air loop."""
    if "vav" in airloop_name.lower() or "cav" in airloop_name.lower():
        return f"{airloop_name} Supply Fan"
    return None


def _vav_points(vav: dict, object_map: dict) -> list[IoPoint]:
    eid = vav["equipment_id"]
    zone = vav.get("zone_name") or vav["idf_name"]
    inlet = vav.get("air_inlet_node") or ""
    return [
        IoPoint(
            role_id=f"{eid}.zone_temp",
            openfdd_role=OFDD["zone_air_temperature"],
            equipment_id=eid,
            unit="°C",
            energyplus_variable="Zone Mean Air Temperature",
            energyplus_key=zone,
        ),
        IoPoint(
            role_id=f"{eid}.airflow",
            equipment_id=eid,
            unit="m³/s",
            energyplus_variable="System Node Mass Flow Rate",
            energyplus_key=inlet or vav["idf_name"],
            notes="Terminal inlet mass flow; may be missing until sized run.",
        ),
        IoPoint(
            role_id=f"{eid}.damper_position",
            equipment_id=eid,
            unit="fraction",
            energyplus_variable="Zone Air Terminal VAV Damper Position",
            energyplus_key=vav["idf_name"],
            notes="May be missing until expanded/sized IDF; quality=missing when absent.",
        ),
    ]