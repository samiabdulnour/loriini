"""The house styles the context and site sheets are drawn in.

Each theme is checked by what it changes on the drawing -- which colours
the zoning takes, whether the streets are white strips or centre lines,
which marks stand for the sun -- against the same tiny bundles the drawing
tests use, so the content is known to be the same and only the hand differs.
"""

from __future__ import annotations

import math
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import cast

import pytest

from sun_study.archicad.site_analysis import (
    CREDIT_MM,
    Drawing,
    Frame,
    Line,
    _aerial,
    _buffered,
    _clipped,
    _cut_under,
    _despiked,
    _loops,
    _strips,
    context_drawing,
    frame_for,
    site_drawing,
)
from sun_study.site import curate, marks, osm, theme
from sun_study.site.geo import point_in_ring, ring_area
from sun_study.site.imagery import Aerial, Tile, toned
from sun_study.site.pipeline import ContextBundle
from tests.unit.test_site_analysis import (
    KOGARAH,
    LAT,
    LON,
    collection,
    context_bundle,
    polygon,
    site_bundle,
    square,
)


def frame() -> Frame:
    return frame_for(KOGARAH, site_centre=(LON, LAT), anchor="site")


def pixel(path: str, xy: tuple[int, int]) -> tuple[int, int, int]:
    from PIL import Image

    with Image.open(path) as opened:
        return cast(tuple[int, int, int], opened.convert("RGB").getpixel(xy))


# -- the data ----------------------------------------------------------------------


def test_every_theme_has_the_whole_legend_in_colours_the_add_on_can_take() -> None:
    ids = {c.id for c in curate.CATEGORIES}
    for t in theme.THEMES:
        assert {c.id for c in t.categories} == ids, t.id
        for cat in t.categories:
            for colour in (cat.fill, cat.stroke, cat.texture_colour, cat.figure):
                if colour is not None:
                    assert len(colour) == 7 and colour.startswith("#"), (t.id, cat.id, colour)
            assert 0.0 < cat.opacity <= 1.0
        for ink in (t.ink, t.street_ink, t.site, t.road, t.rail, t.walk5, t.walk10, t.heritage):
            curate.rgb(ink)


def test_themes_resolve_by_id_and_by_their_former_names() -> None:
    assert theme.theme("Kingfisher").id == "kingfisher"
    assert theme.theme("conure").id == "canary"
    assert theme.theme("flamingo-2").id == "kingfisher"
    assert not theme.is_theme("office") and not theme.is_site_theme("office"), "gone (D152)"
    assert theme.theme("office").id == "flamingo" and theme.site_theme("oatley").id == "heron"
    assert theme.theme(None).id == theme.DEFAULT_THEME == "flamingo"
    assert theme.theme("no such bird").id == "flamingo"
    assert theme.site_theme("dove").id == "heron"
    assert theme.site_theme("kookaburra").id == "kingfisher"
    assert theme.site_theme(None).id == theme.DEFAULT_SITE_THEME == "heron"
    assert theme.theme_ids() == ("flamingo", "kingfisher", "heron", "canary")
    assert theme.site_theme_ids() == ("heron", "kingfisher", "flamingo", "canary")


def test_a_tint_on_paper_is_the_colour_laid_over_white() -> None:
    assert theme.blend("#000000", "#ffffff", 0.5) == "#808080"
    assert theme.blend("#e8705a", "#ffffff", 1.0) == "#e8705a"
    r2 = theme.theme("flamingo").category("r2")
    assert r2.opacity == pytest.approx(0.22) and r2.on_paper() == "#fcefeb"
    assert theme.theme("kingfisher").category("r2").on_paper() == "#fbf4c9", "opacity 1 is itself"


def test_the_lep_colours_are_keyed_by_zone_code() -> None:
    assert theme.zone_fill("R3") == "#ff776e"
    assert theme.zone_fill("r3 medium density") == "#ff776e"
    assert theme.zone_fill("ZZ9") == "#d9d9d9", "an unknown code still shows"


def test_each_site_theme_draws_on_a_context_theme() -> None:
    for st in theme.SITE_THEMES:
        assert theme.theme(st.base).id == st.base, st.id


# -- the context sheet ----------------------------------------------------------


def test_flamingo_sits_on_paper_with_white_streets_and_textured_tints() -> None:
    drawing = context_drawing(context_bundle(), frame(), theme="flamingo")
    assert not drawing.figures, "no photograph under a paper theme"
    r3 = next(f for f in drawing.fills if f.element_id.endswith("(R3)"))
    assert r3.colour == theme.theme("flamingo").category("r3").on_paper() and not r3.wash
    streets = [f for f in drawing.fills if f.element_id == "SA STREET"]
    assert streets and all(f.colour == "#ffffff" for f in streets)
    assert not any(
        line.layer.endswith(".Lines") and line.colour == "#8a8a8a" and len(line.points) == 2
        for line in drawing.lines
        if line.weight_mm == 0.18
    ), "no grey centre lines"
    # The hospital is education's teal with white hatch lines over it.
    medical = next(f for f in drawing.fills if f.element_id.startswith("SA MEDICAL"))
    assert medical.contour == "#3f7f6d"
    hatch = [line for line in drawing.lines if line.weight_mm == 0.13]
    assert hatch, "a textured category is hatched with the drawing's own lines"
    # Solid roundels with a white letter; a plain street name, no band.
    roundel = next(f for f in drawing.fills if f.element_id == "SA BUS STOP")
    assert roundel.colour == "#3b4f8a"
    assert next(t for t in drawing.texts if t.text == "B").colour == "#ffffff"
    assert not any(f.element_id == "SA STREET NAME BAND" for f in drawing.fills)
    assert next(t for t in drawing.texts if t.text == "TEST ST").colour == "#5f9a58"
    # Dotted catchments, labelled with their minutes along the line.
    catchment = [line for line in drawing.lines if line.dotted and line.weight_mm == 0.6]
    assert catchment and any(t.text == "5 MIN" for t in drawing.texts)
    assert any(line.dotted and line.colour == "#7a8bb0" for line in drawing.lines), (
        "dotted bus route"
    )


def test_kingfisher_draws_the_cadastre_white_and_marks_the_site_in_terracotta() -> None:
    """D227: the lot on white in a white contour, in a tenth of the
    terracotta inside a fine dash-dot line of it; the building on it white,
    hatched in the terracotta inside a line of it."""
    bundle = context_bundle()
    bundle.buildings = (osm.Building(LON, LAT, tuple(square(LON, LAT, 8.0))),)
    drawing = context_drawing(bundle, frame(), theme="kingfisher")
    lots = [
        line for line in drawing.lines if line.layer.endswith(".Lines") and line.weight_mm == 0.45
    ]
    assert lots and all(line.colour == "#ffffff" for line in lots)
    site = next(f for f in drawing.fills if f.element_id == "SA SITE")
    assert site.contour == "#c8553a" and not site.wash and site.dashed
    assert site.colour == theme.blend("#c8553a", "#ffffff", 0.1) and site.weight_mm == 0.6
    halo = [f for f in drawing.fills if f.element_id == "SA SITE CONTOUR"]
    assert halo and drawing.fills.index(halo[0]) < drawing.fills.index(site), "under the lot"
    assert abs(ring_area(halo[0].rings[0])) > abs(ring_area(site.rings[0])), "and round it"
    building = next(f for f in drawing.fills if f.element_id == "SA SITE BUILDING")
    assert building.colour == "#ffffff" and building.contour == "#c8553a"
    hatch = [line for line in drawing.lines if line.colour == "#c8553a" and line.weight_mm == 0.25]
    assert hatch, "hatched in the terracotta"
    (a, b) = hatch[0].points[:2]
    assert (b[0] - a[0]) * (b[1] - a[1]) < 0, "falling to the right"
    under = [line for line in drawing.lines if line.part in ("Zoning", "Cadastre")]
    for line in under:
        for x, y in line.points:
            assert not point_in_ring(x, y, site.rings[0]), "nothing under the lot shows on it"


def test_kingfisher_lays_its_grounds_as_flat_pale_tints() -> None:
    """D233: the generator's dotted grounds were rows of a dotted line in
    Archicad and read as stripes; the pale tint the dots stand for is laid
    flat, and no dotted row is drawn. A theme that asks for dots still gets
    them (D227)."""
    drawing = context_drawing(context_bundle(), frame(), theme="kingfisher")
    r3 = theme.theme("kingfisher").category("r3")
    zone = next(f for f in drawing.fills if f.element_id.endswith("(R3)"))
    assert zone.colour == r3.on_paper() != "#ffffff"
    assert not any(line.part == "Zoning" and line.dotted for line in drawing.lines)
    assert drawing.legend is not None
    swatch = next(row for row in drawing.legend[1] if row.label == r3.label)
    assert swatch.kind != "dots"


def test_kingfisher_fills_each_building_in_the_ink_of_its_ground() -> None:
    """D233, as the generator's Kingfisher: a building in its family's strong
    colour inside a white edge, on the family's pale ground."""
    drawing = context_drawing(_with_a_building_over_a_lot_line(), frame(), theme="kingfisher")
    (roof,) = [f for f in drawing.fills if f.element_id == "SA BUILDING"]
    figures = {c.figure for c in theme.theme("kingfisher").categories if c.figure}
    assert roof.colour in figures | {"#d9d9d6"} and roof.colour != "#ffffff"
    assert roof.contour == "#ffffff" and roof.weight_mm == 0.4
    # And its legend row is not the map's white edge round white paper.
    assert drawing.legend is not None
    row = next(r for r in drawing.legend[1] if r.label.startswith("BUILDING FOOTPRINTS"))
    assert "#ffffff" not in (row.colour, row.contour)


def _off(x: float, y: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    """How far the point is from the segment ``a``-``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy or 1.0)))
    return math.hypot(x - a[0] - dx * t, y - a[1] - dy * t)


def _with_a_building_over_a_lot_line() -> ContextBundle:
    """The test bundle with one house standing across its lot's west edge,
    so a lot line runs under the roof."""
    bundle = context_bundle()
    west = LON + 0.001 - (20.0 / (111_320.0 * math.cos(math.radians(LAT)))) / 2
    bundle.buildings = (osm.Building(west, LAT, tuple(square(west, LAT, 8.0))),)
    return bundle


def test_flamingo_draws_the_buildings_white_over_the_cadastre() -> None:
    """D155. White, edged in the ink of the ground they stand on (D233; the
    road ink on no ground), and nothing drawn before them
    -- the lot lines, the tints' textures -- runs across a roof: a fill cannot
    cover a line in Archicad, so those lines are cut instead."""
    drawing = context_drawing(_with_a_building_over_a_lot_line(), frame(), theme="flamingo")
    (roof,) = [f for f in drawing.fills if f.element_id == "SA BUILDING"]
    flamingo = theme.theme("flamingo")
    inks = {
        theme.blend(ink, "#ffffff", 0.6)
        for ink in {c.figure or c.fill for c in flamingo.categories} | {flamingo.road}
    }
    assert roof.colour == "#ffffff" and roof.contour in inks
    assert roof.layer.endswith(".Land Use")
    ring = roof.rings[0]

    def under_the_roof(x: float, y: float) -> bool:
        """Inside it, and more than a centimetre in from its edge."""
        if not point_in_ring(x, y, ring):
            return False
        return all(_off(x, y, a, b) > 0.01 for a, b in pairwise([*ring, ring[0]]))

    lot_lines = [
        line
        for line in drawing.lines
        if line.colour == theme.blend(flamingo.cadastre, "#ffffff", 0.5)
        and line.weight_mm == flamingo.lot_width_mm
    ]
    assert lot_lines, "the cadastre is still drawn"
    for line in drawing.lines:
        for (ax, ay), (bx, by) in pairwise(line.points):
            for step in range(51):
                x, y = ax + (bx - ax) * step / 50, ay + (by - ay) * step / 50
                assert not under_the_roof(x, y), f"a {line.colour} line on the roof"
    assert any(t.text == "BUILDING FOOTPRINTS (OSM)" for t in drawing.texts)


def test_a_theme_on_the_aerial_leaves_the_roofs_to_the_photograph() -> None:
    drawing = context_drawing(_with_a_building_over_a_lot_line(), frame(), theme="heron")
    assert not [f for f in drawing.fills if f.element_id == "SA BUILDING"]
    assert not any(t.text == "BUILDING FOOTPRINTS (OSM)" for t in drawing.texts)


def test_a_line_under_a_roof_is_cut_and_a_courtyard_keeps_its_stretch() -> None:
    roof = [
        [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)],
        [(4.0, 4.0), (6.0, 4.0), (6.0, 6.0), (4.0, 6.0)],
    ]
    lines = [
        Line("L", [(-5.0, 2.0), (15.0, 2.0)]),
        Line("L", [(-5.0, 5.0), (15.0, 5.0)]),
        Line("L", [(-5.0, 8.0), (2.0, 8.0), (2.0, 15.0)]),
        Line("L", [(-5.0, 20.0), (15.0, 20.0)]),
    ]
    pieces = sorted(
        [tuple((round(x, 6), round(y, 6)) for x, y in line.points)]
        for line in _cut_under(lines, [roof])
    )
    assert pieces == sorted(
        [
            [((-5.0, 2.0), (0.0, 2.0))],
            [((10.0, 2.0), (15.0, 2.0))],
            [((-5.0, 5.0), (0.0, 5.0))],
            [((4.0, 5.0), (6.0, 5.0))],
            [((10.0, 5.0), (15.0, 5.0))],
            [((-5.0, 8.0), (0.0, 8.0))],
            [((2.0, 10.0), (2.0, 15.0))],
            [((-5.0, 20.0), (15.0, 20.0))],
        ]
    )


def test_a_cut_leaves_no_sliver_archicad_would_refuse() -> None:
    """Half a millimetre of line before a roof is not kept: on the Redfern
    sheet 754 such slivers, some of no length at all, made Archicad refuse
    the polylines and stop the run."""
    roof = [[(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]]
    (piece,) = _cut_under([Line("L", [(-0.0005, 2.0), (15.0, 2.0)])], [roof])
    assert piece.points == [pytest.approx((10.0, 2.0)), pytest.approx((15.0, 2.0))]


def test_a_context_bundle_keeps_its_buildings_and_an_older_one_has_none() -> None:
    bundle = _with_a_building_over_a_lot_line()
    data = bundle.as_dict()
    assert ContextBundle.from_dict(data).buildings == bundle.buildings
    del data["buildings"]
    assert ContextBundle.from_dict(data).buildings == ()


def test_heron_tones_the_aerial_grey_and_letters_in_white(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    Image.new("RGB", (40, 32), (200, 60, 60)).save(tmp_path / "aerial_0_0.jpg", "JPEG")
    bundle = context_bundle()
    bundle.aerial = Aerial((Tile("aerial_0_0.jpg", 0.0, 0.0, 1.0, 1.0),), 40, 32, str(tmp_path))
    drawing = context_drawing(bundle, frame(), theme="heron")
    (figure,) = drawing.figures
    assert figure.path.endswith("aerial_0_0-grey36.jpg"), "a toned copy beside the tile"
    r, g, b = pixel(figure.path, (20, 16))
    assert abs(r - g) < 8 and abs(g - b) < 8, "grey"
    assert r > 120, "and veiled toward white"
    assert not any(f.element_id == "SA AERIAL WASH" for f in drawing.fills), "the veil is baked in"
    assert next(t for t in drawing.texts if t.text == "TEST ST").colour == "#ffffff"
    assert not any(line.colour == "#7d7d7d" for line in drawing.lines), (
        "the photo shows the streets"
    )
    walkers = [f for f in drawing.fills if f.element_id == "SA WALKER"]
    assert len(walkers) == 4, "walker discs along the catchment"


def test_heron_without_a_photograph_falls_back_to_centre_lines() -> None:
    drawing = context_drawing(context_bundle(), frame(), theme="heron")
    assert not drawing.figures
    assert any(line.weight_mm == 0.18 and line.colour == "#7d7d7d" for line in drawing.lines)


def test_canary_keys_the_zoning_by_code_in_the_eplanning_colours() -> None:
    drawing = context_drawing(context_bundle(), frame(), theme="canary")
    r3 = next(f for f in drawing.fills if f.element_id.startswith("SA R3"))
    assert r3.colour == "#ff776e"
    assert not any(f.element_id.startswith("SA MEDICAL") for f in drawing.fills), (
        "no institution tint over the statutory colours"
    )
    legend = [t.text for t in drawing.texts if t.layer.endswith(".Sheet")]
    assert "R3 MEDIUM DENSITY RESIDENTIAL" in legend
    assert any(t.text == "5 MIN · 400M" for t in drawing.texts), "labelled catchments"


def test_the_sheets_own_words_keep_their_size_whatever_the_theme() -> None:
    for name in ("flamingo", "heron"):
        drawing = context_drawing(context_bundle(), frame(), theme=name)
        assert any(t.height_mm == CREDIT_MM for t in drawing.texts), name
        street = next(t for t in drawing.texts if t.text == "TEST ST")
        assert street.height_mm == pytest.approx(3.0 * 0.96), name


def test_the_legend_names_what_is_on_the_map_in_every_theme() -> None:
    for t in theme.THEMES:
        drawing = context_drawing(context_bundle(), frame(), theme=t)
        legend = [x.text for x in drawing.texts if x.layer.endswith(".Sheet")]
        assert "SITE" in legend and "TRAIN STATION" in legend, t.id
        assert "R2 LOW DENSITY RESIDENTIAL" not in legend, t.id
        assert len(drawing.layers) <= 5, (t.id, drawing.layers)


def test_a_street_strip_is_the_road_widened_with_round_ends() -> None:
    strip = _buffered([(0.0, 0.0), (100.0, 0.0)], 5.0)
    xs = [x for x, _ in strip]
    ys = [y for _, y in strip]
    assert min(xs) == pytest.approx(-5.0) and max(xs) == pytest.approx(105.0)
    assert min(ys) == pytest.approx(-5.0) and max(ys) == pytest.approx(5.0)
    bent = _buffered([(0.0, 0.0), (50.0, 0.0), (50.0, 50.0)], 5.0)
    assert len(bent) > len(strip), "a bend keeps both offsets"
    assert _buffered([(0.0, 0.0)], 5.0) == []


# -- the site sheet -------------------------------------------------------------


def test_heron_draws_in_black_white_and_one_yellow_orange() -> None:
    """D227: the crowns, the strands, the outlines and the words in black;
    the site's levels in the yellow-orange; every zone a black hatch of its
    category's own, no tint under it; the contours dotted."""
    drawing = site_drawing(site_bundle(), frame(), theme="heron")
    black = "#1a1a1a"
    suns = [f for f in drawing.fills if f.element_id == "SA SUN"]
    assert len(suns) == 8, "four crowns, each with its inner circle"
    assert all(f.contour == black for f in suns)
    winds = [f for f in drawing.fills if f.element_id == "SA WIND"]
    assert len(winds) == 9, "three strands for each of three winds"
    names = {t.text for t in drawing.texts}
    assert {"WINTER\nSUNRISE", "SUMMER\nSUNSET", "NE SUMMER\nSEA BREEZE"} <= names
    assert any(t.text == "12PM" for t in drawing.texts), "the solar hours along the arcs"
    outline = [line for line in drawing.lines if line.colour == black and line.weight_mm == 0.3]
    assert outline, "the neighbour as a black outline, not a grey mass"
    assert not any(f.element_id == "SA BUILDINGS" for f in drawing.fills)
    levels = [t for t in drawing.texts if t.text.startswith("RL ") and t.layer.endswith(".Site")]
    assert levels and all(t.colour == theme.HERON_ACCENT for t in levels)
    assert "3\n2 STOREY" in names and not any("RESIDENTIAL" in t for t in names if "\n" in t)
    zone = next(f for f in drawing.fills if f.element_id.endswith("(R3)"))
    assert zone.hatch and not zone.wash and zone.contour == black and zone.weight_mm == 0.6
    hatch = [line for line in drawing.lines if line.part == "Zoning" and line.colour == black]
    assert hatch and all(line.weight_mm == 0.22 for line in hatch)
    (a, b) = hatch[0].points[:2]
    assert (b[0] - a[0]) * (b[1] - a[1]) < 0, "R3 in lines falling to the right"
    # Lines along (-1, 1) keep x + y; one polygon's rows come one after another.
    offsets = [line.points[0][0] + line.points[0][1] for line in hatch]
    steps = [abs(q - p) for p, q in pairwise(offsets) if abs(q - p) > 1e-6]
    assert min(steps) == pytest.approx(drawing.mm(3.0) * math.sqrt(2), rel=0.01), (
        "3 mm apart on paper"
    )
    neighbour = next(t for t in drawing.texts if t.text == "3\n2 STOREY")
    assert neighbour.colour == black
    assert neighbour.height_mm == pytest.approx(3.0 * 1.2), "a fifth larger"
    contours = [line for line in drawing.lines if line.part == "Contours"]
    assert contours and all(line.dotted and line.weight_mm == 0.7 for line in contours)
    assert drawing.legend is not None
    row = next(r for r in drawing.legend[1] if r.label.startswith("R3"))
    assert row.kind == "hatch" and row.pattern == theme.Hatch("lines", 3.0)


def test_each_zone_heron_hatches_has_a_pattern_of_its_own() -> None:
    cats = theme.HERON_MONO.categories
    zoned = {cat.id for cat in cats if cat.hatch is not None}
    assert {"r2", "r3", "r4", "mixedUse", "localCentre", "commercial"} <= zoned
    assert {"industrial", "infrastructure", "openSpace", "water"} <= zoned
    patterns = [cat.hatch for cat in cats if cat.hatch is not None]
    assert len(set(patterns)) == len(patterns), "no two alike"
    assert theme.site_theme("heron").template is theme.HERON_MONO
    assert theme.theme("heron").site == "#cf4a2e", "the context Heron keeps the office palette"


def test_kingfisher_fills_the_lots_by_zone_and_dots_the_climate() -> None:
    """D227: the buildings white in a vivid line of their family's colour,
    finely hatched; the site's tint under them; the sun's and the winds'
    crescents as bitmaps of dots."""
    bundle = site_bundle()
    bundle.all_lots = bundle.site_lots
    drawing = site_drawing(bundle, frame(), theme="kingfisher")
    assert not drawing.figures
    lot = next(f for f in drawing.fills if f.element_id == "SA R3 MEDIUM DENSITY RESIDENTIAL")
    assert lot.colour == "#f9e3f1" and lot.contour == "#ffffff"
    building = next(f for f in drawing.fills if f.element_id == "SA BUILDINGS")
    edge = theme.vivid("#f8cee8", 0.5, 0.62)
    assert building.colour == "#ffffff" and building.contour == edge and building.weight_mm == 0.7
    hatch = [line for line in drawing.lines if line.colour == theme.blend(edge, "#ffffff", 0.55)]
    assert hatch and all(line.weight_mm == 0.25 for line in hatch), "finely hatched"
    (a, b) = hatch[0].points[:2]
    assert (b[0] - a[0]) * (b[1] - a[1]) > 0, "rising to the right"
    site = next(f for f in drawing.fills if f.element_id == "SA SITE")
    assert site.colour == theme.blend("#c8553a", "#ffffff", 0.1)
    assert drawing.fills.index(site) < drawing.fills.index(building), "the tint under them"
    paths = [f for f in drawing.fills if f.element_id == "SA SUN PATH"]
    assert len(paths) > 100, "each crescent a bitmap of dots"
    assert all(len(f.rings[0]) == 6 for f in paths)
    band = theme.site_theme("kingfisher").look.sun_band
    steps = {theme.blend(band[1], band[0], k / 4) for k in range(5)}
    assert {f.colour for f in paths} <= steps and len({f.colour for f in paths}) > 1
    winds = [f for f in drawing.fills if f.element_id == "SA WIND"]
    assert winds and {f.colour for f in winds} == {"#5b8fd6"}
    arrows = [f for f in drawing.fills if f.element_id == "SA WIND ARROW"]
    assert len(arrows) == 27, "three arrows on each of three winds, each of three pieces"
    assert drawing.fills.index(winds[0]) < drawing.fills.index(arrows[0]), "over the dots"
    assert drawing.fills.index(winds[-1]) < drawing.fills.index(arrows[-1])
    assert drawing.legend is not None
    rows = {r.label: r for r in drawing.legend[1]}
    assert rows["SUN PATH, SUMMER AND WINTER"].kind == "bitmap"


def test_a_crescents_dots_thin_toward_its_points() -> None:
    from sun_study.archicad.site_analysis import _dither

    ring = [(0.0, 0.0), (100.0, 0.0), (100.0, 10.0), (0.0, 10.0)]
    dots = _dither(ring, 1.0, lambda x, _y: 0.1 if x < 50 else 0.9)
    left = sum(1 for x, _ in dots if x < 50)
    right = len(dots) - left
    assert left == pytest.approx(50, abs=15) and right == pytest.approx(450, abs=15)
    assert all(0 < x < 100 and 0 < y < 10 for x, y in dots)


def test_a_flamingo_building_on_the_site_is_drawn_in_the_sites_coral() -> None:
    bundle = site_bundle()
    bundle.furniture = replace(
        bundle.furniture,
        buildings=(osm.Building(LON, LAT, tuple(square(LON, LAT, 6.0)), levels=2),),
    )
    drawing = site_drawing(bundle, frame(), theme="flamingo")
    building = next(f for f in drawing.fills if f.element_id == "SA BUILDINGS")
    assert building.colour == "#ffffff" and building.contour == theme.CORAL
    site = next(f for f in drawing.fills if f.element_id == "SA SITE")
    assert drawing.fills.index(site) < drawing.fills.index(building)


def test_flamingo_draws_white_hatched_buildings_and_the_office_marks() -> None:
    drawing = site_drawing(site_bundle(), frame(), theme="flamingo")
    building = next(f for f in drawing.fills if f.element_id == "SA BUILDINGS")
    assert building.colour == "#ffffff" and building.contour == "#d48b75"
    hatch = [line for line in drawing.lines if line.colour == "#d48b75" and line.weight_mm == 0.13]
    assert hatch, "finely hatched in the family's ink"
    suns = [f for f in drawing.fills if f.element_id == "SA SUN"]
    assert len(suns) >= 4 * 9 and all(f.colour == "#d48f00" for f in suns)
    winds = [f for f in drawing.fills if f.element_id == "SA WIND"]
    assert winds and all(f.colour == "#3d8fd1" for f in winds)
    paths = [f for f in drawing.fills if f.element_id == "SA SUN PATH"]
    assert paths and all(f.colour == theme.site_theme("flamingo").look.sun_pen for f in paths)
    assert any(len(f.rings[0]) == 12 for f in paths), "the winter arc in round dots"
    ring = [f for f in drawing.fills if f.element_id == "SA WIND RING"]
    assert ring, "and the winds' ring, as heavy, in fills (D233)"


def test_canary_draws_one_climate_circle_and_the_statutory_colours() -> None:
    bundle = site_bundle()
    drawing = site_drawing(bundle, frame(), theme="canary")
    zone = next(f for f in drawing.fills if f.element_id.startswith("SA R3"))
    assert zone.colour == "#ff776e" and zone.wash
    ring = [f for f in drawing.fills if f.element_id == "SA CLIMATE RING"]
    assert len(ring) > 20, "one dashed ring about the site, in fills (D233)"
    assert [f for f in drawing.fills if f.element_id == "SA SUN PATH"], "and the two paths"
    suns = [f for f in drawing.fills if f.element_id == "SA SUN"]
    assert len(suns) == 4 and all(f.colour == "#ffffff" for f in suns)
    quarters = [f for f in drawing.fills if f.element_id == "SA WIND"]
    assert len(quarters) == 3 and all(f.hatch for f in quarters)
    assert any(f.element_id == "SA NORTH" for f in drawing.fills)
    assert not any(line.colour == "#3f9a5c" for line in drawing.lines), "no contours"
    names = {t.text for t in drawing.texts}
    assert "NE SUMMER SEA BREEZE" in names and "WINTER\nSUNRISE" in names
    assert not any("STOREY\n" in t for t in names), "number and storeys, no zone"


def test_heritage_is_hatched_in_the_eplanning_inks_where_a_theme_asks() -> None:
    from tests.unit.test_site_analysis import collection, polygon, square

    bundle = site_bundle()
    bundle.heritage = collection(
        polygon(square(LON + 0.0005, LAT, 10.0), LAY_CLASS="Item - General"),
        polygon(square(LON - 0.0005, LAT, 30.0), LAY_CLASS="Conservation Area - General"),
    )
    drawing = site_drawing(bundle, frame(), theme="canary")
    items = [f for f in drawing.fills if f.element_id == "SA HERITAGE ITEM"]
    areas = [f for f in drawing.fills if f.element_id == "SA HERITAGE CONSERVATION AREA"]
    assert items and items[0].colour == "#dbbb7b" and items[0].hatch
    assert areas and areas[0].colour == "#ff0000"
    plain = site_drawing(bundle, frame(), theme="heron")
    assert not any(f.element_id.startswith("SA HERITAGE") for f in plain.fills)


def test_the_site_keeps_its_colours_on_a_toned_photograph(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    Image.new("RGB", (100, 86), (200, 60, 60)).save(tmp_path / "aerial_0_0.jpg", "JPEG")
    bundle = site_bundle()
    bundle.aerial = Aerial((Tile("aerial_0_0.jpg", 0.0, 0.0, 1.0, 1.0),), 100, 86, str(tmp_path))
    drawing = site_drawing(bundle, frame(), theme="canary")
    (figure,) = drawing.figures
    centre = pixel(figure.path, (50, 43))
    corner = pixel(figure.path, (3, 3))
    assert centre[0] - centre[1] > 80, "the site, in the middle, keeps its red"
    assert abs(corner[0] - corner[1]) < 8, "the rest is grey"


def test_heron_greys_the_site_too_and_spares_it_the_veil(tmp_path: Path) -> None:
    """D227: black and white and one colour, the photograph grey all over;
    the site, unveiled, darker than the rest."""
    pytest.importorskip("PIL")
    from PIL import Image

    Image.new("RGB", (100, 86), (200, 60, 60)).save(tmp_path / "aerial_0_0.jpg", "JPEG")
    bundle = site_bundle()
    bundle.aerial = Aerial((Tile("aerial_0_0.jpg", 0.0, 0.0, 1.0, 1.0),), 100, 86, str(tmp_path))
    drawing = site_drawing(bundle, frame(), theme="heron")
    (figure,) = drawing.figures
    assert figure.path.endswith("aerial_0_0-mono74.jpg")
    centre = pixel(figure.path, (50, 43))
    corner = pixel(figure.path, (3, 3))
    assert abs(centre[0] - centre[1]) < 8 and abs(corner[0] - corner[1]) < 8, "grey all over"
    assert centre[0] < corner[0] - 60, "the site unveiled"


def test_a_toned_tile_is_reused_and_a_bad_one_left_alone(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    source = tmp_path / "t.jpg"
    Image.new("RGB", (8, 8), (10, 200, 10)).save(source, "JPEG")
    first = toned(source, grey=True, veil=0.5)
    assert first != source and first.is_file()
    stamp = first.stat().st_mtime
    assert toned(source, grey=True, veil=0.5) == first and first.stat().st_mtime == stamp
    assert toned(source, grey=False, veil=0.0) == source, "nothing to do"
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not a picture")
    assert toned(bad, grey=True, veil=0.5) == bad, "a tile Pillow cannot read keeps its photo"


# -- the marks ---------------------------------------------------------------------


def test_the_office_symbols_flatten_to_polygons_with_their_holes() -> None:
    eye = marks.polygons(marks.EYE, 10.0, (0.0, 0.0))
    assert len(eye) == 2 and sum(len(holes) for _, holes in eye) == 1, "the pupil is a hole"
    sun = marks.polygons(marks.SUN, 10.0, (5.0, 5.0))
    assert len(sun) == 9, "eight rays and a disc"
    xs = [x for outer, _ in sun for x, _ in outer]
    assert max(xs) == pytest.approx(15.0, abs=0.05) and min(xs) == pytest.approx(-5.0, abs=0.05)
    turned = marks.polygons(marks.ARROW, 10.0, (0.0, 0.0), math.pi / 2)
    ys = [y for outer, _ in turned for _, y in outer]
    assert max(ys) == pytest.approx(10.0, abs=0.05), "turned to point along +y"


def test_the_crown_and_the_crescent_are_sized_in_the_sheets_millimetre() -> None:
    ring, inner = marks.crown_sun((0.0, 0.0), 2.0, seed=3)
    assert inner == pytest.approx(19.2)
    reach = max(math.hypot(x, y) for x, y in ring)
    assert 36.0 <= reach <= 46.0, "teeth to about 18-22 mm, at 2 m a millimetre"
    other, _ = marks.crown_sun((0.0, 0.0), 2.0, seed=4)
    assert other != ring, "each sun from its own seed"
    crescent = marks.crescent((0.0, 0.0), 100.0, 0.0, math.pi, 10.0)
    radii = [math.hypot(x, y) for x, y in crescent]
    assert max(radii) == pytest.approx(100.0) and min(radii) == pytest.approx(90.0, abs=0.5)


def test_a_sketched_arrow_widens_toward_its_head() -> None:
    arrow = marks.sketch_arrow((0.0, 0.0), (1.0, 0.0), 50.0, bow=0.0)
    xs = [x for x, _ in arrow]
    assert max(xs) == pytest.approx(50.0)
    ys = [abs(y) for _, y in arrow]
    assert max(ys) == pytest.approx(8.8), "the head's wings, twice the strip's end width"


def test_a_drawing_scales_its_map_words_and_not_the_sheets() -> None:
    drawing = Drawing(1000.0, "Site Analysis", text_scale=1.5)
    drawing.text("Neighbours", "12", (0.0, 0.0), height_mm=3.0)
    drawing.text("Legend", "SITE", (0.0, 0.0), height_mm=3.0)
    heights = {t.text: t.height_mm for t in drawing.texts}
    assert heights == {"12": 4.5, "SITE": 3.0}


def test_an_aerial_on_paper_is_never_asked_for() -> None:
    drawing = Drawing(3000.0, "Context Analysis")
    bundle = context_bundle()
    assert not _aerial(drawing, bundle, frame()), "no tiles, nothing placed"


def test_a_zone_is_cut_to_the_map_field_and_one_outside_it_dropped() -> None:
    window = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]
    big = [(-500.0, -500.0), (500.0, -500.0), (500.0, 500.0), (-500.0, 500.0)]
    (cut,) = _clipped([big], window)
    assert sorted(cut) == sorted(window), "a zone round the whole sheet becomes the sheet"
    half = [(50.0, -10.0), (200.0, -10.0), (200.0, 60.0), (50.0, 60.0)]
    (cut,) = _clipped([half], window)
    assert min(x for x, _ in cut) == pytest.approx(50.0) and max(x for x, _ in cut) == 100.0
    assert _clipped([[(300.0, 300.0), (400.0, 300.0), (400.0, 400.0)]], window) == []
    turned = [(0.0, 0.0), (70.7, 70.7), (0.0, 141.4), (-70.7, 70.7)]
    (cut,) = _clipped([big], turned)
    assert abs(ring_area(cut)) == pytest.approx(abs(ring_area(turned)), rel=1e-3), (
        "any convex window"
    )


def test_the_site_is_a_hole_in_the_zone_wash_it_lies_in() -> None:
    drawing = site_drawing(site_bundle(), frame(), theme="canary")
    zone = next(f for f in drawing.fills if f.element_id.startswith("SA R3"))
    assert len(zone.rings) == 2, "the outer ring, and the site cut out of it"


def test_a_site_across_two_zones_is_cut_out_of_each() -> None:
    """D227: a zone is never drawn over the site, whichever zone holds the
    site's middle."""
    bundle = site_bundle()
    north = polygon(square(LON, LAT + 0.0018, 400.0), SYM_CODE="R4")
    south = polygon(square(LON, LAT - 0.0018 + 0.00005, 400.0), SYM_CODE="R3")
    bundle.zoning = collection(north, south)
    drawing = site_drawing(bundle, frame(), theme="heron")
    site = frame().ring(bundle.site_rings[0])
    inside = [pt for line in drawing.lines if line.part == "Zoning" for pt in line.points[:1]]
    assert inside, "both zones hatched"
    middle = (sum(x for x, _ in site) / len(site), sum(y for _, y in site) / len(site))
    for f in drawing.fills:
        if f.part == "Zoning":
            assert not point_in_ring(middle[0], middle[1], f.rings[0]) or any(
                point_in_ring(middle[0], middle[1], r) for r in f.rings[1:]
            )
    for line in drawing.lines:
        if line.part == "Zoning":
            mx = (line.points[0][0] + line.points[-1][0]) / 2
            my = (line.points[0][1] + line.points[-1][1]) / 2
            assert not point_in_ring(mx, my, site), "no hatch over the site"


def test_a_hole_that_reaches_the_sheets_edge_is_kept_just_inside_it() -> None:
    from sun_study.site.geo import point_in_ring

    window = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]
    outer = [(-500.0, -500.0), (500.0, -500.0), (500.0, 500.0), (-500.0, 500.0)]
    hole = [(40.0, 20.0), (60.0, 20.0), (60.0, 80.0), (40.0, 80.0)]
    cut_outer, cut_hole = _clipped([outer, hole], window)
    assert all(point_in_ring(x, y, cut_outer) for x, y in cut_hole), "strictly inside"
    assert max(y for _, y in cut_hole) < 50.0


def test_a_pinched_ring_is_split_into_its_loops() -> None:
    pinched = [
        (0.0, 0.0),
        (10.0, 0.0),
        (10.0, 10.0),
        (5.0, 5.0),
        (0.0, 10.0),
        (0.0, 7.0),
        (5.0, 5.0),
    ]
    loops = _loops(pinched)
    assert len(loops) == 2 and all(len(loop) >= 3 for loop in loops)
    assert _loops([(0.0, 0.0), (10.0, 0.0), (7.0, 3.0), (10.0, 0.0), (10.0, 10.0)]) == [
        [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
    ], "a spike out and back has no area and goes"
    assert _loops([(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]) == [
        [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
    ]


def test_a_hairpin_road_becomes_rectangles_and_discs_rather_than_a_crossed_strip() -> None:
    straight = _strips([(0.0, 0.0), (100.0, 0.0)], 5.0)
    assert len(straight) == 1
    hairpin = _strips([(0.0, 0.0), (100.0, 0.0), (0.0, 1.0)], 5.0)
    assert len(hairpin) == 2 + 3, "a rectangle per segment and a disc per joint"


def test_loops_split_at_a_pinch_no_longer_share_the_vertex() -> None:
    pinched = [
        (0.0, 0.0),
        (10.0, 0.0),
        (10.0, 10.0),
        (5.0, 5.0),
        (0.0, 10.0),
        (0.0, 7.0),
        (5.0, 5.0),
    ]
    big, small = sorted(_loops(pinched), key=lambda loop: -abs(ring_area(loop)))
    assert (5.0, 5.0) in big and (5.0, 5.0) not in small
    moved = next(pt for pt in small if math.dist(pt, (5.0, 5.0)) < 0.1)
    assert 0.0 < math.dist(moved, (5.0, 5.0)) <= 0.051


def test_a_ring_that_nearly_touches_itself_is_split_as_if_it_did() -> None:
    # A square with a bay cut in from the top that comes within a centimetre
    # of the bottom edge: two loops once the bay's tip is snapped onto it.
    ring = [
        (0.0, 0.0),
        (10.0, 0.0),
        (10.0, 10.0),
        (6.0, 10.0),
        (6.0, 0.01),
        (4.0, 0.01),
        (4.0, 10.0),
        (0.0, 10.0),
    ]
    loops = _loops(ring)
    assert len(loops) == 2, [len(loop) for loop in loops]


def test_a_ring_that_nearly_touches_itself_more_than_eight_times_is_split_at_each() -> None:
    """D232: the pinch repair gave up after eight near-touches, and the long
    SP2 zone cut to the Marrickville sheet had more; one left over was a spike
    Archicad refused. A comb of twelve teeth, each hanging to a centimetre of
    the bottom edge, is thirteen loops, not five."""
    ring = [(0.0, 0.0), (130.0, 0.0), (130.0, 10.0)]
    for k in range(12, 0, -1):
        x = 10.0 * k
        ring += [(x + 3.0, 10.0), (x + 0.5, 0.01), (x - 0.5, 0.01), (x - 3.0, 10.0)]
    ring.append((0.0, 10.0))
    loops = _loops(ring)
    assert len(loops) == 13, [len(loop) for loop in loops]


#: The SP2 zone's ring as it reached CreateFills on both Marrickville context
#: sheets (Flamingo and Kingfisher, 10 Dec 2026), and was refused.
REFUSED_SP2 = [
    (1142.369869, 926.959808),
    (1142.369869, -841.793575),
    (1141.689614, -842.319148),
    (1133.682674, -848.505398),
    (1133.597724, -848.571030),
    (1093.609867, -848.571180),
    (1122.133359, -826.254990),
    (1136.652007, -814.882449),
    (1142.369869, -810.680655),
]


def test_the_spike_a_cut_leaves_at_the_window_corner_is_taken_off_a_fill() -> None:
    """D232: the outline ran up the window's right edge to its top corner and
    straight back down the same edge, so the corner was the tip of a spike of
    no width, and Archicad refused the fill. The fill is sent without it, and
    with the same area, as the spike had none."""
    drawing = Drawing(1000.0, "Context Analysis")
    drawing.fill("Zoning", [REFUSED_SP2], "#f0f0f0")
    (fill,) = drawing.fills
    (ring,) = fill.rings
    assert len(ring) == 8 and REFUSED_SP2[0] not in ring
    assert abs(ring_area(ring)) == pytest.approx(abs(ring_area(REFUSED_SP2)))


def test_a_vertex_the_outline_passes_straight_through_is_not_a_spike() -> None:
    square = [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert _despiked(square) == square
    sharp = [(0.0, 0.0), (10.0, 0.0), (0.0, 0.5)]
    assert _despiked(sharp) == sharp, "a sharp corner half a metre wide is a corner"
    assert _despiked([(0.0, 0.0), (10.0, 0.0), (0.0, 0.00001)]) == [], "a sliver goes"


# -- numbered places and the legend on the layout (D138) ---------------------------


def test_the_site_analyst_themes_number_the_places_and_key_them() -> None:
    drawing = context_drawing(context_bundle(), frame(), theme="flamingo")
    discs = [f for f in drawing.fills if f.element_id.startswith("SA PLACE ")]
    assert [f.element_id for f in discs] == [
        "SA PLACE 1: ST GEORGE HOSPITAL",
        "SA PLACE 2: JUBILEE OVAL",
    ], "institutions in legend order, then the open spaces, each name once"
    assert discs[0].colour == "#c49a52" and discs[1].colour == "#5f9a58", "disc inks"
    on_map = {t.text for t in drawing.texts if not t.layer.endswith(".Sheet")}
    assert {"1", "2", "T", "TEST ST"} <= on_map
    assert not {"ST GEORGE\nHOSPITAL", "JUBILEE OVAL", "KOGARAH"} & on_map, (
        "the only words on the map are the street names"
    )
    legend = [t.text for t in drawing.texts if t.layer.endswith(".Sheet")]
    assert "KEY" in legend
    assert {"ST GEORGE HOSPITAL", "JUBILEE OVAL", "KOGARAH"} <= set(legend)
    assert drawing.legend is not None
    keyed = [row for row in drawing.legend[1] if row.key]
    assert [(row.mark, row.label) for row in keyed] == [
        ("1", "ST GEORGE HOSPITAL"),
        ("2", "JUBILEE OVAL"),
        ("T", "KOGARAH"),
    ]


def test_more_than_one_station_is_numbered_nearest_the_site_first() -> None:
    from sun_study.site import nsw

    bundle = context_bundle()
    bundle.stations = (
        nsw.NamedPoint("ALLAWAH", LON - 0.006, LAT),
        nsw.NamedPoint("KOGARAH", LON + 0.002, LAT),
        nsw.NamedPoint("KOGARAH LIGHT RAIL", LON, LAT - 0.002),
    )
    drawing = context_drawing(bundle, frame(), theme="heron")
    assert drawing.legend is not None
    keyed = {row.label: row.mark for row in drawing.legend[1] if row.key and row.mark}
    assert keyed["KOGARAH"] == "T1" and keyed["ALLAWAH"] == "T2"
    assert keyed["KOGARAH LIGHT RAIL"] == "L", "one light rail stop needs no number"
    on_map = {t.text for t in drawing.texts if not t.layer.endswith(".Sheet")}
    assert {"T1", "T2", "L"} <= on_map


def test_a_key_too_long_for_the_column_keeps_the_places_nearest_the_site() -> None:
    from sun_study.archicad.site_analysis import Place, Row, _within_the_column

    places = [Place(i + 1, f"PLACE {i + 1}", "medical", (float(i) * 10.0, 0.0)) for i in range(80)]
    legend = [Row("fill", "#ffffff", None, f"ROW {i}") for i in range(20)]
    kept = _within_the_column(places, legend, [], (0.0, 0.0))
    assert 20 < len(kept) < 80
    assert [p.number for p in kept] == list(range(1, len(kept) + 1)), "numbered again"
    assert kept[-1].name == f"PLACE {len(kept)}", "the nearest are the ones kept"
    few = places[:5]
    assert _within_the_column(few, legend, [], (0.0, 0.0)) == few


def test_a_legend_drawn_on_paper_breaks_its_labels_to_the_column() -> None:
    from sun_study.archicad.site_analysis import Row, _legend

    rows = [
        Row("fill", "#ffffff", None, "MIXED USE CLUSTER RESIDENTIAL/COMMERCIAL AND MORE WORDS"),
        Row("disc", "#000000", None, "A PLACE", mark="1", key=True),
    ]
    paper = Drawing(1.0, "Context Analysis")
    _legend(paper, rows, (0.7, 0.5), title="CONTEXT ANALYSIS", width_mm=60.0)
    labels = [t.text for t in paper.texts]
    assert any("\n" in label for label in labels), "a long label goes onto a second line"
    assert "KEY" in labels and "1" in labels
    sheet = Drawing(3000.0, "Context Analysis")
    _legend(sheet, rows, (0.0, 0.0), title="CONTEXT ANALYSIS")
    assert not any("\n" in t.text for t in sheet.texts), "the worksheet's has room to spare"


def test_the_legend_comes_off_a_drawing_and_keeps_its_rows() -> None:
    drawing = context_drawing(context_bundle(), frame(), theme="kingfisher")
    bare = drawing.without(frozenset({"Legend"}))
    assert not any(t.part == "Legend" for t in bare.texts)
    assert not any(f.part == "Legend" for f in bare.fills)
    assert bare.legend == drawing.legend, "the rows go with it, for the layout to draw"
    assert any(t.text == "TEST ST" for t in bare.texts), "the map stays"


def test_the_map_field_is_centred_from_the_bottom_margin() -> None:
    from sun_study.archicad.layout import LayoutSheet
    from sun_study.archicad.site_analysis import _sheet_frame

    sheet = LayoutSheet(
        width_mm=841.0, height_mm=594.0, left_mm=10.0, top_mm=40.0, right_mm=10.0, bottom_mm=10.0
    )
    _x0, y0, _x1, y1 = _sheet_frame(sheet, width_mm=690.0, height_mm=500.0, title_block_mm=100.0)
    assert (y0 + y1) / 2 * 1000 == pytest.approx(10.0 + (594.0 - 50.0) / 2), (
        "midway between the bottom and top margins, layout y running upward"
    )


def test_a_legend_on_paper_keeps_its_small_marks() -> None:
    from sun_study.archicad.site_analysis import Row, _legend

    rows = [
        Row("disc", "#3b4f8a", None, "BUS STOP", mark="B"),
        Row("disc", "#c49a52", None, "A PLACE", mark="1", key=True),
        Row("arrow", "#ffffff", "#6f7377", "PREVAILING BREEZES"),
        Row("sun", "#ffffff", "#6f7377", "WINTER / SUMMER SUN"),
        Row("symbol", "#d48f00", "#d48f00", "SUNRISE AND SUNSET", mark="SUN"),
        Row("outline", "#ffffff", "#a8a8a8", "BUILDING FOOTPRINTS (OSM)"),
    ]
    paper = Drawing(1.0, "Site Analysis")
    _legend(paper, rows, (0.731, 0.567), title="LEGEND", width_mm=93.0)
    colours = [f.colour for f in paper.fills]
    assert colours.count("#3b4f8a") == 1 and colours.count("#c49a52") == 1, "the 3 mm discs"
    assert "#d48f00" in colours, "the office's sun, flattened"
    assert colours.count("#ffffff") >= 2, "the arrow and the sun's disc"
    assert "#a8a8a8" in colours, "the grey under the white outline"


def test_every_label_on_a_layout_legend_stays_in_its_column() -> None:
    from sun_study.archicad.site_analysis import CAPS_WIDTH

    for drawing in (
        context_drawing(context_bundle(), frame(), theme="flamingo"),
        site_drawing(site_bundle(), frame(), theme="heron"),
    ):
        from sun_study.archicad.site_analysis import _legend

        assert drawing.legend is not None
        title, rows = drawing.legend
        paper = Drawing(1.0, drawing.word)
        _legend(paper, rows, (0.0, 0.5), title=title, width_mm=93.0)
        for text in paper.texts:
            longest = max(len(line) for line in text.text.split("\n"))
            right = text.at[0] * 1000 + longest * text.height_mm * CAPS_WIDTH
            assert right <= 93.0 + 0.5, (text.text, right)


def _distance_to_line(pt: tuple[float, float], line: list[tuple[float, float]]) -> float:
    best = math.inf
    for (ax, ay), (bx, by) in pairwise(line):
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy or 1e-12
        t = max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / l2))
        best = min(best, math.hypot(pt[0] - ax - t * dx, pt[1] - ay - t * dy))
    return best


def test_heron_draws_noise_as_a_white_band_beside_the_road_on_the_sites_side() -> None:
    from sun_study.site.geo import point_in_ring

    bundle = site_bundle()
    drawing = site_drawing(bundle, frame(), theme="heron")
    bands = [f for f in drawing.fills if f.element_id == "SA NOISE"]
    assert bands and all(f.colour == "#ffffff" and f.contour == "#1a1a1a" for f in bands)
    road = frame().ring(bundle.roads[0].coords)
    site = frame().ring(bundle.site_rings[0])
    for band in bands:
        for pt in band.rings[0]:
            assert not point_in_ring(pt[0], pt[1], site), "never across the site"
            # 11 mm out at 1:200 is 2.2 m, give or take its sway and width.
            assert 0.9 <= _distance_to_line(pt, road) <= 3.6
    centre = sum(x for x, _ in site) / len(site), sum(y for _, y in site) / len(site)
    probe = bands[0].rings[0][0]
    assert _distance_to_line(centre, road) > _distance_to_line(probe, road) - 4.0, "site's side"


def test_canary_draws_the_offices_zigzag_beside_the_road() -> None:
    bundle = site_bundle()
    drawing = site_drawing(bundle, frame(), theme="canary")
    road = frame().ring(bundle.roads[0].coords)
    zigzags = [line for line in drawing.lines if line.part == "Noise"]
    assert zigzags
    for line in zigzags:
        for pt in line.points:
            assert 1.5 <= _distance_to_line(pt, road) <= 2.5, "10 mm out, teeth 2 mm either way"


def test_herons_sun_paths_are_white_bands_winters_broken_into_dashes() -> None:
    drawing = site_drawing(site_bundle(), frame(), theme="heron")
    paths = [f for f in drawing.fills if f.element_id == "SA SUN PATH"]
    assert len(paths) > 5, "summer's band whole, winter's in dashes"
    assert all(
        f.colour == "#ffffff" and f.contour == "#1a1a1a" and f.weight_mm == 0.7 for f in paths
    )
    largest = max(paths, key=lambda f: abs(ring_area(f.rings[0])))
    smallest = min(paths, key=lambda f: abs(ring_area(f.rings[0])))
    assert abs(ring_area(largest.rings[0])) > 10 * abs(ring_area(smallest.rings[0]))


# -- colours as Archicad draws them (D139) -----------------------------------------


def test_a_legend_on_paper_carries_every_colour_in_a_fill_and_none_in_a_pen() -> None:
    from sun_study.archicad.site_analysis import (
        NO_EDGE,
        Row,
        _Attributes,
        _fill_data,
        _in_fills,
        _legend,
    )

    rows = [
        Row("dashed", "#cf4a2e", None, "SITE"),
        Row("fill", "#ceddde", "#4a5a63", "MEDICAL"),
        Row("ring", "#2f7fd6", None, "BUS STOPS", mark="B"),
    ]
    paper = Drawing(1.0, "Site Analysis")
    _legend(paper, rows, (0.731, 0.567), title="LEGEND", width_mm=93.0)
    exact = _in_fills(paper)
    assert not exact.lines, "no line left to take a pen"
    # In the layout's white, a contour printed over the strokes it went round.
    assert all(f.contour == NO_EDGE for f in exact.fills)
    flat = _fill_data(exact.fills[0], _Attributes(solid_fill=1, dashed=2, pens=()))
    assert flat["contourPen"] == 0
    colours = {f.colour for f in exact.fills}
    assert {"#cf4a2e", "#4a5a63", "#2f7fd6", "#ceddde"} <= colours, "outlines and lines as fills"
    dashes = [f for f in exact.fills if f.colour == "#cf4a2e"]
    assert len(dashes) > 3, "the site's dashed line as dashes"
    assert exact.texts == paper.texts


def test_a_line_becomes_rectangles_its_width_dashes_with_gaps() -> None:
    from sun_study.archicad.site_analysis import Line, _line_fills

    mm = Drawing(1.0, "x").mm
    solid = _line_fills(Line("l", [(0.0, 0.0), (0.01, 0.0)], weight_mm=0.5), mm)
    assert len(solid) == 1
    ys = [y for _, y in solid[0]]
    assert max(ys) - min(ys) == pytest.approx(0.0005)
    dashed = _line_fills(Line("l", [(0.0, 0.0), (0.01, 0.0)], dashed=True, weight_mm=0.5), mm)
    assert len(dashed) == 3, "2.5 mm on, 1.2 mm off, along 10 mm"


def test_an_opacity_is_blended_on_paper_and_washed_over_the_photo() -> None:
    from sun_study.archicad.site_analysis import _tint

    assert _tint("#000000", 0.5, True) == ("#808080", False)
    assert _tint("#5a9c89", 0.38, False) == ("#5a9c89", True)
    assert _tint("#9b5b6e", 1.0, True) == ("#9b5b6e", False)


def test_the_generator_themes_draw_the_site_sheets_furniture_in_its_colours() -> None:
    drawing = site_drawing(site_bundle(), frame(), theme="kingfisher")
    tree = next(
        f
        for f in drawing.fills
        if f.element_id.startswith("SA TREE") and "TRUNK" not in f.element_id
    )
    assert tree.colour == theme.blend("#5a9c89", "#ffffff", 0.38) and tree.contour == "#3f7f6d"
    trunk = next(f for f in drawing.fills if f.element_id == "SA TREE TRUNK")
    assert trunk.colour == "#3f7f6d"
    heron = site_drawing(site_bundle(), frame(), theme="heron")
    canopy = next(
        f for f in heron.fills if f.element_id.startswith("SA TREE") and "TRUNK" not in f.element_id
    )
    assert canopy.colour == "#9c9c9c" and canopy.wash, "Heron's trees in its one ink (D233)"
    assert canopy.contour == theme.MONO_BLACK


def test_bus_stops_on_the_site_sheet_are_the_blue_ring_in_every_theme() -> None:
    from sun_study.site import osm

    for name in theme.site_theme_ids():
        bundle = site_bundle()
        bundle.bus_stops = (osm.Stop(LON + 0.0002, LAT + 0.0002, "Test St"),)
        drawing = site_drawing(bundle, frame(), theme=name)
        stop = next(f for f in drawing.fills if f.part == "Bus stops")
        assert stop.colour == "#ffffff" and stop.contour == "#2f7fd6", name
        letter = next(t for t in drawing.texts if t.part == "Bus stops")
        assert letter.colour == "#2f7fd6", name


def test_flamingo_and_canary_take_the_generators_settings() -> None:
    flamingo = theme.site_theme("flamingo").look
    assert flamingo.building_edge_mm == 1.5 and flamingo.wind_band == "#5ba8e1"
    assert (
        flamingo.lot_ink == theme.blend("#8c8c8c", "#ffffff", 0.6) and flamingo.lot_width_mm == 0.3
    )
    assert theme.site_theme("canary").base == "flamingo", (
        "as the generator's Canary draws on Flamingo"
    )
    for name in ("kingfisher", "canary"):
        assert theme.site_theme(name).look.lot_width_mm == 0.7, name
    assert theme.site_theme("heron").look.lot_width_mm == 0.3, "Heron's fine black lot line"
    assert flamingo.site_figure_style is None and flamingo.bitmap_mm is None, (
        "what Kingfisher took up in D227 and Flamingo did not"
    )
    assert flamingo.sun_band == ("#f7a21b", "#ffd12e") and flamingo.noise_pen == "#3f6fc2"


def test_a_preset_saved_under_a_former_style_name_still_draws_that_style() -> None:
    # The window imports tkinter, which the Linux runners do not have; the
    # window's own tests skip there the same way (test_app.py).
    pytest.importorskip("tkinter", reason="this machine has no tkinter")
    from sun_study.app.window import CONTEXT_STYLES, SITE_STYLES, _style_id

    assert list(CONTEXT_STYLES) == ["Flamingo", "Kingfisher", "Heron", "Canary"]
    assert list(SITE_STYLES) == list(CONTEXT_STYLES), "in the context sheet's order"
    assert _style_id("Conure", site=False) == "canary", "a preset saved before the rename"
    # The office legend is gone (D152): a preset that chose it names nothing, and the
    # sheet is drawn in the default.
    assert _style_id("Office", site=False) == "" and _style_id("Oatley", site=True) == ""
    assert _style_id("Heron", site=True) == "heron"
    assert _style_id("nonsense", site=False) == ""


def test_a_white_road_has_a_border_open_at_its_junctions() -> None:
    """D233: each road's strip outlined in a grey just outside the white, the
    outline cut wherever it runs inside another road's strip."""
    for name in ("flamingo", "kingfisher"):
        drawing = context_drawing(context_bundle(), frame(), theme=name)
        ink = theme.blend(theme.theme(name).rule, "#ffffff", 0.85)
        edges = [line for line in drawing.lines if line.part == "Streets" and line.colour == ink]
        assert edges, name
        strips = [f.rings[0] for f in drawing.fills if f.element_id == "SA STREET"]
        for line in edges:
            for (ax, ay), (bx, by) in pairwise(line.points):
                x, y = (ax + bx) / 2, (ay + by) / 2
                inside = [s for s in strips if point_in_ring(x, y, s)]
                assert all(
                    min(_off(x, y, a, b) for a, b in pairwise([*s, s[0]])) < 0.2 for s in inside
                ), "no border runs across a road"
