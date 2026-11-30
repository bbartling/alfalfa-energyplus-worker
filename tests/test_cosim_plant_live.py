"""Live pyenergyplus chilled-water plant co-simulation (ASHRAE 90.1 large office)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = [pytest.mark.cosim_live, pytest.mark.energyplus]

REPO = Path(__file__).resolve().parents[1]
EPLUS_ROOT = Path(os.environ.get("ENERGYPLUS_ROOT", os.path.expanduser("~/EnergyPlus-26-1-0")))
MODEL_ID = "ashrae901_large_office_chw"
CHILLER_1 = "coolsys1-chiller1"
CHILLER_2 = "coolsys1-chiller2"


@pytest.fixture(scope="module")
def energyplus_root() -> Path:
    exe = EPLUS_ROOT / "energyplus"
    if not exe.is_file():
        pytest.skip(f"EnergyPlus not installed at {EPLUS_ROOT}")
    return EPLUS_ROOT


def _value(outputs, role_id: str) -> float | None:
    for item in outputs:
        if item.role_id == role_id:
            return item.value
    return None


def test_live_chw_setpoint_and_chiller_staging(energyplus_root: Path, tmp_path_factory) -> None:
    os.environ["ENERGYPLUS_ROOT"] = str(energyplus_root)
    os.environ["COSIM_DATA"] = str(tmp_path_factory.mktemp("cosim-plant"))
    from app.cosim.sessions import SessionManager

    manager = SessionManager(eplus_root=energyplus_root)
    session = manager.create(MODEL_ID)

    chw: float | None = None
    load1 = load2 = None
    for _ in range(25000):
        pkt = session.step(timeout_s=1800)
        chw = _value(pkt.outputs, "plant.chw_supply_temp")
        load1 = _value(pkt.outputs, f"{CHILLER_1}.evaporator_load")
        load2 = _value(pkt.outputs, f"{CHILLER_2}.evaporator_load")
        if (
            chw is not None
            and not pkt.warmup
            and pkt.sim_month == 7
            and pkt.sim_day == 21
            and (pkt.sim_hour or 0) >= 13
        ):
            break

    assert chw is not None, "expected plant CHW supply temp after warmup"

    session.engine.submit_actuators({"plant.chw_supply_temp_sp": 9.0})
    after_sp = session.step(timeout_s=1800)
    assert after_sp.commands_applied.get("plant.chw_supply_temp_sp") == 9.0

    stepped_chw = chw
    for _ in range(30):
        pkt = session.step(timeout_s=1800)
        val = _value(pkt.outputs, "plant.chw_supply_temp")
        if val is not None:
            stepped_chw = val
        if val is not None and val >= chw + 0.15:
            break
    assert stepped_chw is not None and stepped_chw >= chw + 0.05, "CHW supply should rise after SP increase"

    before_plr_1 = _value(after_sp.outputs, f"{CHILLER_1}.part_load_ratio") or 0.0
    before_plr_2 = _value(after_sp.outputs, f"{CHILLER_2}.part_load_ratio") or 0.0
    session.engine.submit_actuators({f"{CHILLER_1}.on_command": 0.0})
    pkt_off = session.step(timeout_s=1800)
    after_plr_1 = _value(pkt_off.outputs, f"{CHILLER_1}.part_load_ratio") or 0.0
    after_plr_2 = _value(pkt_off.outputs, f"{CHILLER_2}.part_load_ratio") or 0.0
    assert pkt_off.commands_applied.get(f"{CHILLER_1}.on_command") == 0.0
    assert after_plr_1 <= before_plr_1 * 0.25 + 0.05, "chiller 1 PLR should fall when commanded off"
    if before_plr_2 > 0.1:
        assert after_plr_2 >= before_plr_2 * 0.5 or after_plr_2 > after_plr_1 + 0.05, (
            "staging should shift part-load toward remaining chiller when plant is loaded"
        )

    reset = session.step({f"{CHILLER_1}.on_command": None, "plant.chw_supply_temp_sp": None})
    assert f"{CHILLER_1}.on_command" in reset.actuator_resets_acknowledged
    assert "plant.chw_supply_temp_sp" in reset.actuator_resets_acknowledged
    session.stop()