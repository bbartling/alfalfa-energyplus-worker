from app.cosim.bundle import load_bundle
from app.cosim.role_map import load_role_map


def test_acme_bundle_role_map_covers_all_vavs():
    bundle = load_bundle("acme_office_cz6a")
    points = load_role_map(bundle.role_map_path)
    by_id = {p.role_id: p for p in points}
    assert by_id["rtu-1.oa_damper_command"].actuator_component == "Outdoor Air Controller"
    assert by_id["rtu-1.mat"].energyplus_key == "rtu-1 PackagedVAV Mixed Air Outlet"
    vav_cmds = [p for p in points if p.writable and p.role_id.endswith(".min_flow_fraction")]
    assert len(vav_cmds) == 36
    assert all(p.idf_terminal_name for p in vav_cmds)
    assert "chilled_water" not in str(points)


def test_large_office_chw_bundle_has_plant_roles():
    bundle = load_bundle("ashrae901_large_office_chw")
    points = load_role_map(bundle.role_map_path)
    roles = {p.role_id for p in points}
    assert "plant.chw_supply_temp" in roles
    assert "plant.chw_supply_temp_sp" in roles
    assert any(r.endswith(".on_command") for r in roles)
    assert bundle.bundle_kind == "energyplus_example"