"""Backward-compatible uvicorn target (`app.cosim_main:app`)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SERVER = Path(__file__).resolve().parents[1] / "sim-device" / "eplus" / "cosim_server.py"
_spec = importlib.util.spec_from_file_location("sim_device.eplus.cosim_server", _SERVER)
assert _spec and _spec.loader
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
app = _module.app
manager = _module.manager