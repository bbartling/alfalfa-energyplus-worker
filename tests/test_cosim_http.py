"""Co-sim HTTP contract (unit-level, no EnergyPlus)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from app.cosim_main import app, manager
from fastapi.testclient import TestClient

ROLE_MAP = (
    Path(__file__).resolve().parents[1] / "models/cosim_bundles/acme_office_cz6a/role_map.json"
)


def test_post_actuators_values_shape_queues_by_role_id() -> None:
    mock_engine = MagicMock()
    mock_session = MagicMock()
    mock_session.engine = mock_engine
    mock_session.bundle.role_map_path = ROLE_MAP
    with patch.object(manager, "get", return_value=mock_session):
        client = TestClient(app)
        response = client.post(
            "/v1/sessions/test-session/actuators",
            json={
                "values": [
                    {
                        "equipment_id": "rtu-1",
                        "role_id": "rtu-1.oa_damper_command",
                        "value": 0.25,
                        "unit": "kg/s",
                    }
                ]
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 1
    assert body["rejected"] == []
    mock_engine.submit_actuators.assert_called_once_with({"rtu-1.oa_damper_command": 0.25})


def test_put_actuators_twice_merges_via_engine() -> None:
    mock_engine = MagicMock()
    mock_session = MagicMock()
    mock_session.engine = mock_engine
    mock_session.bundle.role_map_path = ROLE_MAP
    with patch.object(manager, "get", return_value=mock_session):
        client = TestClient(app)
        for value in (0.0, 1.0):
            client.put(
                "/v1/sessions/test-session/actuators",
                json={
                    "actuators": [
                        {
                            "role_id": "rtu-1.cooling_availability_command",
                            "equipment_id": "rtu-1",
                            "value": value,
                        }
                    ]
                },
            )
    assert mock_engine.submit_actuators.call_count == 2


def test_session_outputs_includes_last_simulation_time() -> None:
    mock_session = MagicMock()
    mock_session.last_simulation_time = "07-21T13:05"
    mock_session.last_outputs = []
    with patch.object(manager, "get", return_value=mock_session):
        client = TestClient(app)
        response = client.get("/v1/sessions/test-session/outputs")
    assert response.status_code == 200
    assert response.json()["simulation_time"] == "07-21T13:05"


def test_put_actuators_shape_unchanged() -> None:
    mock_engine = MagicMock()
    mock_session = MagicMock()
    mock_session.engine = mock_engine
    mock_session.bundle.role_map_path = ROLE_MAP
    with patch.object(manager, "get", return_value=mock_session):
        client = TestClient(app)
        response = client.put(
            "/v1/sessions/test-session/actuators",
            json={
                "actuators": [
                    {"role_id": "rtu-1.oa_damper_command", "equipment_id": "rtu-1", "value": 0.0}
                ]
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["session_id"] == "test-session"
    assert body["pending"] == ["rtu-1.oa_damper_command"]
    assert body["accepted"] == 1
    mock_engine.submit_actuators.assert_called_once_with({"rtu-1.oa_damper_command": 0.0})