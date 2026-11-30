"""Patch role-map bindings from an expanded co-sim IDF."""

from __future__ import annotations

import re
from typing import Iterable

from app.cosim.schemas import IoPoint


def _first_plant_loop_outlet_inlet(idf_text: str) -> tuple[str | None, str | None]:
    """Return (supply outlet node, supply inlet node) from the first PlantLoop block."""
    match = re.search(
        r"PlantLoop,\s*\n\s*([^,;\n]+),[\s\S]*?"
        r"([^,;\n]+),\s*!-\s*Plant Side Outlet Node Name[\s\S]*?"
        r"([^,;\n]+),\s*!-\s*Plant Side Inlet Node Name",
        idf_text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None, None
    return match.group(2).strip(), match.group(3).strip()


def _pump_names(idf_text: str) -> list[str]:
    return [
        name.strip()
        for name in re.findall(
            r"^Pump:VariableSpeed,\s*\n\s*([^,;\n]+)",
            idf_text,
            flags=re.IGNORECASE | re.MULTILINE,
        )
    ]


def _warmest_setpoint_node(idf_text: str, airloop_name: str) -> str | None:
    """Setpoint node of the air loop's warmest-zone SAT manager.

    Matches both ``SetpointManager:Warmest`` and ``SetpointManager:WarmestTemperatureFlow``
    (OpenStudio's packaged VAV template emits the latter). EnergyPlus exposes no EMS
    actuator on the manager itself, so the SAT setpoint role writes the node setpoint.
    """
    pattern = (
        r"^SetpointManager:Warmest(?:TemperatureFlow)?,[^;]*?"
        r"([^,;\n]+),\s*!-\s*HVAC Air Loop Name[^;]*?"
        r"([^,;\n]+)[,;]\s*!-\s*Setpoint Node or NodeList Name"
    )
    for match in re.finditer(pattern, idf_text, flags=re.IGNORECASE | re.MULTILINE):
        loop_name = match.group(1).strip()
        if loop_name == airloop_name or airloop_name in loop_name:
            return match.group(2).strip()
    return None


def _coil_schedule_names(idf_text: str, ahu_system_prefix: str) -> dict[str, str | None]:
    """Discover DX / fuel coil names for availability schedule wiring."""
    cooling = None
    heating = None
    for m in re.finditer(
        r"Coil:Cooling:DX:[^\n]*\n\s*([^,;\n]+),",
        idf_text,
        flags=re.IGNORECASE,
    ):
        name = m.group(1).strip()
        if ahu_system_prefix in name:
            cooling = name
            break
    for m in re.finditer(
        r"Coil:Heating:Fuel,\s*\n\s*([^,;\n]+),",
        idf_text,
        flags=re.IGNORECASE,
    ):
        name = m.group(1).strip()
        if ahu_system_prefix in name:
            heating = name
            break
    return {"cooling_coil": cooling, "heating_coil": heating}


def patch_catalog_from_expanded_idf(
    idf_text: str,
    points: Iterable[IoPoint],
    *,
    ahu_ids: list[str] | None = None,
) -> list[IoPoint]:
    """Align plant keys / pump names with names present in the expanded IDF."""
    outlet, inlet = _first_plant_loop_outlet_inlet(idf_text)
    pumps = _pump_names(idf_text)
    patched: list[IoPoint] = []
    ahu_ids = ahu_ids or []
    coil_meta: dict[str, str | None] = {}
    sat_node_by_ahu: dict[str, str | None] = {}
    for ahu_id in ahu_ids or []:
        loop = f"{ahu_id} PackagedVAV"
        sat_node_by_ahu[ahu_id] = _warmest_setpoint_node(idf_text, loop)
    if ahu_ids:
        coil_meta = _coil_schedule_names(idf_text, f"{ahu_ids[0]} PackagedVAV")

    for point in points:
        p = point
        if point.role_id == "plant.hw_supply_temp" and outlet:
            p = p.model_copy(update={"energyplus_key": outlet})
        elif point.role_id == "plant.hw_return_temp" and inlet:
            p = p.model_copy(update={"energyplus_key": inlet})
        elif point.role_id == "plant.pump_power" and pumps:
            p = p.model_copy(update={"energyplus_key": pumps[0]})
        elif point.role_id.endswith(".cooling_availability_command") and coil_meta.get("cooling_coil"):
            p = p.model_copy(
                update={
                    "notes": f"Availability schedule for {coil_meta['cooling_coil']}; keeps fan operational when off.",
                }
            )
        elif point.role_id.endswith(".heating_availability_command") and coil_meta.get("heating_coil"):
            p = p.model_copy(
                update={
                    "notes": f"Availability schedule for {coil_meta['heating_coil']}; keeps fan operational when off.",
                }
            )
        elif (
            point.role_id.endswith(".supply_air_temp_setpoint")
            and point.equipment_id
            and point.actuator_component == "System Node Setpoint"
        ):
            node = sat_node_by_ahu.get(point.equipment_id)
            if node:
                p = p.model_copy(update={"actuator_key": node})
        patched.append(p)
    return patched


def validate_required_handles(
    points: Iterable[IoPoint],
    var_handles: dict[str, int],
    actuator_handles: dict[str, int],
    *,
    require_writable: bool = True,
) -> list[str]:
    """Return role_ids that are required but unresolved (-1 / missing handle)."""
    missing: list[str] = []
    for point in points:
        if point.binding_kind == "synthetic":
            continue
        if point.binding_kind == "variable":
            handle = var_handles.get(point.role_id)
            if handle is None or handle == -1:
                missing.append(point.role_id)
        elif point.binding_kind == "actuator" and point.writable and require_writable:
            handle = actuator_handles.get(point.role_id)
            if handle is None or handle == -1:
                missing.append(point.role_id)
    return missing