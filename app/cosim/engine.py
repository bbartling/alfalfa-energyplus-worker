"""pyenergyplus live stepping: callback holds the zone clock until the client steps."""

from __future__ import annotations

import logging
import queue
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.cosim.schemas import IoPoint, PointValue, ValueProvenance

log = logging.getLogger(__name__)

AIR_DENSITY = 1.2  # kg/m³, approximate at room temperature


@dataclass
class StepCommand:
    actuators: dict[str, float]
    stop: bool = False


@dataclass
class LiveStepPacket:
    step_index: int
    sim_time: dict[str, int]
    warmup: bool
    outputs: list[PointValue]


@dataclass
class CosimEngine:
    energyplus_root: Path
    catalog: list[IoPoint]
    _api: Any = field(default=None, repr=False)
    _state: Any = field(default=None, repr=False)
    _cmd_q: queue.Queue[StepCommand] = field(default_factory=queue.Queue)
    _out_q: queue.Queue[LiveStepPacket | Exception] = field(default_factory=queue.Queue)
    _handles_ready: threading.Event = field(default_factory=threading.Event)
    _var_handles: dict[str, int] = field(default_factory=dict)
    _actuator_handles: dict[str, int] = field(default_factory=dict)
    _step_index: int = 0
    _stop_requested: bool = False
    _runtime_error: str | None = None

    def _ensure_api(self) -> None:
        if self._api is not None:
            return
        root = str(self.energyplus_root)
        if root not in sys.path:
            sys.path.insert(0, root)
        from pyenergyplus.api import EnergyPlusAPI  # noqa: WPS433

        self._api = EnergyPlusAPI()
        self._state = self._api.state_manager.new_state()

    def start_in_background(self, idf: Path, epw: Path, out_dir: Path) -> threading.Thread:
        self._ensure_api()
        out_dir.mkdir(parents=True, exist_ok=True)
        self._api.runtime.callback_end_zone_timestep_after_zone_reporting(
            self._state, self._on_end_zone_timestep
        )
        for point in self.catalog:
            if point.binding_kind == "variable" and point.energyplus_variable:
                self._api.exchange.request_variable(
                    self._state, point.energyplus_variable, point.energyplus_key or "*"
                )
        args = ["-w", str(epw), "-d", str(out_dir), str(idf)]

        def _run() -> None:
            try:
                exit_code = self._api.runtime.run_energyplus(self._state, args)
                if exit_code != 0 and not self._stop_requested:
                    self._out_q.put(RuntimeError(f"EnergyPlus exit code {exit_code}"))
            except Exception as exc:  # noqa: BLE001
                self._out_q.put(exc)

        thread = threading.Thread(target=_run, name="energyplus-live", daemon=True)
        thread.start()
        return thread

    def _on_end_zone_timestep(self, state) -> None:  # noqa: ANN001
        api = self._api
        if not api.exchange.api_data_fully_ready(state):
            return
        # 3 = weather-file run period (CosimDay); sizing/design days are not client-stepped.
        if api.exchange.kind_of_sim(state) != 3:
            return
        if not self._handles_ready.is_set():
            self._init_handles(state)
            self._handles_ready.set()
        outputs = self._read_outputs(state)
        warmup = bool(api.exchange.warmup_flag(state))
        month = int(api.exchange.month(state))
        day = int(api.exchange.day_of_month(state))
        hour = int(api.exchange.hour(state))
        minute = int(api.exchange.minutes(state))
        year = int(api.exchange.calendar_year(state))
        packet = LiveStepPacket(
            step_index=self._step_index,
            sim_time={"year": year, "month": month, "day": day, "hour": hour, "minute": minute},
            warmup=warmup,
            outputs=outputs,
        )
        self._out_q.put(packet)
        try:
            cmd = self._cmd_q.get(timeout=3600)
        except queue.Empty:
            api.runtime.stop_simulation(state)
            return
        if cmd.stop:
            self._stop_requested = True
            api.runtime.stop_simulation(state)
            return
        self._apply_actuators(state, cmd.actuators)
        self._step_index += 1

    def _init_handles(self, state) -> None:  # noqa: ANN001
        api = self._api
        for point in self.catalog:
            if point.binding_kind == "variable" and point.energyplus_variable:
                handle = api.exchange.get_variable_handle(
                    state, point.energyplus_variable, point.energyplus_key or "*"
                )
                if handle != -1:
                    self._var_handles[point.role_id] = handle
            if point.writable and point.binding_kind == "actuator":
                if not point.actuator_component or not point.actuator_control or not point.actuator_key:
                    continue
                handle = api.exchange.get_actuator_handle(
                    state,
                    point.actuator_component,
                    point.actuator_control,
                    point.actuator_key,
                )
                if handle != -1:
                    self._actuator_handles[point.role_id] = handle
                else:
                    log.warning(
                        "missing actuator %s / %s / %s for %s",
                        point.actuator_component,
                        point.actuator_control,
                        point.actuator_key,
                        point.role_id,
                    )

    def _apply_actuators(self, state, values: dict[str, float]) -> None:  # noqa: ANN001
        api = self._api
        for role_id, value in values.items():
            handle = self._actuator_handles.get(role_id)
            if handle is None or handle == -1:
                continue
            magnitude = float(value)
            if role_id.endswith(".supply_fan_command"):
                # Client may send kg/s or fraction; values < 3 treated as PLR-like are scaled to mdot.
                if magnitude <= 3.0:
                    point = next((p for p in self.catalog if p.role_id == role_id), None)
                    if point and point.actuator_control == "Fan Air Mass Flow Rate":
                        # Leave as-is: client should send kg/s. Fraction commands use fan PLR variable only.
                        pass
            api.exchange.set_actuator_value(state, handle, magnitude)

    def _read_outputs(self, state) -> list[PointValue]:  # noqa: ANN001
        api = self._api
        values: list[PointValue] = []
        derived_power: dict[str, float] = {}
        derived_plr: dict[str, float] = {}
        for point in self.catalog:
            prov = point.default_provenance
            val: float | None = None
            if point.binding_kind == "variable":
                handle = self._var_handles.get(point.role_id)
                if handle is not None and handle != -1:
                    val = float(api.exchange.get_variable_value(state, handle))
                    prov = ValueProvenance.energyplus_live
                    if point.role_id.endswith(".fan_power"):
                        derived_power[point.equipment_id or ""] = val
                    if point.role_id.endswith(".fan_speed"):
                        derived_plr[point.equipment_id or ""] = val
                    if "airflow" in point.role_id and val is not None and point.unit == "m³/s":
                        val = val / AIR_DENSITY
            elif point.binding_kind == "synthetic":
                if point.role_id.endswith(".fan_status"):
                    power = derived_power.get(point.equipment_id or "", 0.0)
                    val = 1.0 if power > 50.0 else 0.0
                    prov = ValueProvenance.synthetic
                elif point.role_id.endswith(".duct_static"):
                    plr = derived_plr.get(point.equipment_id or "", 0.0)
                    rated_pa = 600.0
                    val = rated_pa * (plr**2) if plr > 0 else 0.0
                    prov = ValueProvenance.synthetic
                elif point.role_id.endswith(".boiler_status") or point.role_id.endswith(".pump_status"):
                    val = 0.0
                    prov = ValueProvenance.synthetic
            values.append(
                PointValue(
                    role_id=point.role_id,
                    value=val,
                    unit=point.unit,
                    provenance=prov,
                    openfdd_role=point.openfdd_role,
                    equipment_id=point.equipment_id,
                )
            )
        return values

    def submit_actuators(self, values: dict[str, float]) -> None:
        self._pending_actuators = dict(values)  # noqa: attribute-defined-outside-init

    def step(self, actuators: dict[str, float] | None = None, *, timeout_s: float = 900) -> LiveStepPacket:
        merged = dict(getattr(self, "_pending_actuators", {}))
        if actuators:
            merged.update(actuators)
        self._cmd_q.put(StepCommand(actuators=merged))
        self._pending_actuators = {}
        item = self._out_q.get(timeout=timeout_s)
        if isinstance(item, Exception):
            raise item
        return item

    def stop(self) -> None:
        self._cmd_q.put(StepCommand(actuators={}, stop=True))
        self._stop_requested = True