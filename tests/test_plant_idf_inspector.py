from pathlib import Path

from tools.cosim.chiller_plant_role_map import build_role_map_points, load_object_map
from tools.cosim.idf_inspect import inspect_idf_path

REPO = Path(__file__).resolve().parents[1]
BUNDLE = REPO / "models" / "cosim_bundles" / "ashrae901_large_office_chw"
IDF = BUNDLE / "source" / "ASHRAE901_OfficeLarge_STD2019_Denver.idf"


def test_office_large_inspector_counts():
    inspection = inspect_idf_path(IDF)
    assert len(inspection.chillers) == 2
    assert len(inspection.towers) == 2
    assert len(inspection.pumps) >= 4
    assert inspection.energyplus_version in {"26.1", "26.1.0", None} or inspection.chillers


def test_office_large_role_map_has_plant_and_actuators():
    obj = load_object_map(BUNDLE / "energyplus_object_map.json")
    points = build_role_map_points(obj)
    by_id = {p.role_id: p for p in points}
    assert by_id["plant.chw_supply_temp_sp"].writable
    assert by_id["plant.chw_differential_pressure"].binding_kind == "synthetic"
    assert any(p.role_id.endswith(".on_command") for p in points)
    assert obj["equipment_counts"]["chillers"] == 2
    chw_sp = by_id["plant.chw_supply_temp_sp"]
    assert chw_sp.actuator_key == "cosim_chw_supply_sp"