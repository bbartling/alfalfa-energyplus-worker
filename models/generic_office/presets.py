"""Building presets (layout + design pairs)."""

from __future__ import annotations

from pathlib import Path

MODELS = Path(__file__).resolve().parents[1]

PRESETS: dict[str, dict[str, str]] = {
    "acme_office_cz6a": {
        "title": "ACME building, 2-story office",
        "layout": str(MODELS / "layouts" / "acme_office_cz6a.json"),
        "design": str(MODELS / "generic_office" / "presets" / "acme_office_cz6a_design.json"),
    },
    "default_two_story_office": {
        "title": "Generic two-story Chicago office",
        "layout": str(MODELS / "layouts" / "default_two_story_office.json"),
        "design": str(MODELS / "generic_office" / "design_values.json"),
    },
}


def preset_paths(preset_id: str) -> tuple[Path, Path, str]:
    if preset_id not in PRESETS:
        raise KeyError(f"unknown preset {preset_id!r}; choices: {', '.join(PRESETS)}")
    meta = PRESETS[preset_id]
    return Path(meta["layout"]), Path(meta["design"]), meta["title"]