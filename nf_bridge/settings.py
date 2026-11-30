from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Runtime flags from the environment (no secrets in the repo)."""

    nf_base_url: str
    nf_token: str | None
    cosim_base_url: str
    cosim_adapter: str
    map_path: str | None
    bridge_config: str
    enable_loop: bool
    confirm_patch: bool
    dry_run: bool
    model_id: str
    step_minutes: int
    loop_interval_s: float

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            nf_base_url=os.environ.get("NF_BRIDGE_NF_URL", "http://nf-station:8080").rstrip("/"),
            nf_token=os.environ.get("NF_BRIDGE_NF_TOKEN"),
            cosim_base_url=os.environ.get("NF_BRIDGE_COSIM_URL", "http://cosim:8090").rstrip("/"),
            cosim_adapter=os.environ.get("NF_BRIDGE_COSIM_ADAPTER", "documented"),
            map_path=os.environ.get("NF_BRIDGE_MAP_PATH"),
            bridge_config=os.environ.get("NF_BRIDGE_CONFIG", "/config/acme_office.yaml"),
            enable_loop=_truthy(os.environ.get("NF_BRIDGE_ENABLE_LOOP", "0")),
            confirm_patch=_truthy(os.environ.get("NF_BRIDGE_CONFIRM_PATCH", "0")),
            dry_run=_truthy(os.environ.get("NF_BRIDGE_DRY_RUN", "0")),
            model_id=os.environ.get("NF_BRIDGE_MODEL_ID", "acme_office_cz6a"),
            step_minutes=int(os.environ.get("NF_BRIDGE_STEP_MINUTES", "1")),
            loop_interval_s=float(os.environ.get("NF_BRIDGE_LOOP_INTERVAL_S", "60")),
        )


def _truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}