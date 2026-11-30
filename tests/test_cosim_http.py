"""Co-sim HTTP contract (unit-level, no EnergyPlus)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.cosim_main import app, manager
from fastapi.testclient import TestClient


def test_post_actuators_values_shape_queues_by_role_id() -> None:
    mock_engine = MagicMock()
    mock_session = MagicMock()
    mock_session.engine = mock_engine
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
    assert response.json() == {"accepted": 1, "rejected": []}
    mock_engine.submit_actuators.assert_called_once_with({"rtu-1.oa_damper_command": 0.25})


def test_put_actuators_shape_unchanged() -> None:
    mock_engine = MagicMock()
    mock_session = MagicMock()
    mock_session.engine = mock_engine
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
    mock_engine.submit_actuators.assert_called_once_with({"rtu-1.oa_damper_command": 0.0})