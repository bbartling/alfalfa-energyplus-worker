"""Live EnergyPlus co-simulation (nf_bridge / sim-device HTTP contract)."""

from __future__ import annotations

from app.cosim.bundle import list_bundle_ids
from app.cosim.role_map import load_role_map
from app.cosim.schemas import (
    ActuatorWrite,
    OutputPoint,
    PluginActuatorWrite,
    SessionCreate,
    SessionInfo,
    StepResult,
    actuators_to_dict,
    values_to_dict,
)
from app.cosim.sessions import SessionManager
from fastapi import FastAPI, HTTPException

app = FastAPI(
    title="EnergyPlus live co-simulation",
    version="0.3.0",
    description=(
        "pyenergyplus live stepping; see docs/cosim-http-contract.md. "
        "Model bundles under models/cosim_bundles/."
    ),
)
manager = SessionManager()


@app.get("/health")
@app.get("/healthz")
def health() -> dict:
    eplus = manager.eplus_root / "energyplus"
    return {
        "ok": eplus.is_file(),
        "energyplus_root": str(manager.eplus_root),
        "mode": "live_pyenergyplus",
        "bundles": list_bundle_ids(),
    }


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


def _queue_actuators(session_id: str, pending: dict[str, float]):
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    session.engine.submit_actuators(pending)
    return session


@app.put("/v1/sessions/{session_id}/actuators")
def write_actuators_put(session_id: str, body: ActuatorWrite) -> dict:
    pending = actuators_to_dict(body.actuators)
    _queue_actuators(session_id, pending)
    return {"session_id": session_id, "pending": list(pending.keys())}


@app.post("/v1/sessions/{session_id}/actuators")
def write_actuators_post(session_id: str, body: PluginActuatorWrite) -> dict:
    """Plugin contract (nf-hvac-functional-test sim-device): POST with ``values`` array."""
    pending = values_to_dict(body.values)
    _queue_actuators(session_id, pending)
    return {"accepted": len(body.values), "rejected": []}


@app.post("/v1/sessions/{session_id}/step", response_model=StepResult)
def step_session(session_id: str, body: ActuatorWrite | None = None) -> StepResult:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    values = actuators_to_dict(body.actuators) if body else None
    try:
        return session.step(values)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/v1/sessions/{session_id}/outputs")
def session_outputs(session_id: str) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    outputs: list[OutputPoint] = session.last_outputs
    return {"session_id": session_id, "outputs": [o.model_dump() for o in outputs]}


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


@app.delete("/v1/sessions/{session_id}")
def delete_session(session_id: str) -> dict:
    try:
        manager.delete(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return {"deleted": True, "session_id": session_id}