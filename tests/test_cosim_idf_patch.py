"""Unit tests for co-sim IDF prep (no EnergyPlus)."""

from __future__ import annotations

from app.cosim.idf_patch import _wire_coil_availability_schedules


def test_coil_availability_wires_two_speed_dx_coils():
    text = (
        "Coil:Cooling:DX:TwoSpeed,\n"
        "  rtu-1 PackagedVAV DX Cooling Coil,\n"
        "  FanAvailSched,                              !- Availability Schedule Name\n"
        "  autosize,\n"
        "Coil:Heating:Fuel,\n"
        "  rtu-1 PackagedVAV Gas Heating Coil,\n"
        "  FanAvailSched,                              !- Availability Schedule Name\n"
    )
    out = _wire_coil_availability_schedules(text, "rtu-1 PackagedVAV")
    assert "cosim_dx_cooling_avail" in out
    assert "cosim_fuel_heating_avail" in out
    assert "rtu-1 PackagedVAV DX Cooling Coil" in out
    assert "rtu-1 PackagedVAV DX Cooling Coil,\n  FanAvailSched" not in out
    assert "rtu-1 PackagedVAV Gas Heating Coil,\n  FanAvailSched" not in out

def test_timestep_patch_handles_one_line_form():
    from app.cosim.idf_patch import _patch_timestep

    assert "Timestep,60;" in _patch_timestep("Version,26.1;\n\n  Timestep,4;\n", 60)
    assert "Timestep,\n  60;" in _patch_timestep("Timestep,\n  4;\n", 60)


def test_run_period_patch_leaves_only_the_cosim_day():
    from app.cosim.idf_patch import _patch_run_period

    text = (
        "Timestep,4;\n"
        "  RunPeriod,\n    RUNPERIOD 1,             !- Name\n    1,  !- Begin Month\n    1;  !- End\n\n"
        "  RunPeriod,\n    RUNPERIOD 2,             !- Name\n    4,  !- Begin Month\n    1;  !- End\n\n"
        "  RunPeriod,\n    RUNPERIOD 3,             !- Name\n    7,  !- Begin Month\n    1;  !- End\n\n"
        "Building,x;\n"
    )
    out = _patch_run_period(text, 7, 21)
    assert out.count("RunPeriod,") == 1
    assert "CosimDay" in out and "RUNPERIOD" not in out
    assert "Timestep,4;" in out and "Building,x;" in out



def test_run_period_default_is_one_day_and_run_days_sets_the_end():
    import re

    import pytest
    from app.cosim.idf_patch import _patch_run_period

    def end(out):
        m = re.search(r"(\d+),\s+!- End Month\n\s+(\d+),\s+!- End Day", out)
        return int(m.group(1)), int(m.group(2))

    assert end(_patch_run_period("", 7, 21)) == (7, 21)
    assert end(_patch_run_period("", 7, 21, 3)) == (7, 23)
    assert end(_patch_run_period("", 1, 30, 4)) == (2, 2)
    with pytest.raises(ValueError):
        _patch_run_period("", 12, 30, 3)
    with pytest.raises(ValueError):
        _patch_run_period("", 7, 21, 0)



def test_zone_heat_balance_is_analytical_and_replaces_the_source_setting():
    from app.cosim.idf_patch import _patch_zone_heat_balance

    out = _patch_zone_heat_balance("Building,x;\n\nZoneAirHeatBalanceAlgorithm,\n  ThirdOrderBackwardDifference;\n\nTimestep,60;\n")
    assert out.count("ZoneAirHeatBalanceAlgorithm,") == 1
    assert "AnalyticalSolution;" in out and "ThirdOrderBackwardDifference" not in out
    assert "Building,x;" in out and "Timestep,60;" in out
    assert _patch_zone_heat_balance("Building,x;\n").count("AnalyticalSolution;") == 1

def test_session_create_run_days_bounds():
    import pytest
    from app.cosim.schemas import SessionCreate
    from pydantic import ValidationError

    assert SessionCreate().run_days == 1
    assert SessionCreate(run_days=5).run_days == 5
    with pytest.raises(ValidationError):
        SessionCreate(run_days=15)

def test_chw_bundle_does_not_advertise_tower_fan_writes():
    from app.cosim.bundle import load_bundle
    from app.cosim.role_map import load_role_map

    points = load_role_map(load_bundle("ashrae901_large_office_chw").role_map_path)
    towers = [p for p in points if p.role_id.endswith(".fan_command") and "cooltower" in p.role_id]
    assert towers and not any(p.writable for p in towers)


def test_plant_setpoint_managers_retargeted_in_example_idf_layout(tmp_path):
    import json

    from app.cosim.idf_patch import _wire_plant_cosim_schedules

    text = (
        "  SetpointManager:Scheduled,\n"
        "    CoolSys1 Loop Setpoint Manager,  !- Name\n"
        "    Temperature,             !- Control Variable\n"
        "    CW-Loop-Temp-Schedule,   !- Schedule Name\n"
        "    CoolSys1 Supply Outlet Node;  !- Setpoint Node or NodeList Name\n"
        "\n"
        "  SetpointManager:Scheduled,\n"
        "    TowerWaterSystem Loop Setpoint Manager,  !- Name\n"
        "    Temperature,             !- Control Variable\n"
        "    Tower-Loop-Temp-Schedule,!- Schedule Name\n"
        "    TowerWaterSys Supply Outlet Node;  !- Setpoint Node or NodeList Name\n"
        "\n"
        "  SetpointManager:Scheduled,\n"
        "    CoolSys1 Loop Plant Demand Inlet Setpoint Manager,  !- Name\n"
        "    Temperature,             !- Control Variable\n"
        "    CW-Loop-Temp-Schedule,   !- Schedule Name\n"
        "    CoolSys1 Demand Inlet Node;  !- Setpoint Node or NodeList Name\n"
    )
    om = tmp_path / "om.json"
    om.write_text(json.dumps({"chilled_water_plant": {"legacy_schedule_name": "CW-Loop-Temp-Schedule"}}))
    out = _wire_plant_cosim_schedules(text, om)
    head = out.split("! Co-sim plant setpoint schedules")[0]
    assert "CW-Loop-Temp-Schedule" not in head
    assert "Tower-Loop-Temp-Schedule" not in head
    assert head.count("cosim_chw_supply_sp,") == 2
    assert "cosim_cw_supply_sp,!- Schedule Name" in head


def test_coils_off_schedules_never_reach_the_supply_fan():
    """Regression: the lazy match used to run past a coil already on the co-sim schedule into the next object, so
    Fan:VariableVolume got cosim_dx_cooling_avail and the supply fan stopped whenever the coils were turned off."""
    text = (
        "CoilSystem:Cooling:DX,\n"
        "  rtu-1 PackagedVAV System,                                !- Name\n"
        "  FanAvailSched,                                           !- Availability Schedule Name\n"
        "  Coil:Cooling:DX:TwoSpeed,                                !- Cooling Coil Object Type\n"
        "  rtu-1 PackagedVAV Cooling Coil;                          !- Cooling Coil Name\n"
        "\n"
        "Coil:Cooling:DX:TwoSpeed,\n"
        "  rtu-1 PackagedVAV Cooling Coil,                          !- Name\n"
        "  FanAvailSched,                                           !- Availability Schedule Name\n"
        "  autosize;                                                !- Rated High Speed Total Cooling Capacity\n"
        "\n"
        "Coil:Heating:Fuel,\n"
        "  rtu-1 PackagedVAV Heating Coil,                          !- Name\n"
        "  FanAvailSched,                                           !- Availability Schedule Name\n"
        "  NaturalGas;                                              !- Fuel Type\n"
        "\n"
        "Fan:VariableVolume,\n"
        "  rtu-1 PackagedVAV Supply Fan,                            !- Name\n"
        "  FanAvailSched,                                           !- Availability Schedule Name\n"
        "  0.7;                                                     !- Fan Efficiency\n"
    )
    out = _wire_coil_availability_schedules(text, "rtu-1 PackagedVAV")
    fan = out[out.index("Fan:VariableVolume,") :]
    assert "FanAvailSched" in fan.split(";")[0]
    assert "cosim_" not in fan.split(";")[0]
    coil = out[out.index("Coil:Cooling:DX:TwoSpeed,\n") :].split(";")[0]
    assert "cosim_dx_cooling_avail" in coil
    heat = out[out.index("Coil:Heating:Fuel,") :].split(";")[0]
    assert "cosim_fuel_heating_avail" in heat
    # Idempotent: a second pass (sessions re-prepare IDFs) still leaves the fan alone.
    again = _wire_coil_availability_schedules(out, "rtu-1 PackagedVAV")
    assert "cosim_" not in again[again.index("Fan:VariableVolume,") :].split(";")[0]
