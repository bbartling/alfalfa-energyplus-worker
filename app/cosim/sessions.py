"""In-process co-simulation session registry."""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.cosim.bundle import ModelBundle, list_bundle_ids, load_bundle
from app.cosim.engine import CosimEngine, LiveStepPacket
from app.cosim.idf_patch import prepare_cosim_idf
from app.cosim.role_map import load_role_map
from app.cosim.schemas import OutputPoint, SessionInfo, StepResult, point_values_to_outputs

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from models.generic_office.weather import ensure_madison_tmy3  # noqa: E402

DEFAULT_EPLUS_ROOT = Path(os.getenv("ENERGYPLUS_ROOT", os.path.expanduser("~/EnergyPlus-26-1-0")))


@dataclass
class CosimSession:
    session_id: str
    model_id: str
    bundle: ModelBundle
    info: SessionInfo
    layout: dict
    engine: CosimEngine
    thread: threading.Thread | None = None
    work_dir: Path = field(default_factory=Path)
    last_outputs: list[OutputPoint] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def step(self, actuators: dict[str, float] | None = None, *, timeout_s: float = 900) -> StepResult:
        packet = self.engine.step(actuators, timeout_s=timeout_s)
        result = _packet_to_result(self.session_id, packet, self.bundle.timestep_minutes)
        self.last_outputs = result.outputs
        return result

    def stop(self) -> None:
        self.engine.stop()


class SessionManager:
    def __init__(self, eplus_root: Path | None = None, data_root: Path | None = None) -> None:
        self.eplus_root = eplus_root or DEFAULT_EPLUS_ROOT
        self.data_root = data_root or Path(os.getenv("COSIM_DATA", "/tmp/cosim-sessions"))
        self._sessions: dict[str, CosimSession] = {}
        self._lock = threading.Lock()

    def create(
        self,
        model_id: str,
        begin_month: int | None = None,
        begin_day: int | None = None,
    ) -> CosimSession:
        bundle = load_bundle(model_id)
        if begin_month is None:
            begin_month = bundle.begin_month
        if begin_day is None:
            begin_day = bundle.begin_day
        layout = json.loads(bundle.layout_path.read_text(encoding="utf-8"))
        catalog = load_role_map(bundle.role_map_path)
        session_id = str(uuid.uuid4())
        work_dir = self.data_root / session_id
        weather_dir = work_dir / "weather"
        epw = _resolve_weather(bundle, weather_dir)
        eplus_exe = self.eplus_root / "energyplus"
        if not eplus_exe.is_file():
            raise RuntimeError(f"EnergyPlus not found at {eplus_exe}")
        idf, _epw = prepare_cosim_idf(
            bundle.layout_path,
            bundle.design_path,
            work_dir,
            epw=epw,
            energyplus_exe=eplus_exe,
            begin_month=begin_month,
            begin_day=begin_day,
            role_map=catalog,
            timesteps_per_hour=bundle.timesteps_per_hour,
            energyplus_version=bundle.energyplus_version,
        )
        version = _energyplus_version(eplus_exe)
        info = SessionInfo(
            session_id=session_id,
            model_id=model_id,
            status="starting",
            energyplus_version=version,
            idf_path=str(idf),
            timestep_minutes=bundle.timestep_minutes,
        )
        engine = CosimEngine(energyplus_root=self.eplus_root, catalog=catalog)
        out_dir = work_dir / "live-run"
        thread = engine.start_in_background(idf, epw, out_dir)
        session = CosimSession(
            session_id=session_id,
            model_id=model_id,
            bundle=bundle,
            info=info,
            layout=layout,
            engine=engine,
            thread=thread,
            work_dir=work_dir,
        )
        info.status = "running"
        with self._lock:
            self._sessions[session_id] = session
        return session

    def get(self, session_id: str) -> CosimSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(session_id)
        return session

    def delete(self, session_id: str) -> None:
        session = self.get(session_id)
        session.stop()
        with self._lock:
            self._sessions.pop(session_id, None)


def _resolve_weather(bundle: ModelBundle, weather_dir: Path) -> Path:
    kind = bundle.weather.get("kind", "madison_tmy3")
    if kind == "madison_tmy3":
        return ensure_madison_tmy3(weather_dir)
    raise ValueError(f"unsupported weather kind {kind!r} in bundle {bundle.model_id}")


def _energyplus_version(exe: Path) -> str:
    import subprocess

    text = subprocess.run([str(exe), "--version"], check=True, capture_output=True, text=True).stdout
    for line in text.splitlines():
        if "EnergyPlus" in line:
            return line.strip()
    return text.strip()


def _packet_to_result(session_id: str, packet: LiveStepPacket, timestep_minutes: int) -> StepResult:
    return StepResult(
        session_id=session_id,
        step_index=packet.step_index,
        sim_year=packet.sim_time.get("year"),
        sim_month=packet.sim_time.get("month"),
        sim_day=packet.sim_time.get("day"),
        sim_hour=packet.sim_time.get("hour"),
        sim_minute=packet.sim_time.get("minute"),
        warmup=packet.warmup,
        outputs=point_values_to_outputs(packet.outputs),
        meta={
            "idf_prep": "one_time_energyplus_expand",
            "timestep_minutes": timestep_minutes,
            "mode": "live_pyenergyplus",
            "clock_held": not packet.warmup or packet.step_index >= 0,
        },
    )