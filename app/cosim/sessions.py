"""In-process co-simulation session registry."""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.cosim.binding_resolve import patch_catalog_from_expanded_idf
from app.cosim.bundle import ModelBundle, load_bundle
from app.cosim.engine import CosimEngine, LiveStepPacket
from app.cosim.eplus_exec import resolve_energyplus_executable
from app.cosim.idf_patch import prepare_cosim_idf, prepare_cosim_idf_from_source
from app.cosim.role_map import load_role_map
from app.cosim.schemas import (
    DEFAULT_CAPABILITIES,
    OutputPoint,
    SessionInfo,
    StepResult,
    point_values_to_outputs,
)

DEFAULT_EPLUS_ROOT = Path(os.getenv("ENERGYPLUS_ROOT", os.path.expanduser("~/EnergyPlus-26-1-0")))

# Documented fast-forward from weather period start (bundle default 7/21 00:01) to 13:00.
TYPICAL_WARMUP_STEPS_TO_START_AT = 15840


@dataclass
class CosimSession:
    session_id: str
    model_id: str
    bundle: ModelBundle
    info: SessionInfo
    layout: dict | None
    engine: CosimEngine
    thread: threading.Thread | None = None
    work_dir: Path = field(default_factory=Path)
    epw_path: Path = field(default_factory=Path)
    last_outputs: list[OutputPoint] = field(default_factory=list)
    last_simulation_time: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def step(
        self,
        actuators: dict[str, float | None] | None = None,
        *,
        request_command_id: str | None = None,
        timeout_s: float = 900,
    ) -> StepResult:
        try:
            packet = self.engine.step(
                actuators, request_command_id=request_command_id, timeout_s=timeout_s
            )
        except Exception:
            self.refresh_status()
            raise
        result = _packet_to_result(self.session_id, packet, self.bundle.timestep_minutes)
        self.last_outputs = result.outputs
        self.last_simulation_time = result.simulation_time
        return result

    def refresh_status(self) -> SessionInfo:
        """Mark the session failed or ended once its EnergyPlus run is over (GET and step report it)."""
        ended, reason, failed = self.engine.ended
        if ended and self.info.status in ("starting", "running", "ready"):
            self.info.status = "failed" if failed else "ended"
            self.info.error = reason
        return self.info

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
        run_days: int = 1,
    ) -> CosimSession:
        bundle = load_bundle(model_id)
        if begin_month is None:
            begin_month = bundle.begin_month
        if begin_day is None:
            begin_day = bundle.begin_day
        layout: dict | None = None
        if bundle.layout_path is not None:
            layout = json.loads(bundle.layout_path.read_text(encoding="utf-8"))
        catalog = load_role_map(bundle.role_map_path)
        session_id = str(uuid.uuid4())
        work_dir = self.data_root / session_id
        weather_dir = work_dir / "weather"
        epw = _resolve_weather(bundle, weather_dir)
        eplus_exe = resolve_energyplus_executable(self.eplus_root)
        if bundle.bundle_kind == "energyplus_example":
            if bundle.idf_path is None:
                raise ValueError(f"bundle {bundle.model_id} missing idf path")
            idf, _epw = prepare_cosim_idf_from_source(
                bundle.idf_path,
                bundle.object_map_path,
                work_dir,
                epw=epw,
                energyplus_exe=eplus_exe,
                eplus_root=self.eplus_root,
                begin_month=begin_month,
                begin_day=begin_day,
                run_days=run_days,
                timesteps_per_hour=bundle.timesteps_per_hour,
                energyplus_version=bundle.energyplus_version,
            )
            expanded_text = idf.read_text(encoding="utf-8")
            catalog = patch_catalog_from_expanded_idf(expanded_text, catalog, ahu_ids=[])
        else:
            if bundle.layout_path is None or bundle.design_path is None:
                raise ValueError(f"bundle {bundle.model_id} missing layout/design")
            idf, _epw = prepare_cosim_idf(
                bundle.layout_path,
                bundle.design_path,
                work_dir,
                epw=epw,
                energyplus_exe=eplus_exe,
                eplus_root=self.eplus_root,
                begin_month=begin_month,
                begin_day=begin_day,
                run_days=run_days,
                role_map=catalog,
                timesteps_per_hour=bundle.timesteps_per_hour,
                energyplus_version=bundle.energyplus_version,
            )
            expanded_text = idf.read_text(encoding="utf-8")
            ahu_ids = [a["id"] for a in (layout or {}).get("ahus", [])]
            catalog = patch_catalog_from_expanded_idf(expanded_text, catalog, ahu_ids=ahu_ids)
        version = _energyplus_version(eplus_exe)
        op_hour = bundle.operational_start_hour
        op_min = bundle.operational_start_minute
        operational_start = (
            f"{begin_month:02d}-{begin_day:02d}T{op_hour:02d}:{op_min:02d}"
        )
        # The session's own run period (a begin_month/begin_day override moves it), not the bundle default.
        run_period_calendar_start = f"{begin_month:02d}-{begin_day:02d}T00:00"
        writable_roles = sorted(p.role_id for p in catalog if p.writable)
        capabilities = dict(DEFAULT_CAPABILITIES)
        capabilities.update(bundle.capabilities_overlay)
        capabilities.update(
            {
                "model_id": model_id,
                "energyplus_version": bundle.energyplus_version,
                "timestep_minutes": bundle.timestep_minutes,
                "warmup_typical_steps": TYPICAL_WARMUP_STEPS_TO_START_AT,
                "session_create_may_exceed_seconds": 120,
                "bundle_kind": bundle.bundle_kind,
                "run_period_calendar_start": run_period_calendar_start,
                "run_days": run_days,
                "operational_start_simulation_time": operational_start,
                "writable_roles": writable_roles,
                "vav_airflow_output_unit": "m³/s",
                "vav_airflow_source_variable": "System Node Standard Density Volume Flow Rate",
            }
        )
        if bundle.object_map_path and bundle.object_map_path.is_file():
            obj = json.loads(bundle.object_map_path.read_text(encoding="utf-8"))
            if obj.get("equipment_counts"):
                capabilities["equipment_counts"] = obj["equipment_counts"]
            if obj.get("source"):
                capabilities["source_provenance"] = obj["source"]
        info = SessionInfo(
            session_id=session_id,
            model_id=model_id,
            status="starting",
            energyplus_version=version,
            idf_path=str(idf),
            timestep_minutes=bundle.timestep_minutes,
            capabilities=capabilities,
            warmup_typical_steps=TYPICAL_WARMUP_STEPS_TO_START_AT,
        )
        if bundle.required_binding_roles:
            required_roles = set(bundle.required_binding_roles)
        elif bundle.bundle_kind == "energyplus_example":
            required_roles = {"plant.chw_supply_temp_sp"}
        else:
            required_roles = {
                "rtu-1.oa_damper_command",
                "rtu-1.cooling_availability_command",
                "rtu-1.heating_availability_command",
            }
        engine = CosimEngine(
            energyplus_root=self.eplus_root,
            catalog=catalog,
            required_binding_roles=required_roles,
        )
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
            epw_path=epw,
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

    def latest_for_model(self, model_id: str) -> CosimSession | None:
        """Newest live session of ``model_id`` (sessions are kept in creation order), or None."""
        with self._lock:
            matches = [s for s in self._sessions.values() if s.model_id == model_id]
        return matches[-1] if matches else None

    def delete(self, session_id: str) -> None:
        session = self.get(session_id)
        session.engine.reset_owned_actuators()
        try:
            session.step(timeout_s=120)
        except Exception:  # noqa: BLE001
            pass
        session.stop()
        with self._lock:
            self._sessions.pop(session_id, None)


def _resolve_weather(bundle: ModelBundle, weather_dir: Path) -> Path:
    from models.generic_office.weather import ensure_denver_intl_tmy3, ensure_madison_tmy3

    kind = bundle.weather.get("kind", "madison_tmy3")
    if kind == "madison_tmy3":
        return ensure_madison_tmy3(weather_dir)
    if kind == "denver_intl_tmy3":
        return ensure_denver_intl_tmy3(weather_dir)
    raise ValueError(f"unsupported weather kind {kind!r} in bundle {bundle.model_id}")


def _energyplus_version(exe: Path) -> str:
    import subprocess

    text = subprocess.run([str(exe), "--version"], check=True, capture_output=True, text=True).stdout
    for line in text.splitlines():
        if "EnergyPlus" in line:
            return line.strip()
    return text.strip()


def _packet_to_result(session_id: str, packet: LiveStepPacket, timestep_minutes: int) -> StepResult:
    month, day = packet.sim_time.get("month"), packet.sim_time.get("day")
    hour, minute = packet.sim_time.get("hour"), packet.sim_time.get("minute")
    sim_time: str | None = None
    if month is not None and day is not None:
        sim_time = f"{month:02d}-{day:02d}T{hour or 0:02d}:{minute or 0:02d}"
    return StepResult(
        session_id=session_id,
        step_index=packet.step_index,
        sim_year=packet.sim_time.get("year"),
        sim_month=month,
        sim_day=day,
        sim_hour=hour,
        sim_minute=minute,
        warmup=packet.warmup,
        outputs=point_values_to_outputs(packet.outputs),
        command_id=packet.command_id,
        request_command_id=packet.request_command_id,
        commands_applied=packet.commands_applied,
        applied_at_step_index=packet.applied_at_step_index,
        completed_at_step_index=packet.completed_at_step_index,
        actuator_resets_acknowledged=packet.actuator_resets_acknowledged,
        simulation_time=sim_time,
        meta={
            "idf_prep": "expand_objects_plus_official_version_when_available",
            "timestep_minutes": timestep_minutes,
            "mode": "live_pyenergyplus",
            "clock_held": not packet.warmup or packet.step_index >= 0,
        },
    )