"""Zone points a Guideline 36 zone request generator needs on the generic office bundle (no EnergyPlus).

Cooling requests compare the zone temperature with the zone's cooling setpoint and look at the zone cooling loop. The
office model has no loop signal, so the worker derives one from the box damper while the zone needs cooling.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.cosim.bundle import load_bundle
from app.cosim.engine import _zone_cooling_loop
from app.cosim.role_map import load_role_map
from app.cosim.schemas import ValueQuality

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "cosim"))


def test_every_acme_box_has_cooling_setpoint_load_and_loop():
    points = {p.role_id: p for p in load_role_map(load_bundle("acme_office_cz6a").role_map_path)}
    vavs = sorted({p.equipment_id for p in points.values() if p.role_id.endswith(".damper_position")})
    assert len(vavs) == 36
    for v in vavs:
        sp = points[f"{v}.cooling_setpoint"]
        assert (sp.openfdd_role, sp.energyplus_variable, sp.writable) == (
            "zone_air_temperature_setpoint",
            "Zone Thermostat Cooling Setpoint Temperature",
            False,
        )
        assert sp.energyplus_key == points[f"{v}.zone_temp"].energyplus_key
        load = points[f"{v}.cooling_load"]
        assert load.energyplus_variable == "Zone Predicted Sensible Load to Cooling Setpoint Heat Transfer Rate"
        assert load.openfdd_role is None
        assert points[f"{v}.damper_position"].energyplus_variable == "Zone Air Terminal VAV Damper Position"
        loop = points[f"{v}.cooling_loop"]
        assert (loop.openfdd_role, loop.binding_kind, loop.unit) == ("zone_cooling_loop_output", "synthetic", "%")


def test_zone_cooling_loop_follows_the_damper_only_while_cooling_is_needed():
    v = "vav-1"
    assert _zone_cooling_loop({f"{v}.damper_position": 1.0, f"{v}.cooling_load": -1500.0}, v)[:2] == (100.0, ValueQuality.valid)
    assert _zone_cooling_loop({f"{v}.damper_position": 0.3, f"{v}.cooling_load": -10.0}, v)[0] == 30.0
    assert _zone_cooling_loop({f"{v}.damper_position": 1.0, f"{v}.cooling_load": 200.0}, v)[0] == 0.0
    assert _zone_cooling_loop({f"{v}.damper_position": 1.2, f"{v}.cooling_load": -1.0}, v)[0] == 100.0
    val, quality, _ = _zone_cooling_loop({f"{v}.cooling_load": -1.0}, v)
    assert val is None and quality == ValueQuality.unsupported


def test_role_map_generators_use_energyplus_26_pump_power_name():
    for name in ("generic_office_role_map.py", "chiller_plant_role_map.py"):
        src = (ROOT / "tools" / "cosim" / name).read_text(encoding="utf-8")
        assert '"Pump Electric Power"' not in src, name
        assert '"Pump Electricity Rate"' in src, name
    bundle = json.loads(load_bundle("acme_office_cz6a").role_map_path.read_text(encoding="utf-8"))
    pump = next(p for p in bundle["points"] if p["role_id"] == "plant.pump_power")
    assert pump["energyplus_variable"] == "Pump Electricity Rate"
