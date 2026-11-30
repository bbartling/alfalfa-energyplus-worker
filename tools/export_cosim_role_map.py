#!/usr/bin/env python3
"""Generate role_map.json (+ idf prep entries) for a co-sim model bundle."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools" / "cosim"))

from app.cosim.bundle import bundle_dir_for, load_bundle  # noqa: E402
from app.cosim.role_map import save_role_map  # noqa: E402
from generic_office_role_map import (  # noqa: E402
    build_idf_prep_entries,
    build_role_map_points,
    load_object_map,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_id", help="Bundle id under models/cosim_bundles/")
    args = parser.parse_args()
    bundle = load_bundle(args.model_id)
    if bundle.object_map_path is None:
        raise SystemExit("bundle.json must set energyplus_object_map")
    layout = json.loads(bundle.layout_path.read_text(encoding="utf-8"))
    object_map = load_object_map(bundle.object_map_path)
    points = build_role_map_points(layout, object_map)
    out = bundle_dir_for(args.model_id) / "role_map.json"
    save_role_map(points, out, model_id=bundle.model_id, topology_id=None)
    prep = bundle_dir_for(args.model_id) / "idf_prep.json"
    prep.write_text(
        json.dumps({"vav_min_flow_schedules": build_idf_prep_entries(points)}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(points)} points to {out}")


if __name__ == "__main__":
    main()