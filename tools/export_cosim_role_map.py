#!/usr/bin/env python3
"""Generate models/cosim_bundles/<model_id>/role_map.json from layout + topology."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.cosim.bundle import bundle_dir_for, load_bundle
from app.cosim.role_map import save_role_map
from app.cosim.topology import build_role_map_points


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_id", help="Bundle id under models/cosim_bundles/")
    args = parser.parse_args()
    bundle = load_bundle(args.model_id)
    layout = json.loads(bundle.layout_path.read_text(encoding="utf-8"))
    points = build_role_map_points(layout, topology_id=bundle.topology_id)
    out = bundle_dir_for(args.model_id) / "role_map.json"
    save_role_map(points, out, model_id=bundle.model_id, topology_id=bundle.topology_id)
    print(f"Wrote {len(points)} points to {out}")


if __name__ == "__main__":
    main()