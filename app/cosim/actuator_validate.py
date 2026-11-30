"""Actuator write validation against bundle catalog."""

from __future__ import annotations

from app.cosim.schemas import ActuatorReject, IoPoint


def validate_actuator_writes(
    pending: dict[str, float | None],
    catalog: list[IoPoint],
    *,
    strict_unknown: bool = True,
    unresolved: set[str] | frozenset[str] = frozenset(),
) -> tuple[dict[str, float | None], list[ActuatorReject]]:
    """Split pending writes into accepted and rejected.

    ``unresolved`` lists writable roles whose EnergyPlus actuator handle did not resolve
    in this session; writes to them are rejected instead of being silently dropped.
    """
    writable = {p.role_id: p for p in catalog if p.writable and p.binding_kind == "actuator"}
    accepted: dict[str, float | None] = {}
    rejected: list[ActuatorReject] = []
    for role_id, value in pending.items():
        if role_id not in writable:
            if strict_unknown:
                rejected.append(ActuatorReject(role_id=role_id, reason="unknown_role_id"))
            continue
        if role_id in unresolved:
            rejected.append(ActuatorReject(role_id=role_id, reason="unresolved_actuator"))
            continue
        accepted[role_id] = value
    return accepted, rejected