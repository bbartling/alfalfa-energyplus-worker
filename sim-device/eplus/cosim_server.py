"""Live EnergyPlus co-simulation (nf_bridge / sim-device HTTP contract)."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.actuator_validate import validate_actuator_writes
from app.cosim.bundle import list_bundle_ids, load_bundle
from app.cosim.engine import EngineEnded
from app.cosim.eplus_exec import resolve_energyplus_executable
from app.cosim.model_artifacts import (
    describe_bundle,
    describe_session_model,
    effective_role_map_points,
    list_models_payload,
    resolve_bundle_base_idf,
    resolve_bundle_file,
    session_epw_path,
    session_idf_path,
    sha256_file,
    sha256_text,
)
from app.cosim.role_map import load_role_map
from app.cosim.schemas import (
    CONTRACT_VERSION,
    DEFAULT_CAPABILITIES,
    ActuatorWrite,
    ActuatorWriteResult,
    HealthResponse,
    OutputPoint,
    PluginActuatorWrite,
    SessionCreate,
    SessionInfo,
    StepRequest,
    StepResult,
    actuators_to_dict,
    values_to_dict,
)
from app.cosim.sessions import SessionManager
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, JSONResponse

app = FastAPI(
    title="EnergyPlus live co-simulation",
    version="0.4.0",
    description=(
        "pyenergyplus live stepping; see docs/cosim-http-contract.md. "
        "Model bundles under models/cosim_bundles/."
    ),
)
manager = SessionManager()


def _health_payload() -> dict:
    try:
        resolve_energyplus_executable(manager.eplus_root)
        ok = True
    except FileNotFoundError:
        ok = False
    caps = dict(DEFAULT_CAPABILITIES)
    caps["bundles"] = list_bundle_ids()
    return HealthResponse(
        ok=ok,
        contract_version=CONTRACT_VERSION,
        energyplus_root=str(manager.eplus_root),
        mode="live_pyenergyplus",
        engine="energyplus",
        bundles=list_bundle_ids(),
        capabilities=caps,
    ).model_dump()


@app.get("/health")
@app.get("/healthz")
def health() -> dict:
    return _health_payload()


@app.get("/v1/health")
def health_v1() -> dict:
    return _health_payload()


@app.get("/v1/capabilities")
def capabilities() -> dict:
    caps = dict(DEFAULT_CAPABILITIES)
    caps["bundles"] = list_bundle_ids()
    return {"contract_version": CONTRACT_VERSION, "capabilities": caps}


def _binary_file_response(
    path: Path,
    *,
    media_type: str,
    download_name: str,
    energyplus_version: str | None,
    sha256: str,
    idf_digest_headers: bool = False,
) -> FileResponse:
    headers = {
        "X-Cosim-Sha256": sha256,
        "X-Cosim-Filename": download_name,
    }
    if idf_digest_headers:
        headers["X-IDF-SHA256"] = sha256
    if energyplus_version:
        headers["X-EnergyPlus-Version"] = energyplus_version
    return FileResponse(
        path,
        media_type=media_type,
        filename=download_name,
        headers=headers,
    )


@app.get("/v1/models")
def list_models() -> dict:
    return list_models_payload()


@app.get("/v1/models/{model_id}")
def get_model_bundle(model_id: str) -> dict:
    try:
        return describe_bundle(model_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/v1/models/{model_id}/files/{filename}")
def download_bundle_file(model_id: str, filename: str) -> FileResponse:
    try:
        path = resolve_bundle_file(model_id, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    digest = sha256_file(path)
    media = "application/json" if path.suffix == ".json" else "application/octet-stream"
    return _binary_file_response(
        path,
        media_type=media,
        download_name=f"{model_id}-{filename}",
        energyplus_version=load_bundle_safe_version(model_id),
        sha256=digest,
    )


def load_bundle_safe_version(model_id: str) -> str | None:
    try:
        return describe_bundle(model_id)["energyplus_version"]
    except FileNotFoundError:
        return None


@app.get("/v1/models/{model_id}/idf")
def download_model_idf(
    model_id: str,
    session_id: str | None = Query(
        None,
        description="When set, download that session's prepared IDF; otherwise the bundle base IDF, or the newest live session's when the bundle has none",
    ),
) -> FileResponse:
    session = None
    if session_id is not None:
        try:
            session = manager.get(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="session not found") from exc
    else:
        try:
            resolve_bundle_base_idf(load_bundle(model_id))
        except FileNotFoundError:
            # No shipped base IDF (the generic office): serve the newest live session's
            # prepared IDF, so a client that does not own the session (the NF page's
            # Download IDF button) still gets the running model. None live: 404.
            session = manager.latest_for_model(model_id)
    if session is not None:
        session_id = session.session_id
        if session.model_id != model_id:
            raise HTTPException(
                status_code=404,
                detail=f"session {session_id!r} is model {session.model_id!r}, not {model_id!r}",
            )
        try:
            path = session_idf_path(session)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        digest = sha256_file(path)
        ep_version = session.info.energyplus_version
        download_name = f"{model_id}-{session_id[:8]}-cosim_expanded.idf"
    else:
        try:
            bundle = load_bundle(model_id)
            path = resolve_bundle_base_idf(bundle)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        digest = sha256_file(path)
        ep_version = bundle.energyplus_version
        download_name = f"{model_id}-{path.name}"
    return _binary_file_response(
        path,
        media_type="application/x-idf",
        download_name=download_name,
        energyplus_version=ep_version,
        sha256=digest,
        idf_digest_headers=True,
    )


@app.get("/v1/sessions/{session_id}/model")
def get_session_model(session_id: str) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return describe_session_model(session)


@app.get("/v1/sessions/{session_id}/model/idf")
def download_session_idf(session_id: str) -> FileResponse:
    try:
        session = manager.get(session_id)
        path = session_idf_path(session)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    digest = sha256_file(path)
    return _binary_file_response(
        path,
        media_type="application/x-idf",
        download_name=f"{session.model_id}-{session_id[:8]}-cosim_expanded.idf",
        energyplus_version=session.info.energyplus_version,
        sha256=digest,
        idf_digest_headers=True,
    )


@app.get("/v1/sessions/{session_id}/model/epw")
def download_session_epw(session_id: str) -> FileResponse:
    try:
        session = manager.get(session_id)
        path = session_epw_path(session)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    digest = sha256_file(path)
    return _binary_file_response(
        path,
        media_type="application/octet-stream",
        download_name=path.name,
        energyplus_version=session.info.energyplus_version,
        sha256=digest,
    )


@app.get("/v1/sessions/{session_id}/model/role_map")
def download_session_role_map(session_id: str) -> JSONResponse:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    points = effective_role_map_points(session)
    body = {
        "model_id": session.model_id,
        "session_id": session_id,
        "point_count": len(points),
        "points": [p.model_dump() for p in points],
    }
    text = json.dumps(body, sort_keys=True)
    digest = sha256_text(text)
    return JSONResponse(
        body,
        headers={
            "X-Cosim-Sha256": digest,
            "X-EnergyPlus-Version": session.info.energyplus_version or "",
        },
    )


@app.post("/v1/sessions", status_code=201, response_model=SessionInfo)
def create_session(body: SessionCreate) -> SessionInfo:
    try:
        session = manager.create(body.model_id, body.begin_month, body.begin_day, run_days=body.run_days)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return session.info


@app.get("/v1/sessions/{session_id}", response_model=SessionInfo)
def get_session(session_id: str) -> SessionInfo:
    try:
        return manager.get(session_id).refresh_status()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc


def _queue_actuators(session_id: str, pending: dict[str, float | None]) -> tuple:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    catalog = load_role_map(session.bundle.role_map_path)
    accepted, rejected = validate_actuator_writes(
        pending, catalog, strict_unknown=True, unresolved=session.engine.unresolved_actuators
    )
    if rejected and not accepted:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "all actuator writes rejected",
                "rejected": [r.model_dump() for r in rejected],
            },
        )
    if rejected:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "one or more unknown or unresolved role_ids",
                "rejected": [r.model_dump() for r in rejected],
                "accepted": list(accepted.keys()),
            },
        )
    session.engine.submit_actuators(accepted)
    return session, accepted, rejected


@app.put("/v1/sessions/{session_id}/actuators")
def write_actuators_put(session_id: str, body: ActuatorWrite) -> dict:
    pending = actuators_to_dict(body.actuators)
    _session, accepted, _rejected = _queue_actuators(session_id, pending)
    return ActuatorWriteResult(
        accepted=len(accepted),
        rejected=[],
        pending=list(accepted.keys()),
        session_id=session_id,
    ).model_dump()


@app.post("/v1/sessions/{session_id}/actuators")
def write_actuators_post(session_id: str, body: PluginActuatorWrite) -> dict:
    pending = values_to_dict(body.values)
    _session, accepted, rejected = _queue_actuators(session_id, pending)
    return ActuatorWriteResult(
        accepted=len(accepted),
        rejected=rejected,
        pending=list(accepted.keys()),
        session_id=session_id,
    ).model_dump()


@app.post("/v1/sessions/{session_id}/step", response_model=StepResult)
def step_session(session_id: str, body: StepRequest | ActuatorWrite | None = None) -> StepResult:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    values: dict[str, float | None] | None = None
    request_command_id: str | None = None
    if body is not None:
        actuators = body.actuators
        if actuators:
            pending = actuators_to_dict(actuators)
            catalog = load_role_map(session.bundle.role_map_path)
            accepted, rejected = validate_actuator_writes(
                pending,
                catalog,
                strict_unknown=True,
                unresolved=session.engine.unresolved_actuators,
            )
            if rejected:
                raise HTTPException(
                    status_code=422,
                    detail={"rejected": [r.model_dump() for r in rejected]},
                )
            values = accepted
        if isinstance(body, StepRequest):
            request_command_id = body.request_command_id
    try:
        return session.step(values, request_command_id=request_command_id)
    except EngineEnded as exc:
        # The run is over for good: 409 with the reason, so a client starts a new session instead of retrying.
        raise HTTPException(
            status_code=409,
            detail={"message": "EnergyPlus run ended", "reason": str(exc), "status": session.info.status},
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/v1/sessions/{session_id}/outputs")
def session_outputs(session_id: str) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    outputs: list[OutputPoint] = session.last_outputs
    sim_time = session.last_simulation_time
    return {
        "session_id": session_id,
        "simulation_time": sim_time,
        "outputs": [o.model_dump() for o in outputs],
        "values": [o.model_dump() for o in outputs],
    }


@app.get("/v1/sessions/{session_id}/io")
def io_catalog(session_id: str) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    catalog = load_role_map(session.bundle.role_map_path)
    return {
        "session_id": session_id,
        "model_id": session.model_id,
        "timestep_minutes": session.bundle.timestep_minutes,
        "points": [p.model_dump() for p in catalog],
        "unresolved_actuators": sorted(session.engine.unresolved_actuators),
    }


@app.delete("/v1/sessions/{session_id}", status_code=204)
def delete_session(session_id: str) -> Response:
    try:
        manager.delete(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return Response(status_code=204)


@app.delete("/v1/sessions/{session_id}/legacy-json")
def delete_session_legacy_json(session_id: str) -> dict:
    """Backward-compatible delete body for older clients."""
    try:
        manager.delete(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return {"deleted": True, "session_id": session_id}


def write_run_manifest(session: "CosimSession", path: Path) -> None:  # noqa: F821
    """Persist run manifest JSON for integration tests."""
    manifest = {
        "session_id": session.session_id,
        "model_id": session.model_id,
        "energyplus_version": session.info.energyplus_version,
        "idf_path": session.info.idf_path,
        "capabilities": session.info.capabilities,
    }
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")