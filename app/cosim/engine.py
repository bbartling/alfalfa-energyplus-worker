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
HW_TEMP_PLAUSIBLE_MIN_C = 5.0
HW_TEMP_PLAUSIBLE_MAX_C = 120.0


def _zone_cooling_loop(direct: dict[str, float], equipment_id: str) -> tuple[float | None, ValueQuality, str]:
    """Zone cooling loop output in %, from the box damper while the zone needs cooling.

    On a VAV reheat box the cooling loop drives the damper between its minimum and full open, so the damper position
    stands in for the loop: 100 x damper (fraction) while the zone's predicted load to its cooling setpoint is
    negative (cooling needed), else 0. At low cooling demand it reads the minimum fraction, not 0.
    """
    damper = direct.get(f"{equipment_id}.damper_position")
    load = direct.get(f"{equipment_id}.cooling_load")
    if damper is None or load is None:
        return None, ValueQuality.unsupported, "damper position or zone cooling load unavailable"
    loop = 100.0 * max(0.0, min(1.0, damper)) if load < 0 else 0.0
    return loop, ValueQuality.valid, "100 x damper position while the zone cooling load is negative, else 0"


def _is_fan_speed_from_flow(point: IoPoint) -> bool:
    """fan_speed bound to the fan air mass flow; the engine divides it by the fan maximum mass flow."""
    return point.role_id.endswith(".fan_speed") and point.energyplus_variable == "Fan Air Mass Flow Rate"


NODE_MAX_LIMIT_FLOW = "System Node Maximum Limit Mass Flow Rate"


def _is_valve_from_node_flow(point: IoPoint) -> bool:
    """cooling_valve bound to the coil water inlet node flow; the engine divides it by that node's maximum limit flow
    (the coil design water flow) and reports %."""
    return point.role_id.endswith(".cooling_valve") and point.energyplus_variable == "System Node Mass Flow Rate"


def _is_volumetric_airflow_point(point: IoPoint) -> bool:
    if point.unit != "m³/s":
        return False
    if point.role_id.endswith((".airflow", ".supply_airflow")):
        return True
    return "airflow" in point.role_id


def _plausible_hw_temp_c(value: float | None) -> bool:
    if value is None:
        return False
    return HW_TEMP_PLAUSIBLE_MIN_C <= value <= HW_TEMP_PLAUSIBLE_MAX_C


@dataclass
class StepCommand:
    command_id: str
    actuators: dict[str, float | None]
    request_command_id: str | None = None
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


class EngineEnded(RuntimeError):
    """The EnergyPlus run of this engine has ended (run period finished, fatal error or stop); no more steps."""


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
    # fan_speed role -> "Fan Maximum Mass Flow Rate" internal variable (fan speed = air mass flow / maximum).
    _fan_max_flow_handles: dict[str, int] = field(default_factory=dict)
    # cooling_valve role -> "System Node Maximum Limit Mass Flow Rate" of the same node (valve = flow / limit).
    _node_max_flow_handles: dict[str, int] = field(default_factory=dict)
    _actuator_handles: dict[str, int] = field(default_factory=dict)
    _step_index: int = 0
    _stop_requested: bool = False
    _runtime_error: str | None = None
    # Set once the EnergyPlus thread has returned, with why (exit code, exception or run period finished).
    _run_ended: threading.Event = field(default_factory=threading.Event)
    _end_reason: str | None = None
    _end_failed: bool = False
    _actuators_for_timestep: dict[str, float | None] = field(default_factory=dict)
    _current_command_id: str | None = None
    _owned_actuators: set[str] = field(default_factory=set)
    _owned_actuator_values: dict[str, float] = field(default_factory=dict)
    _pending_actuators: dict[str, float | None] = field(default_factory=dict)
    _last_resets: list[str] = field(default_factory=list)
    _binding_errors: list[str] = field(default_factory=list)
    unresolved_actuators: set[str] = field(default_factory=set)
    _node_setpoint_roles: set[str] = field(default_factory=set)
    _follower_handles: dict[str, list[int]] = field(default_factory=dict)
    _step_command_latched: bool = False
    _step_packet_emitted: bool = False
    _cosim_moment: tuple[int, ...] = field(default_factory=tuple)

    def _sim_moment(self, state) -> tuple[int, ...]:  # noqa: ANN001
        api = self._api
        warmup = int(bool(api.exchange.warmup_flag(state)))
        return (
            warmup,
            int(api.exchange.month(state)),
            int(api.exchange.day_of_month(state)),
            int(api.exchange.hour(state)),
            int(api.exchange.minutes(state)),
        )

    def _sync_cosim_moment(self, state) -> None:  # noqa: ANN001
        moment = self._sim_moment(state)
        if moment != self._cosim_moment:
            self._cosim_moment = moment
            self._step_command_latched = False
            self._step_packet_emitted = False

    def _ensure_step_command(self, state) -> None:  # noqa: ANN001
        if self._step_command_latched:
            return
        api = self._api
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
        self._step_command_latched = True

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
        self._api.runtime.callback_after_predictor_after_hvac_managers(
            self._state, self._on_after_hvac_managers
        )
        for point in self.catalog:
            if point.binding_kind == "variable" and point.energyplus_variable:
                self._api.exchange.request_variable(
                    self._state, point.energyplus_variable, point.energyplus_key or "*"
                )
                if _is_valve_from_node_flow(point):
                    self._api.exchange.request_variable(self._state, NODE_MAX_LIMIT_FLOW, point.energyplus_key or "*")
        args = ["-w", str(epw), "-d", str(out_dir), str(idf)]

        def _run() -> None:
            reason = "EnergyPlus run ended (run period finished)"
            failed = False
            try:
                exit_code = self._api.runtime.run_energyplus(self._state, args)
                if self._stop_requested:
                    reason = "EnergyPlus run stopped"
                elif exit_code != 0:
                    reason, failed = f"EnergyPlus exit code {exit_code}", True
                    self._out_q.put(RuntimeError(reason))
            except Exception as exc:  # noqa: BLE001
                reason, failed = f"EnergyPlus run failed: {exc}", True
                self._out_q.put(exc)
            finally:
                self._mark_ended(reason, failed)

        thread = threading.Thread(target=_run, name="energyplus-live", daemon=True)
        thread.start()
        return thread

    def _on_before_hvac(self, state) -> None:  # noqa: ANN001
        """Hold the zone clock until the client steps, then apply actuators before HVAC."""
        api = self._api
        if not api.exchange.api_data_fully_ready(state):
            return
        if api.exchange.kind_of_sim(state) != 3:
            return
        if not self._handles_ready.is_set():
            return
        self._sync_cosim_moment(state)
        self._ensure_step_command(state)
        to_apply = dict(self._owned_actuator_values)
        to_apply.update(self._actuators_for_timestep)
        if to_apply:
            self._last_resets = []
            self._apply_actuators(state, to_apply)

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

        self._sync_cosim_moment(state)
        self._ensure_step_command(state)
        if self._step_packet_emitted:
            return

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
            commands_applied=self._applied_commands(),
            applied_at_step_index=self._step_index if self._applied_commands() else None,
            completed_at_step_index=self._step_index,
            sim_time={"year": year, "month": month, "day": day, "hour": hour, "minute": minute},
            warmup=warmup,
            outputs=outputs,
            actuator_resets_acknowledged=list(self._last_resets),
            unresolved_bindings=list(self._binding_errors),
        )
        self._out_q.put(packet)
        self._step_packet_emitted = True
        self._step_index += 1

    def _on_after_hvac_managers(self, state) -> None:  # noqa: ANN001
        """Re-assert node setpoint overrides after the setpoint managers ran this timestep."""
        if not self._handles_ready.is_set() or not self._node_setpoint_roles:
            return
        for role_id, value in self._owned_actuator_values.items():
            if role_id not in self._node_setpoint_roles:
                continue
            self._override_node_setpoint(state, role_id, value)

    def _override_node_setpoint(self, state, role_id: str, value: float) -> None:  # noqa: ANN001
        """Set a node setpoint and shift its MixedAir followers by the same amount.

        Values read here are what the setpoint managers wrote this timestep, so the followers keep the
        manager's fan-heat offset from the reference node.
        """
        api = self._api
        handle = self._actuator_handles[role_id]
        manager_value = float(api.exchange.get_actuator_value(state, handle))
        delta = value - manager_value
        api.exchange.set_actuator_value(state, handle, value)
        for fh in self._follower_handles.get(role_id, []):
            follower_value = float(api.exchange.get_actuator_value(state, fh))
            api.exchange.set_actuator_value(state, fh, follower_value + delta)

    def _reset_followers(self, state, role_id: str) -> None:  # noqa: ANN001
        for fh in self._follower_handles.get(role_id, []):
            self._api.exchange.reset_actuator(state, fh)

    def _applied_commands(self) -> dict[str, float | None]:
        """Commands from this step's batch that reached a resolved actuator."""
        return {
            role_id: value
            for role_id, value in self._actuators_for_timestep.items()
            if role_id not in self.unresolved_actuators
        }

    def _init_handles(self, state) -> None:  # noqa: ANN001
        api = self._api
        for point in self.catalog:
            if point.binding_kind == "variable" and point.energyplus_variable:
                handle = api.exchange.get_variable_handle(
                    state, point.energyplus_variable, point.energyplus_key or "*"
                )
                if handle != -1:
                    self._var_handles[point.role_id] = handle
                if _is_fan_speed_from_flow(point):
                    max_handle = api.exchange.get_internal_variable_handle(
                        state, "Fan Maximum Mass Flow Rate", point.energyplus_key or ""
                    )
                    if max_handle != -1:
                        self._fan_max_flow_handles[point.role_id] = max_handle
                    else:
                        log.warning("no Fan Maximum Mass Flow Rate for %s", point.role_id)
                if _is_valve_from_node_flow(point):
                    max_handle = api.exchange.get_variable_handle(state, NODE_MAX_LIMIT_FLOW, point.energyplus_key or "*")
                    if max_handle != -1:
                        self._node_max_flow_handles[point.role_id] = max_handle
                    else:
                        log.warning("no %s for %s (advanced report variables off?)", NODE_MAX_LIMIT_FLOW, point.role_id)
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
                    if point.actuator_component == "System Node Setpoint":
                        self._node_setpoint_roles.add(point.role_id)
                        followers = []
                        for node in point.follower_setpoint_nodes or []:
                            fh = api.exchange.get_actuator_handle(
                                state, "System Node Setpoint", point.actuator_control, node
                            )
                            if fh != -1:
                                followers.append(fh)
                            else:
                                log.warning("missing follower setpoint node %s for %s", node, point.role_id)
                        self._follower_handles[point.role_id] = followers
                else:
                    self.unresolved_actuators.add(point.role_id)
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
                self._reset_followers(state, role_id)
                self._owned_actuators.discard(role_id)
                self._owned_actuator_values.pop(role_id, None)
                self._last_resets.append(role_id)
                continue
            magnitude = float(value)
            api.exchange.set_actuator_value(state, handle, magnitude)
            self._owned_actuators.add(role_id)
            self._owned_actuator_values[role_id] = magnitude

    def _release_all(self, state) -> None:  # noqa: ANN001
        api = self._api
        self._last_resets = []
        for role_id in list(self._owned_actuators):
            handle = self._actuator_handles.get(role_id)
            if handle is None or handle == -1:
                continue
            api.exchange.reset_actuator(state, handle)
            self._reset_followers(state, role_id)
            self._last_resets.append(role_id)
        self._owned_actuators.clear()
        self._owned_actuator_values.clear()

    def _read_outputs(self, state) -> list[PointValue]:  # noqa: ANN001
        api = self._api
        values: list[PointValue] = []
        derived_power: dict[str, float] = {}
        derived_plr: dict[str, float] = {}
        direct: dict[str, float] = {}
        # Synthetic points are derived from the direct ones (plant.total_kw sums the chiller, pump and tower powers),
        # so read every direct point first; the result keeps the catalog order.
        ordered = sorted(self.catalog, key=lambda p: p.binding_kind == "synthetic")
        for point in ordered:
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
                        if (
                            val is not None
                            and point.unit == "m³/s"
                            and point.energyplus_variable == "System Node Mass Flow Rate"
                        ):
                            if _is_volumetric_airflow_point(point):
                                val = val / AIR_DENSITY
                                transform_note = f"mass_flow_kg_s / {AIR_DENSITY} -> m³/s"
                            elif "chw" in point.role_id or "condenser" in point.role_id or "plant.chw" in point.role_id:
                                val = val / WATER_DENSITY
                                transform_note = f"mass_flow_kg_s / {WATER_DENSITY} -> m³/s"
                        elif (
                            val is not None
                            and _is_volumetric_airflow_point(point)
                            and point.energyplus_variable
                            == "System Node Standard Density Volume Flow Rate"
                        ):
                            transform_note = "standard_density_volume_flow_rate_m3_s"
                        if val is not None and _is_fan_speed_from_flow(point):
                            max_handle = self._fan_max_flow_handles.get(point.role_id)
                            max_flow = (
                                float(api.exchange.get_internal_variable_value(state, max_handle))
                                if max_handle is not None
                                else 0.0
                            )
                            if max_flow > 0:
                                val = max(0.0, min(1.0, val / max_flow))
                                transform_note = "fan air mass flow / fan maximum mass flow"
                            else:
                                val = None
                                quality = ValueQuality.unsupported
                                prov = ValueProvenance.missing
                                transform_note = "fan maximum mass flow unavailable"
                        if val is not None and _is_valve_from_node_flow(point):
                            limit_handle = self._node_max_flow_handles.get(point.role_id)
                            limit = (
                                float(api.exchange.get_variable_value(state, limit_handle))
                                if limit_handle is not None
                                else 0.0
                            )
                            if limit > 0:
                                val = 100.0 * max(0.0, min(1.0, val / limit))
                                transform_note = "100 x coil water flow / coil water inlet node maximum limit flow"
                            else:
                                val = None
                                quality = ValueQuality.unsupported
                                prov = ValueProvenance.missing
                                transform_note = "coil water inlet node maximum limit flow unavailable"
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
                        if val is not None:
                            direct[point.role_id] = val
                    except Exception:  # noqa: BLE001
                        val = None
                        quality = ValueQuality.invalid
                else:
                    quality = ValueQuality.missing
                    prov = ValueProvenance.missing
                if val is None and prov != ValueProvenance.missing:
                    quality = ValueQuality.missing
                    prov = ValueProvenance.missing
                if point.role_id.startswith("plant.hw_") and val is not None:
                    if not _plausible_hw_temp_c(val):
                        quality = ValueQuality.unsupported
                        prov = ValueProvenance.missing
                        transform_note = (
                            "plant loop inactive or node temperature unavailable in this run period"
                        )
                        val = None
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
                elif point.role_id.endswith(".cooling_loop"):
                    val, quality, transform_note = _zone_cooling_loop(direct, point.equipment_id or "")
                    prov = ValueProvenance.synthetic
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
        position = {id(p): k for k, p in enumerate(self.catalog)}
        order = [position[id(p)] for p in ordered]
        return [v for _, v in sorted(zip(order, values), key=lambda t: t[0])]

    def submit_actuators(self, values: dict[str, float | None]) -> None:
        self._pending_actuators.update(values)

    def _mark_ended(self, reason: str, failed: bool) -> None:
        if not self._run_ended.is_set():
            self._end_reason = reason
            self._end_failed = failed
            self._run_ended.set()

    @property
    def ended(self) -> tuple[bool, str | None, bool]:
        """(ended, reason, failed): whether the EnergyPlus run is over, why, and whether that was an error."""
        return self._run_ended.is_set(), self._end_reason, self._end_failed

    def _raise_if_ended(self) -> None:
        if self._run_ended.is_set() and self._out_q.empty():
            raise EngineEnded(self._end_reason or "EnergyPlus run ended")

    def step(
        self,
        actuators: dict[str, float | None] | None = None,
        *,
        request_command_id: str | None = None,
        timeout_s: float = 900,
        poll_s: float = 0.5,
    ) -> LiveStepPacket:
        # A run that has ended never answers again: say so at once instead of waiting out the timeout.
        self._raise_if_ended()
        merged = dict(self._pending_actuators)
        if actuators:
            merged.update(actuators)
        observation_id = str(uuid.uuid4())
        client_token = request_command_id or observation_id
        self._cmd_q.put(
            StepCommand(
                command_id=observation_id,
                actuators=merged,
                request_command_id=client_token,
            )
        )
        self._pending_actuators = {}
        waited = 0.0
        while True:
            try:
                item = self._out_q.get(timeout=poll_s)
                break
            except queue.Empty:
                waited += poll_s
                # The run ended while this step waited (fatal error after the step was queued, end of run period).
                self._raise_if_ended()
                if waited >= timeout_s:
                    raise TimeoutError(f"no EnergyPlus step result within {timeout_s:g} s") from None
        if isinstance(item, Exception):
            raise item
        return replace(item, request_command_id=client_token)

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