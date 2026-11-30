"""HTTP contract unit tests (mocked sessions; no EnergyPlus)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.cosim.schemas import (
    OutputPoint,
    StepResult,
    ValueProvenance,
    ValueQuality,
)
from app.cosim_main import app, manager


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_v1_health_ok(client: TestClient) -> None:
    with patch("app.cosim.eplus_exec.resolve_energyplus_executable", return_value=MagicMock()):
        response = client.get("/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body.get("contract_version")
    assert body.get("engine") == "energyplus"


def test_null_release_accepted_in_schema(client: TestClient) -> None:
    mock_engine = MagicMock()
    mock_session = MagicMock()
    mock_session.engine = mock_engine
    catalog_path = (
        __import__("pathlib").Path(__file__).resolve().parents[1]
        / "models/cosim_bundles/acme_office_cz6a/role_map.json"
    )
    mock_session.bundle.role_map_path = catalog_path
    with patch.object(manager, "get", return_value=mock_session):
        response = client.post(
            "/v1/sessions/test-session/actuators",
            json={"values": [{"role_id": "rtu-1.oa_damper_command", "value": None}]},
        )
    assert response.status_code == 200
    mock_engine.submit_actuators.assert_called_once()
    args = mock_engine.submit_actuators.call_args[0][0]
    assert args["rtu-1.oa_damper_command"] is None


def test_unknown_role_rejected(client: TestClient) -> None:
    mock_session = MagicMock()
    catalog_path = (
        __import__("pathlib").Path(__file__).resolve().parents[1]
        / "models/cosim_bundles/acme_office_cz6a/role_map.json"
    )
    mock_session.bundle.role_map_path = catalog_path
    with patch.object(manager, "get", return_value=mock_session):
        response = client.post(
            "/v1/sessions/test-session/actuators",
            json={"values": [{"role_id": "rtu-1.no_such_role", "value": 1.0}]},
        )
    assert response.status_code == 422


def test_delete_returns_204(client: TestClient) -> None:
    with patch.object(manager, "delete") as del_mock:
        response = client.delete("/v1/sessions/abc")
    assert response.status_code == 204
    del_mock.assert_called_once_with("abc")


def test_step_result_includes_command_correlation_fields() -> None:
    result = StepResult(
        session_id="s",
        step_index=3,
        warmup=False,
        outputs=[
            OutputPoint(
                role_id="rtu-1.oa_damper_position",
                unit="fraction",
                value=None,
                source=ValueProvenance.missing.value,
                quality=ValueQuality.missing.value,
            )
        ],
        command_id="applied-1",
        request_command_id="request-2",
        commands_applied={"rtu-1.oa_damper_command": 0.0},
        simulation_time="07-21T13:02",
    )
    assert result.request_command_id == "request-2"
    assert result.outputs[0].source == "missing"