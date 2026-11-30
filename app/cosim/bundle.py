"""Load co-simulation model bundles (IDF sources, weather, timestep, role map)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BUNDLES_ROOT = REPO_ROOT / "models" / "cosim_bundles"


@dataclass(frozen=True)
class ModelBundle:
    model_id: str
    layout_path: Path | None
    design_path: Path | None
    idf_path: Path | None
    bundle_kind: str
    role_map_path: Path
    object_map_path: Path | None
    timesteps_per_hour: int
    energyplus_version: str
    weather: dict
    begin_month: int
    begin_day: int
    operational_start_hour: int
    operational_start_minute: int
    bundle_dir: Path
    required_binding_roles: tuple[str, ...]
    capabilities_overlay: dict

    @property
    def timestep_minutes(self) -> int:
        return max(1, 60 // self.timesteps_per_hour)


def bundle_dir_for(model_id: str) -> Path:
    return BUNDLES_ROOT / model_id


def load_bundle(model_id: str) -> ModelBundle:
    bundle_dir = bundle_dir_for(model_id)
    manifest = bundle_dir / "bundle.json"
    if not manifest.is_file():
        raise FileNotFoundError(f"No co-sim bundle at {manifest}")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    role_map_name = data.get("role_map", "role_map.json")
    obj_name = data.get("energyplus_object_map")
    object_map_path = (bundle_dir / obj_name).resolve() if obj_name else None
    run_period = data.get("run_period", {})
    bundle_kind = str(data.get("bundle_kind", "generic_office"))
    layout_path = (bundle_dir / data["layout"]).resolve() if data.get("layout") else None
    design_path = (bundle_dir / data["design"]).resolve() if data.get("design") else None
    idf_path = (bundle_dir / data["idf"]).resolve() if data.get("idf") else None
    required = tuple(data.get("required_binding_roles") or ())
    return ModelBundle(
        model_id=data.get("model_id", model_id),
        layout_path=layout_path,
        design_path=design_path,
        idf_path=idf_path,
        bundle_kind=bundle_kind,
        role_map_path=(bundle_dir / role_map_name).resolve(),
        object_map_path=object_map_path,
        timesteps_per_hour=int(data.get("timesteps_per_hour", 60)),
        energyplus_version=str(data.get("energyplus_version", "26.1")),
        weather=dict(data.get("weather", {})),
        begin_month=int(run_period.get("begin_month", 7)),
        begin_day=int(run_period.get("begin_day", 21)),
        operational_start_hour=int(run_period.get("operational_start_hour", 12)),
        operational_start_minute=int(run_period.get("operational_start_minute", 0)),
        bundle_dir=bundle_dir,
        required_binding_roles=required,
        capabilities_overlay=dict(data.get("capabilities_overlay") or {}),
    )


def list_bundle_ids() -> list[str]:
    if not BUNDLES_ROOT.is_dir():
        return []
    return sorted(
        p.name
        for p in BUNDLES_ROOT.iterdir()
        if p.is_dir() and (p / "bundle.json").is_file()
    )