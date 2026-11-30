from __future__ import annotations

import logging
from typing import Any

import httpx

LOG = logging.getLogger(__name__)


class NfClient:
    """Normal Framework local BACnet HTTP client (GET configuration/local, PATCH local only)."""

    def __init__(self, base_url: str, token: str | None = None, client: httpx.Client | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = client or httpx.Client(base_url=self.base_url, headers=headers, timeout=30.0)
        self._owns_client = client is None
        self._uuid_by_nf_name: dict[str, str] | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def get_configuration(self) -> list[dict[str, Any]]:
        response = self._client.get("/api/v1/bacnet/configuration")
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict):
            return list(payload.get("points", payload.get("objects", [])))
        return list(payload)

    def get_local_present(self) -> dict[str, float]:
        response = self._client.get("/api/v1/bacnet/local")
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("points", payload) if isinstance(payload, dict) else payload
        out: dict[str, float] = {}
        for row in rows:
            name = row.get("name") or row.get("point_name") or row.get("id")
            if not name:
                continue
            value = row.get("present_value", row.get("value"))
            if value is not None:
                out[str(name)] = float(value)
        return out

    def resolve_uuids(self, nf_point_names: list[str]) -> dict[str, str]:
        if self._uuid_by_nf_name is None:
            mapping: dict[str, str] = {}
            for row in self.get_configuration():
                name = row.get("name") or row.get("point_name") or row.get("haystack_id")
                uid = row.get("uuid") or row.get("id")
                if name and uid:
                    mapping[str(name)] = str(uid)
            self._uuid_by_nf_name = mapping
        return {name: self._uuid_by_nf_name[name] for name in nf_point_names if name in self._uuid_by_nf_name}

    def patch_local_present(
        self,
        updates: dict[str, float],
        *,
        dry_run: bool = False,
        confirm: bool = False,
    ) -> dict[str, Any]:
        if not confirm:
            LOG.warning("patch skipped: NF_BRIDGE_CONFIRM_PATCH is not set")
            return {"patched": 0, "skipped": len(updates), "reason": "confirm_required"}
        if dry_run:
            LOG.info("dry-run PATCH local present: %s", updates)
            return {"patched": 0, "dry_run": True, "would_patch": updates}

        uuids = self.resolve_uuids(list(updates.keys()))
        missing = [name for name in updates if name not in uuids]
        if missing:
            LOG.warning("PATCH skipped unknown NF points (not in configuration): %s", missing)

        body_points = [
            {"uuid": uuids[name], "present_value": updates[name]} for name in updates if name in uuids
        ]
        if not body_points:
            return {"patched": 0, "skipped": len(updates)}

        response = self._client.patch("/api/v1/bacnet/local", json={"points": body_points})
        response.raise_for_status()
        return {"patched": len(body_points), "response": response.json()}