"""Parse EnergyPlus IDF objects and discover plant + airside equipment for co-sim maps."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class IdfObject:
    object_type: str
    name: str
    fields: list[str]


def slug_id(name: str, *, prefix: str, index: int) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or f"{prefix}-{index}"
    return f"{prefix}-{index}" if len(base) > 48 else base


def parse_idf(text: str) -> list[IdfObject]:
    """Split IDF text into objects (EnergyPlus editor / special format)."""
    objects: list[IdfObject] = []
    pattern = re.compile(
        r"(?m)^\s{0,2}([A-Za-z0-9:_]+),\s*\n(.*?)(?=^\s{0,2}[A-Za-z0-9:_]+,\s*\n|\Z)",
        re.DOTALL,
    )
    for match in pattern.finditer(text):
        obj_type = match.group(1).strip()
        body = match.group(2)
        if obj_type.lower() == "version":
            continue
        fields = [_field_value(line) for line in body.splitlines() if line.strip()]
        if not fields:
            continue
        name = fields[0]
        objects.append(IdfObject(object_type=obj_type, name=name, fields=fields))
    return objects


def _field_value(line: str) -> str:
    """First comma-separated field, strip trailing comment."""
    part = line.split("!-")[0].strip().rstrip(",;")
    return part.strip()


def objects_by_type(objects: list[IdfObject], object_type: str) -> list[IdfObject]:
    want = object_type.lower()
    return [o for o in objects if o.object_type.lower() == want.lower()]


@dataclass
class PlantInspectResult:
    energyplus_version: str | None
    chillers: list[dict] = field(default_factory=list)
    towers: list[dict] = field(default_factory=list)
    pumps: list[dict] = field(default_factory=list)
    plant_loops: list[dict] = field(default_factory=list)
    condenser_loops: list[dict] = field(default_factory=list)
    air_loops: list[dict] = field(default_factory=list)
    vav_terminals: list[dict] = field(default_factory=list)
    setpoint_managers: list[dict] = field(default_factory=list)


def inspect_idf_path(idf_path: Path) -> PlantInspectResult:
    text = idf_path.read_text(encoding="utf-8", errors="replace")
    return inspect_idf_text(text)


def inspect_idf_text(text: str) -> PlantInspectResult:
    objects = parse_idf(text)
    ver = None
    for o in objects:
        if o.object_type.lower() == "version":
            ver = o.name
            break
    if ver is None:
        m = re.search(r"(?im)^\s*Version,\s*(?:\n\s*)?([0-9.]+)", text)
        ver = m.group(1) if m else None

    chillers: list[dict] = []
    for idx, o in enumerate(
        sorted(
            [x for x in objects if x.object_type.lower().startswith("chiller:electric")],
            key=lambda x: x.name,
        ),
        start=1,
    ):
        # ReformulatedEIR field indices (0-based name at 0)
        f = o.fields
        chillers.append(
            {
                "equipment_id": slug_id(o.name, prefix="chiller", index=idx),
                "idf_name": o.name,
                "idf_type": o.object_type,
                "chw_inlet_node": f[15] if len(f) > 15 else "",
                "chw_outlet_node": f[16] if len(f) > 16 else "",
                "cw_inlet_node": f[17] if len(f) > 17 else "",
                "cw_outlet_node": f[18] if len(f) > 18 else "",
                "availability_schedule_cosim": f"cosim_avail_{slug_id(o.name, prefix='ch', index=idx)}",
            }
        )

    towers: list[dict] = []
    for idx, o in enumerate(
        sorted([x for x in objects if x.object_type.lower().startswith("coolingtower:")], key=lambda x: x.name),
        start=1,
    ):
        f = o.fields
        towers.append(
            {
                "equipment_id": slug_id(o.name, prefix="tower", index=idx),
                "idf_name": o.name,
                "idf_type": o.object_type,
                "inlet_node": f[1] if len(f) > 1 else "",
                "outlet_node": f[2] if len(f) > 2 else "",
            }
        )

    pumps: list[dict] = []
    for idx, o in enumerate(
        sorted(
            [x for x in objects if x.object_type.lower() in {"pump:variablespeed", "pump:constantspeed"}],
            key=lambda x: x.name,
        ),
        start=1,
    ):
        pumps.append(
            {
                "equipment_id": slug_id(o.name, prefix="pump", index=idx),
                "idf_name": o.name,
                "idf_type": o.object_type,
                "ems_actuator_key": o.name.upper(),
            }
        )

    plant_loops: list[dict] = []
    for o in objects_by_type(objects, "PlantLoop"):
        f = o.fields
        plant_loops.append(
            {
                "loop_name": o.name,
                "fluid_type": f[1] if len(f) > 1 else "Water",
                "setpoint_node": f[4] if len(f) > 4 else "",
                "supply_outlet_node": f[11] if len(f) > 11 else "",
                "demand_outlet_node": f[15] if len(f) > 15 else "",
            }
        )

    condenser_loops: list[dict] = []
    for o in objects_by_type(objects, "CondenserLoop"):
        f = o.fields
        condenser_loops.append(
            {
                "loop_name": o.name,
                "setpoint_node": f[4] if len(f) > 4 else "",
                "supply_outlet_node": f[11] if len(f) > 11 else (f[10] if len(f) > 10 else ""),
                "supply_inlet_node": f[10] if len(f) > 10 else "",
                "demand_outlet_node": f[15] if len(f) > 15 else (f[13] if len(f) > 13 else ""),
            }
        )

    oa_by_return: dict[str, dict] = {}
    for o in objects_by_type(objects, "Controller:OutdoorAir"):
        f = o.fields
        oa_by_return[f[2] if len(f) > 2 else ""] = {
            "controller_name": o.name,
            "return_node": f[2] if len(f) > 2 else "",
            "mixed_air_node": f[3] if len(f) > 3 else "",
        }

    fan_names = [x.name for x in objects if x.object_type.lower().startswith("fan:")]

    air_loops: list[dict] = []
    for idx, o in enumerate(sorted(objects_by_type(objects, "AirLoopHVAC"), key=lambda x: x.name), start=1):
        f = o.fields
        equip_outlet = f[9] if len(f) > 9 else (f[8] if len(f) > 8 else "")
        ret_inlet = f[6] if len(f) > 6 else ""
        oa = oa_by_return.get(ret_inlet) or {}
        if not oa:
            for key, ctrl in oa_by_return.items():
                if o.name.split()[0] in ctrl["controller_name"] or o.name in ctrl["controller_name"]:
                    oa = ctrl
                    break
        fan_key = next((fn for fn in fan_names if o.name in fn or fn.startswith(o.name)), None)
        if fan_key is None:
            fan_key = f"{o.name} Supply Fan"
        air_loops.append(
            {
                "equipment_id": slug_id(o.name, prefix="ahu", index=idx),
                "idf_name": o.name,
                "supply_outlet_node": equip_outlet,
                "return_air_node": ret_inlet,
                "mixed_air_node": oa.get("mixed_air_node", ""),
                "oa_controller_name": oa.get("controller_name", ""),
                "supply_fan_name": fan_key,
            }
        )

    adu_zone: dict[str, str] = {}
    for o in objects:
        if o.object_type.lower() != "zonehvac:airdistributionunit":
            continue
        if len(o.fields) >= 4:
            term = o.fields[3]
            adu_zone[term] = o.fields[0].replace(" VAV Box", "").strip()

    vav_terminals: list[dict] = []
    for idx, o in enumerate(
        sorted(
            [x for x in objects if "airterminal:singleduct:vav" in x.object_type.lower()],
            key=lambda x: x.name,
        ),
        start=1,
    ):
        damper_out = o.fields[1] if len(o.fields) > 1 else ""
        air_in = o.fields[2] if len(o.fields) > 2 else ""
        zone = adu_zone.get(o.name, o.name.replace(" VAV Box Component", ""))
        vav_terminals.append(
            {
                "equipment_id": slug_id(o.name, prefix="vav", index=idx),
                "idf_name": o.name,
                "zone_name": zone,
                "air_inlet_node": air_in,
                "damper_outlet_node": damper_out,
            }
        )

    setpoint_managers: list[dict] = []
    for o in objects:
        if not o.object_type.lower().startswith("setpointmanager:"):
            continue
        f = o.fields
        setpoint_managers.append(
            {
                "name": o.name,
                "type": o.object_type,
                "control_variable": f[1] if len(f) > 1 else "",
                "schedule_name": f[2] if len(f) > 2 and "scheduled" in o.object_type.lower() else "",
                "setpoint_node": f[-1] if f else "",
            }
        )

    return PlantInspectResult(
        energyplus_version=ver,
        chillers=chillers,
        towers=towers,
        pumps=pumps,
        plant_loops=plant_loops,
        condenser_loops=condenser_loops,
        air_loops=air_loops,
        vav_terminals=vav_terminals,
        setpoint_managers=setpoint_managers,
    )


def build_energyplus_object_map(inspection: PlantInspectResult, *, source_meta: dict) -> dict:
    chw_loop = _pick_chw_loop(inspection)
    cw_loop = _pick_condenser_loop(inspection)
    chw_sp = _find_loop_setpoint_manager(inspection, chw_loop.get("setpoint_node", ""))

    return {
        "source": source_meta,
        "equipment_counts": {
            "chillers": len(inspection.chillers),
            "towers": len(inspection.towers),
            "pumps": len(inspection.pumps),
            "plant_loops": len(inspection.plant_loops),
            "condenser_loops": len(inspection.condenser_loops),
            "air_loops": len(inspection.air_loops),
            "vav_terminals": len(inspection.vav_terminals),
        },
        "chilled_water_plant": {
            "loop_name": chw_loop.get("loop_name"),
            "supply_outlet_node": chw_loop.get("supply_outlet_node"),
            "demand_return_node": chw_loop.get("demand_outlet_node"),
            "setpoint_manager_name": chw_sp.get("name") if chw_sp else None,
            "legacy_schedule_name": chw_sp.get("schedule_name") if chw_sp else None,
            "cosim_chw_supply_sp_schedule": "cosim_chw_supply_sp",
            "cosim_cw_supply_sp_schedule": "cosim_cw_supply_sp",
        },
        "condenser_plant": {
            "loop_name": cw_loop.get("loop_name"),
            "supply_outlet_node": cw_loop.get("supply_outlet_node"),
        },
        "chillers": inspection.chillers,
        "towers": inspection.towers,
        "pumps": inspection.pumps,
        "air_loops": inspection.air_loops,
        "vav_terminals": inspection.vav_terminals,
    }


def _pick_chw_loop(inspection: PlantInspectResult) -> dict:
    primary: dict | None = None
    secondary_return: str | None = None
    for loop in inspection.plant_loops:
        name = (loop.get("loop_name") or "").lower()
        if "cool" in name and "supply" in name:
            primary = dict(loop)
        if "cool" in name and "demand" in name:
            secondary_return = loop.get("demand_outlet_node")
    if primary:
        if secondary_return:
            primary["demand_return_node"] = secondary_return
        return primary
    for loop in inspection.plant_loops:
        if (loop.get("fluid_type") or "").lower() == "water":
            return loop
    return inspection.plant_loops[0] if inspection.plant_loops else {}


def _pick_condenser_loop(inspection: PlantInspectResult) -> dict:
    return inspection.condenser_loops[0] if inspection.condenser_loops else {}


def _find_loop_setpoint_manager(inspection: PlantInspectResult, node: str) -> dict | None:
    if not node:
        return None
    for mgr in inspection.setpoint_managers:
        if mgr.get("setpoint_node", "").strip() == node.strip():
            return mgr
    return None


def write_object_map(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")