"""Request/response models for live co-simulation sessions."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ValueProvenance(str, Enum):
    energyplus_live = "energyplus_live"
    energyplus_report = "energyplus_report"
    synthetic = "synthetic"
    missing = "missing"


class ValueQuality(str, Enum):
    valid = "valid"
    missing = "missing"
    invalid = "invalid"
    unsupported = "unsupported"


class IoPoint(BaseModel):
    role_id: str
    openfdd_role: str | None = None
    equipment_id: str | None = None
    writable: bool = False
    unit: str
    binding_kind: str = "variable"
    energyplus_variable: str | None = None
    energyplus_key: str | None = None
    actuator_component: str | None = None
    actuator_control: str | None = None
    actuator_key: str | None = None
    idf_terminal_name: str | None = None
    default_provenance: ValueProvenance = ValueProvenance.energyplus_live
    notes: str | None = None
    follower_setpoint_nodes: list[str] | None = Field(
        default=None,
        description=(
            "Node-setpoint roles only: nodes whose setpoint a SetpointManager:MixedAir derives from this node "
            "(resolved per session from the expanded IDF). They are shifted by the same amount as the written value."
        ),
    )


class SessionCreate(BaseModel):
    model_id: str = Field(
        default="acme_office_cz6a",
        description="Co-sim bundle id (models/cosim_bundles/<model_id>/).",
    )
    begin_month: int | None = None
    begin_day: int | None = None
    run_days: int = Field(
        default=1,
        ge=1,
        le=14,
        description="Days in the co-sim run period, from begin_month/begin_day (default one day).",
    )
    timestep_minutes: int | None = Field(
        default=None,
        description="Requested client timestep (informational; must match bundle for live runs).",
    )


class SessionInfo(BaseModel):
    session_id: str
    model_id: str
    status: str
    energyplus_version: str | None = None
    idf_path: str | None = None
    timestep_minutes: int = 1
    mode: str = "live_pyenergyplus"
    error: str | None = None
    engine: str = "energyplus"
    warmup_typical_steps: int | None = Field(
        default=None,
        description="Approximate zone steps before weather run period at default fast-forward.",
    )
    capabilities: dict[str, Any] = Field(default_factory=dict)


class ActuatorItem(BaseModel):
    role_id: str
    value: float | None = Field(
        default=None,
        description="Null releases the actuator (EnergyPlus reset_actuator).",
    )
    equipment_id: str | None = None


class ActuatorWrite(BaseModel):
    actuators: list[ActuatorItem] = Field(default_factory=list)


class StepRequest(BaseModel):
    """Optional body for POST .../step (actuators + client correlation id)."""

    actuators: list[ActuatorItem] = Field(default_factory=list)
    request_command_id: str | None = Field(
        default=None,
        description="Client token echoed on the step response; server generates one if omitted.",
    )


class PluginActuatorItem(BaseModel):
    """nf-hvac-functional-test sim-device POST /actuators body item."""

    role_id: str
    value: float | None = Field(default=None, description="Null releases the actuator.")
    equipment_id: str | None = None
    unit: str | None = None


class PluginActuatorWrite(BaseModel):
    values: list[PluginActuatorItem] = Field(default_factory=list)


class ActuatorReject(BaseModel):
    role_id: str
    reason: str


class ActuatorWriteResult(BaseModel):
    accepted: int = 0
    rejected: list[ActuatorReject] = Field(default_factory=list)
    pending: list[str] = Field(default_factory=list)
    session_id: str | None = None


class OutputPoint(BaseModel):
    equipment_id: str | None = None
    role_id: str
    value: float | None = None
    unit: str
    source: str
    quality: str = ValueQuality.valid.value
    transform_note: str | None = None


class PointValue(BaseModel):
    role_id: str
    value: float | None
    unit: str
    provenance: ValueProvenance
    quality: ValueQuality = ValueQuality.valid
    openfdd_role: str | None = None
    equipment_id: str | None = None
    transform_note: str | None = None


class StepResult(BaseModel):
    session_id: str
    step_index: int
    sim_year: int | None = None
    sim_month: int | None = None
    sim_day: int | None = None
    sim_hour: int | None = None
    sim_minute: int | None = None
    warmup: bool
    outputs: list[OutputPoint]
    meta: dict[str, Any] = Field(default_factory=dict)
    command_id: str | None = None
    request_command_id: str | None = None
    commands_applied: dict[str, float | None] = Field(default_factory=dict)
    applied_at_step_index: int | None = None
    completed_at_step_index: int | None = None
    actuator_resets_acknowledged: list[str] = Field(default_factory=list)
    simulation_time: str | None = None


class HealthResponse(BaseModel):
    ok: bool
    contract_version: str = "cosim-http/1.0"
    energyplus_root: str
    mode: str
    engine: str = "energyplus"
    bundles: list[str]
    capabilities: dict[str, Any] = Field(default_factory=dict)


def actuators_to_dict(items: list[ActuatorItem]) -> dict[str, float | None]:
    return {item.role_id: item.value for item in items}


def values_to_dict(items: list[PluginActuatorItem]) -> dict[str, float | None]:
    return {item.role_id: item.value for item in items}


def point_values_to_outputs(points: list[PointValue]) -> list[OutputPoint]:
    return [
        OutputPoint(
            equipment_id=p.equipment_id,
            role_id=p.role_id,
            value=p.value,
            unit=p.unit,
            source=p.provenance.value,
            quality=p.quality.value,
            transform_note=p.transform_note,
        )
        for p in points
    ]


CONTRACT_VERSION = "cosim-http/1.0"

DEFAULT_CAPABILITIES: dict[str, Any] = {
    "contract_version": CONTRACT_VERSION,
    "supports_null_release": True,
    "supports_command_correlation": True,
    "synthetic_outputs": ["rtu-1.duct_static", "rtu-1.fan_status", "plant.pump_status"],
    "unsupported_certification": ["duct_static_from_setpoint", "fan_headroom_from_setpoint"],
    "vav_max_flow_strategy": "scheduled_minimum_air_flow_fraction_to_terminal_maximum",
    "run_period_calendar_start": "MM-DDT00:00",
    "operational_start_simulation_time": "MM-DDT12:00",
    "oa_recirc_strategy": "outdoor_air_controller_mass_flow_override",
    "coil_off_strategy": "availability_schedule_override",
    "model_download": True,
    "model_artifacts": {
        "list_models": "GET /v1/models",
        "bundle_detail": "GET /v1/models/{model_id}",
        "bundle_files": "GET /v1/models/{model_id}/files/{filename}",
        "bundle_idf": "GET /v1/models/{model_id}/idf",
        "bundle_idf_session_prepared": "GET /v1/models/{model_id}/idf?session_id={session_id}",
        "session_model": "GET /v1/sessions/{session_id}/model",
        "session_idf": "GET /v1/sessions/{session_id}/model/idf",
        "session_epw": "GET /v1/sessions/{session_id}/model/epw",
        "session_role_map": "GET /v1/sessions/{session_id}/model/role_map",
    },
}