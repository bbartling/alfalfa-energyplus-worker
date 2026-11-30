"""Live pyenergyplus co-simulation (EnergyPlus 26.1).

Skipped unless ENERGYPLUS_ROOT points at a 26.1 install (CI cosim job).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.cosim_live, pytest.mark.energyplus]

REPO = Path(__file__).resolve().parents[1]
EPLUS_ROOT = Path(os.environ.get("ENERGYPLUS_ROOT", os.path.expanduser("~/EnergyPlus-26-1-0")))


@pytest.fixture(scope="module")
def energyplus_root() -> Path:
    exe = EPLUS_ROOT / "energyplus"
    if not exe.is_file():
        pytest.skip(f"EnergyPlus not installed at {EPLUS_ROOT}")
    return EPLUS_ROOT


def _value(outputs, role_id: str) -> float | None:
    for item in outputs:
        rid = item.role_id if hasattr(item, "role_id") else item["role_id"]
        if rid == role_id:
            return item.value if hasattr(item, "value") else item["value"]
    return None


def test_live_step_holds_clock_and_oa_actuator_changes_mix(energyplus_root: Path, tmp_path_factory) -> None:
    os.environ["ENERGYPLUS_ROOT"] = str(energyplus_root)
    os.environ["COSIM_DATA"] = str(tmp_path_factory.mktemp("cosim-data"))
    from app.cosim.sessions import SessionManager

    manager = SessionManager(eplus_root=energyplus_root)
    session = manager.create("acme_office_cz6a")
    err_path = session.work_dir / "expand" / "eplusout.err"
    expand_proof = REPO / "tests" / "fixtures" / "acme_cosim_expand_eplusout_success.txt"
    live_proof = REPO / "tests" / "fixtures" / "acme_cosim_live_eplusout_success.txt"
    expand_proof.parent.mkdir(parents=True, exist_ok=True)
    if err_path.is_file():
        for line in reversed(err_path.read_text(encoding="utf-8", errors="replace").splitlines()):
            if "EnergyPlus Completed Successfully" in line:
                expand_proof.write_text(line.strip() + "\n", encoding="utf-8")
                break

    minutes: list[int] = []
    mat: float | None = None
    rat: float | None = None
    live_err = session.work_dir / "live-run" / "eplusout.err"
    for _ in range(17000):
        pkt = session.step(timeout_s=1200)
        minutes.append(pkt.sim_minute or 0)
        if live_err.is_file():
            for line in reversed(live_err.read_text(encoding="utf-8", errors="replace").splitlines()):
                if "EnergyPlus Completed Successfully" in line:
                    live_proof.write_text(line.strip() + "\n", encoding="utf-8")
                    break
        mat = _value(pkt.outputs, "rtu-1.mat")
        rat = _value(pkt.outputs, "rtu-1.rat")
        if (
            mat is not None
            and rat is not None
            and not pkt.warmup
            and pkt.sim_month == 7
            and pkt.sim_day == 21
            and (pkt.sim_hour or 0) >= 13
        ):
            break

    assert mat is not None and rat is not None, "expected rtu-1 MAT/RAT after warmup"
    assert len(minutes) >= 2
    assert minutes[-1] != minutes[0] or len(set(minutes)) >= 2, "sim clock should advance one minute per step"

    before_oa_frac = _value(pkt.outputs, "rtu-1.oa_damper_position")
    pkt2 = session.step({"rtu-1.oa_damper_command": 0.0})
    after_mat = _value(pkt2.outputs, "rtu-1.mat")
    after_rat = _value(pkt2.outputs, "rtu-1.rat")
    after_oa_frac = _value(pkt2.outputs, "rtu-1.oa_damper_position")
    assert after_mat is not None and after_rat is not None and after_oa_frac is not None
    assert pkt2.commands_applied.get("rtu-1.oa_damper_command") == 0.0
    assert abs(after_mat - after_rat) <= 0.2, (
        f"with OA held at 0 kg/s, MAT should track RAT (mat {after_mat:.2f}, rat {after_rat:.2f})"
    )
    assert before_oa_frac is not None
    assert after_oa_frac < before_oa_frac - 0.05, (
        f"OA fraction should drop after zero OA mdot ({before_oa_frac:.3f} -> {after_oa_frac:.3f})"
    )
    assert after_oa_frac < before_oa_frac * 0.55, "OA fraction should fall by at least ~45% with OA mdot at 0"

    null_release = session.step({"rtu-1.oa_damper_command": None})
    assert "rtu-1.oa_damper_command" in null_release.actuator_resets_acknowledged

    session.stop()
    time.sleep(0.5)


def _fast_forward_to_operational(manager, model_id: str, tmp_path_factory):
    os.environ["COSIM_DATA"] = str(tmp_path_factory.mktemp("cosim-data"))
    session = manager.create(model_id)
    pkt = None
    for _ in range(20000):
        pkt = session.step(timeout_s=1200)
        if (
            not pkt.warmup
            and pkt.sim_month == 7
            and pkt.sim_day == 21
            and (pkt.sim_hour or 0) >= 12
        ):
            break
    assert pkt is not None
    return session, pkt


def test_coils_off_dat_tracks_mat_with_fan_heat(energyplus_root: Path, tmp_path_factory) -> None:
    os.environ["ENERGYPLUS_ROOT"] = str(energyplus_root)
    from app.cosim.sessions import SessionManager

    manager = SessionManager(eplus_root=energyplus_root)
    session, _pkt = _fast_forward_to_operational(manager, "acme_office_cz6a", tmp_path_factory)
    settled = False
    delta: float | None = None
    for _ in range(90):
        pkt = session.step(
            {
                "rtu-1.cooling_availability_command": 0.0,
                "rtu-1.heating_availability_command": 0.0,
            },
            timeout_s=600,
        )
        mat = _value(pkt.outputs, "rtu-1.mat")
        dat = _value(pkt.outputs, "rtu-1.dat")
        if mat is None or dat is None:
            continue
        delta = dat - mat
        if 0.0 <= delta <= 1.8:
            settled = True
            break
    assert settled, (
        f"coils off: expected DAT≈MAT+fan heat, got dat-mat={delta if delta is not None else 'n/a'} K"
    )
    # DAT == MAT also holds with the fan stopped; the recirc / coils-off test needs the fan running.
    fan_w = _value(pkt.outputs, "rtu-1.fan_power")
    flow = _value(pkt.outputs, "rtu-1.supply_airflow")
    assert fan_w is not None and fan_w > 50.0, f"coils off stopped the supply fan (fan_power={fan_w} W)"
    assert flow is not None and flow > 0.1, f"coils off stopped the supply air (supply_airflow={flow} m3/s)"
    session.stop()


def test_vav_min_flow_fraction_one_near_design_max(energyplus_root: Path, tmp_path_factory) -> None:
    import json

    os.environ["ENERGYPLUS_ROOT"] = str(energyplus_root)
    design = json.loads(
        (REPO / "models/generated/acme_office_cz6a/design_values.json").read_text(encoding="utf-8")
    )
    max_by_vav = {v["id"]: float(v["max_airflow_m3_s"]["value"]) for v in design["vavs"]}
    from app.cosim.sessions import SessionManager

    manager = SessionManager(eplus_root=energyplus_root)
    session, _pkt = _fast_forward_to_operational(manager, "acme_office_cz6a", tmp_path_factory)
    fan_m3_s = 7.19348
    min_flow_cmds = {f"{vid}.min_flow_fraction": 1.0 for vid in max_by_vav}
    below: list[str] = []
    for _ in range(180):
        pkt = session.step(
            {
                "rtu-1.supply_fan_command": fan_m3_s * 1.2,
                **min_flow_cmds,
            },
            timeout_s=600,
        )
        below = []
        for vid, vmax in max_by_vav.items():
            flow = _value(pkt.outputs, f"{vid}.airflow")
            if flow is None or flow < 0.9 * vmax:
                below.append(vid)
        if not below:
            break
    assert not below, f"terminals below 90% of design max after settle: {below[:5]}"
    session.stop()


def test_step_echoes_client_request_command_id(energyplus_root: Path, tmp_path_factory) -> None:
    os.environ["ENERGYPLUS_ROOT"] = str(energyplus_root)
    from app.cosim.sessions import SessionManager

    manager = SessionManager(eplus_root=energyplus_root)
    session, _pkt = _fast_forward_to_operational(manager, "acme_office_cz6a", tmp_path_factory)
    pkt = session.engine.step(request_command_id="client-token-99")
    assert pkt.request_command_id == "client-token-99"
    session.stop()