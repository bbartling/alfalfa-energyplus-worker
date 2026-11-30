from __future__ import annotations

from typing import Any, Protocol


class CosimAdapter(Protocol):
    """Translate documented HTTP shapes to an alternate co-sim API."""

    def session_body(self, model_id: str, timestep_minutes: int) -> dict[str, Any]: ...

    def actuators_body(self, values: list[dict[str, Any]]) -> dict[str, Any]: ...

    def step_body(self, minutes: int) -> dict[str, Any]: ...

    def outputs_query(self, role_ids: list[str]) -> dict[str, str]: ...

    def parse_session(self, payload: dict[str, Any]) -> tuple[str, str | None]: ...

    def parse_outputs(self, payload: dict[str, Any]) -> list[dict[str, Any]]: ...


class DocumentedAdapter:
    """Pass-through for nf_bridge/docs/cosim-http-contract.md."""

    def session_body(self, model_id: str, timestep_minutes: int) -> dict[str, Any]:
        return {"model_id": model_id, "timestep_minutes": timestep_minutes}

    def actuators_body(self, values: list[dict[str, Any]]) -> dict[str, Any]:
        return {"values": values}

    def step_body(self, minutes: int) -> dict[str, Any]:
        return {"minutes": minutes}

    def outputs_query(self, role_ids: list[str]) -> dict[str, str]:
        return {"roles": ",".join(role_ids)}

    def parse_session(self, payload: dict[str, Any]) -> tuple[str, str | None]:
        return str(payload["session_id"]), payload.get("simulation_time")

    def parse_outputs(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        return list(payload.get("values", []))


class LegacyAdapter:
    """Example alternate shape: nested under `data` and `items`."""

    def session_body(self, model_id: str, timestep_minutes: int) -> dict[str, Any]:
        return {"data": {"model": model_id, "dt_min": timestep_minutes}}

    def actuators_body(self, values: list[dict[str, Any]]) -> dict[str, Any]:
        items = [{"role": v["role_id"], "val": v["value"], "u": v.get("unit", "")} for v in values]
        return {"items": items}

    def step_body(self, minutes: int) -> dict[str, Any]:
        return {"delta_minutes": minutes}

    def outputs_query(self, role_ids: list[str]) -> dict[str, str]:
        return {"role": ",".join(role_ids)}

    def parse_session(self, payload: dict[str, Any]) -> tuple[str, str | None]:
        block = payload.get("data", payload)
        return str(block["id"]), block.get("t")

    def parse_outputs(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        rows = payload.get("items", payload.get("values", []))
        out: list[dict[str, Any]] = []
        for row in rows:
            out.append(
                {
                    "role_id": row.get("role_id") or row.get("role"),
                    "value": row["value"] if "value" in row else row.get("val"),
                    "unit": row.get("unit") or row.get("u", ""),
                }
            )
        return out


def adapter_for(name: str) -> CosimAdapter:
    if name == "legacy":
        return LegacyAdapter()
    return DocumentedAdapter()