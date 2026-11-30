#!/usr/bin/env python3
"""Inspect an EnergyPlus IDF and generate plant bundle maps (object_map + role_map)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools" / "cosim"))

from app.cosim.bundle import bundle_dir_for  # noqa: E402
from app.cosim.role_map import save_role_map  # noqa: E402
from chiller_plant_role_map import build_role_map_points  # noqa: E402
from idf_inspect import build_energyplus_object_map, inspect_idf_path, write_object_map  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_id", help="Bundle id under models/cosim_bundles/")
    parser.add_argument(
        "idf_path",
        type=Path,
        help="Source IDF (typically EnergyPlus ExampleFiles/*.idf)",
    )
    parser.add_argument(
        "--copy-idf",
        action="store_true",
        help="Copy IDF into bundle source/ (if not already present)",
    )
    parser.add_argument(
        "--example-name",
        default=None,
        help="EnergyPlus example filename for source metadata",
    )
    args = parser.parse_args()

    bundle_dir = bundle_dir_for(args.model_id)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    src_dir = bundle_dir / "source"
    src_dir.mkdir(exist_ok=True)
    dest_idf = src_dir / args.idf_path.name
    if args.copy_idf or not dest_idf.is_file():
        shutil.copy2(args.idf_path, dest_idf)

    inspection = inspect_idf_path(dest_idf if dest_idf.is_file() else args.idf_path)
    source_meta = {
        "energyplus_example": args.example_name or args.idf_path.name,
        "energyplus_version_shipped": inspection.energyplus_version,
        "license": "EnergyPlus BSD-3-Clause",
        "idf_in_bundle": f"source/{dest_idf.name}",
    }
    object_map = build_energyplus_object_map(inspection, source_meta=source_meta)
    obj_path = bundle_dir / "energyplus_object_map.json"
    write_object_map(obj_path, object_map)

    points = build_role_map_points(object_map)
    role_path = bundle_dir / "role_map.json"
    save_role_map(points, role_path, model_id=args.model_id)

    manifest_path = bundle_dir / "bundle.json"
    if not manifest_path.is_file():
        manifest = {
            "model_id": args.model_id,
            "bundle_kind": "energyplus_example",
            "idf": f"source/{dest_idf.name}",
            "role_map": "role_map.json",
            "energyplus_object_map": "energyplus_object_map.json",
            "energyplus_version": inspection.energyplus_version or "26.1",
            "timesteps_per_hour": 60,
            "weather": {"kind": "denver_intl_tmy3"},
            "run_period": {"begin_month": 7, "begin_day": 21},
            "required_binding_roles": [
                "plant.chw_supply_temp_sp",
                "chiller-1.on_command",
            ],
            "capabilities_overlay": {
                "synthetic_outputs": [
                    "plant.chw_differential_pressure",
                    "plant.total_kw",
                    "plant.total_tons",
                ],
                "unsupported_certification": [
                    "chw_differential_pressure",
                    "tower_approach_from_sp",
                ],
            },
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "object_map": str(obj_path),
                "role_map_points": len(points),
                "equipment_counts": object_map.get("equipment_counts"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()