from __future__ import annotations

import logging
import time
from typing import Any

from nf_bridge.config import BridgeConfig
from nf_bridge.cosim_client import CosimClient
from nf_bridge.map_backend import MapBackend
from nf_bridge.nf_client import NfClient
from nf_bridge.settings import Settings

LOG = logging.getLogger(__name__)


def run_tick(
    config: BridgeConfig,
    cosim: CosimClient,
    *,
    nf: NfClient | None = None,
    map_backend: MapBackend | None = None,
    settings: Settings,
) -> dict[str, Any]:
    """One bridge cycle: read actuators, push to co-sim, step, read sensors, PATCH NF."""

    actuator_points = config.actuators()
    nf_names = [p.nf_point for p in actuator_points]
    if map_backend is not None:
        commanded = map_backend.read_actuator_values(nf_names)
    elif nf is not None:
        commanded = nf.get_local_present()
        commanded = {p.nf_point: commanded[p.nf_point] for p in actuator_points if p.nf_point in commanded}
    else:
        raise RuntimeError("either NF client or map backend is required")

    actuator_payload = [
        {"role_id": p.role_id, "value": commanded[p.nf_point], "unit": p.unit}
        for p in actuator_points
        if p.nf_point in commanded
    ]
    if actuator_payload:
        if settings.dry_run:
            LOG.info("dry-run co-sim actuators: %s", actuator_payload)
        else:
            cosim.write_actuators(actuator_payload)

    if settings.dry_run:
        LOG.info("dry-run co-sim step %s min", settings.step_minutes)
        step_info: dict[str, Any] = {"dry_run": True}
    else:
        step_info = cosim.step(settings.step_minutes)

    sensor_points = config.sensors()
    role_ids = [p.role_id for p in sensor_points]
    if settings.dry_run:
        outputs = [{"role_id": rid, "value": 0.0, "unit": "SI"} for rid in role_ids]
        LOG.info("dry-run co-sim outputs for roles: %s", role_ids)
    else:
        outputs = cosim.read_outputs(role_ids)

    by_role = {row["role_id"]: row for row in outputs}
    sensor_updates: dict[str, float] = {}
    for point in sensor_points:
        row = by_role.get(point.role_id)
        if row is None:
            continue
        sensor_updates[point.nf_point] = float(row["value"])

    patch_result: dict[str, Any] = {"patched": 0}
    if sensor_updates:
        if map_backend is not None:
            patch_result = map_backend.write_sensor_values(sensor_updates, dry_run=settings.dry_run)
        elif nf is not None:
            patch_result = nf.patch_local_present(
                sensor_updates,
                dry_run=settings.dry_run,
                confirm=settings.confirm_patch,
            )

    return {
        "commanded_actuators": len(actuator_payload),
        "sensor_updates": len(sensor_updates),
        "step": step_info,
        "patch": patch_result,
    }


def run_loop(
    config: BridgeConfig,
    cosim: CosimClient,
    settings: Settings,
    *,
    nf: NfClient | None = None,
    map_backend: MapBackend | None = None,
    max_ticks: int | None = None,
) -> None:
    if not settings.enable_loop:
        LOG.info("loop disabled (set NF_BRIDGE_ENABLE_LOOP=1 to run)")
        return

    cosim.start_session(settings.model_id, settings.step_minutes)
    ticks = 0
    try:
        while max_ticks is None or ticks < max_ticks:
            summary = run_tick(config, cosim, nf=nf, map_backend=map_backend, settings=settings)
            LOG.info("tick %s: %s", ticks, summary)
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                break
            time.sleep(settings.loop_interval_s)
    finally:
        cosim.end_session()