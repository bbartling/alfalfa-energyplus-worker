"""Request/response models for live co-simulation sessions."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ValueProvenance(str, Enum):
    energyplus_live = "energyplus_live"
    energyplus_report = "energyplus_report"
    synthetic = "synthetic"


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


class SessionCreate(BaseModel):
    model_id: str = Field(
        default="acme_office_cz6a",
        description="Co-sim bundle id (models/cosim_bundles/<model_id>/).",
    )
    begin_month: int | None = None
    begin_day: int | None = None


class SessionInfo(BaseModel):
    session_id: str
    model_id: str
    status: str
    energyplus_version: str | None = None
    idf_path: str | None = None
    timestep_minutes: int = 1
    mode: str = "live_pyenergyplus"
    error: str | None = None


class ActuatorItem(BaseModel):
    role_id: str
    value: float
    equipment_id: str | None = None


class ActuatorWrite(BaseModel):
    actuators: list[ActuatorItem] = Field(default_factory=list)


class PluginActuatorItem(BaseModel):
    """nf-hvac-functional-test sim-device POST /actuators body item."""

    role_id: str
    value: float
    equipment_id: str | None = None
    unit: str | None = None


class PluginActuatorWrite(BaseModel):
    values: list[PluginActuatorItem] = Field(default_factory=list)


class OutputPoint(BaseModel):
    equipment_id: str | None = None
    role_id: str
    value: float | None = None
    unit: str
    source: str


class PointValue(BaseModel):
    role_id: str
    value: float | None
    unit: str
    provenance: ValueProvenance
    openfdd_role: str | None = None
    equipment_id: str | None = None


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


def actuators_to_dict(items: list[ActuatorItem]) -> dict[str, float]:
    return {item.role_id: item.value for item in items}


def values_to_dict(items: list[PluginActuatorItem]) -> dict[str, float]:
    return {item.role_id: item.value for item in items}


def point_values_to_outputs(points: list[PointValue]) -> list[OutputPoint]:
    return [
        OutputPoint(
            equipment_id=p.equipment_id,
            role_id=p.role_id,
            value=p.value,
            unit=p.unit,
            source=p.provenance.value,
        )
        for p in points
    ]