"""The flat shadow diagram's geometry: what is read out of a drawing, merged,
split between the rows and offered to Archicad. Nothing here needs Archicad."""

from __future__ import annotations

from typing import Any, cast

import pytest
from shapely.geometry import Polygon, box

from sun_study.archicad import shadow_flat
from sun_study.archicad.plan_sheet import PlanWindow


def _square(x: float, y: float, side: float, **more: object) -> dict[str, object]:
    """One polygon as the add-on hands it back: paper metres, closed."""
    xy = [x, y, x + side, y, x + side, y + side, x, y + side, x, y]
    return {"xy": xy, "ends": [5], "solid": True, "fillPen": 74, "pen": 0, **more}


def test_the_shadow_is_the_solid_polygons_in_its_pen_and_nothing_else() -> None:
    """A drawing of a document draws each fill twice, a solid polygon and the
    border of its hatch, and draws the surfaces too, in the transparent pen."""
    drawn = [
        _square(0.30, 0.30, 0.01),
        _square(0.30, 0.30, 0.01, solid=False, hatchPen=74),
        _square(0.40, 0.30, 0.01, fillPen=0),
        _square(0.50, 0.30, 0.01, fillPen=237),
    ]
    pieces = shadow_flat.shadow_pieces(drawn, 74, origin=(0.30, 0.30), scale=500.0)
    assert len(pieces) == 1
    assert pieces[0].bounds == pytest.approx((0.0, 0.0, 5.0, 5.0))


def test_a_piece_with_a_hole_keeps_it() -> None:
    xy = [
        0,
        0,
        0.1,
        0,
        0.1,
        0.1,
        0,
        0.1,
        0,
        0,
        0.04,
        0.04,
        0.06,
        0.04,
        0.06,
        0.06,
        0.04,
        0.06,
        0.04,
        0.04,
    ]
    piece = {"xy": xy, "ends": [5, 10], "solid": True, "fillPen": 74}
    (one,) = shadow_flat.shadow_pieces([piece], 74, origin=(0.0, 0.0), scale=100.0)
    assert len(one.interiors) == 1
    assert one.area == pytest.approx(100.0 - 4.0)


def test_pieces_a_hair_apart_are_one_shadow_and_the_window_cuts_it() -> None:
    """Archicad draws a shadow in a piece for every surface it falls on, and
    the pieces do not always meet to the last decimal."""
    pieces = [box(0.0, 0.0, 10.0, 10.0), box(10.0005, 0.0, 20.0, 10.0), box(40.0, 0.0, 50.0, 10.0)]
    whole = shadow_flat.merged(pieces)
    assert len(shadow_flat.drawable(whole)) == 2
    assert whole.area == pytest.approx(300.0, abs=0.1)
    cut = shadow_flat.merged(pieces, PlanWindow(5.0, -5.0, 45.0, 5.0))
    assert cut.area == pytest.approx((15.0 + 5.0) * 5.0, abs=0.1)
    assert shadow_flat.merged([]).is_empty


def test_a_row_is_seen_only_where_no_row_above_it_casts_a_shadow() -> None:
    """The stack's split, by subtracting: the rows bottom to top, the top one
    whole, each one under it what it adds."""
    existing = box(0.0, 0.0, 10.0, 10.0)
    proposed = box(5.0, 0.0, 20.0, 10.0)
    envelope = box(5.0, 0.0, 30.0, 10.0)
    seen = shadow_flat.seen_of_each(
        [("ENVELOPE", envelope), ("PROPOSED", proposed), ("EXISTING", existing)]
    )
    assert seen["EXISTING"].equals(existing)
    assert seen["PROPOSED"].area == pytest.approx(100.0)
    assert seen["PROPOSED"].bounds == pytest.approx((10.0, 0.0, 20.0, 10.0))
    assert seen["ENVELOPE"].bounds == pytest.approx((20.0, 0.0, 30.0, 10.0))
    total = sum(part.area for part in seen.values())
    assert total == pytest.approx(300.0), "no two fills lie over one another"


def test_what_archicad_is_offered_is_on_the_millimetre_grid_and_has_no_slivers() -> None:
    """Archicad refused 75 of 629 outlines the geometry library called valid,
    and 13 once they were on a grid: a vertex a fraction of a millimetre off
    a line reads to it as an outline crossing itself."""
    ragged = Polygon([(0.0, 0.0), (10.00004, 0.00003), (10.0, 10.0), (0.00002, 9.99996)])
    sliver = box(50.0, 0.0, 50.4, 0.4)
    parts = shadow_flat.drawable(ragged.union(sliver))
    assert len(parts) == 1
    for x, y in parts[0].exterior.coords:
        assert x == pytest.approx(round(x, 3), abs=1e-9) and y == pytest.approx(
            round(y, 3), abs=1e-9
        )
    assert parts[0].exterior.is_ccw, "every outline turned the one way"
    assert shadow_flat.drawable(Polygon()) == []


def test_an_outline_archicad_refuses_can_be_cut_so_no_piece_has_a_hole() -> None:
    holed = (
        box(0.0, 0.0, 30.0, 10.0)
        .difference(box(4.0, 4.0, 6.0, 6.0))
        .difference(box(20.0, 2.0, 24.0, 8.0))
    )
    pieces = shadow_flat.without_holes(shadow_flat.drawable(holed)[0])
    assert len(pieces) > 1
    assert all(not piece.interiors for piece in pieces)
    assert sum(piece.area for piece in pieces) == pytest.approx(holed.area, abs=0.01)
    plain = box(0.0, 0.0, 5.0, 5.0)
    assert shadow_flat.without_holes(plain) == [plain]


def test_the_dashed_outline_is_the_outside_of_each_part_closed() -> None:
    """The outside only: a lit courtyard is a hole in the fill, and a second
    ring inside the first would read as another building's shadow."""
    shadow = (
        box(0.0, 0.0, 20.0, 20.0)
        .difference(box(8.0, 8.0, 12.0, 12.0))
        .union(box(40.0, 0.0, 41.0, 1.0))
    )
    rings = shadow_flat.outline_rings(shadow)
    assert len(rings) == 1, "the courtyard is not outlined, and nor is a scrap"
    assert rings[0][0] == rings[0][-1]
    assert Polygon(rings[0]).area == pytest.approx(400.0)


def test_only_what_a_cell_shows_is_read() -> None:
    """Half a kilometre of context each way is several times a cell at any
    scale worth drawing at, and the cell's frame would clip the rest off."""
    everything = PlanWindow(-580.0, -590.0, 580.0, 590.0)
    shown = shadow_flat.window_a_cell_shows(everything, (175.0, 158.0), 1500.0)
    assert shown.centre == pytest.approx(everything.centre)
    assert (shown.width, shown.height) == pytest.approx((262.5, 237.0))
    small = PlanWindow(0.0, 0.0, 40.0, 30.0)
    assert shadow_flat.window_a_cell_shows(small, (175.0, 158.0), 1500.0) == small
    assert shadow_flat.hour_pitch(shown) == pytest.approx(262.5 * 1.25)
    assert shadow_flat.hour_pitch(small) == pytest.approx(60.0), "never nearer than 20 m"


def test_a_rows_own_shadow_is_its_largest_part_whole() -> None:
    """A road set into the terrain was drawn dark at every hour, the same
    shape each time, a block from the building; and the building shades its
    own roofs. Neither is the shadow the outline is of."""
    cast = box(0.0, 0.0, 60.0, 30.0).difference(box(20.0, 10.0, 30.0, 20.0))
    beside = box(60.5, 0.0, 70.0, 30.0)  # all but touching: the same shadow
    road = box(-200.0, 0.0, -170.0, 12.0)
    own = shadow_flat.own_shadow(cast.union(beside).union(road))
    assert own.geom_type == "Polygon" and not own.interiors
    assert own.bounds == pytest.approx((0.0, 0.0, 70.0, 30.0), abs=0.01)
    assert len(shadow_flat.outline_rings(own)) == 1
    assert shadow_flat.own_shadow(Polygon()).is_empty


def test_an_outline_is_the_rows_colour_at_full_strength() -> None:
    """The proposal's legend blue is pale, to be read through, and came out a
    green pen when it was only darkened."""
    red, green, blue = shadow_flat.outline_colour((156, 172, 191))
    assert blue > 200 and blue > green > red and red < 30
    assert shadow_flat.outline_colour((235, 235, 235)) == (60, 60, 60)


def test_the_smaller_own_shadow_is_put_over_the_larger() -> None:
    from shapely.geometry import box

    from sun_study.archicad.shadow_flat import seen_of_each, smaller_above

    neighbours = box(0, 0, 10, 10)
    envelope = box(8, 0, 20, 10)
    proposal = box(8, 0, 30, 10)
    stack = [("LEP", envelope), ("PROPOSED", proposal), ("EXISTING", neighbours)]
    ordered = smaller_above(stack, {"LEP": 120.0, "PROPOSED": 220.0})
    assert [label for label, _ in ordered] == ["PROPOSED", "LEP", "EXISTING"]
    seen = seen_of_each(ordered)
    assert seen["LEP"].area == 100.0
    assert seen["PROPOSED"].area == 100.0
    # Already the smaller on top: left as it is.
    assert smaller_above(ordered, {"LEP": 120.0, "PROPOSED": 220.0}) == ordered


def test_every_hour_series_carries_one_outline_an_hour_and_the_way_it_runs() -> None:
    import datetime as dt
    from types import SimpleNamespace

    from shapely.geometry import box

    from sun_study.archicad.shadow_flat import every_hour_series

    nine = dt.datetime(2026, 6, 21, 9)
    noon = dt.datetime(2026, 6, 21, 12)
    plans = [SimpleNamespace(when=nine, label="9AM"), SimpleNamespace(when=noon, label="12PM")]
    alone = {("PROPOSED", nine): box(-60, 0, 10, 10), ("PROPOSED", noon): box(0, 0, 10, 40)}
    series = every_hour_series("PROPOSED", plans, alone)
    first, second = series.instants
    assert first.label == "9AM" and len(first.outlines["PROPOSED"]) == 1
    assert first.shadow_direction is not None and first.shadow_direction[0] < -0.9
    assert second.shadow_direction is not None and second.shadow_direction[1] > 0.9


def test_an_outline_where_the_shadow_falls_steps_back_on_a_lit_roof() -> None:
    """On bare ground the proposal's shadow runs 100 m; a neighbour's roof
    catches it short, so the far end of that roof is in the sun, and the
    outline that ran across it said shadow where there is none."""
    reach = box(0.0, 0.0, 100.0, 20.0)
    roofs = box(60.0, -10.0, 110.0, 30.0)
    lit = box(80.0, -10.0, 110.0, 30.0)  # the roof's far end, past the shadow on it
    standing = box(-20.0, -40.0, 120.0, -5.0)  # what stands shades a street beside
    with_row = standing.union(reach.difference(lit))
    fallen = shadow_flat.fallen_shadow(reach, with_row, standing, roofs)
    assert fallen.bounds == pytest.approx((0.0, 0.0, 80.0, 20.0), abs=0.2)
    assert len(shadow_flat.outline_rings(fallen)) == 1


def test_in_the_shade_of_what_stands_the_outline_keeps_the_ground_and_not_the_roofs() -> None:
    """No document says where the proposal's shadow lies inside a shadow
    that is there already: in a street it is the ground's reach; on a roof
    it is not known, and is not drawn."""
    reach = box(0.0, 0.0, 100.0, 20.0)
    street = box(30.0, -30.0, 50.0, 50.0)  # shaded already, and ground
    roof = box(70.0, -30.0, 120.0, 50.0)  # shaded already, and a neighbour's
    standing = street.union(roof)
    with_row = standing.union(reach)
    fallen = shadow_flat.fallen_shadow(reach, with_row, standing, roof)
    assert fallen.bounds == pytest.approx((0.0, 0.0, 70.0, 20.0), abs=0.2)
    assert fallen.area == pytest.approx(70.0 * 20.0, rel=0.01), "the street is not a gap"
    assert shadow_flat.fallen_shadow(Polygon(), with_row, standing, roof).is_empty


def test_the_outline_where_it_falls_still_starts_from_the_building() -> None:
    """The building's own roof is in the sun, and so no part of what it
    adds; the hours' own shadows share the ground it stands on."""
    nine = box(-60.0, 0.0, 10.0, 10.0)
    noon = box(0.0, 0.0, 10.0, 40.0)
    building = shadow_flat.stood_on_every_hour([nine, Polygon(), noon])
    assert building.bounds == pytest.approx((0.0, 0.0, 10.0, 10.0))
    with_row = nine.difference(building)  # its roof is lit
    fallen = shadow_flat.fallen_shadow(nine, with_row, Polygon(), Polygon(), building)
    assert fallen.area == pytest.approx(700.0, rel=0.01)
    without = shadow_flat.fallen_shadow(nine, with_row, Polygon(), Polygon())
    assert without.area == pytest.approx(600.0, rel=0.01)


def test_a_scrap_between_two_documents_is_not_outlined() -> None:
    reach = box(0.0, 0.0, 100.0, 20.0)
    standing = box(40.0, -20.0, 120.0, 40.0)
    scrap = box(60.0, 5.0, 90.0, 5.2)  # the two documents' shared shadow, a hair apart
    with_row = standing.union(reach).union(scrap)
    fallen = shadow_flat.fallen_shadow(
        reach, with_row, standing.difference(scrap), standing.buffer(1.0)
    )
    assert len(shadow_flat.outline_rings(fallen)) == 1
    assert fallen.bounds == pytest.approx((0.0, 0.0, 40.0, 20.0), abs=0.2)


def test_with_no_pen_every_surface_is_read_and_not_the_drawings_ground() -> None:
    square = [0.0, 0.0, 0.01, 0.0, 0.01, 0.01, 0.0, 0.01, 0.0, 0.0]
    frame = [-1.0, -1.0, 1.0, -1.0, 1.0, 1.0, -1.0, 1.0, -1.0, -1.0]
    drawn = [
        {"solid": True, "fillPen": -1, "xy": frame, "ends": [5]},
        {"solid": True, "fillPen": 0, "xy": square, "ends": [5]},
        {"solid": False, "fillPen": 237, "xy": square, "ends": [5]},
    ]
    pieces = shadow_flat.shadow_pieces(drawn, None, origin=(0.0, 0.0), scale=1000.0)
    assert [piece.area for piece in pieces] == pytest.approx([100.0])


def test_five_proposals_are_each_outlined_in_a_colour_of_their_own() -> None:
    """The designed row in its own blue, and the four under it in four
    colours: a fifth proposal took the first one's magenta."""
    rows = [
        shadow_flat.FlatRow(
            label=label,
            rgb=(156, 172, 191),
            shadow_pen=74,
            documents=(),
            alone=(object(),),  # type: ignore[arg-type]
        )
        for label in ("PROPOSED 5", "PROPOSED 4", "PROPOSED 3", "PROPOSED 2", "PROPOSED")
    ]
    colours = shadow_flat.outline_colours(rows)
    assert len(set(colours.values())) == 5
    assert colours["PROPOSED"] == shadow_flat.outline_colour((156, 172, 191))


# -- D219: some rows kept live -----------------------------------------------


def test_the_rows_drawn_as_fills_are_cut_into_bands_at_the_live_rows() -> None:
    """D220: every live row keeps its place in the stack. The rows drawn as
    fills under, between and over the live ones are each a band, a worksheet
    of its own, and the cell's levels run bottom to top."""
    order = ["PROPOSED 2", "PROPOSED", "EXISTING ON SITE", "FUTURE", "EXISTING"]

    assert shadow_flat.fill_bands(order, ["proposed", "PROPOSED 2"]) == (
        ("PROPOSED 2", "PROPOSED", 0),
        (("EXISTING ON SITE", "FUTURE", "EXISTING"),),
    ), "the context as fills over the proposals, live"
    assert shadow_flat.fill_bands(order, ["EXISTING"]) == (
        (0, "EXISTING"),
        (("PROPOSED 2", "PROPOSED", "EXISTING ON SITE", "FUTURE"),),
    )
    assert shadow_flat.fill_bands(order, ["PROPOSED"]) == (
        (0, "PROPOSED", 1),
        (("PROPOSED 2",), ("EXISTING ON SITE", "FUTURE", "EXISTING")),
    ), "the option as fills under the live design, the context as fills over it"
    assert shadow_flat.fill_bands(order, ["PROPOSED", "FUTURE"]) == (
        (0, "PROPOSED", 1, "FUTURE", 2),
        (("PROPOSED 2",), ("EXISTING ON SITE",), ("EXISTING",)),
    )
    assert shadow_flat.fill_bands(order, []) == ((0,), (tuple(order),))
    assert shadow_flat.fill_bands(order, order) == (tuple(order), ())


def test_a_band_under_a_live_row_is_named_for_it_and_the_top_band_as_always() -> None:
    """The top band's worksheet keeps the one worksheet's name, so a run
    with no live row in the middle names nothing new; a band under a live
    row carries the row right above it."""
    levels = (0, "CURRENT PROPOSED", 1, "Future", 2)

    assert shadow_flat.band_word(levels, 2) == ""
    assert shadow_flat.band_word(levels, 1) == " UNDER FUTURE"
    assert shadow_flat.band_word(levels, 0) == " UNDER CURRENT PROPOSED"
    assert shadow_flat.band_word((0, "PROPOSED"), 0) == "", "the only band is the top one"


def test_a_band_fills_its_own_rows_and_only_the_top_band_draws_the_outlines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D220: each band's worksheet fills that band's rows alone; the dashed
    outlines, of every row with a shadow of its own, are drawn once, in the
    top band's worksheet, over every band."""
    import datetime as dt

    when = dt.datetime(2024, 6, 21, 9, 0)
    drawn: list[list[str]] = []
    lines: list[int] = []

    class Answering:
        def run_tapir(self, command: str, body: dict[str, Any]) -> dict[str, Any]:
            if command == "CreatePolylines":
                lines.append(len(body["polylinesData"]))
            return {}

    def draw_all(_c: object, fills: Any) -> list[int]:
        drawn.append([one.get("elementId", one.get("id", "")) for one in fills])
        return []

    monkeypatch.setattr(shadow_flat, "ensure_worksheet", lambda *_a, **_k: (0, "WS", None))
    monkeypatch.setattr(
        shadow_flat, "ensure_layer", lambda *_a, **_k: type("Layer", (), {"index": 7})()
    )
    monkeypatch.setattr(shadow_flat, "attribute_index", lambda *_a, **_k: 1)
    monkeypatch.setattr(shadow_flat, "pen_table", lambda *_a, **_k: ())
    monkeypatch.setattr(shadow_flat, "clear_layer", lambda *_a, **_k: None)
    monkeypatch.setattr(shadow_flat, "_draw_all", draw_all)

    option = shadow_flat.FlatRow("14 ST", (192, 182, 214), 1, (), alone=("x",))  # type: ignore[arg-type]
    existing = shadow_flat.FlatRow("EXISTING", (235, 235, 235), 2, ())
    rows = [option, existing]
    whole = {("14 ST", when): box(0, 0, 40, 40), ("EXISTING", when): box(30, 0, 60, 40)}
    alone = {("14 ST", when): box(0, 0, 40, 40)}
    window = PlanWindow(-100.0, -100.0, 100.0, 100.0)

    _, under, under_lines, _ = shadow_flat.draw_flat_worksheet(
        Answering(),  # type: ignore[arg-type]
        rows,
        [when],
        whole,
        alone,
        name="UNDER",
        window=window,
        fill={"14 ST"},
        outline=False,
    )
    _, top, top_lines, _ = shadow_flat.draw_flat_worksheet(
        Answering(),  # type: ignore[arg-type]
        rows,
        [when],
        whole,
        alone,
        name="TOP",
        window=window,
        fill={"EXISTING"},
    )

    assert under >= 1 and top >= 1
    assert all("14 ST" in word for word in drawn[0]), "the band under fills the option alone"
    assert all("EXISTING" in word for word in drawn[1]), "the top band fills the context alone"
    assert under_lines == 0 and top_lines >= 1, "the option's outline is in the top band"
    assert len(lines) == 1, "one batch of outlines, from the top band"


def test_the_every_hour_drawings_scale_reaches_its_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    """D229: a scale asked of the every-hour drawing read out of the
    documents is the scale its sheet is built at; none leaves it fitted."""
    from types import SimpleNamespace

    from sun_study import cli

    asked: list[object] = []
    drawn = SimpleNamespace(describe=lambda: "", all_hours_extents={})
    monkeypatch.setattr(cli, "ensure_model_database", lambda _connection: None)
    monkeypatch.setattr(cli, "draw_shadow_series", lambda *_a, **_k: drawn)
    monkeypatch.setattr(shadow_flat, "every_hour_series", lambda *_a: SimpleNamespace(instants=()))

    def build(*_a: object, **kwargs: object) -> SimpleNamespace:
        asked.append(kwargs.get("all_hours_scale"))
        return SimpleNamespace(describe=lambda: "")

    monkeypatch.setattr(cli, "build_shadow_sheets", build)
    clock = SimpleNamespace(said=lambda words: words)
    for scale in (500.0, None):
        cli._every_hour_from_documents(
            cast(Any, None),
            [],
            "PROPOSED",
            {},
            every_hour=shadow_flat.EveryHour(only=True, scale=scale),
            master_layout=None,
            subset=None,
            sheets="one",
            clock=cast(Any, clock),
        )
    assert asked == [500.0, None]


def _necked() -> Any:
    """Two squares joined by a neck thinner than the grid: snapped, it parts
    into a multipolygon."""
    from shapely.geometry import Polygon

    return Polygon(
        [
            (0, 0),
            (10, 0),
            (10, 5),
            (20, 5.0002),
            (20, 0),
            (30, 0),
            (30, 10),
            (20, 10),
            (20, 5.0006),
            (10, 5.0004),
            (10, 10),
            (0, 10),
        ]
    )


def test_a_polygon_that_parts_on_the_grid_inside_a_collection_is_still_drawn() -> None:
    """Darlinghurst, 13:00 on 17 December 2026: 2,600 m2 of the existing
    shadow never became fills. Snapped to the grid, a collection holds the
    parted polygon as a multipolygon, and only its top level was read."""
    from shapely.geometry import GeometryCollection, LineString, box

    shadow = GeometryCollection([_necked(), box(40, 0, 50, 10), LineString([(60, 0), (61, 0)])])
    drawn = shadow_flat.drawable(shadow)
    assert sum(part.area for part in drawn) == pytest.approx(300.0, abs=0.01)
    assert len(drawn) == 3


def test_casting_onto_the_design_leaves_every_row_an_area_and_nothing_else() -> None:
    """A neighbour's shadow that meets the footprint along an edge leaves a
    line in the overlay; the rows come back as area only (D246)."""
    import datetime as dt

    from shapely.geometry import box

    noon = dt.datetime(2026, 6, 21, 12, 0)
    footprint = box(0, 0, 10, 10)
    whole = {
        ("EXISTING", noon): box(-20, -20, 5, 0).union(box(10, 0, 20, 5)),
        ("LEP", noon): box(-5, -5, 15, 15),
        ("PROPOSED", noon): box(10, 0, 20, 5).union(box(2, 2, 4, 4)).union(box(3, 10, 6, 12)),
    }
    alone = {("PROPOSED", noon): box(10, 0, 20, 5)}
    out, on_roofs = shadow_flat.onto_design(
        whole,
        alone,
        design="PROPOSED",
        footprint=footprint,
        receives="EXISTING",
        cut=["EXISTING", "LEP"],
        hours=[noon],
    )
    for label in ("EXISTING", "LEP"):
        assert out[(label, noon)].geom_type in ("Polygon", "MultiPolygon"), label
    assert on_roofs[noon] == pytest.approx(4.0)
    assert out[("EXISTING", noon)].area == pytest.approx(500 + 50 + 4)


def test_a_document_drawn_over_a_patch_of_the_plan_is_cut_short() -> None:
    """Darlinghurst, 18 December 2026: made while the 3D window showed a
    marquee, every document drew 54 x 39 m of a 256 x 237 m window (D248)."""
    window = PlanWindow(x_min=-127.75, y_min=-118.5, x_max=127.75, y_max=118.5)
    patch = {"xMin": 0.508315712, "yMin": 0.284056916, "xMax": 0.544334224, "yMax": 0.309975603}
    cut = shadow_flat.cut_short(patch, scale=1500, window=window)
    assert cut is not None
    assert cut[0] == pytest.approx(54.0, abs=0.1)
    assert cut[1] == pytest.approx(38.9, abs=0.1)
    message = shadow_flat.documents_cut_message(cut, window)
    assert "54 x 39 m of the 256 x 237 m plan" in message
    assert "Show All in 3D" in message


def test_a_document_that_fills_the_plan_is_not_cut_short() -> None:
    window = PlanWindow(x_min=-127.75, y_min=-118.5, x_max=127.75, y_max=118.5)
    whole = {"xMin": 0.440666665, "yMin": 0.217999999, "xMax": 0.611000001, "yMax": 0.376000001}
    assert shadow_flat.cut_short(whole, scale=1500, window=window) is None
    # One way across is enough: a long street of neighbours is not a cut.
    strip = {"xMin": 0.44, "yMin": 0.30, "xMax": 0.61, "yMax": 0.31}
    assert shadow_flat.cut_short(strip, scale=1500, window=window) is None
    assert shadow_flat.cut_short(None, scale=1500, window=window) is None
    assert shadow_flat.cut_short({"xMin": 0.4}, scale=1500, window=window) is None


def test_a_compared_row_keeps_its_colour_when_the_design_is_live() -> None:
    """D253: counted over the fills alone, the row under a live design was
    outlined in the design's own blue."""
    from sun_study.archicad import shadow_flat

    colours = shadow_flat.scenario_outlines(
        [("TOD", (207, 215, 224)), ("LEP", (175, 191, 204)), ("PROPOSED", (156, 172, 191))]
    )
    assert colours["LEP"] == (79, 154, 30)
    assert colours["TOD"] == (255, 160, 30)
    assert colours["PROPOSED"] == shadow_flat.outline_colour((156, 172, 191))
    row = shadow_flat.FlatRow("LEP", (175, 191, 204), 5, (), (), outline=colours["LEP"])
    assert row.outline == (79, 154, 30)
