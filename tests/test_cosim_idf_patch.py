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
