from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator


class PointMapping(BaseModel):
    """One Open-FDD role id bound to NF and co-sim."""

    role_id: str
    direction: Literal["actuator", "sensor"]
    nf_point: str
    unit: str
    bacnet_object: str | None = None
    equipment_id: str | None = None


class BridgeConfig(BaseModel):
    version: str = "1"
    open_fdd: str = "5.0.22"
    title: str = ""
    equipment_ids: list[str] = Field(default_factory=list)
    points: list[PointMapping]

    @field_validator("points")
    @classmethod
    def unique_roles(cls, points: list[PointMapping]) -> list[PointMapping]:
        seen: set[str] = set()
        for item in points:
            if item.role_id in seen:
                msg = f"duplicate role_id in config: {item.role_id}"
                raise ValueError(msg)
            seen.add(item.role_id)
        return points

    def actuators(self) -> list[PointMapping]:
        return [p for p in self.points if p.direction == "actuator"]

    def sensors(self) -> list[PointMapping]:
        return [p for p in self.points if p.direction == "sensor"]


def load_bridge_config(path: str | Path) -> BridgeConfig:
    data: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return BridgeConfig.model_validate(data)