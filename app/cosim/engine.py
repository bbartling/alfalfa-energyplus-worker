"""pyenergyplus live stepping: callback holds the zone clock until the client steps."""

from __future__ import annotations

import logging
import queue
import sys
import threading
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from app.cosim.binding_resolve import validate_required_handles
from app.cosim.schemas import IoPoint, PointValue, ValueProvenance, ValueQuality

log = logging.getLogger(__name__)

AIR_DENSITY = 1.2  # kg/m³, approximate at room temperature
WATER_DENSITY = 1000.0
KW_PER_TON = 3.5168528420666667


@dataclass
class StepCommand:
    command_id: str
    actuators: dict[str, float | None]
    stop: bool = False


@dataclass
class LiveStepPacket:
    step_index: int
    command_id: str | None
    commands_applied: dict[str, float | None]
    applied_at_step_index: int | None
    completed_at_step_index: int
    sim_time: dict[str, int]
    warmup: bool
    outputs: list[PointValue]
    actuator_resets_acknowledged: list[str] = field(default_factory=list)
    unresolved_bindings: list[str] = field(default_factory=list)
    request_command_id: str | None = None


class UnresolvedBindingError(RuntimeError):
    """Raised when required catalog handles are missing at runtime."""


@dataclass
class CosimEngine:
    energyplus_root: Path
    catalog: list[IoPoint]
    required_binding_roles: set[str] = field(default_factory=set)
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
    _actuators_for_timestep: dict[str, float | None] = field(default_factory=dict)
    _current_command_id: str | None = None
    _owned_actuators: set[str] = field(default_factory=set)
    _pending_actuators: dict[str, float | None] = field(default_factory=dict)
    _last_resets: list[str] = field(default_factory=list)
    _binding_errors: list[str] = field(default_factory=list)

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
        self._api.runtime.callback_after_predictor_before_hvac_managers(
            self._state, self._on_before_hvac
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

    def _on_before_hvac(self, state) -> None:  # noqa: ANN001
        """Apply all pending actuators before HVAC managers consume them."""
        api = self._api
        if not api.exchange.api_data_fully_ready(state):
            return
        if api.exchange.kind_of_sim(state) != 3:
            return
        if not self._handles_ready.is_set():
            return
        if self._actuators_for_timestep:
            self._last_resets = []
            self._apply_actuators(state, self._actuators_for_timestep)

    def _on_end_zone_timestep(self, state) -> None:  # noqa: ANN001
        api = self._api
        if not api.exchange.api_data_fully_ready(state):
            return
        if api.exchange.kind_of_sim(state) != 3:
            return
        if not self._handles_ready.is_set():
            self._init_handles(state)
            missing = validate_required_handles(
                self.catalog,
                self._var_handles,
                self._actuator_handles,
                require_writable=False,
            )
            self._binding_errors = [m for m in missing if m in self.required_binding_roles]
            if self._binding_errors:
                self._out_q.put(
                    UnresolvedBindingError(
                        f"Unresolved required bindings: {', '.join(self._binding_errors)}"
                    )
                )
                api.runtime.stop_simulation(state)
                return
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
            command_id=self._current_command_id,
            commands_applied=dict(self._actuators_for_timestep),
            applied_at_step_index=self._step_index if self._actuators_for_timestep else None,
            completed_at_step_index=self._step_index,
            sim_time={"year": year, "month": month, "day": day, "hour": hour, "minute": minute},
            warmup=warmup,
            outputs=outputs,
            actuator_resets_acknowledged=list(self._last_resets),
            unresolved_bindings=list(self._binding_errors),
        )
        self._out_q.put(packet)
        try:
            cmd = self._cmd_q.get(timeout=3600)
        except queue.Empty:
            api.runtime.stop_simulation(state)
            return
        if cmd.stop:
            self._release_all(state)
            self._stop_requested = True
            api.runtime.stop_simulation(state)
            return
        self._current_command_id = cmd.command_id
        self._actuators_for_timestep = dict(cmd.actuators)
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

    def _apply_actuators(self, state, values: dict[str, float | None]) -> None:  # noqa: ANN001
        api = self._api
        for role_id, value in values.items():
            handle = self._actuator_handles.get(role_id)
            if handle is None or handle == -1:
                if role_id in self.required_binding_roles:
                    raise UnresolvedBindingError(f"No actuator handle for required role {role_id}")
                continue
            if value is None:
                api.exchange.reset_actuator(state, handle)
                self._owned_actuators.discard(role_id)
                self._last_resets.append(role_id)
                continue
            magnitude = float(value)
            api.exchange.set_actuator_value(state, handle, magnitude)
            self._owned_actuators.add(role_id)

    def _release_all(self, state) -> None:  # noqa: ANN001
        api = self._api
        self._last_resets = []
        for role_id in list(self._owned_actuators):
            handle = self._actuator_handles.get(role_id)
            if handle is None or handle == -1:
                continue
            api.exchange.reset_actuator(state, handle)
            self._last_resets.append(role_id)
        self._owned_actuators.clear()

    def _read_outputs(self, state) -> list[PointValue]:  # noqa: ANN001
        api = self._api
        values: list[PointValue] = []
        derived_power: dict[str, float] = {}
        derived_plr: dict[str, float] = {}
        for point in self.catalog:
            prov = point.default_provenance
            quality = ValueQuality.valid
            val: float | None = None
            transform_note: str | None = None
            if point.binding_kind == "variable":
                handle = self._var_handles.get(point.role_id)
                if handle is not None and handle != -1:
                    try:
                        val = float(api.exchange.get_variable_value(state, handle))
                        if val is not None:
                            prov = (
                                ValueProvenance.energyplus_report
                                if point.default_provenance == ValueProvenance.energyplus_report
                                else ValueProvenance.energyplus_live
                            )
                        if val is not None and point.unit == "m³/s" and point.energyplus_variable == "System Node Mass Flow Rate":
                            density = WATER_DENSITY if "chw" in point.role_id or "condenser" in point.role_id or "plant.chw" in point.role_id else AIR_DENSITY
                            val = val / density
                            transform_note = f"mass_flow_kg_s / {density} -> m³/s"
                        elif "airflow" in point.role_id and val is not None and point.unit == "m³/s":
                            val = val / AIR_DENSITY
                            transform_note = f"mass_flow_kg_s / {AIR_DENSITY} -> m³/s"
                        if point.role_id.endswith(".fan_power") and val is not None:
                            derived_power[point.equipment_id or ""] = val
                        if point.role_id.endswith(".fan_speed") and val is not None:
                            derived_plr[point.equipment_id or ""] = val
                        if point.role_id.endswith(".electric_power") and val is not None:
                            derived_power[point.role_id] = val
                        if point.role_id.endswith(".evaporator_load") and val is not None:
                            derived_plr[point.role_id] = val
                        if point.role_id.endswith(".fan_power") and val is not None:
                            derived_power[point.role_id] = val
                    except Exception:  # noqa: BLE001
                        val = None
                        quality = ValueQuality.invalid
                else:
                    quality = ValueQuality.missing
                    prov = ValueProvenance.missing
                if val is None and prov != ValueProvenance.missing:
                    quality = ValueQuality.missing
                    prov = ValueProvenance.missing
            elif point.binding_kind == "synthetic":
                if point.role_id.endswith(".fan_status"):
                    power = derived_power.get(point.equipment_id or "", 0.0)
                    val = 1.0 if power > 50.0 else 0.0
                    prov = ValueProvenance.synthetic
                    quality = ValueQuality.valid if derived_power else ValueQuality.unsupported
                elif point.role_id.endswith(".duct_static"):
                    plr = derived_plr.get(point.equipment_id or "", 0.0)
                    rated_pa = 600.0
                    val = rated_pa * (plr**2) if plr > 0 else 0.0
                    prov = ValueProvenance.synthetic
                    quality = ValueQuality.unsupported
                    transform_note = "synthetic from fan PLR²; not independently modeled static"
                elif point.role_id.endswith(".boiler_status") or point.role_id.endswith(".pump_status"):
                    val = 0.0
                    prov = ValueProvenance.synthetic
                    quality = ValueQuality.unsupported
                elif point.role_id == "plant.chw_differential_pressure":
                    val = None
                    prov = ValueProvenance.synthetic
                    quality = ValueQuality.unsupported
                elif point.role_id == "plant.total_kw":
                    kw = sum(v for k, v in derived_power.items() if k.endswith((".electric_power", ".fan_power"))) / 1000.0
                    val = kw if kw > 0 else None
                    prov = ValueProvenance.synthetic
                    quality = ValueQuality.valid if val is not None else ValueQuality.unsupported
                    transform_note = "Sum chiller/pump/tower fan W -> kW"
                elif point.role_id == "plant.total_tons":
                    load_w = sum(v for k, v in derived_plr.items() if k.endswith(".evaporator_load"))
                    val = (load_w / KW_PER_TON / 1000.0) if load_w > 0 else None
                    prov = ValueProvenance.synthetic
                    quality = ValueQuality.valid if val is not None else ValueQuality.unsupported
                    transform_note = f"Sum evaporator W / {KW_PER_TON} kW/ton"
            values.append(
                PointValue(
                    role_id=point.role_id,
                    value=val,
                    unit=point.unit,
                    provenance=prov,
                    quality=quality,
                    openfdd_role=point.openfdd_role,
                    equipment_id=point.equipment_id,
                    transform_note=transform_note,
                )
            )
        return values

    def submit_actuators(self, values: dict[str, float | None]) -> None:
        self._pending_actuators = dict(values)

    def step(self, actuators: dict[str, float | None] | None = None, *, timeout_s: float = 900) -> LiveStepPacket:
        merged = dict(self._pending_actuators)
        if actuators:
            merged.update(actuators)
        command_id = str(uuid.uuid4())
        self._cmd_q.put(StepCommand(command_id=command_id, actuators=merged))
        self._pending_actuators = {}
        attempts = 0
        while attempts < 4:
            item = self._out_q.get(timeout=timeout_s)
            if isinstance(item, Exception):
                raise item
            if not merged or item.commands_applied == merged:
                return replace(item, request_command_id=command_id)
            # Advance one held timestep when client queued new actuators: wait for matching application.
            self._cmd_q.put(StepCommand(command_id=str(uuid.uuid4()), actuators=merged))
            attempts += 1
        raise TimeoutError(f"step did not observe applied commands {merged!r} within {attempts} timesteps")

    def reset_owned_actuators(self) -> list[str]:
        """Queue release (null) for every owned override; applied on next step."""
        releases = {role_id: None for role_id in self._owned_actuators}
        self._pending_actuators.update(releases)
        return list(releases.keys())

    def owned_actuator_roles(self) -> list[str]:
        return sorted(self._owned_actuators)

    def stop(self) -> None:
        self._cmd_q.put(StepCommand(command_id=str(uuid.uuid4()), actuators={}, stop=True))
        self._stop_requested = True