"""The solar analysis sheets on a master whose title block runs along the foot.

Every case here was a sheet of the promo sample on Archicad 26 (17 December
2026): plans dealt over the title block, communal plans shrunk to fit and
printing empty, the apartments sheet blank, labels standing on each other.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from sun_study.archicad.connection import ArchicadError
from sun_study.archicad.draw import BandStyle
from sun_study.archicad.layout import (
    LayoutSheet,
    clear_of_title_block,
    tile_positions,
    title_block_strips,
)
from sun_study.archicad.paper import StudyElements
from sun_study.archicad.sheets import (
    LABEL_FLOOR_MM,
    LEGEND_COLUMN_MM,
    TITLE_BLOCK_MM,
    TableRow,
    lay_study_on_sheet,
    legend_place,
    place_by_origin,
)

#: The A1 landscape master of the promo sample, as Archicad 26 reports it.
A1 = LayoutSheet(
    width_mm=841.0, height_mm=594.0, left_mm=30.0, top_mm=15.0, right_mm=15.0, bottom_mm=15.0
)
#: Its title block along the foot and the scale bar standing on it, in mm.
SAMPLE_BLOCKS = [(30.0, 15.0, 826.0, 51.0), (30.0, 51.0, 269.0, 58.0)]


def test_a_title_block_along_the_foot_is_kept_clear_scale_bar_and_all() -> None:
    left, top, right, bottom = title_block_strips(A1, SAMPLE_BLOCKS)

    assert (left, top, right) == (0.0, 0.0, 0.0)
    assert bottom == pytest.approx(58.0 - 15.0 + 6.0), "up to the scale bar's top, and a gap"


def test_a_title_block_down_the_right_is_kept_clear() -> None:
    portrait = LayoutSheet(
        width_mm=841.0, height_mm=594.0, left_mm=15.0, top_mm=15.0, right_mm=15.0, bottom_mm=15.0
    )
    _, _, right, bottom = title_block_strips(portrait, [(744.0, 15.0, 826.0, 579.0)])

    assert right == pytest.approx(826.0 - 744.0 + 6.0)
    assert bottom == 0.0


def test_a_logo_in_the_middle_or_a_border_round_the_page_is_not_a_title_block() -> None:
    logo = (400.0, 300.0, 450.0, 330.0)
    border = (30.0, 15.0, 826.0, 579.0)

    assert title_block_strips(A1, [logo]) == (0.0, 0.0, 0.0, 0.0)
    assert title_block_strips(A1, [border]) == (0.0, 0.0, 0.0, 0.0)


class _Master:
    """A connection that answers for one master and its drawings."""

    def __init__(self, drawings: list[dict[str, Any]] | None, *, refuse: bool = False) -> None:
        self.drawings = drawings
        self.refuse = refuse

    def run_tapir(self, command: str, _body: dict[str, Any]) -> dict[str, Any]:
        assert command == "GetDatabaseIdFromNavigatorItemId"
        if self.refuse:
            raise ArchicadError("unknown command")
        return {"databases": [{"databaseId": {"guid": "master-db"}}]}

    def run_loriini(self, command: str, body: dict[str, Any]) -> dict[str, Any]:
        assert command == "GetDrawings"
        assert body == {"layoutDatabaseId": {"guid": "master-db"}}
        return {"drawings": self.drawings or []}


def _bounds(x0: float, y0: float, x1: float, y1: float) -> dict[str, Any]:
    return {"bounds": {"xMin": x0 / 1000, "yMin": y0 / 1000, "xMax": x1 / 1000, "yMax": y1 / 1000}}


def test_the_master_is_read_for_its_title_block_and_the_sheet_marked_measured() -> None:
    master = _Master([_bounds(*box) for box in SAMPLE_BLOCKS])

    sheet = clear_of_title_block(master, A1, "master-item")  # type: ignore[arg-type]

    assert sheet.title_block_measured
    assert sheet.bottom_mm == pytest.approx(15.0 + 43.0 + 6.0)
    assert (sheet.left_mm, sheet.top_mm, sheet.right_mm) == (30.0, 15.0, 15.0)


def test_a_master_that_will_not_say_keeps_the_strip_the_studies_always_kept() -> None:
    refused = clear_of_title_block(_Master(None, refuse=True), A1, "master-item")  # type: ignore[arg-type]
    bare = clear_of_title_block(_Master([]), A1, "master-item")  # type: ignore[arg-type]

    assert refused == A1 and not refused.title_block_measured
    assert bare == A1 and not bare.title_block_measured


def test_plans_are_dealt_up_from_the_bottom_margin_not_the_top_one() -> None:
    """Rows were measured from the top margin, 15 mm; with the title block
    taken into the bottom margin, 64 mm, the lowest row stood over it."""
    sheet = clear_of_title_block(
        _Master([_bounds(*box) for box in SAMPLE_BLOCKS]),  # type: ignore[arg-type]
        A1,
        "master-item",
    )
    tile = (0.39, 0.23)
    tiling = tile_positions(sheet, 4, tile)

    lowest = min(y for _, y in tiling.positions) - tile[1] * tiling.fit / 2.0
    highest = max(y for _, y in tiling.positions) + tile[1] * tiling.fit / 2.0
    assert lowest >= sheet.bottom_mm / 1000 - 1e-9, "clear of the title block"
    assert highest <= (sheet.height_mm - sheet.top_mm) / 1000 + 1e-9, "and of the top margin"


def test_the_legend_column_needs_no_assumed_title_block_once_it_is_measured() -> None:
    measured = LayoutSheet(
        width_mm=841.0,
        height_mm=594.0,
        left_mm=30.0,
        top_mm=15.0,
        right_mm=15.0,
        bottom_mm=64.0,
        title_block_measured=True,
    )
    assumed = LayoutSheet(width_mm=841.0, height_mm=594.0, left_mm=30.0, top_mm=15.0, right_mm=15.0)

    x_measured, _ = legend_place(measured)
    x_assumed, _ = legend_place(assumed)

    assert x_measured == pytest.approx((826.0 - LEGEND_COLUMN_MM) / 1000)
    assert x_assumed == pytest.approx(x_measured - TITLE_BLOCK_MM / 1000)


class _Layout:
    """A connection standing in a layout of named drawings."""

    def __init__(self, names: list[str], *, refuse_ratio: bool = False) -> None:
        self.names = names
        self.refuse_ratio = refuse_ratio
        self.ratio_set: float | None = None
        self.arranged: dict[str, Any] | None = None
        self.created: list[tuple[str, dict[str, Any]]] = []

    def run_loriini(self, command: str, body: dict[str, Any]) -> dict[str, Any]:
        if command == "GetDrawings":
            return {"drawings": [{"guid": f"g-{name}", "name": name} for name in self.names]}
        if command == "ArrangeDrawings":
            self.arranged = body
            return {"success": True}
        if command == "SetCurrentDatabase":
            return {"success": True}
        if command in {"CreateTexts", "CreateFills", "CreatePolylines"}:
            self.created.append((command, body))
            key = next(iter(body))
            return {"elements": [{"elementId": {"guid": "x"}} for _ in body[key]]}
        raise AssertionError(command)

    def run_tapir(self, command: str, body: dict[str, Any]) -> dict[str, Any]:
        if command == "SetDetailsOfElements":
            if self.refuse_ratio:
                raise ArchicadError("refused")
            ratios = {
                row["details"]["typeSpecificDetails"]["ratio"]
                for row in body["elementsWithDetails"]
            }
            assert len(ratios) == 1
            self.ratio_set = ratios.pop()
            return {"executionResults": [{"success": True}]}
        if command == "CreateHatches":
            self.created.append((command, body))
            return {"elements": [{"elementId": {"guid": "x"}} for _ in body["hatchesData"]]}
        raise AssertionError(command)

    def run(self, command: str, _body: dict[str, Any] | None = None) -> dict[str, Any]:
        raise AssertionError(command)


#: The communal plans of the promo sample: 133 m by 68 m at 1:300.
COMMUNAL_ZOOM = (345.86, 451.72, 479.19, 519.86)


def test_a_shrunk_plan_keeps_its_building_inside_its_frame() -> None:
    """At 87% the communal plans printed empty: the drawing shrank about a
    corner of the whole storey while the frame stayed where it was. Pinned by
    the origin, the frame is the zoom box at the shrunk scale."""
    names = [f"Communal {hour}" for hour in ("09:00", "10:00", "11:00", "12:00", "13:00")]
    layout = _Layout(names)
    sheet = LayoutSheet(
        width_mm=841.0, height_mm=594.0, left_mm=30.0, top_mm=15.0, right_mm=15.0, bottom_mm=64.0
    )

    laid = place_by_origin(
        layout,  # type: ignore[arg-type]
        "layout-db",
        sheet,
        names=names,
        zoom=COMMUNAL_ZOOM,
        scale=300.0,
    )

    assert laid.ratio < 1.0 and layout.ratio_set == pytest.approx(laid.ratio)
    assert layout.arranged is not None and layout.arranged["anchor"] == "origin"
    x0, y0, x1, y1 = COMMUNAL_ZOOM
    k = laid.ratio / 300.0
    for row, (_, frame) in zip(layout.arranged["drawings"], laid.frames, strict=True):
        clip = row["frame"]
        # Both corners of the zoom box land exactly on the corners of the clip.
        assert frame.point(x0, y0) == pytest.approx((clip["xMin"], clip["yMin"]))
        assert frame.point(x1, y1) == pytest.approx((clip["xMax"], clip["yMax"]))
        assert clip["xMax"] - clip["xMin"] == pytest.approx((x1 - x0) * k)
        assert (row["x"], row["y"]) == pytest.approx(frame.origin)
        assert clip["yMin"] >= sheet.bottom_mm / 1000 - 1e-9, "and clear of the title block"


def test_a_plan_that_fits_is_left_at_its_scale() -> None:
    layout = _Layout(["Communal 09:00"])

    laid = place_by_origin(
        layout,  # type: ignore[arg-type]
        "layout-db",
        A1,
        names=["Communal 09:00"],
        zoom=COMMUNAL_ZOOM,
        scale=300.0,
    )

    assert laid.ratio == 1.0 and layout.ratio_set is None


def test_a_drawing_not_on_the_layout_is_named_and_the_rest_still_placed() -> None:
    layout = _Layout(["Communal 09:00"])

    laid = place_by_origin(
        layout,  # type: ignore[arg-type]
        "layout-db",
        A1,
        names=["Communal 09:00", "Communal 10:00"],
        zoom=COMMUNAL_ZOOM,
        scale=300.0,
    )

    assert [name for name, _ in laid.frames] == ["Communal 09:00"]
    assert laid.missing == ("Communal 10:00",)
    assert "not found on the layout: Communal 10:00" in laid.describe()


def test_labels_shrink_with_their_plan_and_the_unreadable_are_left_off() -> None:
    names = [f"Level {n}" for n in range(10)]
    layout = _Layout(names)
    big = {"coordinate": {"x": 400.0, "y": 470.0, "z": 0.0}, "text": "A101", "height": 2.5}
    small = {"coordinate": {"x": 410.0, "y": 470.0, "z": 0.0}, "text": "note", "height": 1.5}
    held = StudyElements(fills=[], polylines=[], texts=[big, small])

    report, _ = lay_study_on_sheet(
        layout,  # type: ignore[arg-type]
        "layout-db",
        A1,
        drawings=[(name, held) for name in names],
        zoom=(354.94, 419.65, 471.24, 511.20),
        scale=200.0,
    )

    # Ten storeys at 1:200 on an A1: about 30%, as the promo sample's A506.
    assert 0.25 < report.ratio < 0.35
    heights = [
        text["height"]
        for command, body in layout.created
        if command == "CreateTexts"
        for text in body["texts"]
    ]
    assert heights, "the labels that stay readable are drawn"
    assert all(height >= LABEL_FLOOR_MM for height in heights)
    assert all(height == pytest.approx(2.5 * report.ratio) for height in heights)
    assert len(heights) == len(names), "every apartment keeps its 2.5 mm label, shrunk"
    assert report.labels_left_off == len(names), "the 1.5 mm note, under the floor shrunk"
    assert "10 labels left off" in report.describe()


def test_a_band_row_reads_as_apartments_where_it_counts_them() -> None:
    from sun_study.cli import apartment_band_rows

    bands = [
        BandStyle("No sun", 1.0, 1),
        BandStyle("< 2 hrs", 120.0, 2),
        BandStyle("2+ hrs", math.inf, 3),
    ]
    rows = apartment_band_rows([0.0, 0.0, 30.0, 150.0, 200.0, 240.0, 120.0, 119.0], bands)

    assert [row.label for row in rows] == ["2+ hrs", "< 2 hrs", "No sun"], "top band first"
    assert [row.count for row in rows] == [4, 2, 2]
    assert rows[0].share == pytest.approx(0.5)
    assert rows[0].figures.split() == ["4", "apartments", "50.0%"]
    assert "m²" in TableRow("Lawn", 120.0, 0.25).figures, "an area row is unchanged"


def _zone(guid: str, element_id: str, zone_name: str) -> Any:
    import numpy as np

    from sun_study.core.geometry import TriangleMesh
    from sun_study.ingest.ifc import IfcElement

    return IfcElement(
        global_id=guid,
        ifc_class="IfcSpace",
        name=element_id,
        long_name=zone_name,
        predefined_type="",
        storey=None,
        mesh=TriangleMesh(np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)),
    )


def test_flats_whose_ids_are_all_the_same_are_named_by_their_zone_names() -> None:
    """The promo sample: every ID "Zone-01", every Zone named after its flat."""
    from sun_study.pipeline import apartment_names

    zones = [
        _zone("g1", "Zone-01", "A212"),
        _zone("g2", "Zone-01", "A312"),
        _zone("g3", "Zone-01", ""),
    ]

    assert apartment_names(zones, ["g1", "g2", "g3"]) == {
        "g1": "A212",
        "g2": "A312",
        "g3": "Zone-01",
    }


def test_flats_numbered_in_their_ids_keep_those_numbers() -> None:
    """The practice's own projects: "A.401" in the ID, "2 BED" in the name."""
    from sun_study.pipeline import apartment_names

    zones = [_zone("g1", "A.401", "2 BED"), _zone("g2", "A.402", "2 BED"), _zone("g3", "", "")]

    assert apartment_names(zones, ["g1", "g2", "g3"]) == {"g1": "A.401", "g2": "A.402", "g3": "g3"}


def test_a_table_in_the_legend_column_fits_the_column_title_and_all() -> None:
    from sun_study.archicad.sheets import CHARACTER_WIDTH, LEGEND_GAP_MM, draw_table

    layout = _Layout([])
    rows = [TableRow(f"{hour:02d}:00", 1234.5, 0.123, fill_pen=5) for hour in range(9, 16)]
    title = "Sunlit communal open space by hour, 21 June"

    draw_table(
        layout,  # type: ignore[arg-type]
        "layout-db",
        title=title,
        rows=rows,
        height_mm=4.5,
        placements=[],
        at=(0.7, 0.5),
    )

    texts = [
        text
        for command, body in layout.created
        if command == "CreateTexts"
        for text in body["texts"]
    ]
    room = LEGEND_COLUMN_MM - LEGEND_GAP_MM
    for text in texts:
        width = len(text["text"]) * CHARACTER_WIDTH * text["height"]  # mm, as sent
        assert width <= room + 0.01, f"{text['text']!r} runs {width:.0f} mm in a {room:g} mm column"
    assert texts[0]["text"] == title


def test_a_summary_closes_up_to_stay_on_its_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from sun_study.archicad.sheets import draw_statistics

    class _Sheet(_Layout):
        def run_tapir(self, command: str, body: dict[str, Any]) -> dict[str, Any]:
            if command == "GetElementsByType":
                return {"elements": []}
            return super().run_tapir(command, body)

        def run(self, command: str, _body: dict[str, Any] | None = None) -> dict[str, Any]:
            return {"success": True}

    layout = _Sheet([])
    page = LayoutSheet(
        width_mm=841.0, height_mm=594.0, left_mm=30.0, top_mm=15.0, right_mm=15.0, bottom_mm=64.0
    )
    rows = [(f"line {n}", "1.0 m2") for n in range(60)]

    monkeypatch.setattr("sun_study.archicad.sheets.activate", lambda *_a, **_k: None)
    draw_statistics(layout, "layout-db", title="Summary", rows=rows, sheet=page)  # type: ignore[arg-type]

    ys = [text["coordinate"]["y"] for _, body in layout.created for text in body["texts"]]
    assert min(ys) >= page.bottom_mm / 1000, "above the title block"
    assert max(ys) <= (page.height_mm - page.top_mm) / 1000, "under the top margin"


def test_the_report_names_each_flat_as_archicad_labels_its_zone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sample: IDs all "Zone-01", names "2 Bed"; the flat is the number."""
    from dataclasses import dataclass

    from sun_study import cli
    from sun_study.archicad.read import ArchicadZone
    from sun_study.archicad.write import ApartmentMatch
    from sun_study.rules.assessment import ApartmentResult

    def flat(apartment_id: str) -> ApartmentResult:
        return ApartmentResult(
            apartment_id=apartment_id,
            apartment_name="2 Bed",
            living_room_minutes=0.0,
            open_space_minutes=None,
            governing_minutes=0.0,
            meets_minimum=False,
            receives_no_sunlight=True,
            counted=True,
        )

    @dataclass(frozen=True)
    class _Assessment:
        apartments: tuple[ApartmentResult, ...]

    @dataclass(frozen=True)
    class _Result:
        assessment: _Assessment

    zones = [
        ArchicadZone(guid="z1", name="2 Bed", number="A212"),
        ArchicadZone(guid="z2", name="2 Bed", number="A312"),
        ArchicadZone(guid="z3", name="2 Bed", number=""),
        ArchicadZone(guid="z4", name="2 Bed", number=""),
    ]
    monkeypatch.setattr(cli, "read_zones", lambda _connection: zones)
    result = _Result(_Assessment(tuple(flat(one) for one in ("i1", "i2", "i3", "i4", "i5"))))
    match = ApartmentMatch({"i1": "z1", "i2": "z2", "i3": "z3", "i4": "z4"}, ("i5",), ())

    named = cli.named_by_their_zones(None, result, match)  # type: ignore[arg-type]

    names = [one.apartment_name for one in named.assessment.apartments]
    assert names[:2] == ["A212 2 Bed", "A312 2 Bed"]
    assert names[2].startswith("2 Bed [") and names[3].startswith("2 Bed ["), "repeats told apart"
    assert names[2] != names[3]
    assert names[4] == "2 Bed", "an unpaired flat keeps the name it had"


def test_a_plan_shrunk_to_fit_is_given_a_standard_scale() -> None:
    """34% of 1:200 titled every apartments plan "1:580.34"."""
    from sun_study.archicad.sheets import STANDARD_SCALES, standard_ratio

    assert 200 / standard_ratio(200.0, 0.3446) == pytest.approx(600)
    assert 200 / standard_ratio(200.0, 0.26) == pytest.approx(800)
    assert 300 / standard_ratio(300.0, 0.77) == pytest.approx(400)
    assert standard_ratio(200.0, 1.0) == 1.0

    names = [f"Communal {hour}" for hour in ("09:00", "10:00", "11:00", "12:00", "13:00")]
    laid = place_by_origin(
        _Layout(names),  # type: ignore[arg-type]
        "layout-db",
        A1,
        names=names,
        zoom=COMMUNAL_ZOOM,
        scale=300.0,
    )
    assert round(300.0 / laid.ratio) in STANDARD_SCALES


class _PlanLayers:
    """A floor plan current, with layers a run can switch (D246)."""

    def __init__(self, layers: dict[str, bool], *, window: str = "FloorPlan") -> None:
        self.layers = dict(layers)  # name -> hidden
        self.window = window
        self.database = None
        self.writes: list[list[str]] = []

    def note_model_database(self, guid: str | None = None) -> None:
        return None

    def run_loriini(self, command: str, parameters: dict[str, object]) -> dict[str, object]:
        if command == "GetCurrentDatabase":
            return {"success": True, "windowType": self.window, "databaseId": {"guid": "db"}}
        raise ArchicadError(command)

    def run_tapir(self, command: str, parameters: dict[str, object]) -> dict[str, object]:
        if command == "GetAttributesByType":
            return {
                "attributes": [
                    {"attributeId": {"guid": name}, "name": name, "index": index}
                    for index, name in enumerate(self.layers)
                ]
            }
        if command == "GetLayers":
            return {
                "layers": [
                    {"layerAttribute": {"name": name, "isHidden": hidden, "isLocked": False}}
                    for name, hidden in self.layers.items()
                ]
            }
        if command == "CreateLayers":
            rows = parameters["layerDataArray"]
            assert isinstance(rows, list)
            self.writes.append([row["name"] for row in rows])
            for row in rows:
                self.layers[row["name"]] = row["isHidden"]
            return {}
        raise ArchicadError(command)


class _Closing:
    """The two things ``_keep_plan_layers`` asks of the command's context."""

    def __init__(self) -> None:
        self.meta: dict[str, object] = {}
        self.closers: list[object] = []

    def call_on_close(self, closer: object) -> None:
        self.closers.append(closer)

    def close(self) -> None:
        for closer in self.closers:
            closer()  # type: ignore[operator]


def test_a_run_puts_the_plans_layers_back_but_not_its_own() -> None:
    """Measured on the promo sample: a solar run started under '110 - Plan -
    Sketch' and left eleven other studies' layers showing on the plan."""
    from sun_study import cli
    from sun_study.archicad import naming

    naming.set_prefix("Solar |")
    plan = _PlanLayers(
        {
            "Site | Site Analysis.Sheet": True,
            "Shadow Every Hour | Shadow Diagram.Legend": True,
            "Walls - External": False,
            "Solar | Solar Analysis.Results": True,
        }
    )
    command = _Closing()
    cli._keep_plan_layers(plan, command)  # type: ignore[arg-type]
    cli._keep_plan_layers(plan, command)  # type: ignore[arg-type]  # a second connect holds nothing more
    plan.layers.update(
        {
            "Site | Site Analysis.Sheet": False,
            "Shadow Every Hour | Shadow Diagram.Legend": False,
            "Solar | Solar Analysis.Results": False,
        }
    )
    command.close()
    assert plan.layers == {
        "Site | Site Analysis.Sheet": True,
        "Shadow Every Hour | Shadow Diagram.Legend": True,
        "Walls - External": False,
        "Solar | Solar Analysis.Results": False,
    }, "the others' layers back as they were, the run's own as it left them"
    assert [sorted(written) for written in plan.writes] == [
        ["Shadow Every Hour | Shadow Diagram.Legend", "Site | Site Analysis.Sheet"]
    ], "in one write"


def test_a_layouts_layers_are_never_written_over_the_plans() -> None:
    from sun_study import cli

    on_a_layout = _PlanLayers({"Site | Site Analysis.Sheet": False}, window="Layout")
    command = _Closing()
    cli._keep_plan_layers(on_a_layout, command)  # type: ignore[arg-type]
    on_a_layout.layers["Site | Site Analysis.Sheet"] = True
    command.close()
    assert on_a_layout.writes == []


def test_a_range_of_pages_says_its_shared_words_once() -> None:
    from sun_study.archicad.sheeting import sheet_title

    assert sheet_title(["Communal 08:00", "Communal 09:00", "Communal 11:00"]) == (
        "Communal 08:00-11:00"
    )
    assert sheet_title(["09:00", "12:00"]) == "09:00-12:00"
    assert sheet_title(["Level 2", "Roof"]) == "Level 2-Roof"
    assert sheet_title(["Communal 15:00"]) == "Communal 15:00"
