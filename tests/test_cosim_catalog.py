from pathlib import Path

from app.cosim.catalog import build_catalog
from app.cosim.schemas import ValueProvenance


def test_acme_catalog_maps_openfdd_roles():
    layout = __import__("json").loads(
        Path("models/layouts/acme_office_cz6a.json").read_text(encoding="utf-8")
    )
    points = build_catalog(layout)
    by_id = {p.role_id: p for p in points}
    assert by_id["rtu-1.oa_damper_command"].openfdd_role == "outdoor_air_intake_damper_position_command"
    assert by_id["rtu-1.mat"].energyplus_key == "rtu-1 PackagedVAV Mixed Air Outlet"
    assert by_id["rtu-1.fan_status"].default_provenance == ValueProvenance.synthetic