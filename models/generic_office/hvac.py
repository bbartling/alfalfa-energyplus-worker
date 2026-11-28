"""Packaged VAV systems via HVACTemplate (expanded by EnergyPlus at run time)."""

from __future__ import annotations

from .idf_writer import IdfDocument, IdfObject
from .layout import AhuSpec, Layout, VavSpec


def add_hvac(doc: IdfDocument, layout: Layout, design: dict) -> None:
    doc.extend(_hvac_schedules(design))
    if design.get("dcv_outdoor_air_spec", True):
        doc.add(_dcv_outdoor_air_spec(design))
    doc.add(
        IdfObject(
            "HVACTemplate:Thermostat",
            [
                "Office Thermostat",
                "Thermostat Heating Setpoint",
                "",
                "Thermostat Cooling Setpoint",
                "",
            ],
        )
    )
    if any(v.reheat == "hot_water" for v in layout.all_vavs()):
        doc.extend(_hot_water_plant(design))
    for ahu in layout.ahus:
        doc.add(_packaged_vav_system(ahu, design))
        for vav in ahu.vavs:
            doc.add(_zone_vav(vav, ahu, design))


def _hvac_schedules(design: dict) -> list[IdfObject]:
    sat = design.get("supply_air_temp_cooling_c", 13.0)
    return [
        IdfObject("Schedule:Constant", ["FanAvailSched", "Fraction", 1]),
        IdfObject("Schedule:Constant", ["Min OA Sched", "Fraction", 1]),
        IdfObject(
            "Schedule:Compact",
            [
                "SAT Reset Schedule",
                "Temperature",
                "Through: 12/31",
                "For: AllDays",
                "Until: 24:00",
                sat,
            ],
        ),
    ]


def _hot_water_plant(design: dict) -> list[IdfObject]:
    loop = design.get("hw_loop_name", "HW Loop")
    setpoint_c = design.get("hw_setpoint_c", 82.0)
    pump_head_pa = design.get("hw_pump_design_head_pa", 179352.0)
    return [
        IdfObject(
            "HVACTemplate:Plant:HotWaterLoop",
            [
                loop,
                "FanAvailSched",
                "Continuous",
                "Default",
                "",
                "",
                setpoint_c,
                "VariableFlow",
                pump_head_pa,
                "None",
                82.2,
                -6.7,
                65.6,
                10.0,
                "SinglePump",
                "Yes",
                "Yes",
                "Water",
                11.0,
                "",
                "Optimal",
            ],
        ),
        IdfObject(
            "HVACTemplate:Plant:Boiler",
            [
                design.get("hw_boiler_name", "Gas Boiler"),
                "HotWaterBoiler",
                "autosize",
                design.get("hw_boiler_efficiency", 0.82),
                "NaturalGas",
                1,
                1.0,
                0.0,
                1.1,
                1.0,
                100.0,
                "HotWater",
            ],
        ),
    ]


def _dcv_outdoor_air_spec(design: dict) -> IdfObject:
    return IdfObject(
        "DesignSpecification:OutdoorAir",
        [
            "DCV OA Spec",
            design.get("outdoor_air_method", "Sum"),
            design.get("oa_per_person_m3_s", 0.0025),
            design.get("oa_per_area_m3_s_m2", 0.0003),
            0.0,
        ],
    )


def _packaged_vav_system(ahu: AhuSpec, design: dict) -> IdfObject:
    sys_name = f"{ahu.id} PackagedVAV"
    if ahu.heating_coil_gas or ahu.gas_preheat:
        heating_coil = "Gas"
    else:
        heating_coil = design.get("heating_coil_type", "Electric")
    fan_plc = design.get("fan_part_load_coefficients", "VariableSpeedMotor")
    sat_reset = design.get("sat_reset_type", "WarmestTemperatureFirst")
    economizer = design.get("economizer_type", "DifferentialEnthalpy")
    erv_type = design.get("heat_recovery_type", "Enthalpy")
    erv_sens = design.get("erv_sensible_effectiveness", 0.72)
    erv_lat = design.get("erv_latent_effectiveness", 0.65)
    return IdfObject(
        "HVACTemplate:System:PackagedVAV",
        [
            sys_name,
            "FanAvailSched",
            "autosize",
            "autosize",
            "DrawThrough",
            design.get("fan_total_efficiency", 0.7),
            design.get("fan_pressure_rise_pa", 600.0),
            design.get("fan_motor_efficiency", 0.9),
            1.0,
            design.get("cooling_coil_type", "TwoSpeedDX"),
            "",
            "SAT Reset Schedule",
            design.get("supply_air_temp_cooling_c", 13.0),
            "autosize",
            "autosize",
            design.get("cooling_cop", 3.2),
            heating_coil,
            "",
            "",
            design.get("heating_coil_setpoint_c", 10.0),
            "autosize",
            design.get("gas_heating_efficiency", 0.82),
            "",
            "autosize",
            "autosize",
            "ProportionalMinimum",
            "Min OA Sched",
            economizer,
            "NoLockout",
            19.0,
            "",
            "",
            4.0,
            "",
            "",
            fan_plc,
            "CycleOnAny",
            "",
            erv_type,
            erv_sens,
            erv_lat,
            sat_reset,
            "None",
            "None",
            "",
            60.0,
            "None",
            "",
            0.000001,
            2690.0,
            "",
            30.0,
            "NonCoincident",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
    )


def _zone_vav(vav: VavSpec, ahu: AhuSpec, design: dict) -> IdfObject:
    sys_name = f"{ahu.id} PackagedVAV"
    reheat = "HotWater" if vav.reheat == "hot_water" else "Electric"
    oa_method = design.get("outdoor_air_method", "Sum")
    min_frac = design.get("vav_min_flow_fraction", 0.2)
    oa_person = design.get("oa_per_person_m3_s", 0.00236)
    oa_area = design.get("oa_per_area_m3_s_m2", 0.000305)
    oa_zone = 0.0
    oa_control = "DCV OA Spec" if design.get("dcv_outdoor_air_spec", True) else ""
    return IdfObject(
        "HVACTemplate:Zone:VAV",
        [
            vav.zone,
            sys_name,
            "Office Thermostat",
            "autosize",
            "",
            "",
            "Constant",
            min_frac,
            "",
            "",
            oa_method,
            oa_person,
            oa_area,
            oa_zone,
            reheat,
            "",
            "Reverse",
            "",
            "",
            "",
            oa_control,
            "",
            "",
            "None",
            "",
            "autosize",
            "SystemSupplyAirTemperature",
            "",
            "",
            "SupplyAirTemperature",
            design.get("design_heating_supply_c", 50.0),
            "",
            "",
            "",
        ],
    )