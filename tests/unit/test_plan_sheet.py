"""The combined shadow-plan sheet (D143): the fitted scale, the window of the
plan, the stack's own pen set, and the legend and site outline on the sheet."""

from __future__ import annotations

import math
from typing import Any

import pytest

from sun_study.archicad import plan_sheet
from sun_study.archicad.connection import ArchicadConnection
from sun_study.archicad.draw import DEFAULT_BANDS, Pen
from sun_study.archicad.layout import LayoutSheet
from sun_study.archicad.plan_sheet import (
    LOWEST_SUN_DEG,
    REACH_MARGIN_M,
    PlanWindow,
    boundary_rings,
    draw_legend_and_outline,
    fitted_scale,
    legend_pen_set,
    nearest_pen,
    overlap,
    plan_window,
    reach_window,
    ring_window,
    shadow_reach,
)
from sun_study.archicad.sheets import SheetReport


class Project:
    """An Archicad that answers from a script, add-on and official commands alike."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = {"GetAddOnVersion": {"version": "1.5.8"}, **answers}
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["command"] == "API.ExecuteAddOnCommand":
            name = payload["parameters"]["addOnCommandId"]["commandName"]
            given = payload["parameters"].get("addOnCommandParameters") or {}
            self.sent.append((name, given))
            answer = self.answers[name]
            answer = answer(given) if callable(answer) else answer
            return {"succeeded": True, "result": {"addOnCommandResponse": answer}}
        name = payload["command"]
        given = payload.get("parameters") or {}
        self.sent.append((name, given))
        answer = self.answers[name]
        return {"succeeded": True, "result": answer(given) if callable(answer) else answer}

    def asked(self, name: str) -> list[dict[str, Any]]:
        return [given for command, given in self.sent if command == name]


def test_the_scale_is_the_largest_standard_one_the_window_fits_a_cell_at() -> None:
    """The sample project: 421 m in a 230 x 540 mm cell needs 1:1990, so 1:2000;
    the same site in a cell twice as wide fits at 1:1000."""
    site = PlanWindow(-183.0, -187.0, 238.0, 234.0)
    assert fitted_scale(site, (230.0, 540.0)) == 2000
    assert fitted_scale(site, (460.0, 540.0)) == 1000
    assert fitted_scale(PlanWindow(0.0, 0.0, 40.0, 30.0), (230.0, 540.0)) == 200
    assert fitted_scale(PlanWindow(0.0, 0.0, 30000.0, 10.0), (230.0, 540.0)) == 142000


def test_the_window_is_the_model_on_the_layers_the_combinations_show() -> None:
    """Read-only, by layer: a wall on a shown layer counts, one on a hidden
    layer does not, and a dimension on a shown layer does not either, since
    a document draws no annotation."""
    project = Project(
        {
            "GetAttributesByType": lambda given: {
                "attributes": [
                    {"attributeId": {"guid": "L-SHOWN"}, "index": 5, "name": "Shown"},
                    {"attributeId": {"guid": "L-HIDDEN"}, "index": 6, "name": "Hidden"},
                ]
                if given["attributeType"] == "Layer"
                else [{"attributeId": {"guid": "C1"}, "name": "15 | Shadow Plans EXISTING"}]
            },
            "GetLayerCombinations": {
                "layerCombinations": [
                    {
                        "layerCombination": {
                            "layers": [
                                {"attributeId": {"guid": "L-SHOWN"}, "isHidden": False},
                                {"attributeId": {"guid": "L-HIDDEN"}, "isHidden": True},
                            ]
                        }
                    }
                ]
            },
            "API.GetAllElements": {
                "elements": [{"elementId": {"guid": g}} for g in ("W1", "W2", "D1")]
            },
            "GetDetailsOfElements": {
                "detailsOfElements": [
                    {"type": "Wall", "layerIndex": 5},
                    {"type": "Wall", "layerIndex": 6},
                    {"type": "Dimension", "layerIndex": 5},
                ]
            },
            "API.Get2DBoundingBoxes": lambda given: {
                "boundingBoxes2D": [
                    {"boundingBox2D": {"xMin": -10.0, "yMin": 0.0, "xMax": 30.0, "yMax": 20.0}}
                    for _ in given["elements"]
                ]
            },
        }
    )
    window = plan_window(ArchicadConnection(project), ["15 | Shadow Plans EXISTING"])
    assert window == PlanWindow(-10.0, 0.0, 30.0, 20.0)
    (boxes,) = project.asked("API.Get2DBoundingBoxes")
    assert boxes["elements"] == [{"elementId": {"guid": "W1"}}], "only the shown wall"
    assert window.centre == (10.0, 10.0)


def test_a_shadow_reaches_the_height_over_the_tangent_of_the_lowest_sun() -> None:
    """D240: 24 m at the winter solstice's 9 am sun (18.9 degrees) is 70 m;
    the lowest of the day's suns decides; nothing tall or no sun casts
    nothing; and a sun on the horizon is taken at the floor, not forever."""
    assert shadow_reach(24.0, [32.7, 18.9, 26.3]) == pytest.approx(70.1, abs=0.1)
    assert shadow_reach(0.0, [18.9]) == 0.0
    assert shadow_reach(24.0, []) == 0.0
    assert shadow_reach(24.0, [0.5]) == pytest.approx(24.0 / math.tan(math.radians(LOWEST_SUN_DEG)))


def test_two_windows_overlap_in_the_part_both_hold() -> None:
    a = PlanWindow(0.0, 0.0, 100.0, 50.0)
    assert overlap(a, PlanWindow(40.0, -10.0, 300.0, 30.0)) == PlanWindow(40.0, 0.0, 100.0, 30.0)
    assert overlap(a, PlanWindow(200.0, 0.0, 300.0, 50.0)) is None


def test_the_site_window_is_the_box_of_its_outlines() -> None:
    assert ring_window([]) is None
    rings = [[(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)], [(-3.0, 2.0), (4.0, 9.0), (1.0, 1.0)]]
    assert ring_window(rings) == PlanWindow(-3.0, 0.0, 10.0, 9.0)


def _reach_project(boxes: list[dict[str, float]]) -> Project:
    return Project(
        {
            "GetAttributesByType": {
                "attributes": [
                    {"attributeId": {"guid": "L-P"}, "index": 7, "name": "Wall - External"},
                    {"attributeId": {"guid": "L-C"}, "index": 8, "name": "Site Context.Buildings"},
                ]
            },
            "API.GetAllElements": {
                "elements": [{"elementId": {"guid": g}} for g in ("P1", "P2", "C1")]
            },
            "GetDetailsOfElements": {
                "detailsOfElements": [
                    {"type": "Wall", "layerIndex": 7},
                    {"type": "Slab", "layerIndex": 7},
                    {"type": "Slab", "layerIndex": 8},
                ]
            },
            "API.Get3DBoundingBoxes": {"boundingBoxes3D": [{"boundingBox3D": b} for b in boxes]},
        }
    )


def test_the_reach_window_is_the_proposal_grown_by_its_longest_shadow() -> None:
    """D240, the promo sample: a 500 m context made the plans 1:10000. The
    window is now the proposal's own plan, from its 3D boxes, grown on every
    side by its height over the tangent of the lowest sun and a margin --
    and only the proposal's layers are measured, not the neighbours'."""
    project = _reach_project(
        [
            {"xMin": 0.0, "yMin": 0.0, "zMin": 0.0, "xMax": 100.0, "yMax": 60.0, "zMax": 4.0},
            {"xMin": 20.0, "yMin": 10.0, "zMin": 3.0, "xMax": 160.0, "yMax": 130.0, "zMax": 24.0},
        ]
    )
    reached = reach_window(ArchicadConnection(project), ["wall - external"], [18.9, 32.7])
    assert reached is not None
    assert reached.held == PlanWindow(0.0, 0.0, 160.0, 130.0)
    assert reached.height_m == pytest.approx(24.0)
    grow = shadow_reach(24.0, [18.9]) + REACH_MARGIN_M
    assert reached.window == PlanWindow(-grow, -grow, 160.0 + grow, 130.0 + grow)
    (asked,) = project.asked("API.Get3DBoundingBoxes")
    assert asked["elements"] == [{"elementId": {"guid": g}} for g in ("P1", "P2")]


def test_the_reach_window_takes_the_site_in_and_is_none_for_an_empty_proposal() -> None:
    box = {"xMin": 0.0, "yMin": 0.0, "zMin": 0.0, "xMax": 10.0, "yMax": 10.0, "zMax": 0.0}
    site = PlanWindow(-50.0, 0.0, 10.0, 10.0)
    reached = reach_window(
        ArchicadConnection(_reach_project([box, box])), ["Wall - External"], [30.0], also=site
    )
    assert reached is not None
    assert reached.window.x_min == -50.0 - REACH_MARGIN_M
    assert reach_window(ArchicadConnection(_reach_project([])), ["Nowhere"], [30.0]) is None


def test_the_outline_is_read_from_tapirs_polylines_too() -> None:
    """D240: Archicad 26's whole-model list leaves 2D elements out, and the
    promo sample's lot is a polyline; Tapir's own list of polylines holds it."""
    project = Project(
        {
            "GetAttributesByType": {
                "attributes": [
                    {"attributeId": {"guid": "L-B"}, "index": 102, "name": "Site Boundary"}
                ]
            },
            "API.GetAllElements": {"elements": [{"elementId": {"guid": "W1"}}]},
            "GetElementsByType": lambda given: {
                "elements": [{"elementId": {"guid": "PL1"}}]
                if given["elementType"] == "PolyLine"
                else []
            },
            "GetDetailsOfElements": lambda given: {
                "detailsOfElements": [
                    {"type": "Wall", "layerIndex": 3}
                    if e["elementId"]["guid"] == "W1"
                    else {
                        "type": "PolyLine",
                        "layerIndex": 102,
                        "details": {
                            "coordinates": [
                                {"x": 0.0, "y": 0.0},
                                {"x": 40.0, "y": 0.0},
                                {"x": 40.0, "y": 30.0},
                            ]
                        },
                    }
                    for e in given["elements"]
                ]
            },
        }
    )
    assert boundary_rings(ArchicadConnection(project), "Site Boundary") == [
        [(0.0, 0.0), (40.0, 0.0), (40.0, 30.0)]
    ]


def test_the_pen_set_is_a_copy_of_the_source_with_the_legend_colours() -> None:
    project = Project(
        {
            "CreatePenTables": {"attributeIds": [{"attributeId": {"guid": "NEW"}}]},
            "GetAttributesByType": {
                "attributes": [{"attributeId": {"guid": "NEW"}, "index": 17, "name": "x"}]
            },
        }
    )
    index = legend_pen_set(
        ArchicadConnection(project), "15 | Shadow Plans", "SRC", {236: (235, 235, 235)}
    )
    assert index == 17
    (asked,) = project.asked("CreatePenTables")
    assert asked["overwriteExisting"] is True
    (table,) = asked["penTableDataArray"]
    assert table["name"] == "15 | Shadow Plans"
    assert table["sourceAttributeId"] == {"attributeId": {"guid": "SRC"}}
    assert table["pens"] == [
        {"index": 236, "color": {"red": 235 / 255, "green": 235 / 255, "blue": 235 / 255}}
    ]


def test_an_archicad_without_create_pen_tables_keeps_the_nearest_pens() -> None:
    project = Project({"CreatePenTables": {"error": {"code": 4010, "message": "not registered"}}})
    assert legend_pen_set(ArchicadConnection(project), "x", "SRC", {1: (0, 0, 0)}) is None


def test_the_nearest_pen_to_the_boundary_red() -> None:
    pens = [Pen(1, (0, 0, 0)), Pen(20, (230, 20, 20)), Pen(30, (20, 20, 230))]
    assert nearest_pen(pens, (220, 30, 30)) == 20
    assert nearest_pen([], (220, 30, 30)) is None


def test_the_legend_and_the_outline_go_on_the_sheet_where_the_drawings_are(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A swatch per row in its exact colour and the legend's words beside it,
    in the column left of the title block; and the site ring drawn in every
    cell where the drawing puts it -- the window's centre at the cell's centre,
    at the scale -- in the outline pen with the empty fill."""
    project = Project({"CreateFills": lambda given: {"elements": given["fills"]}})
    texts: list[dict[str, Any]] = []
    monkeypatch.setattr(plan_sheet, "enter_layout", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "clear_layout", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "_to_the_top", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "ink_pen", lambda *_a, **_k: 1)
    monkeypatch.setattr(
        plan_sheet, "layout_sheet", lambda *_a: (LayoutSheet(841.0, 594.0, 10, 10, 10, 10), False)
    )
    monkeypatch.setattr(
        plan_sheet,
        "attribute_index",
        lambda _c, _kind, names: 9 if "Empty Fill" in names else 65,
    )

    def write(_c: object, given: Any, **kwargs: Any) -> tuple[list[Any], bool]:
        texts.extend(given)
        assert kwargs["layer_index"] == plan_sheet.ARCHICAD_LAYER_INDEX
        return [], True

    monkeypatch.setattr(plan_sheet, "create_texts", write)
    rows = [
        ("EXISTING NEIGHBOURING BUILDINGS", (235, 235, 235)),
        ("PROPOSED BUILDING ENVELOPE", (156, 172, 191)),
    ]
    cells = [(0.10, 0.10, 0.30, 0.50), (0.32, 0.10, 0.52, 0.50)]

    shown = draw_legend_and_outline(
        ArchicadConnection(project),
        "LAYOUT",
        title="SHADOW LEGEND",
        rows=rows,
        cells=cells,
        window=PlanWindow(-100.0, -100.0, 100.0, 100.0),
        scale=2000.0,
        rings=[[(0.0, 0.0), (20.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 0.0)]],
        outline_pen=20,
        title_block_mm=100.0,
    )

    assert shown == (2, 2)
    (asked,) = project.asked("CreateFills")
    swatches, outlines = asked["fills"][:2], asked["fills"][2:]
    assert [s["foregroundColour"]["red"] for s in swatches] == [235 / 255, 156 / 255]
    assert all(s["contourPen"] == 0 and s["fillIndex"] == 65 for s in swatches)
    assert all(s["layerIndex"] == plan_sheet.ARCHICAD_LAYER_INDEX for s in swatches)
    first = outlines[0]["contours"][0]["points"]
    assert first[0] == {"x": 0.20, "y": 0.30}, "the model origin at the window centre"
    assert first[1]["x"] == pytest.approx(0.21), "20 m at 1:2000 is 10 mm"
    assert len(first) == 3 and first[-1] != first[0], "left open; the add-on closes it"
    assert all(len(s["contours"][0]["points"]) == 4 for s in swatches), "four corners, open"
    assert outlines[1]["contours"][0]["points"][0]["x"] == pytest.approx(0.42)
    assert all(o["fillIndex"] == 9 and o["contourPen"] == 20 for o in outlines)
    assert all(o["backgroundPen"] == 0 for o in outlines)
    assert [t["text"] for t in texts] == ["SHADOW LEGEND", *(words for words, _ in rows)]
    assert texts[0]["coordinate"]["x"] == pytest.approx(texts[1]["coordinate"]["x"] - 0.016)
    assert texts[0]["coordinate"]["x"] == pytest.approx(0.54), "where the next column would stand"


def test_without_a_window_or_a_ring_the_legend_is_drawn_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = Project({"CreateFills": lambda given: {"elements": given["fills"]}})
    monkeypatch.setattr(plan_sheet, "enter_layout", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "clear_layout", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "_to_the_top", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "layout_sheet", lambda *_a: (LayoutSheet(841.0, 594.0), False))
    monkeypatch.setattr(plan_sheet, "attribute_index", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "create_texts", lambda *_a, **_k: ([], True))
    monkeypatch.setattr(plan_sheet, "ink_pen", lambda *_a, **_k: None)
    shown = draw_legend_and_outline(
        ArchicadConnection(project),
        "LAYOUT",
        title="SHADOW LEGEND",
        rows=[("EXISTING", (235, 235, 235))],
        cells=[(0.1, 0.1, 0.3, 0.5)],
        window=None,
        scale=1000.0,
        rings=[[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]],
        outline_pen=20,
        title_block_mm=100.0,
    )
    assert shown == (1, 0)
    (asked,) = project.asked("CreateFills")
    assert len(asked["fills"]) == 1 and "fillIndex" not in asked["fills"][0]


def test_the_grid_follows_the_shape_of_what_it_holds() -> None:
    """Three cells on an A1: a square site is two by two, which holds it
    larger than three tall strips would, and so is a site of no stated shape
    (D200); a site three times as wide as it is deep is one column of three."""
    from sun_study.archicad.sun_eyes import sheet_cells_for

    a1 = LayoutSheet(841.0, 594.0, 10.0, 10.0, 10.0, 10.0)
    square = sheet_cells_for(a1, 3, title_block_mm=195.0, aspect=1.0)
    unstated = sheet_cells_for(a1, 3, title_block_mm=195.0)
    wide = sheet_cells_for(a1, 3, title_block_mm=195.0, aspect=3.0)
    assert len({round(x0, 3) for x0, _, _, _ in square}) == 2, "two columns"
    assert unstated == square
    assert len({round(x0, 3) for x0, _, _, _ in wide}) == 1, "one column"
    assert len({round(y0, 3) for _, y0, _, _ in wide}) == 3, "three rows"
    side = min(square[0][2] - square[0][0], square[0][3] - square[0][1])
    # A strip a third of the width, less the 20 mm gap on either side.
    strip = ((a1.usable[2] - 195.0) / 3 - 40.0) / 1000.0
    assert side > strip * 1.4, "larger than a strip would hold it"


def test_the_sheets_fills_and_texts_go_to_the_top_level() -> None:
    """D143: drawn after the drawings, a fill still lands at its tool's level
    and the outline was under the plan; every fill and text is moved to 14."""
    project = Project(
        {
            "GetElementsByType": lambda given: {
                "elements": [{"elementId": {"guid": f"{given['elementType']}-1"}}]
            },
            "SetDetailsOfElements": {"executionResults": [{"success": True}] * 2},
        }
    )
    plan_sheet._to_the_top(ArchicadConnection(project))
    (asked,) = project.asked("SetDetailsOfElements")
    assert asked["elementsWithDetails"] == [
        {"elementId": {"guid": "Hatch-1"}, "details": {"drawIndex": 14}},
        {"elementId": {"guid": "Text-1"}, "details": {"drawIndex": 14}},
    ]


def test_drawings_already_on_top_are_not_brought_forward_again() -> None:
    from sun_study.archicad.connection import ArchicadError
    from sun_study.archicad.plan_sheet import TOP_LEVEL, all_on_top

    class Reads:
        def __init__(self, levels: list[int] | None) -> None:
            self.levels = levels

        def run_tapir(self, command: str, parameters: dict[str, object]) -> dict[str, object]:
            assert command == "GetDetailsOfElements"
            if self.levels is None:
                raise ArchicadError("no answer")
            return {"detailsOfElements": [{"drawIndex": level} for level in self.levels]}

    assert all_on_top(Reads([TOP_LEVEL, TOP_LEVEL]), ["a", "b"])  # type: ignore[arg-type]
    assert not all_on_top(Reads([TOP_LEVEL, 6]), ["a", "b"])  # type: ignore[arg-type]
    assert not all_on_top(Reads(None), ["a"])  # type: ignore[arg-type]


# -- the clear before a sheet's texts and fills are drawn again ---------------


def _sheet(current: dict[str, Any]) -> Project:
    """A project whose current database holds a text and a fill, and says it
    is ``current`` when asked. Which database that is, is the whole question."""
    return Project(
        {
            "ChangeWindow": {"success": True},
            "SetCurrentDatabase": {"success": True},
            "GetCurrentDatabase": current,
            "GetElementsByType": lambda given: {
                "elements": [{"elementId": {"guid": f"a-{given['elementType']}"}}]
            },
            "DeleteElements": {"success": True},
        }
    )


def _deleted(project: Project) -> list[str]:
    return [
        element["elementId"]["guid"]
        for name, given in project.sent
        if name == "DeleteElements"
        for element in given["elements"]
    ]


def test_a_sheet_is_cleared_of_its_texts_and_fills_once_archicad_says_it_is_current() -> None:
    from sun_study.archicad.sheets import clear_layout

    project = _sheet({"success": True, "databaseId": {"guid": "LAYOUT"}, "windowType": "Layout"})

    clear_layout(ArchicadConnection(project), "LAYOUT")

    assert _deleted(project) == ["a-Text", "a-Hatch", "a-PolyLine"]
    asked = [name for name, _ in project.sent]
    assert asked.index("GetCurrentDatabase") < asked.index("GetElementsByType")


def test_a_statistics_sheet_does_not_clear_the_floor_plan_when_the_move_was_not_made() -> None:
    """Tapir's ``ChangeWindow`` answers success for a move it did not make.
    Every text and fill of the floor plan was next."""
    from sun_study.archicad.connection import ArchicadError
    from sun_study.archicad.sheets import draw_statistics

    project = _sheet(
        {
            "success": True,
            "databaseId": {"guid": "PLAN"},
            "windowType": "FloorPlan",
            "name": "1. Ground Floor",
        }
    )

    with pytest.raises(ArchicadError, match="standing in a FloorPlan") as refused:
        draw_statistics(
            ArchicadConnection(project), "LAYOUT", title="Solar access", rows=[("a", "1")]
        )

    assert "Nothing was deleted" in str(refused.value)
    assert _deleted(project) == []
    assert "CreateTexts" not in [name for name, _ in project.sent]


def test_a_legend_is_not_drawn_over_a_sheet_that_could_not_be_confirmed() -> None:
    """The add-on's move reads itself back now; one from before that says
    ``success`` on trust, and one from before ``GetCurrentDatabase`` cannot
    be asked. Either way nothing is deleted."""
    from sun_study.archicad.connection import ArchicadError

    project = _sheet(
        {
            "error": {
                "code": 4010,
                "message": "does not have the registered Add-On command GetCurrentDatabase",
            }
        }
    )

    with pytest.raises(ArchicadError, match="Install the current Loriini add-on"):
        draw_legend_and_outline(
            ArchicadConnection(project),
            "LAYOUT",
            title="SHADOW LEGEND",
            rows=[("EXISTING", (235, 235, 235))],
            cells=[],
            window=None,
            scale=500.0,
            title_block_mm=115.0,
        )

    assert _deleted(project) == []


def _pens_of(layout_pens: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "GetAttributesByType": {
            "attributes": [{"attributeId": {"guid": "T"}, "index": 1, "name": "x"}]
        },
        "GetPenTables": {
            "penTables": [
                {"penTableAttribute": {"attributeId": {"guid": "T"}, "pens": layout_pens}}
            ]
        },
    }


BLUE_AND_BLACK = [
    {"index": 4, "color": {"red": 0.36, "green": 0.63, "blue": 0.96}},
    {"index": 7, "color": {"red": 0.0, "green": 0.0, "blue": 0.0}},
]


def test_the_legends_words_are_black_and_level_with_their_swatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D253: no pen given, a text took the Text tool's, a light blue."""
    project = Project(
        {"CreateFills": lambda given: {"elements": given["fills"]}, **_pens_of(BLUE_AND_BLACK)}
    )
    texts: list[dict[str, Any]] = []
    monkeypatch.setattr(plan_sheet, "enter_layout", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "clear_layout", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "_to_the_top", lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "layout_sheet", lambda *_a: (LayoutSheet(841.0, 594.0), False))
    monkeypatch.setattr(plan_sheet, "attribute_index", lambda *_a: None)

    def write(_c: object, given: Any, **_k: Any) -> tuple[list[Any], bool]:
        texts.extend(given)
        return [], True

    monkeypatch.setattr(plan_sheet, "create_texts", write)
    draw_legend_and_outline(
        ArchicadConnection(project),
        "LAYOUT",
        title="SHADOW LEGEND",
        rows=[("EXISTING", (235, 235, 235))],
        cells=[],
        window=None,
        scale=1000.0,
        title_block_mm=100.0,
    )
    assert [text["pen"] for text in texts] == [7, 7]
    assert [text["anchor"] for text in texts] == ["LeftTop", "LeftMiddle"]
    (asked,) = project.asked("CreateFills")
    ys = [point["y"] for point in asked["fills"][0]["contours"][0]["points"]]
    assert texts[1]["coordinate"]["y"] == pytest.approx((min(ys) + max(ys)) / 2.0)


def test_a_hatch_no_layout_pen_has_the_colour_of_is_drawn_as_fills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D253: a layout's black and white pen set drew the legend's hatch grey."""
    green = (74, 138, 106)
    grey = (Pen(1, (0, 0, 0)), Pen(2, (120, 120, 120)))
    assert plan_sheet.pen_near(grey, green) is None
    assert plan_sheet.pen_near((*grey, Pen(3, (70, 140, 100))), green) == 3
    project = Project(
        {"CreateFills": lambda given: {"elements": given["fills"]}, **_pens_of(BLUE_AND_BLACK)}
    )
    for name in ("enter_layout", "clear_layout", "_to_the_top"):
        monkeypatch.setattr(plan_sheet, name, lambda *_a: None)
    monkeypatch.setattr(plan_sheet, "layout_sheet", lambda *_a: (LayoutSheet(841.0, 594.0), False))
    monkeypatch.setattr(plan_sheet, "attribute_index", lambda *_a: 4)
    monkeypatch.setattr(plan_sheet, "create_texts", lambda *_a, **_k: ([], True))
    draw_legend_and_outline(
        ArchicadConnection(project),
        "LAYOUT",
        title="SHADOW LEGEND",
        rows=[("LEP HEIGHT", (207, 218, 223))],
        cells=[],
        window=None,
        scale=1000.0,
        title_block_mm=100.0,
        row_edges=[None],
        row_hatches=[(12, green)],
    )
    (asked,) = project.asked("CreateFills")
    swatch, *dashes = asked["fills"]
    assert len(dashes) > 10 and all(one["fillIndex"] == 4 for one in asked["fills"])
    assert len({str(one["foregroundColour"]) for one in dashes}) == 1
    assert dashes[0]["foregroundColour"] != swatch["foregroundColour"]
    box = swatch["contours"][0]["points"]
    for axis in ("x", "y"):
        low, high = min(p[axis] for p in box), max(p[axis] for p in box)
        for one in dashes:
            for point in one["contours"][0]["points"]:
                assert low - 1e-9 <= point[axis] <= high + 1e-9


def test_the_drawing_titles_are_set_in_the_layouts_black() -> None:
    from sun_study.archicad.layout import ink_titles

    project = Project(
        {
            "SetDrawingTitlePen": {"success": True, "changed": 2, "failures": []},
            **_pens_of(BLUE_AND_BLACK),
        }
    )
    assert ink_titles(ArchicadConnection(project), "LAYOUT") is None
    (asked,) = project.asked("SetDrawingTitlePen")
    assert asked == {"layoutDatabaseId": {"guid": "LAYOUT"}, "penIndex": 7}


def test_an_older_add_on_leaves_the_titles_and_says_so() -> None:
    from sun_study.archicad.layout import ink_titles

    project = Project(
        {
            "SetDrawingTitlePen": {"error": {"code": 4010, "message": "not registered"}},
            **_pens_of(BLUE_AND_BLACK),
        }
    )
    note = ink_titles(ArchicadConnection(project), "LAYOUT")
    assert note is not None and "older" in note


def _texts_of(project: Project) -> list[dict[str, Any]]:
    return [text for call in project.asked("CreateTexts") for text in call["texts"]]


def _writing() -> Project:
    return Project(
        {
            "CreateTexts": {"elements": [{"guid": "t"}]},
            "CreateHatches": {"elements": [{"elementId": {"guid": "h"}}]},
            "CreatePolylines": {"elements": [{"elementId": {"guid": "l"}}]},
            **_pens_of(BLUE_AND_BLACK),
        }
    )


def test_a_text_that_names_no_pen_is_written_in_black() -> None:
    """Every study's words, not only the shadow sheets' (D253)."""
    from sun_study.archicad.draw import create_texts

    project = _writing()
    create_texts(ArchicadConnection(project), [{"text": "a"}, {"text": "b", "pen": 4}])
    assert [text["penIndex"] for text in _texts_of(project)] == [7, 4]


def test_a_line_to_be_seen_takes_the_heaviest_black_pen() -> None:
    """A weight given to a polyline is not printed; its pen's is."""
    from sun_study.archicad.draw import heavy_ink_pen

    black = {"red": 0.0, "green": 0.0, "blue": 0.0}
    pens = [
        {"index": 1, "color": black, "width": 0.13},
        {"index": 21, "color": black, "width": 0.35},
        {"index": 30, "color": black, "width": 1.4},
        {"index": 40, "color": {"red": 1.0, "green": 0.0, "blue": 0.0}, "width": 0.5},
    ]
    assert heavy_ink_pen(ArchicadConnection(Project(_pens_of(pens)))) == 21


def test_a_table_with_little_room_wraps_its_title_and_writes_smaller() -> None:
    """On the communal sheet it ran off the right edge of the paper."""
    from sun_study.archicad.sheets import TableRow, _line_width_m, draw_table

    title = "Communal open space, hours of direct sun by area, 21 June, 09:00 to 15:00"
    rows = [
        TableRow("COMMUNAL OPEN SPACE", 347.4, 1.0),
        TableRow("0hr", 62.3, 0.179, fill_pen=3),
        TableRow(title, 0.0, 0.0, heading=True),
    ]
    project = _writing()
    draw_table(
        ArchicadConnection(project),
        "LAYOUT",
        title=title,
        rows=rows,
        height_mm=4.5,
        placements=[],
        at=(0.6, 0.5),
        width_m=0.095,
    )
    texts = _texts_of(project)
    wrapped = texts[:-7]
    assert len(wrapped) > 1 and " ".join(text["text"] for text in wrapped) == title
    heights = [text["coordinate"]["y"] for text in wrapped]
    assert heights == sorted(heights, reverse=True) and heights[0] == 0.5, "hung from its corner"
    for text in texts:
        wide = _line_width_m(text["text"], text["height"])
        ends = text["anchor"].startswith("Right")
        right = text["coordinate"]["x"] + (0.0 if ends else wide)
        assert right <= 0.6 + 0.095 + 1e-9, text["text"]
    assert {text["penIndex"] for text in texts} == {7}
    assert {text["layerIndex"] for text in texts} == {1}, "the layer nothing can hide"
    shares = {text["coordinate"]["x"] for text in texts if text["text"].endswith("%")}
    assert len(shares) == 1, "the figures stand in columns"


def test_a_communal_plan_takes_the_largest_scale_its_sheet_has_room_for() -> None:
    from sun_study.cli import _plan_frame

    building, space = (0.0, 0.0, 60.0, 55.0), (20.0, 0.0, 66.0, 45.0)
    assert _plan_frame((building, space), 1) == (building, 150.0)
    frame, scale = _plan_frame((building, space), 7)
    assert frame == space and scale == 300.0
    # Campsie: 60 m wide with 5 m round it, which is 1:150; with 3 m it is 1:100.
    wide, close = (0.0, 0.0, 60.5, 38.0), (2.0, 2.0, 58.5, 36.0)
    assert _plan_frame((wide, close), 1, alike=2) == (close, 100.0)
    assert _plan_frame((wide, close), 1) == (wide, 150.0)
    # A space that fits at none of them goes smaller, and is never shrunk.
    large = (340.0, 420.0, 450.0, 515.0)
    assert _plan_frame((large,), 7) == (large, 600.0)


def test_nine_storeys_stand_on_one_sheet_at_a_true_scale() -> None:
    from sun_study.cli import STOREY_SCALES, _plan_frame

    campsie = (0.0, 0.0, 28.0, 30.0)
    assert _plan_frame([campsie], 9, STOREY_SCALES) == (campsie, 200.0)
    broad = (0.0, 0.0, 90.0, 60.0)
    assert _plan_frame([broad], 4, STOREY_SCALES)[1] == 400.0
    # Three buildings round one site: past 1:500, and still a scale rather than
    # plans shrunk to whatever fits.
    site = (340.0, 420.0, 450.0, 515.0)
    assert _plan_frame([site], 8, STOREY_SCALES) == (site, 600.0)


def test_the_storey_sheet_carries_its_colours_and_how_many_are_in_each(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model's own key stands clear of the plan, and no frame reached it."""
    from types import SimpleNamespace

    import sun_study.cli as cli

    flats = [SimpleNamespace(governing_minutes=minutes) for minutes in (30.0, 150.0, 155.0)]
    assessed: Any = SimpleNamespace(apartments=flats)
    key = cli._apartment_key(assessed, DEFAULT_BANDS)
    assert [row.label for row in key[:-1]] == [band.label for band in reversed(DEFAULT_BANDS)]
    assert sum(int(row.amount) for row in key[:-1]) == 3 == int(key[-1].amount)

    rooms: list[LayoutSheet] = []
    tables: list[dict[str, Any]] = []
    page = LayoutSheet(841.0, 594.0)
    placed = SimpleNamespace(describe=lambda: "", complete=True, database_id="lay")
    asked: list[float] = []

    def results(*_: Any, scale: float, **__: Any) -> Any:
        asked.append(scale)
        return placed

    def tile(_connection: Any, _layout: str, room: LayoutSheet) -> SheetReport:
        rooms.append(room)
        return SheetReport(0, 0)

    monkeypatch.setattr(cli, "layout_results", results)
    monkeypatch.setattr(cli, "_save_or_read", lambda *a, **k: None)
    monkeypatch.setattr(cli, "layout_sheet", lambda *a, **k: (page, False))
    monkeypatch.setattr(cli, "straighten_and_tile", tile)
    monkeypatch.setattr(cli, "draw_table", lambda *a, **k: tables.append(k))
    frames = [(0.03, 0.4, 0.2, 0.579), (0.21, 0.4, 0.38, 0.579)]
    monkeypatch.setattr(cli, "_frames_on", lambda *a, **k: frames)
    monkeypatch.setattr(cli, "ensure_model_database", lambda *a, **k: None)
    cli.report_layout(
        None,  # type: ignore[arg-type]
        list(range(9)),
        name="Solar Analysis",
        zoom=(0.0, 0.0, 28.0, 30.0),
        key=key,
        key_title="Hours of sun to each apartment",
    )
    assert asked == [200.0]
    assert rooms[0].bottom_mm == page.foot_mm == 12.0, "room for the drawings' titles"
    assert rooms[0].right_mm > page.right_mm, "and of the key"
    assert tables[0]["rows"] == key
    assert tables[0]["at"] == pytest.approx((0.39, 0.579 - 0.015)), "the next column, level"


def test_a_legend_stands_on_the_drawings_grid() -> None:
    """Sami: "better align the legend please. graphically"."""
    from sun_study.archicad.sheets import legend_beside, legend_place

    page = LayoutSheet(841.0, 594.0)
    grid = [
        (0.03 + 0.15 * column, y, 0.17 + 0.15 * column, y + 0.2)
        for y in (0.36, 0.1)
        for column in range(3)
    ]
    assert legend_beside(page, grid) == pytest.approx((0.48, 0.56))
    assert legend_beside(page, grid[:1]) == pytest.approx((0.182, 0.56)), "one drawing"
    wide = [(0.03, 0.1, 0.4, 0.5), (0.41, 0.1, 0.78, 0.5)]
    assert legend_beside(page, wide)[0] == legend_place(page)[0], "never in the title block"


def test_a_key_says_what_each_colour_is_and_boxes_what_was_measured() -> None:
    from sun_study.archicad.sheets import TableRow, draw_table

    project = _writing()
    rows = [
        TableRow("communal open space", 347.4, 1.0, hollow=True),
        TableRow("in the sun", 0.0, 0.0, fill_pen=3, colour_only=True),
        TableRow("sun at 09:00", 62.3, 0.179),
    ]
    draw_table(
        ArchicadConnection(project), "LAYOUT", title="Key", rows=rows, placements=[], at=(0.6, 0.5)
    )
    texts = _texts_of(project)
    assert [text["text"] for text in texts if "sun" in text["text"]] == [
        "in the sun",
        "sun at 09:00",
    ]
    assert not [text for text in texts if text["text"].startswith("0.0")], "no empty figures"
    (boxes,) = project.asked("CreatePolylines")
    (box,) = boxes["polylinesData"]
    assert box["coordinates"][0] == box["coordinates"][-1] and len(box["coordinates"]) == 5
    assert box["linePenIndex"] == 7, "black"


def test_a_grid_stands_clear_of_a_title_block_along_the_bottom() -> None:
    """The 3:00 pm plan of seven stood in the sample's title block."""
    from sun_study.archicad import layout
    from sun_study.archicad.sun_eyes import sheet_cells_for

    page = {"horizontalSize": 841.0, "verticalSize": 594.0, "topMargin": 15.0, "bottomMargin": 5.0}
    project: Any = Project({"GetLayoutSettings": {"layoutSettings": [page]}})
    connection = ArchicadConnection(project)
    try:
        layout.keep_foot_clear(60.0)
        sheet, _ = layout.layout_sheet(connection, "lay")
    finally:
        layout.keep_foot_clear(0.0)
    cells = sheet_cells_for(sheet, 7, title_block_mm=195.0)
    assert min(y0 for _, y0, _, _ in cells) >= 0.060
    assert max(y1 for *_, y1 in cells) <= 0.594 - 0.015, "and inside the top margin"
    assert layout.layout_sheet(connection, "lay")[0].bottom_mm == 5.0, "only when asked"


def test_the_sun_views_are_centred_on_the_building_and_not_on_its_lot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Campsie: a building at one end of its lot stood against the cell's edge.
    The terrain reaches past the outline, and a hidden layer is not asked for."""
    from types import SimpleNamespace

    project = _reach_project(
        [
            {"xMin": 2.0, "yMin": 1.0, "zMin": 0.0, "xMax": 22.0, "yMax": 21.0, "zMax": 30.0},
            {"xMin": -90.0, "yMin": -90.0, "zMin": -4.0, "xMax": 90.0, "yMax": 90.0, "zMax": 2.0},
        ]
    )
    layers = [SimpleNamespace(index=7, hidden=False), SimpleNamespace(index=8, hidden=True)]
    monkeypatch.setattr(plan_sheet, "read_layers", lambda _connection: layers)
    connection = ArchicadConnection(project)
    site = PlanWindow(0.0, 0.0, 60.0, 25.0)
    assert plan_sheet.middle_of_the_building(connection, site) == (12.0, 11.0, 15.0)
    (asked,) = project.asked("API.Get3DBoundingBoxes")
    assert asked["elements"] == [{"elementId": {"guid": g}} for g in ("P1", "P2")]
    assert plan_sheet.middle_of_the_building(connection, PlanWindow(0, 0, 5, 5)) is None


def test_a_slab_over_the_whole_lot_does_not_move_the_middle_of_the_building(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Campsie's ground slab is the lot's shape, and the building stood to one
    side of every sun view."""
    from types import SimpleNamespace

    project = _reach_project(
        [
            {"xMin": 2.0, "yMin": 1.0, "zMin": 0.0, "xMax": 22.0, "yMax": 21.0, "zMax": 30.0},
            {"xMin": 0.0, "yMin": 0.0, "zMin": -0.5, "xMax": 60.0, "yMax": 25.0, "zMax": 0.0},
        ]
    )
    layers = [SimpleNamespace(index=7, hidden=False)]
    monkeypatch.setattr(plan_sheet, "read_layers", lambda _connection: layers)
    middle = plan_sheet.middle_of_the_building(
        ArchicadConnection(project), PlanWindow(0.0, 0.0, 60.0, 25.0)
    )
    assert middle == (12.0, 11.0, 14.75)
