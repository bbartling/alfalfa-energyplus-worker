from __future__ import annotations

import logging
from typing import Any

import httpx

from nf_bridge.cosim_adapter import CosimAdapter, adapter_for

LOG = logging.getLogger(__name__)


class CosimClient:
    """HTTP client for the documented co-simulation API (see docs/cosim-http-contract.md)."""

    def __init__(
        self,
        base_url: str,
        *,
        adapter: CosimAdapter | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.adapter = adapter or adapter_for("documented")
        self._client = client or httpx.Client(base_url=self.base_url, timeout=60.0)
        self._owns_client = client is None
        self.session_id: str | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def start_session(self, model_id: str, timestep_minutes: int = 1) -> dict[str, Any]:
        body = self.adapter.session_body(model_id, timestep_minutes)
        response = self._client.post("/v1/sessions", json=body)
        response.raise_for_status()
        payload = response.json()
        session_id, sim_time = self.adapter.parse_session(payload)
        self.session_id = session_id
        return {"session_id": session_id, "simulation_time": sim_time}

    def write_actuators(self, values: list[dict[str, Any]]) -> dict[str, Any]:
        if not self.session_id:
            raise RuntimeError("co-sim session not started")
        body = self.adapter.actuators_body(values)
        path = f"/v1/sessions/{self.session_id}/actuators"
        response = self._client.post(path, json=body)
        response.raise_for_status()
        return response.json()

    def step(self, minutes: int = 1) -> dict[str, Any]:
        if not self.session_id:
            raise RuntimeError("co-sim session not started")
        body = self.adapter.step_body(minutes)
        path = f"/v1/sessions/{self.session_id}/step"
        response = self._client.post(path, json=body)
        response.raise_for_status()
        return response.json()

    def read_outputs(self, role_ids: list[str]) -> list[dict[str, Any]]:
        if not self.session_id:
            raise RuntimeError("co-sim session not started")
        params = self.adapter.outputs_query(role_ids)
        path = f"/v1/sessions/{self.session_id}/outputs"
        response = self._client.get(path, params=params)
        response.raise_for_status()
        return self.adapter.parse_outputs(response.json())

    def end_session(self) -> None:
        if not self.session_id:
            return
        path = f"/v1/sessions/{self.session_id}"
        self._client.delete(path)
        self.session_id = None