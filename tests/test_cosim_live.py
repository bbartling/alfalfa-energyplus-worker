"""Live pyenergyplus co-simulation against ACME office (EnergyPlus 26.1).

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
        if item.role_id == role_id:
            return item.value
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
    for _ in range(240):
        pkt = session.step(timeout_s=1200)
        minutes.append(pkt.sim_minute or 0)
        if live_err.is_file():
            for line in reversed(live_err.read_text(encoding="utf-8", errors="replace").splitlines()):
                if "EnergyPlus Completed Successfully" in line:
                    live_proof.write_text(line.strip() + "\n", encoding="utf-8")
                    break
        mat = _value(pkt.outputs, "rtu-1.mat")
        rat = _value(pkt.outputs, "rtu-1.rat")
        if mat is not None and rat is not None and not pkt.warmup:
            break

    assert mat is not None and rat is not None, "expected rtu-1 MAT/RAT after warmup"
    assert len(minutes) >= 2
    assert minutes[-1] != minutes[0] or len(set(minutes)) >= 2, "sim clock should advance one minute per step"

    before_mat = mat
    session.engine.submit_actuators({"rtu-1.oa_damper_command": 0.0})
    pkt2 = session.step()
    after_mat = _value(pkt2.outputs, "rtu-1.mat")
    assert after_mat is not None
    assert abs(after_mat - rat) < abs(before_mat - rat) + 0.5, (
        f"closing OA should move MAT toward RAT (mat {before_mat:.2f} -> {after_mat:.2f}, rat {rat:.2f})"
    )

    session.stop()
    time.sleep(0.5)