"""Synthetic outputs are derived after the direct outputs they sum, whatever the catalog order (no EnergyPlus)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.cosim.engine import CosimEngine
from app.cosim.schemas import IoPoint


def _engine(catalog: list[IoPoint], readings: dict[str, float]) -> CosimEngine:
    eng = CosimEngine(energyplus_root=Path("."), catalog=catalog)
    handles = {p.role_id: k + 1 for k, p in enumerate(catalog) if p.binding_kind == "variable"}
    by_handle = {h: readings[r] for r, h in handles.items()}
    eng._var_handles = handles
    eng._api = SimpleNamespace(exchange=SimpleNamespace(get_variable_value=lambda _s, h: by_handle[h]))
    return eng


def test_plant_total_kw_listed_before_its_inputs_still_sums_them() -> None:
    catalog = [
        IoPoint(role_id="plant.total_kw", unit="kW", binding_kind="synthetic"),
        IoPoint(role_id="plant.total_tons", unit="ton", binding_kind="synthetic"),
        IoPoint(role_id="chiller1.electric_power", unit="W", energyplus_variable="Chiller Electricity Rate"),
        IoPoint(role_id="pump1.electric_power", unit="W", energyplus_variable="Pump Electricity Rate"),
        IoPoint(role_id="tower1.fan_power", unit="W", equipment_id="tower1", energyplus_variable="Cooling Tower Fan Electricity Rate"),
        IoPoint(role_id="chiller1.evaporator_load", unit="W", energyplus_variable="Chiller Evaporator Cooling Rate"),
    ]
    eng = _engine(
        catalog,
        {
            "chiller1.electric_power": 95_000.0,
            "pump1.electric_power": 3_000.0,
            "tower1.fan_power": 14_000.0,
            "chiller1.evaporator_load": 351_685.0,
        },
    )
    out = eng._read_outputs(state=None)
    assert [v.role_id for v in out] == [p.role_id for p in catalog]
    by = {v.role_id: v for v in out}
    assert by["plant.total_kw"].value == 112.0
    assert by["plant.total_kw"].quality.value == "valid"
    assert by["plant.total_tons"].value is not None and abs(by["plant.total_tons"].value - 100.0) < 0.1
