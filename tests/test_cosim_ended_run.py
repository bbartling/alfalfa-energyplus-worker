"""A session whose EnergyPlus run is over answers at once instead of hanging (no EnergyPlus needed)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from app.cosim.engine import CosimEngine, EngineEnded
from app.cosim.schemas import SessionInfo
from app.cosim.sessions import CosimSession
from app.cosim_main import app, manager
from fastapi.testclient import TestClient


def _engine() -> CosimEngine:
    return CosimEngine(energyplus_root=Path("/nonexistent"), catalog=[])


def test_fatal_error_then_every_later_step_fails_fast() -> None:
    engine = _engine()
    # What the EnergyPlus thread does on a fatal error: queue the error for the waiting step, then mark the end.
    engine._out_q.put(RuntimeError("EnergyPlus exit code 1"))
    engine._mark_ended("EnergyPlus exit code 1", True)
    with pytest.raises(RuntimeError, match="exit code 1"):
        engine.step(timeout_s=5, poll_s=0.05)
    started = time.monotonic()
    with pytest.raises(EngineEnded, match="exit code 1"):
        engine.step(timeout_s=900, poll_s=0.05)
    assert time.monotonic() - started < 0.5
    assert engine.ended == (True, "EnergyPlus exit code 1", True)


def test_run_ending_while_a_step_waits_releases_it() -> None:
    engine = _engine()
    timer = threading.Timer(0.3, engine._mark_ended, args=("EnergyPlus run ended (run period finished)", False))
    timer.start()
    started = time.monotonic()
    with pytest.raises(EngineEnded, match="run period finished"):
        engine.step(timeout_s=900, poll_s=0.05)
    assert time.monotonic() - started < 2.0


def test_no_answer_and_no_end_times_out() -> None:
    engine = _engine()
    with pytest.raises(TimeoutError):
        engine.step(timeout_s=0.2, poll_s=0.05)


def test_session_status_reports_failed_or_ended() -> None:
    for failed, want in ((True, "failed"), (False, "ended")):
        engine = _engine()
        info = SessionInfo(session_id="s", model_id="m", status="running")
        session = CosimSession(session_id="s", model_id="m", bundle=MagicMock(), info=info, layout=None, engine=engine)
        assert session.refresh_status().status == "running"
        engine._mark_ended("why", failed)
        with pytest.raises(EngineEnded):
            session.step(timeout_s=1)
        assert info.status == want
        assert info.error == "why"


def test_http_step_on_an_ended_run_is_409_and_get_shows_it() -> None:
    engine = _engine()
    engine._mark_ended("EnergyPlus exit code 1", True)
    info = SessionInfo(session_id="s", model_id="m", status="running")
    session = CosimSession(session_id="s", model_id="m", bundle=MagicMock(), info=info, layout=None, engine=engine)
    with patch.object(manager, "get", return_value=session):
        client = TestClient(app)
        started = time.monotonic()
        response = client.post("/v1/sessions/s/step")
        assert time.monotonic() - started < 2.0
        assert response.status_code == 409
        assert response.json()["detail"]["reason"] == "EnergyPlus exit code 1"
        assert response.json()["detail"]["status"] == "failed"
        got = client.get("/v1/sessions/s")
    assert got.status_code == 200
    assert got.json()["status"] == "failed"
    assert got.json()["error"] == "EnergyPlus exit code 1"