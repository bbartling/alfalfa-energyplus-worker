from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class MapBackend:
    """
    In-memory stand-in for NF when testing or when using a BACnet/IP sim map file.

    JSON shape:
    {
      "present": {"nfft-sim.rtu-1.discharge-air-temp-sp": 12.8, ...},
      "by_bacnet": {"analog-value,1": "nfft-sim.rtu-1.discharge-air-temp-sp"}
    }
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self.present: dict[str, float] = {}
        self.by_bacnet: dict[str, str] = {}
        if self.path and self.path.is_file():
            self._load()

    def _load(self) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.present = {str(k): float(v) for k, v in data.get("present", {}).items()}
        self.by_bacnet = {str(k): str(v) for k, v in data.get("by_bacnet", {}).items()}

    def read_actuator_values(self, nf_names: list[str]) -> dict[str, float]:
        return {name: self.present[name] for name in nf_names if name in self.present}

    def write_sensor_values(self, updates: dict[str, float], *, dry_run: bool = False) -> dict[str, Any]:
        if dry_run:
            return {"dry_run": True, "would_write": updates}
        self.present.update(updates)
        if self.path:
            payload = {"present": self.present, "by_bacnet": self.by_bacnet}
            self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return {"written": len(updates)}