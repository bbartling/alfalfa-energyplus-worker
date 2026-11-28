"""Functional-test scenario overlays (EMS + schedules)."""

from __future__ import annotations

from .idf_writer import IdfDocument, IdfObject
from .layout import Layout

SCENARIO_META = {
    "recirc": {
        "title": "100% recirculation (OA damper forced closed)",
        "mechanisms": [
            "EMS actuator **Outdoor Air Controller** / **Air Mass Flow Rate** held at **0 kg/s** each timestep (100% recirculation).",
        ],
    },
    "max_cool": {
        "title": "Maximum cooling / VAV airflow demand",
        "mechanisms": [
            "EMS **Fan** / **Fan Air Mass Flow Rate** set to **50 kg/s** (high demand setpoint; autosize caps actual flow).",
        ],
    },
}


def apply_scenario(doc: IdfDocument, layout: Layout, scenario: str) -> None:
    if scenario not in SCENARIO_META:
        raise ValueError(f"unknown scenario {scenario!r}")
    ahu = layout.ahus[0]
    prefix = f"{ahu.id} PackagedVAV"
    oa_controller = f"{prefix} OA Controller"
    supply_fan = f"{prefix} Supply Fan"
    if scenario == "recirc":
        doc.extend(_ems_recirc(oa_controller))
    elif scenario == "max_cool":
        doc.extend(_ems_max_cool(layout, supply_fan))
    _add_scenario_output_requests(doc)


def scenario_design_overrides(scenario: str) -> dict:
    """One-day run at 1-minute timestep (export filters to test hour)."""
    return {
        "timesteps_per_hour": 60,
        "run_period": {
            "name": "FunctionalTestDay",
            "begin_month": 7,
            "begin_day": 21,
            "end_month": 7,
            "end_day": 21,
        },
        "simulation_control": {
            "do_zone_sizing": "Yes",
            "do_system_sizing": "Yes",
            "do_plant_sizing": "Yes",
            "run_sizing_periods": "No",
            "run_weather_periods": "Yes",
        },
        "scenario": scenario,
    }


def _ems_recirc(oa_controller: str) -> list[IdfObject]:
    actuator = "EMS_Recirc_OA_Mdot"
    return [
        IdfObject(
            "EnergyManagementSystem:Actuator",
            [actuator, oa_controller, "Outdoor Air Controller", "Air Mass Flow Rate"],
        ),
        IdfObject(
            "EnergyManagementSystem:ProgramCallingManager",
            ["EMS_Recirc_Manager", "BeginZoneTimestepBeforeSetCurrentWeather", "EMS_Recirc_Program"],
        ),
        IdfObject("EnergyManagementSystem:Program", ["EMS_Recirc_Program", f"SET {actuator} = 0.0"]),
    ]


def _ems_max_cool(layout: Layout, supply_fan: str) -> list[IdfObject]:
    fan_actuator = "EMS_MaxCool_Fan_Mdot"
    program_lines = [f"SET {fan_actuator} = 50.0"]
    objects: list[IdfObject] = [
        IdfObject(
            "EnergyManagementSystem:Actuator",
            [fan_actuator, supply_fan, "Fan", "Fan Air Mass Flow Rate"],
        ),
        IdfObject(
            "EnergyManagementSystem:ProgramCallingManager",
            ["EMS_MaxCool_Manager", "BeginZoneTimestepBeforeSetCurrentWeather", "EMS_MaxCool_Program"],
        ),
        IdfObject("EnergyManagementSystem:Program", ["EMS_MaxCool_Program", *program_lines]),
    ]
    _ = layout
    return objects


def _add_scenario_output_requests(doc: IdfDocument) -> None:
    extras = [
        ("*", "System Node Temperature", "timestep"),
        ("*", "System Node Pressure", "timestep"),
        ("*", "Fan Electric Power", "timestep"),
        ("*", "Fan Part Load Ratio", "timestep"),
        ("*", "Fan Air Mass Flow Rate", "timestep"),
        ("*", "Air System Outdoor Air Flow Fraction", "timestep"),
        ("*", "Air Terminal Damper Position", "timestep"),
        ("*", "System Node Mass Flow Rate", "timestep"),
        ("*", "Zone Mean Air Temperature", "timestep"),
    ]
    for key, var, freq in extras:
        doc.add(IdfObject("Output:Variable", [key, var, freq]))