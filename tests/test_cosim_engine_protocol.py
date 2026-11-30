"""Deterministic (fake) tests for co-sim command/step correlation — no EnergyPlus."""

from __future__ import annotations

from app.cosim.schemas import IoPoint, PointValue, ValueProvenance, ValueQuality


def test_command_correlation_fields_present_on_step_result() -> None:
    from app.cosim.schemas import StepResult, OutputPoint

    result = StepResult(
        session_id="x",
        step_index=1,
        warmup=False,
        outputs=[],
        command_id="c-applied",
        request_command_id="c-request",
        commands_applied={"rtu-1.oa_damper_command": 0.0},
        applied_at_step_index=1,
        completed_at_step_index=1,
    )
    assert result.command_id == "c-applied"
    assert result.request_command_id == "c-request"
    assert result.commands_applied["rtu-1.oa_damper_command"] == 0.0


def test_missing_output_quality_not_live() -> None:
    point = IoPoint(role_id="plant.hw_supply_temp", unit="°C", energyplus_variable="System Node Temperature")
    pv = PointValue(
        role_id=point.role_id,
        value=None,
        unit=point.unit,
        provenance=ValueProvenance.missing,
        quality=ValueQuality.missing,
    )
    assert pv.provenance != ValueProvenance.energyplus_live
    assert pv.quality == ValueQuality.missing


def test_synthetic_duct_static_marked_unsupported() -> None:
    from app.cosim.schemas import point_values_to_outputs

    pv = PointValue(
        role_id="rtu-1.duct_static",
        value=0.0,
        unit="Pa",
        provenance=ValueProvenance.synthetic,
        quality=ValueQuality.unsupported,
        transform_note="synthetic from fan PLR²",
    )
    outs = point_values_to_outputs([pv])
    assert outs[0].quality == "unsupported"