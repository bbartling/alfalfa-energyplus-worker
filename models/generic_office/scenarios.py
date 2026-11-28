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
            "Prefers **annual expanded IDF** (EIO autosize fill-in, no re-autosize); falls back to **1-day -x** if expand inputs still hold Autosize.",
            "Terminal demand should approach **autosized maximum**; fan **VFD** tracks aggregate zone flow.",
        ],
    },
}


def apply_scenario(doc: IdfDocument, layout: Layout, scenario: str) -> None:
    if scenario not in SCENARIO_META:
        raise ValueError(f"unknown scenario {scenario!r}")
    ahu = layout.ahus[0]
    prefix = f"{ahu.id} PackagedVAV"
    oa_controller = f"{prefix} OA Controller"
    if scenario == "recirc":
        doc.extend(_ems_recirc(oa_controller))
    _add_scenario_output_requests(doc)


def scenario_design_overrides(scenario: str) -> dict:
    """One-day run at 1-minute timestep (export filters to test hour)."""
    base = {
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
    if scenario == "max_cool":
        base.update(
            {
                "max_cool_cooling_setpoint_c": 12.0,
                "max_cool_heating_setpoint_c": 10.0,
                "cooling_setpoint_c": 12.0,
                "heating_setpoint_c": 10.0,
                "vav_min_flow_fraction": 1.0,
                "skip_sizing": True,
            }
        )
    return base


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
        ("*", "Pump Electric Power", "timestep"),
        ("*", "Pump Mass Flow Rate", "timestep"),
    ]
    for key, var, freq in extras:
        doc.add(IdfObject("Output:Variable", [key, var, freq]))