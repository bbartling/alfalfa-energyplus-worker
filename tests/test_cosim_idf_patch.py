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