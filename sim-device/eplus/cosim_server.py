"""Live EnergyPlus co-simulation HTTP service (sim-device contract + /v1/cosim aliases).

Primary routes mirror the sim-device / EnergyPlus 24.2 proof server:
  POST   /eplus/cosim/sessions
  GET    /eplus/cosim/sessions/{session_id}
  GET    /eplus/cosim/sessions/{session_id}/io
  PUT    /eplus/cosim/sessions/{session_id}/actuators
  POST   /eplus/cosim/sessions/{session_id}/step
  DELETE /eplus/cosim/sessions/{session_id}

Legacy aliases under /v1/cosim/ remain for existing clients.
"""

from __future__ import annotations

from app.cosim.bundle import list_bundle_ids
from app.cosim.role_map import load_role_map
from app.cosim.schemas import ActuatorWrite, SessionCreate, SessionInfo, StepResult
from app.cosim.sessions import SessionManager
from fastapi import FastAPI, HTTPException

app = FastAPI(
    title="EnergyPlus live co-simulation",
    version="0.2.0",
    description=(
        "pyenergyplus callback stepping at bundle-defined timesteps (default 1 minute). "
        "Loads model bundles from models/cosim_bundles/<model_id>/."
    ),
)
manager = SessionManager()


def _health_payload() -> dict:
    eplus = manager.eplus_root / "energyplus"
    return {
        "ok": eplus.is_file(),
        "energyplus_root": str(manager.eplus_root),
        "mode": "live_pyenergyplus",
        "bundles": list_bundle_ids(),
    }


@app.get("/health")
@app.get("/healthz")
def health() -> dict:
    return _health_payload()


def _create_session(body: SessionCreate) -> SessionInfo:
    try:
        session = manager.create(body.model_id, body.begin_month, body.begin_day)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return session.info


def _io_catalog(session_id: str) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    catalog = load_role_map(session.bundle.role_map_path)
    return {
        "session_id": session_id,
        "model_id": session.model_id,
        "topology_id": session.bundle.topology_id,
        "timestep_minutes": session.bundle.timestep_minutes,
        "points": [p.model_dump() for p in catalog],
    }


def _write_actuators(session_id: str, body: ActuatorWrite) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    session.engine.submit_actuators(body.values)
    return {"session_id": session_id, "pending": list(body.values.keys())}


def _step(session_id: str, body: ActuatorWrite | None = None) -> StepResult:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    values = body.values if body else None
    try:
        return session.step(values)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _delete(session_id: str) -> dict:
    try:
        manager.delete(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return {"deleted": True, "session_id": session_id}


# --- sim-device / eplus co-sim routes ---


@app.post("/eplus/cosim/sessions", status_code=201, response_model=SessionInfo)
def eplus_create_session(body: SessionCreate) -> SessionInfo:
    return _create_session(body)


@app.get("/eplus/cosim/sessions/{session_id}", response_model=SessionInfo)
def eplus_get_session(session_id: str) -> SessionInfo:
    try:
        return manager.get(session_id).info
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc


@app.get("/eplus/cosim/sessions/{session_id}/io")
def eplus_io_catalog(session_id: str) -> dict:
    return _io_catalog(session_id)


@app.put("/eplus/cosim/sessions/{session_id}/actuators")
def eplus_write_actuators(session_id: str, body: ActuatorWrite) -> dict:
    return _write_actuators(session_id, body)


@app.post("/eplus/cosim/sessions/{session_id}/step", response_model=StepResult)
def eplus_step_session(session_id: str, body: ActuatorWrite | None = None) -> StepResult:
    return _step(session_id, body)


@app.delete("/eplus/cosim/sessions/{session_id}")
def eplus_delete_session(session_id: str) -> dict:
    return _delete(session_id)


# --- legacy /v1/cosim aliases ---


@app.post("/v1/cosim/sessions", status_code=201, response_model=SessionInfo)
def create_session(body: SessionCreate) -> SessionInfo:
    return _create_session(body)


@app.get("/v1/cosim/sessions/{session_id}", response_model=SessionInfo)
def get_session(session_id: str) -> SessionInfo:
    try:
        return manager.get(session_id).info
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc


@app.get("/v1/cosim/sessions/{session_id}/io")
def io_catalog(session_id: str) -> dict:
    return _io_catalog(session_id)


@app.put("/v1/cosim/sessions/{session_id}/actuators")
def write_actuators(session_id: str, body: ActuatorWrite) -> dict:
    return _write_actuators(session_id, body)


@app.post("/v1/cosim/sessions/{session_id}/step", response_model=StepResult)
def step_session(session_id: str, body: ActuatorWrite | None = None) -> StepResult:
    return _step(session_id, body)


@app.delete("/v1/cosim/sessions/{session_id}", status_code=200)
def delete_session(session_id: str) -> dict:
    return _delete(session_id)