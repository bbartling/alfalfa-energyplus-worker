from pathlib import Path

from app.cosim.bundle import load_bundle
from app.cosim.role_map import load_role_map
from app.cosim.schemas import ValueProvenance


def test_acme_role_map_maps_openfdd_roles():
    bundle = load_bundle("acme_office_cz6a")
    points = load_role_map(bundle.role_map_path)
    by_id = {p.role_id: p for p in points}
    assert by_id["rtu-1.oa_damper_command"].openfdd_role == "outdoor_air_intake_damper_position_command"
    assert by_id["rtu-1.mat"].energyplus_key == "rtu-1 PackagedVAV Mixed Air Outlet"
    assert by_id["rtu-1.fan_status"].binding_kind == "synthetic"
    vav_cmds = [p for p in points if p.writable and p.role_id.endswith(".min_flow_fraction")]
    assert len(vav_cmds) == 36
    assert vav_cmds[0].actuator_component == "Schedule:Constant"
    assert "volumetric" not in (vav_cmds[0].notes or "").lower() or "not" in (vav_cmds[0].notes or "").lower()