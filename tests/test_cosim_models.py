"""Model artifact discovery and download (no EnergyPlus)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.cosim.bundle import load_bundle
from app.cosim.model_artifacts import describe_bundle, list_models_payload, sha256_file
from app.cosim.schemas import IoPoint
from app.cosim_main import app, manager
from fastapi.testclient import TestClient

MODEL_ID = "acme_office_cz6a"
PLANT_MODEL_ID = "ashrae901_large_office_chw"


def test_list_models_includes_both_bundles():
    payload = list_models_payload()
    ids = {m["model_id"] for m in payload["models"]}
    assert MODEL_ID in ids
    assert PLANT_MODEL_ID in ids


def test_describe_bundle_has_role_map_sha256():
    desc = describe_bundle(MODEL_ID)
    assert "role_map.json" in desc["files"]
    assert len(desc["files"]["role_map.json"]["sha256"]) == 64


def test_v1_models_route() -> None:
    client = TestClient(app)
    response = client.get("/v1/models")
    assert response.status_code == 200
    assert any(m["model_id"] == MODEL_ID for m in response.json()["models"])


def test_capabilities_advertises_model_artifacts() -> None:
    client = TestClient(app)
    caps = client.get("/v1/capabilities").json()["capabilities"]
    assert caps.get("model_download") is True
    assert "model_artifacts" in caps
    assert caps["model_artifacts"]["list_models"] == "GET /v1/models"


def test_download_bundle_role_map_file() -> None:
    client = TestClient(app)
    bundle = load_bundle(MODEL_ID)
    expected = sha256_file(bundle.role_map_path)
    response = client.get(f"/v1/models/{MODEL_ID}/files/role_map.json")
    assert response.status_code == 200
    assert response.headers["X-Cosim-Sha256"] == expected
    assert response.headers.get("X-EnergyPlus-Version") == "26.1"


def test_session_model_descriptor_and_idf_download(tmp_path: Path) -> None:
    idf = tmp_path / "cosim_expanded.idf"
    idf.write_text("VERSION,\n26.1;\n", encoding="utf-8")
    epw = tmp_path / "weather.epw"
    epw.write_text("EPW placeholder\n", encoding="utf-8")
    mock_engine = MagicMock()
    mock_engine.catalog = [
        IoPoint(role_id="rtu-1.oat", unit="°C", energyplus_variable="Site Outdoor Air Drybulb Temperature")
    ]
    mock_session = MagicMock()
    mock_session.session_id = "sess-1"
    mock_session.model_id = MODEL_ID
    mock_session.info.energyplus_version = "EnergyPlus, Version 26.1"
    mock_session.info.idf_path = str(idf)
    mock_session.epw_path = epw
    mock_session.bundle = load_bundle(MODEL_ID)
    mock_session.engine = mock_engine
    with patch.object(manager, "get", return_value=mock_session):
        client = TestClient(app)
        meta = client.get("/v1/sessions/sess-1/model")
        assert meta.status_code == 200
        body = meta.json()
        digest = sha256_file(idf)
        assert body["model_id"] == MODEL_ID
        assert body["bundle"] == MODEL_ID
        assert body["idf_url"] == "/v1/sessions/sess-1/model/idf"
        assert body["idf_sha256"] == digest
        assert body["idf_bytes"] == idf.stat().st_size
        assert body["idf_version"] == "26.1"
        assert body["idf"]["sha256"] == digest
        assert body["epw"]["name"] == "weather.epw"
        idf_resp = client.get("/v1/sessions/sess-1/model/idf")
        assert idf_resp.status_code == 200
        assert idf_resp.headers["X-Cosim-Sha256"] == digest
        assert idf_resp.headers["X-IDF-SHA256"] == digest
        assert idf_resp.headers.get("X-EnergyPlus-Version")
        assert hashlib.sha256(idf_resp.content).hexdigest() == body["idf_sha256"]
        role_resp = client.get("/v1/sessions/sess-1/model/role_map")
        assert role_resp.status_code == 200
        assert role_resp.json()["point_count"] == 1


def test_models_idf_bundle_base_without_session() -> None:
    client = TestClient(app)
    bundle = load_bundle(PLANT_MODEL_ID)
    assert bundle.idf_path is not None
    expected = sha256_file(bundle.idf_path)
    response = client.get(f"/v1/models/{PLANT_MODEL_ID}/idf")
    assert response.status_code == 200
    assert response.headers["X-Cosim-Sha256"] == expected
    assert response.headers["X-IDF-SHA256"] == expected
    assert response.headers.get("X-EnergyPlus-Version") == bundle.energyplus_version


def test_models_idf_requires_matching_session(tmp_path: Path) -> None:
    idf = tmp_path / "cosim_expanded.idf"
    idf.write_text("VERSION,\n26.1;\n", encoding="utf-8")
    mock_session = MagicMock()
    mock_session.model_id = MODEL_ID
    mock_session.session_id = "sess-2"
    mock_session.info.energyplus_version = "EnergyPlus, Version 26.1"
    mock_session.info.idf_path = str(idf)
    with patch.object(manager, "get", return_value=mock_session):
        client = TestClient(app)
        response = client.get(f"/v1/models/{MODEL_ID}/idf", params={"session_id": "sess-2"})
        assert response.status_code == 200
        digest = sha256_file(idf)
        assert response.headers["X-Cosim-Sha256"] == digest
        assert response.headers["X-IDF-SHA256"] == digest


def test_models_idf_generic_office_needs_session_or_base() -> None:
    with patch.object(manager, "latest_for_model", return_value=None):
        client = TestClient(app)
        response = client.get(f"/v1/models/{MODEL_ID}/idf")
    assert response.status_code == 404


def test_models_idf_without_base_serves_newest_live_session(tmp_path: Path) -> None:
    idf = tmp_path / "cosim_expanded.idf"
    idf.write_text("VERSION,\n26.1;\n", encoding="utf-8")
    mock_session = MagicMock()
    mock_session.model_id = MODEL_ID
    mock_session.session_id = "sess-live-3"
    mock_session.info.energyplus_version = "EnergyPlus, Version 26.1"
    mock_session.info.idf_path = str(idf)
    with patch.object(manager, "latest_for_model", return_value=mock_session) as latest:
        client = TestClient(app)
        response = client.get(f"/v1/models/{MODEL_ID}/idf")
    latest.assert_called_once_with(MODEL_ID)
    assert response.status_code == 200
    digest = sha256_file(idf)
    assert response.headers["X-IDF-SHA256"] == digest
    assert "sess-liv" in response.headers["content-disposition"]


def test_models_idf_with_base_ignores_live_sessions() -> None:
    with patch.object(manager, "latest_for_model") as latest:
        client = TestClient(app)
        response = client.get(f"/v1/models/{PLANT_MODEL_ID}/idf")
    assert response.status_code == 200
    latest.assert_not_called()


def test_session_manager_latest_for_model_is_newest_match() -> None:
    from app.cosim.sessions import SessionManager

    m = SessionManager.__new__(SessionManager)
    import threading

    m._lock = threading.Lock()
    a, b, c = MagicMock(model_id=MODEL_ID), MagicMock(model_id=PLANT_MODEL_ID), MagicMock(model_id=MODEL_ID)
    m._sessions = {"a": a, "b": b, "c": c}
    assert m.latest_for_model(MODEL_ID) is c
    assert m.latest_for_model(PLANT_MODEL_ID) is b
    assert m.latest_for_model("nope") is None