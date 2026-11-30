"""Live EnergyPlus co-simulation (nf_bridge / sim-device HTTP contract)."""

from __future__ import annotations

import json
from pathlib import Path

from app.cosim.actuator_validate import validate_actuator_writes
from app.cosim.bundle import list_bundle_ids
from app.cosim.eplus_exec import resolve_energyplus_executable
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
from fastapi import FastAPI, HTTPException, Response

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
    return {"contract_version": CONTRACT_VERSION, "capabilities": DEFAULT_CAPABILITIES}


@app.post("/v1/sessions", status_code=201, response_model=SessionInfo)
def create_session(body: SessionCreate) -> SessionInfo:
    try:
        session = manager.create(body.model_id, body.begin_month, body.begin_day)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return session.info


@app.get("/v1/sessions/{session_id}", response_model=SessionInfo)
def get_session(session_id: str) -> SessionInfo:
    try:
        return manager.get(session_id).info
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc


def _queue_actuators(session_id: str, pending: dict[str, float | None]) -> tuple:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    catalog = load_role_map(session.bundle.role_map_path)
    accepted, rejected = validate_actuator_writes(pending, catalog, strict_unknown=True)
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
                "message": "one or more unknown role_ids",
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
            accepted, rejected = validate_actuator_writes(pending, catalog, strict_unknown=True)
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