"""CosimEngine unit tests without EnergyPlus."""

from __future__ import annotations

from app.cosim.engine import CosimEngine
from app.cosim.schemas import IoPoint, ValueProvenance


def test_submit_actuators_merges_pending_batches():
    engine = CosimEngine(
        energyplus_root=__import__("pathlib").Path("/tmp"),
        catalog=[],
    )
    engine.submit_actuators({"rtu-1.oa_damper_command": 0.0})
    engine.submit_actuators({"rtu-1.cooling_availability_command": 0.0})
    assert engine._pending_actuators == {
        "rtu-1.oa_damper_command": 0.0,
        "rtu-1.cooling_availability_command": 0.0,
    }


def test_is_volumetric_airflow_point_matches_role_suffixes():
    from app.cosim.engine import _is_volumetric_airflow_point

    assert _is_volumetric_airflow_point(
        IoPoint(role_id="vav-f1-north-01.airflow", unit="m³/s", energyplus_variable="x")
    )
    assert _is_volumetric_airflow_point(
        IoPoint(role_id="rtu-1.supply_airflow", unit="m³/s", energyplus_variable="x")
    )


def test_hw_temp_out_of_range_marked_unsupported():
    from app.cosim.engine import _plausible_hw_temp_c

    assert not _plausible_hw_temp_c(-999.0)
    assert _plausible_hw_temp_c(82.0)