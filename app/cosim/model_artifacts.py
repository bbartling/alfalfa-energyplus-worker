"""Read-only bundle and session model artifacts (IDF, EPW, maps) for experts and agents."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.cosim.bundle import BUNDLES_ROOT, ModelBundle, list_bundle_ids, load_bundle
from app.cosim.idf_version import read_idf_version
from app.cosim.schemas import IoPoint

if TYPE_CHECKING:
    from app.cosim.sessions import CosimSession

BUNDLE_FILE_NAMES = (
    "bundle.json",
    "role_map.json",
    "energyplus_object_map.json",
    "idf_prep.json",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_artifact(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return {
        "name": path.name,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def bundle_artifact_paths(bundle: ModelBundle) -> dict[str, Path]:
    paths: dict[str, Path] = {
        "bundle.json": bundle.bundle_dir / "bundle.json",
        "role_map.json": bundle.role_map_path,
    }
    if bundle.object_map_path and bundle.object_map_path.is_file():
        paths["energyplus_object_map.json"] = bundle.object_map_path
    idf_prep = bundle.bundle_dir / "idf_prep.json"
    if idf_prep.is_file():
        paths["idf_prep.json"] = idf_prep
    return paths


def describe_bundle(model_id: str) -> dict[str, Any]:
    bundle = load_bundle(model_id)
    files: dict[str, Any] = {}
    for name, path in bundle_artifact_paths(bundle).items():
        meta = file_artifact(path)
        if meta:
            files[name] = {
                **meta,
                "download_path": f"/v1/models/{model_id}/files/{name}",
            }
    return {
        "model_id": bundle.model_id,
        "energyplus_version": bundle.energyplus_version,
        "timestep_minutes": bundle.timestep_minutes,
        "timesteps_per_hour": bundle.timesteps_per_hour,
        "run_period": {
            "begin_month": bundle.begin_month,
            "begin_day": bundle.begin_day,
            "operational_start_hour": bundle.operational_start_hour,
            "operational_start_minute": bundle.operational_start_minute,
        },
        "weather": dict(bundle.weather),
        "files": files,
        "idf_download": {
            "note": (
                "Without session_id, serves the bundle base/source IDF when present. "
                "With session_id, serves that session's prepared cosim_expanded.idf."
            ),
            "session_model_path": "/v1/sessions/{session_id}/model",
            "session_idf_path": "/v1/sessions/{session_id}/model/idf",
            "models_idf_path": f"/v1/models/{model_id}/idf",
            "models_idf_has_bundle_base": bundle_has_base_idf(bundle),
        },
    }


def list_models_payload() -> dict[str, Any]:
    models = [describe_bundle(model_id) for model_id in list_bundle_ids()]
    return {"models": models, "bundles_root": str(BUNDLES_ROOT)}


def bundle_has_base_idf(bundle: ModelBundle) -> bool:
    try:
        resolve_bundle_base_idf(bundle)
        return True
    except FileNotFoundError:
        return False


def resolve_bundle_base_idf(bundle: ModelBundle) -> Path:
    """Static/prepared base IDF shipped with the bundle (not session-expanded)."""
    candidates: list[Path] = []
    if bundle.idf_path is not None:
        candidates.append(bundle.idf_path)
    candidates.extend(
        [
            bundle.bundle_dir / "prepared.idf",
            bundle.bundle_dir / "base.idf",
            bundle.bundle_dir / "cosim_base.idf",
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        f"bundle {bundle.model_id!r} has no base IDF; create a live session for the prepared IDF"
    )


def resolve_bundle_file(model_id: str, filename: str) -> Path:
    if filename not in BUNDLE_FILE_NAMES:
        raise FileNotFoundError(f"unknown bundle file {filename!r}")
    bundle = load_bundle(model_id)
    for name, path in bundle_artifact_paths(bundle).items():
        if name == filename:
            if not path.is_file():
                raise FileNotFoundError(filename)
            return path
    raise FileNotFoundError(filename)


def describe_session_model(session: CosimSession) -> dict[str, Any]:
    idf_path = Path(session.info.idf_path or "")
    epw_path = session.epw_path
    bundle_desc = describe_bundle(session.model_id)
    idf_meta = file_artifact(idf_path) if idf_path.is_file() else None
    epw_meta = file_artifact(epw_path) if epw_path.is_file() else None
    effective_role_map = [p.model_dump() for p in session.engine.catalog]
    effective_json = json.dumps(effective_role_map, sort_keys=True)
    sid = session.session_id
    mid = session.model_id
    idf_url = f"/v1/sessions/{sid}/model/idf"
    ep_version = session.info.energyplus_version or session.bundle.energyplus_version
    idf_version = read_idf_version(idf_path) if idf_path.is_file() else None
    idf_sha256 = idf_meta["sha256"] if idf_meta else None
    idf_bytes = idf_meta["size_bytes"] if idf_meta else None
    return {
        "session_id": sid,
        "model_id": mid,
        "bundle": mid,
        "energyplus_version": ep_version,
        "bundle_energyplus_version": session.bundle.energyplus_version,
        "idf_version": idf_version,
        "idf_sha256": idf_sha256,
        "idf_bytes": idf_bytes,
        "idf_url": idf_url,
        "idf": {
            **(idf_meta or {}),
            "download_path": f"/v1/sessions/{sid}/model/idf",
            "alternate_download_path": f"/v1/models/{mid}/idf?session_id={sid}",
        }
        if idf_meta
        else None,
        "epw": {
            **(epw_meta or {}),
            "download_path": f"/v1/sessions/{sid}/model/epw",
        }
        if epw_meta
        else None,
        "bundle_files": bundle_desc.get("files", {}),
        "effective_role_map": {
            "point_count": len(effective_role_map),
            "sha256": sha256_text(effective_json),
            "download_path": f"/v1/sessions/{sid}/model/role_map",
        },
        "object_map": bundle_desc["files"].get("energyplus_object_map.json"),
    }


def session_idf_path(session: CosimSession) -> Path:
    path = Path(session.info.idf_path or "")
    if not path.is_file():
        raise FileNotFoundError("session IDF not materialized")
    return path


def session_epw_path(session: CosimSession) -> Path:
    if not session.epw_path.is_file():
        raise FileNotFoundError("session EPW not found")
    return session.epw_path


def effective_role_map_points(session: CosimSession) -> list[IoPoint]:
    return list(session.engine.catalog)