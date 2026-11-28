"""Zone footprints and BuildingSurface:Detailed geometry."""

from __future__ import annotations

from dataclasses import dataclass

from .idf_writer import IdfDocument, IdfObject
from .layout import BuildingSpec, Layout, PerimeterLabel, VavSpec


@dataclass(frozen=True)
class Rect2D:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def depth(self) -> float:
        return self.y1 - self.y0

    @property
    def area_m2(self) -> float:
        return self.width * self.depth


def perimeter_depth(building: BuildingSpec) -> float:
    """Strip depth for core/perimeter split (~15 ft default, capped by footprint)."""
    target = 4.5
    return min(
        target,
        building.footprint_length_m * 0.2,
        building.footprint_width_m * 0.2,
    )


def zone_rectangles(building: BuildingSpec) -> dict[PerimeterLabel, Rect2D]:
    """Five-zone core-and-perimeter layout on the ground footprint."""
    length = building.footprint_length_m
    width = building.footprint_width_m
    p = perimeter_depth(building)
    if 2 * p >= length or 2 * p >= width:
        p = min(length, width) * 0.15
    core = Rect2D(p, p, length - p, width - p)
    return {
        "core": core,
        "south": Rect2D(0, 0, length, p),
        "north": Rect2D(0, width - p, length, width),
        "west": Rect2D(0, p, p, width - p),
        "east": Rect2D(length - p, p, length, width - p),
    }


def zone_for_vav(vav: VavSpec, rects: dict[PerimeterLabel, Rect2D], peers: list[VavSpec]) -> Rect2D:
    label = vav.perimeter or _perimeter_from_zone_name(vav.zone)
    base = rects[label]
    siblings = sorted(
        [p for p in peers if p.floor == vav.floor and (p.perimeter or _perimeter_from_zone_name(p.zone)) == label],
        key=lambda p: p.id,
    )
    if len(siblings) <= 1:
        return base
    index = siblings.index(vav)
    return _subdivide_rect(base, label, index, len(siblings))


def _subdivide_rect(rect: Rect2D, label: PerimeterLabel, index: int, count: int) -> Rect2D:
    if label in ("north", "south"):
        step = rect.width / count
        x0 = rect.x0 + index * step
        return Rect2D(x0, rect.y0, x0 + step, rect.y1)
    if label in ("east", "west"):
        step = rect.depth / count
        y0 = rect.y0 + index * step
        return Rect2D(rect.x0, y0, rect.x1, y0 + step)
    # core: up to 4 tiles in a 2×N strip
    cols = 2 if count > 2 else count
    rows = (count + cols - 1) // cols
    col = index % cols
    row = index // cols
    step_x = rect.width / cols
    step_y = rect.depth / rows
    return Rect2D(rect.x0 + col * step_x, rect.y0 + row * step_y, rect.x0 + (col + 1) * step_x, rect.y0 + (row + 1) * step_y)


def _perimeter_from_zone_name(zone: str) -> PerimeterLabel:
    parts = zone.split("-")
    for label in ("north", "east", "south", "west", "core"):
        if label in parts:
            return label  # type: ignore[return-value]
    return "core"


def zone_volume_ft3(rect: Rect2D, height_m: float) -> float:
    area_m2 = rect.area_m2
    return area_m2 * height_m * 35.3147


def add_geometry(doc: IdfDocument, layout: Layout, design: dict) -> None:
    """Emit zones, surfaces, and internal gains placeholders."""
    building = layout.building
    rects = zone_rectangles(building)
    story_height = building.floor_to_floor_m * float(design.get("story_height_fraction", 0.88))
    wall_height = story_height
    vavs = layout.all_vavs()
    all_vavs = vavs
    floor_mult = design.get("lighting_w_per_m2", 10.8)
    equip_mult = design.get("equipment_w_per_m2", 10.8)
    people_per_m2 = design.get("people_per_m2", 0.05)
    people_per_zone = design.get("floor_area_per_person_m2")

    if design.get("envelope_preset") == "acme_901_cz6a":
        doc.extend(_acme_envelope_materials(design))
    else:
        doc.extend(_envelope_materials(design))

    for vav in vavs:
        rect = zone_for_vav(vav, rects, all_vavs)
        z_elev = (vav.floor - 1) * building.floor_to_floor_m
        zone_name = vav.zone
        volume = max(rect.area_m2 * wall_height, 1.0)
        doc.add(
            IdfObject(
                "Zone",
                [
                    zone_name,
                    0,
                    0,
                    0,
                    z_elev,
                    1,
                    1,
                    wall_height,
                    volume,
                ],
            )
        )
        footprint = Rect2D(0, 0, building.footprint_length_m, building.footprint_width_m)
        doc.extend(
            _zone_surfaces(
                zone_name,
                rect,
                z_elev,
                wall_height,
                design,
                footprint,
            )
        )
        area = rect.area_m2
        doc.add(
            IdfObject(
                "Lights",
                [
                    f"{zone_name} Lights",
                    zone_name,
                    f"{zone_name} Lights Schedule",
                    "Watts/Area",
                    "",
                    floor_mult,
                    "",
                    0,
                    0.2,
                    0.4,
                    0,
                    f"{zone_name} Lights",
                ],
            )
        )
        doc.add(
            IdfObject(
                "ElectricEquipment",
                [
                    f"{zone_name} Equipment",
                    zone_name,
                    f"{zone_name} Equipment Schedule",
                    "Watts/Area",
                    "",
                    equip_mult,
                    "",
                    0,
                    0.3,
                    0.2,
                ],
            )
        )
        if people_per_zone:
            people_def = ("People", area / people_per_zone)
        else:
            people_def = ("People", people_per_m2 * area)
        doc.add(
            IdfObject(
                "People",
                [
                    f"{zone_name} People",
                    zone_name,
                    f"{zone_name} Occupancy Schedule",
                    people_def[0],
                    people_def[1],
                    "",
                    "",
                    0.3,
                    "",
                    "Activity Schedule",
                ],
            )
        )


def _acme_envelope_materials(design: dict) -> list[IdfObject]:
    """ASHRAE 90.1-2007 CZ6A-style steel-framed wall + R-30ci roof (starter-derived, generic names)."""
    u_glass = design.get("glazing_u_value_w_m2k", 1.82)
    shgc = design.get("glazing_shgc", 0.35)
    vt = design.get("glazing_vt", 0.6)
    return [
        IdfObject("Material", ["Masonry Veneer", "MediumRough", 0.1016, 0.89, 1920, 790, 0.9, 0.7, 0.7]),
        IdfObject("Material", ["XPS CI", "MediumSmooth", 0.0508, 0.029, 29, 1210, 0.9, 0.7, 0.7]),
        IdfObject("Material", ["Fiberglass Batt R13", "MediumRough", 0.089, 0.043, 12, 840, 0.9, 0.7, 0.7]),
        IdfObject("Material", ["Gypsum Board", "MediumSmooth", 0.0159, 0.16, 800, 1090, 0.9, 0.7, 0.7]),
        IdfObject("Material", ["Roof Membrane", "VeryRough", 0.0095, 0.16, 1120, 1460, 0.9, 0.7, 0.7]),
        IdfObject("Material", ["Polyiso Roof R30", "MediumSmooth", 0.1524, 0.025, 32, 920, 0.9, 0.7, 0.7]),
        IdfObject("Material", ["Concrete Slab", "MediumRough", 0.1524, 1.31, 2240, 836.8, 0.9, 0.7, 0.7]),
        IdfObject(
            "Construction",
            ["Ext Wall", "Masonry Veneer", "XPS CI", "Fiberglass Batt R13", "Gypsum Board"],
        ),
        IdfObject("Construction", ["Ext Roof", "Roof Membrane", "Polyiso Roof R30", "Concrete Slab"]),
        IdfObject("Construction", ["Ext Floor", "XPS CI", "Concrete Slab"]),
        IdfObject("Construction", ["Int Partition", "Gypsum Board", "Gypsum Board"]),
        IdfObject("WindowMaterial:SimpleGlazingSystem", ["LowE Argon Glazing", u_glass, shgc, vt]),
        IdfObject("Construction", ["Window", "LowE Argon Glazing"]),
    ]


def _envelope_materials(design: dict) -> list[IdfObject]:
    # Reserved for future conductivity tuning from design u-values.
    _ = (design.get("wall_u_value"), design.get("roof_u_value"), design.get("floor_u_value"))
    return [
        IdfObject(
            "Material",
            ["Wall Insulation", "MediumRough", 0.1016, 0.16, 1200, 800, 0.9, 0.7, 0.7],
        ),
        IdfObject("Material", ["Wall Gypsum", "Smooth", 0.015875, 0.16, 800, 1090, 0.9, 0.7, 0.7]),
        IdfObject(
            "Construction",
            ["Ext Wall", "Wall Gypsum", "Wall Insulation", "Wall Gypsum"],
        ),
        IdfObject(
            "Construction",
            ["Ext Roof", "Wall Insulation"],
        ),
        IdfObject(
            "Construction",
            ["Ext Floor", "Wall Insulation"],
        ),
        IdfObject(
            "Construction",
            ["Int Partition", "Wall Gypsum", "Wall Gypsum"],
        ),
        IdfObject(
            "WindowMaterial:SimpleGlazingSystem",
            [
                "Simple Glazing",
                2.7,
                0.6,
            ],
        ),
        IdfObject("Construction", ["Window", "Simple Glazing"]),
        # Store target U-factors in comments via unused Global vars in design dict consumer
    ]


def _wall_boundary(zone: str, wall_tag: str, footprint: Rect2D) -> tuple[str, str]:
    """Return (outside_boundary, construction) for a zone wall."""
    perim = _perimeter_from_zone_name(zone)
    if perim == "north" and wall_tag == "Wall-N":
        return "Outdoors", "Ext Wall"
    if perim == "south" and wall_tag == "Wall-S":
        return "Outdoors", "Ext Wall"
    if perim == "east" and wall_tag == "Wall-E":
        return "Outdoors", "Ext Wall"
    if perim == "west" and wall_tag == "Wall-W":
        return "Outdoors", "Ext Wall"
    if wall_tag in ("Wall-N", "Wall-S", "Wall-E", "Wall-W"):
        return "Adiabatic", "Int Partition"
    return "Adiabatic", "Int Partition"


def _zone_surfaces(
    zone: str,
    rect: Rect2D,
    z_base: float,
    height: float,
    design: dict,
    footprint: Rect2D,
) -> list[IdfObject]:
    wwr = float(design.get("window_wall_ratio", 0.35))
    objs: list[IdfObject] = []
    faces = [
        ("Floor", "Ground", (rect.x0, rect.y0, rect.x1, rect.y1), "Ext Floor", z_base),
        ("Roof", "Outdoors", (rect.x0, rect.y0, rect.x1, rect.y1), "Ext Roof", z_base),
        ("Wall-N", "Wall-N", (rect.x0, rect.y1, rect.x1, rect.y1), "Ext Wall", z_base, True),
        ("Wall-S", "Wall-S", (rect.x0, rect.y0, rect.x1, rect.y0), "Ext Wall", z_base, True),
        ("Wall-E", "Wall-E", (rect.x1, rect.y0, rect.x1, rect.y1), "Ext Wall", z_base, True),
        ("Wall-W", "Wall-W", (rect.x0, rect.y0, rect.x0, rect.y1), "Ext Wall", z_base, True),
    ]
    for spec in faces:
        wall_tag, _, geom, _default_construction = spec[0], spec[1], spec[2], spec[3]
        z0 = spec[4] if len(spec) > 4 else z_base
        is_wall = len(spec) > 5 and spec[5]
        if wall_tag == "Floor":
            xy = [(geom[0], geom[1]), (geom[2], geom[1]), (geom[2], geom[3]), (geom[0], geom[3])]
            sur = _detailed_surface(zone, f"{zone} {wall_tag}", "Ground", xy, z0, 0, "Ext Floor")
        elif wall_tag == "Roof":
            xy = [(geom[0], geom[1]), (geom[2], geom[1]), (geom[2], geom[3]), (geom[0], geom[3])]
            sur = _detailed_surface(zone, f"{zone} {wall_tag}", "Outdoors", xy, z0, height, "Ext Roof")
        else:
            x0, y0, x1, y1 = geom
            boundary, construction = _wall_boundary(zone, wall_tag, footprint)
            sur = _wall_surface(zone, f"{zone} {wall_tag}", boundary, x0, y0, x1, y1, z0, height, construction)
            wall_len = abs(x1 - x0) if wall_tag in ("Wall-N", "Wall-S") else abs(y1 - y0)
        objs.append(sur)
        if is_wall and boundary == "Outdoors" and wwr > 0:
            objs.append(
                _window_on_wall(
                    f"{zone} {wall_tag} Win",
                    zone,
                    f"{zone} {wall_tag}",
                    wall_tag,
                    z0,
                    height,
                    wwr,
                    wall_len,
                    x0,
                    y0,
                    x1,
                    y1,
                )
            )
    return objs


def _wall_surface(
    zone: str,
    name: str,
    boundary: str,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    z_base: float,
    height: float,
    construction: str,
) -> IdfObject:
    z_top = z_base + height
    verts = [(x0, y0, z_base), (x1, y1, z_base), (x1, y1, z_top), (x0, y0, z_top)]
    sun = "SunExposed" if boundary == "Outdoors" else "NoSun"
    wind = "WindExposed" if boundary == "Outdoors" else ""
    fields: list[str | float | int | None] = [
        name,
        "Wall",
        construction,
        zone,
        "",
        boundary,
        "",
        sun,
        wind,
        0.5 if boundary == "Outdoors" else 0,
        len(verts),
    ]
    for x, y, z in verts:
        fields.extend([x, y, z])
    return IdfObject("BuildingSurface:Detailed", fields)


def _detailed_surface(
    zone: str,
    name: str,
    boundary: str,
    xy: list[tuple[float, float]],
    z_base: float,
    height: float,
    construction: str,
) -> IdfObject:
    z_top = z_base + height
    if name.endswith("Floor"):
        verts = [(x, y, z_base) for x, y in xy]
    elif name.endswith("Roof"):
        verts = [(x, y, z_top) for x, y in xy]
    else:
        # wall: extrude two corners
        x0, y0 = xy[0]
        x1, y1 = xy[1]
        verts = [(x0, y0, z_base), (x1, y1, z_base), (x1, y1, z_top), (x0, y0, z_top)]
    surface_type = "Wall" if "Wall" in name else ("Roof" if "Roof" in name else "Floor")
    sun = "SunExposed" if boundary == "Outdoors" else "NoSun"
    wind = "WindExposed" if boundary == "Outdoors" else ""
    fields: list[str | float | int | None] = [
        name,
        surface_type,
        construction,
        zone,
        "",
        boundary,
        "",
        sun,
        wind,
        0.5 if boundary == "Outdoors" else 0,
        len(verts),
    ]
    for x, y, z in verts:
        fields.extend([x, y, z])
    return IdfObject("BuildingSurface:Detailed", fields)


def _window_on_wall(
    name: str,
    zone: str,
    wall: str,
    wall_tag: str,
    z_base: float,
    height: float,
    wwr: float,
    wall_len: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> IdfObject:
    sill = z_base + height * 0.25
    head = z_base + height * 0.85
    win_span = min(wall_len * 0.85, wall_len * (wwr**0.5))
    if "Wall-N" in wall_tag:
        mid_x = (x0 + x1) / 2
        wx0 = mid_x - win_span / 2
        verts = [(wx0, y1, sill), (wx0 + win_span, y1, sill), (wx0 + win_span, y1, head), (wx0, y1, head)]
    elif "Wall-S" in wall_tag:
        mid_x = (x0 + x1) / 2
        wx0 = mid_x - win_span / 2
        verts = [(wx0, y0, sill), (wx0 + win_span, y0, sill), (wx0 + win_span, y0, head), (wx0, y0, head)]
    elif "Wall-E" in wall_tag:
        mid_y = (y0 + y1) / 2
        wy0 = mid_y - win_span / 2
        verts = [(x1, wy0, sill), (x1, wy0 + win_span, sill), (x1, wy0 + win_span, head), (x1, wy0, head)]
    else:
        mid_y = (y0 + y1) / 2
        wy0 = mid_y - win_span / 2
        verts = [(x0, wy0, sill), (x0, wy0 + win_span, sill), (x0, wy0 + win_span, head), (x0, wy0, head)]
    fields: list[str | float | int | None] = [
        name,
        "Window",
        "Window",
        wall,
        "",
        0.5,
        "",
        1,
        len(verts),
    ]
    for x, y, z in verts:
        fields.extend([x, y, z])
    return IdfObject("FenestrationSurface:Detailed", fields)