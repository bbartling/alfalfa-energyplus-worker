"""HTTP API for live ACME EnergyPlus co-simulation (not batch /v1/jobs)."""

from __future__ import annotations

from app.cosim.catalog import build_catalog
from app.cosim.schemas import ActuatorWrite, SessionCreate, SessionInfo, StepResult
from app.cosim.sessions import SessionManager
from fastapi import FastAPI, HTTPException

app = FastAPI(
    title="ACME EnergyPlus live co-simulation",
    version="0.1.0",
    description=(
        "pyenergyplus callback stepping at 1-minute zone timesteps. "
        "Each POST /step releases exactly one held timestep; the annual run does not race ahead."
    ),
)
manager = SessionManager()


@app.get("/healthz")
def healthz() -> dict:
    eplus = manager.eplus_root / "energyplus"
    return {
        "ok": eplus.is_file(),
        "energyplus_root": str(manager.eplus_root),
        "mode": "live_pyenergyplus",
        "timestep_minutes": 1,
        "model_id": "acme_office_cz6a",
    }


@app.post("/v1/cosim/sessions", status_code=201, response_model=SessionInfo)
def create_session(body: SessionCreate) -> SessionInfo:
    try:
        session = manager.create(body.model_id, body.begin_month, body.begin_day)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return session.info


@app.get("/v1/cosim/sessions/{session_id}", response_model=SessionInfo)
def get_session(session_id: str) -> SessionInfo:
    try:
        return manager.get(session_id).info
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc


@app.get("/v1/cosim/sessions/{session_id}/io")
def io_catalog(session_id: str) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    catalog = build_catalog(session.layout)
    return {
        "session_id": session_id,
        "openfdd_tag": "v5.0.22",
        "timestep_minutes": 1,
        "points": [p.model_dump() for p in catalog],
    }


@app.put("/v1/cosim/sessions/{session_id}/actuators")
def write_actuators(session_id: str, body: ActuatorWrite) -> dict:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    session.engine.submit_actuators(body.values)
    return {"session_id": session_id, "pending": list(body.values.keys())}


@app.post("/v1/cosim/sessions/{session_id}/step", response_model=StepResult)
def step_session(session_id: str, body: ActuatorWrite | None = None) -> StepResult:
    try:
        session = manager.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    values = body.values if body else None
    try:
        return session.step(values)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.delete("/v1/cosim/sessions/{session_id}", status_code=200)
def delete_session(session_id: str) -> dict:
    try:
        manager.delete(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return {"deleted": True, "session_id": session_id}