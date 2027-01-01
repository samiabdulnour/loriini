"""The combined shadow-plan sheet: the scale it is drawn at, the pens it is
printed in, and the legend and site outline drawn on it (D143).

Three things the first combined sheet got wrong on the sample project, each
answered here.

**The site did not fit.** Each drawing is placed by its own origin at the
centre of its cell and clipped to the cell, and a 420 m site drawn at 1:1000
in a cell 230 mm wide is cut at both edges. So the run measures the plan
extent of everything the stack's rows show -- ``plan_window``, read-only,
from the 2D bounding boxes of the model elements on the layers the rows'
combinations show -- and chooses the largest standard scale at which that
window fits a cell (``fitted_scale``); and each drawing's origin is put where
the window's centre lands in the middle of the cell, not the model origin.

**The site was a speck (D240).** Everything the rows show is the context
model too, and a context fetched 500 m round the site is a square kilometre
and more: on the promo sample the window was 1793 x 1396 m and the plans came
out at 1:10000, the building a thumbnail in each cell. What a shadow diagram
is about is the proposal and the ground its shadow reaches. So where the
stack has a proposal, the window is the proposal's own plan grown on every
side by the length of the longest shadow it casts in the hours drawn -- its
height over the tangent of the lowest sun (``reach_window``) -- with the site
outline taken in and kept within what the rows show (``overlap``). A stack
with no proposal keeps the whole of what it shows.

**The colours were the project's, not the legend's.** A 3D Document's shadow
can only be a pen, and a pen is whatever the pen table says. The nearest pen
to the legend's pale grey in the sample project's table was a pale green.
So the run makes its own pen set, ``Shadow | Shadow Plans``, a copy of the one
the drawings print in with each row's pen -- the nearest one, so anything
else drawn in it hardly moves -- set to the legend's exact colour
(``legend_pen_set``), and each drawing on the sheet is told to print in it,
since a drawing of a 3D Document prints in the model's active pen table and
not in the pen set its view pins (measured; ``ArrangeDrawings``
``penTableIndex``). Archicad before 27 has no ``CreatePenTables``; there the
pens are the nearest the table has, and the run says how near.

**There was no legend and no site.** The legend is drawn on the sheet, in the
column left of the title block where every study's legend goes: a swatch per
row in the row's exact colour and the legend's words beside it. The site
boundary, read off the project's boundary layer, is drawn over every drawing
as an outline. Both go on the sheet itself, on Archicad's own layer, which
no combination can hide; and the sheet's earlier texts and fills are cleared
first, since a combined sheet is this tool's own and a rerun that appended
would print a second legend over the first.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sun_study.archicad.connection import ArchicadConnection, ArchicadError
from sun_study.archicad.draw import Pen, create_texts, ink_pen
from sun_study.archicad.layers import combination_states, read_layers
from sun_study.archicad.layout import LayoutSheet, layout_sheet
from sun_study.archicad.series import database_of
from sun_study.archicad.sheets import (
    ARCHICAD_LAYER_INDEX,
    MM,
    clear_layout,
    enter_layout,
    legend_beside,
)
from sun_study.archicad.site_analysis import attribute_index
from sun_study.archicad.sun_eyes import sheet_cells_for

__all__ = [
    "ARCHICAD_LAYER_INDEX",
    "BOUNDARY_RGB",
    "CELL_FILL",
    "STANDARD_SCALES",
    "PlanWindow",
    "boundary_rings",
    "cell_size_mm",
    "draw_legend_and_outline",
    "fitted_scale",
    "legend_pen_set",
    "nearest_pen",
    "overlap",
    "pen_table_index",
    "plan_window",
    "reach_window",
    "ring_window",
    "shadow_reach",
]

#: The scales a site plan is drawn at, smallest first. A fitted scale is the
#: first of these the window fits at, so a sheet reads 1:1500 and not 1:1437.
STANDARD_SCALES: tuple[int, ...] = (
    100,
    200,
    250,
    500,
    750,
    1000,
    1250,
    1500,
    2000,
    2500,
    5000,
    10000,
)

#: How much of a cell a drawing may fill, each way: room for the drawing's
#: title under it and a margin either side.
CELL_FILL = 0.92

#: Kept round the tip of the proposal's longest shadow, in project metres: the
#: tip itself and a little of what it falls on beyond (D240).
REACH_MARGIN_M = 15.0

#: The lowest sun a shadow's length is worked out for, in degrees. Nearer the
#: horizon the length runs away -- a 24 m building's shadow is 275 m at 5
#: degrees and endless at none -- and a diagram that tried to hold it would be
#: the speck it is meant to cure; the plans are clipped to what the rows show
#: in any case.
LOWEST_SUN_DEG = 5.0

#: The site boundary's colour on the sheet: a red, matched to the nearest pen
#: of the layout's pen table, since an outline is a contour and a contour is
#: a pen.
BOUNDARY_RGB: tuple[int, int, int] = (220, 30, 30)

#: Model element types that stand in the 3D Documents, for the window. 2D
#: annotation -- texts, dimensions, markers, the fills a study draws -- is
#: left out: it is not in a document, and a dimension string run off the
#: page would size a plan of nothing.
MODEL_TYPES = frozenset(
    {
        "Wall",
        "Column",
        "Beam",
        "Window",
        "Door",
        "Object",
        "Lamp",
        "Slab",
        "Roof",
        "Mesh",
        "Shell",
        "Morph",
        "Stair",
        "Railing",
        "CurtainWall",
        "Skylight",
    }
)


@dataclass(frozen=True)
class PlanWindow:
    """A rectangle of the plan, in project metres."""

    x_min: float
    y_min: float
    x_max: float
    y_max: float

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        return self.y_max - self.y_min

    @property
    def aspect(self) -> float:
        """Width over height, for the grid the drawings are dealt into."""
        return self.width / self.height if self.height > 0 else 1.0

    @property
    def centre(self) -> tuple[float, float]:
        return ((self.x_min + self.x_max) / 2.0, (self.y_min + self.y_max) / 2.0)


def plan_window(connection: ArchicadConnection, combinations: Sequence[str]) -> PlanWindow | None:
    """The plan extent of the model elements any of these combinations shows.

    Read-only: the combinations' layer states are read and compared, nothing
    is switched. Archicad's element list carries the elements of hidden
    layers too (measured on the sample project, 6,115 of them), so the
    filtering is by layer here rather than by what happens to be on screen.
    ``None`` when no combination can be read or nothing is shown.
    """
    response = connection.run_tapir("GetAttributesByType", {"attributeType": "Layer"})
    attributes = response.get("attributes") if isinstance(response, dict) else None
    index_of = {
        str((a.get("attributeId") or {}).get("guid", "")): a.get("index")
        for a in attributes or []
        if isinstance(a, dict)
    }
    shown: set[int] = set()
    for name in combinations:
        states = combination_states(connection, name)
        for guid, hidden in (states or {}).items():
            index = index_of.get(guid)
            if not hidden and isinstance(index, int):
                shown.add(index)
    if not shown:
        return None
    xs: list[float] = []
    ys: list[float] = []
    wanted = _model_elements_on(connection, shown)
    for start in range(0, len(wanted), 500):
        boxes = connection.run_official(
            "API.Get2DBoundingBoxes", {"elements": wanted[start : start + 500]}
        )
        for entry in (boxes or {}).get("boundingBoxes2D") or []:
            box = entry.get("boundingBox2D") if isinstance(entry, dict) else None
            if isinstance(box, dict):
                xs += [float(box["xMin"]), float(box["xMax"])]
                ys += [float(box["yMin"]), float(box["yMax"])]
    if not xs:
        return None
    return PlanWindow(min(xs), min(ys), max(xs), max(ys))


def _model_elements_on(connection: ArchicadConnection, indexes: set[int]) -> list[dict[str, Any]]:
    """Every model element on these layers, hidden layers' included, as the
    element ids the official API takes."""
    listed = connection.run_official("API.GetAllElements")
    elements = listed.get("elements") if isinstance(listed, dict) else None
    if not isinstance(elements, list) or not elements:
        return []
    wanted: list[dict[str, Any]] = []
    for start in range(0, len(elements), 500):
        batch = elements[start : start + 500]
        details = connection.run_tapir("GetDetailsOfElements", {"elements": batch})
        rows = details.get("detailsOfElements") if isinstance(details, dict) else None
        if not isinstance(rows, list) or len(rows) != len(batch):
            continue
        wanted += [
            element
            for element, row in zip(batch, rows, strict=True)
            if isinstance(row, dict)
            and row.get("layerIndex") in indexes
            and row.get("type") in MODEL_TYPES
        ]
    return wanted


#: How far past the site outline a building may reach and still be the one on
#: the site: an eave, an awning over the footpath.
SITE_SLACK_M = 2.0


#: How far up what stands on a site an element has to reach, as a share of the
#: whole height, to count towards where the building is on the lot.
RISES = 0.25


def middle_of_the_building(
    connection: ArchicadConnection, site: PlanWindow
) -> tuple[float, float, float] | None:
    """The middle of what stands on the site, from the 3D boxes of the model
    elements on the layers that are showing (D253).

    What reaches past the outline is not part of it: the terrain, a street, a
    neighbour across the boundary. Nor, on plan, is what stays low, such as a
    slab over the whole lot. ``None`` when nothing is within it.
    """
    shown = {layer.index for layer in read_layers(connection) if not layer.hidden}
    elements = _model_elements_on(connection, shown)
    held: list[tuple[float, ...]] = []
    for start in range(0, len(elements), 500):
        boxes = connection.run_official(
            "API.Get3DBoundingBoxes", {"elements": elements[start : start + 500]}
        )
        for entry in (boxes or {}).get("boundingBoxes3D") or []:
            box = entry.get("boundingBox3D") if isinstance(entry, dict) else None
            if not isinstance(box, dict):
                continue
            x0, y0, z0 = (float(box[key]) for key in ("xMin", "yMin", "zMin"))
            x1, y1, z1 = (float(box[key]) for key in ("xMax", "yMax", "zMax"))
            if (
                x0 >= site.x_min - SITE_SLACK_M
                and y0 >= site.y_min - SITE_SLACK_M
                and x1 <= site.x_max + SITE_SLACK_M
                and y1 <= site.y_max + SITE_SLACK_M
                and z1 > z0
            ):
                held.append((x0, y0, z0, x1, y1, z1))
    if not held:
        return None
    bottom = min(box[2] for box in held)
    top = max(box[5] for box in held)
    # Paving, a garden and a basement fill the lot; what rises is the building.
    rises = [box for box in held if box[5] - bottom > (top - bottom) * RISES]
    low = [*(min(box[axis] for box in rises) for axis in range(2)), bottom]
    high = [*(max(box[axis + 3] for box in rises) for axis in range(2)), top]
    x, y, z = ((a + b) / 2.0 for a, b in zip(low, high, strict=True))
    return x, y, z


def shadow_reach(height_m: float, altitudes_deg: Sequence[float]) -> float:
    """How far the longest shadow of something ``height_m`` tall falls, in
    metres, over suns at these altitudes: its height over the tangent of the
    lowest, which is never taken below ``LOWEST_SUN_DEG``. Nothing tall, or
    no sun, casts nothing."""
    if height_m <= 0 or not altitudes_deg:
        return 0.0
    lowest = max(min(altitudes_deg), LOWEST_SUN_DEG)
    return height_m / math.tan(math.radians(lowest))


def overlap(a: PlanWindow, b: PlanWindow) -> PlanWindow | None:
    """The part of the plan both windows hold, or ``None`` when they are apart."""
    x_min, y_min = max(a.x_min, b.x_min), max(a.y_min, b.y_min)
    x_max, y_max = min(a.x_max, b.x_max), min(a.y_max, b.y_max)
    if x_max <= x_min or y_max <= y_min:
        return None
    return PlanWindow(x_min, y_min, x_max, y_max)


def ring_window(rings: Sequence[Sequence[tuple[float, float]]]) -> PlanWindow | None:
    """The plan the site outlines cover, or ``None`` with no outline."""
    points = [point for ring in rings for point in ring]
    if not points:
        return None
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return PlanWindow(min(xs), min(ys), max(xs), max(ys))


@dataclass(frozen=True)
class ReachWindow:
    """The plan a shadow diagram is about: what the layers hold, and round it
    the ground its shadow reaches."""

    window: PlanWindow
    held: PlanWindow
    """The plan of the layers' elements alone."""
    height_m: float
    reach_m: float


def reach_window(
    connection: ArchicadConnection,
    layers: Sequence[str],
    altitudes_deg: Sequence[float],
    *,
    also: PlanWindow | None = None,
    margin_m: float = REACH_MARGIN_M,
) -> ReachWindow | None:
    """The plan of the model elements on these layers -- the proposal --
    grown on every side by the reach of the longest shadow they cast at
    these sun altitudes, and by ``margin_m`` beyond its tip (D240).

    The height is the elements' own, from their 3D boxes: the top of the
    highest less the foot of the lowest. Every side, not only the side away
    from the sun, so the drawing keeps the proposal in the middle of its cell
    through the day. ``also`` -- the site outline -- is taken into the plan
    grown. ``None`` when nothing is on the layers.
    """
    response = connection.run_tapir("GetAttributesByType", {"attributeType": "Layer"})
    wanted_names = {name.casefold() for name in layers}
    indexes = {
        a["index"]
        for a in (response or {}).get("attributes") or []
        if isinstance(a, dict)
        and isinstance(a.get("index"), int)
        and str(a.get("name", "")).casefold() in wanted_names
    }
    if not indexes:
        return None
    elements = _model_elements_on(connection, indexes)
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for start in range(0, len(elements), 500):
        boxes = connection.run_official(
            "API.Get3DBoundingBoxes", {"elements": elements[start : start + 500]}
        )
        for entry in (boxes or {}).get("boundingBoxes3D") or []:
            box = entry.get("boundingBox3D") if isinstance(entry, dict) else None
            if isinstance(box, dict):
                xs += [float(box["xMin"]), float(box["xMax"])]
                ys += [float(box["yMin"]), float(box["yMax"])]
                zs += [float(box["zMin"]), float(box["zMax"])]
    if not xs:
        return None
    held = PlanWindow(min(xs), min(ys), max(xs), max(ys))
    height = max(zs) - min(zs)
    reach = shadow_reach(height, altitudes_deg)
    grow = reach + margin_m
    window = PlanWindow(held.x_min - grow, held.y_min - grow, held.x_max + grow, held.y_max + grow)
    if also is not None:
        window = PlanWindow(
            min(window.x_min, also.x_min - margin_m),
            min(window.y_min, also.y_min - margin_m),
            max(window.x_max, also.x_max + margin_m),
            max(window.y_max, also.y_max + margin_m),
        )
    return ReachWindow(window=window, held=held, height_m=height, reach_m=reach)


def fitted_scale(window: PlanWindow, cell_mm: tuple[float, float]) -> int:
    """The largest standard scale at which the window fits a cell.

    A window ``w`` metres wide is ``w * 1000 / scale`` millimetres on paper,
    and it has to be within ``CELL_FILL`` of the cell each way. Past the last
    standard scale, the next whole thousand.
    """
    width_mm, height_mm = cell_mm
    need = max(
        window.width * 1000.0 / max(width_mm * CELL_FILL, 1.0),
        window.height * 1000.0 / max(height_mm * CELL_FILL, 1.0),
    )
    for scale in STANDARD_SCALES:
        if scale >= need:
            return scale
    return int(math.ceil(need / 1000.0) * 1000)


def cell_size_mm(
    connection: ArchicadConnection,
    master_item: str,
    cells: int,
    *,
    title_block_mm: float,
    aspect: float | None = None,
) -> tuple[float, float] | None:
    """The size of one cell of a sheet on this master, before the sheet exists.

    ``master_item`` is the master's navigator id, as ``choose_master`` gives
    it. The master's own page, read as a layout's is, is cut into ``cells`` as
    the sheet will be. ``None`` when the master will not describe itself.
    """
    if cells <= 0 or not master_item:
        return None
    try:
        sheet, assumed = layout_sheet(connection, database_of(connection, master_item))
    except ArchicadError:
        return None
    if assumed:
        return None
    x0, y0, x1, y1 = sheet_cells_for(sheet, cells, title_block_mm=title_block_mm, aspect=aspect)[0]
    return ((x1 - x0) * 1000.0, (y1 - y0) * 1000.0)


def pen_table_index(connection: ArchicadConnection, guid: str) -> int | None:
    """A pen table's attribute index, which is how a drawing names it."""
    response = connection.run_tapir("GetAttributesByType", {"attributeType": "PenTable"})
    for entry in (response or {}).get("attributes") or []:
        if isinstance(entry, dict) and (entry.get("attributeId") or {}).get("guid") == guid:
            index = entry.get("index")
            return int(index) if isinstance(index, int | float) else None
    return None


#: Why the last :func:`legend_pen_set` made nothing, as Archicad said it, or
#: ``""``. Every refusal used to be reported as "needs Archicad 27", and on
#: Darlinghurst (Archicad 26, 17 December 2026) it was a pen set table not
#: reserved in Teamwork -- one the same Archicad had made a week before.
last_pen_set_refusal = ""


def legend_pen_set(
    connection: ArchicadConnection,
    name: str,
    source_guid: str,
    colours: Mapping[int, tuple[int, int, int]],
) -> int | None:
    """Make (or remake) the stack's own pen set; its attribute index, or ``None``.

    A copy of ``source_guid``'s 255 pens with each pen in ``colours`` set to
    the colour given. Remade from the source on every run, so a pen table the
    office has changed since is followed. ``None`` on an Archicad without
    ``CreatePenTables`` (before 27), where the caller keeps the nearest pens.
    Why it made nothing is left in :data:`last_pen_set_refusal`.
    """
    global last_pen_set_refusal
    last_pen_set_refusal = ""
    try:
        answer = connection.run_tapir(
            "CreatePenTables",
            {
                "penTableDataArray": [
                    {
                        "name": name,
                        "sourceAttributeId": {"attributeId": {"guid": source_guid}},
                        "pens": [
                            {
                                "index": pen,
                                "color": {
                                    "red": rgb[0] / 255.0,
                                    "green": rgb[1] / 255.0,
                                    "blue": rgb[2] / 255.0,
                                },
                            }
                            for pen, rgb in sorted(colours.items())
                        ],
                    }
                ],
                "overwriteExisting": True,
            },
        )
    except ArchicadError as error:
        last_pen_set_refusal = str(error)
        return None
    made = (answer or {}).get("attributeIds") if isinstance(answer, dict) else None
    first = made[0] if isinstance(made, list) and made else None
    guid = ((first or {}).get("attributeId") or {}).get("guid") if isinstance(first, dict) else None
    return pen_table_index(connection, str(guid)) if guid else None


def boundary_rings(
    connection: ArchicadConnection, layer_name: str
) -> list[list[tuple[float, float]]]:
    """The outlines on the boundary layer, in project metres.

    A slab's ``polygonOutline`` -- the sample project draws its site as three
    slabs -- and a fill's or a polyline's own points. Anything else on the
    layer, a line or a text, is not an outline and is left out. Read from the
    whole model's element list, as the window is, since Tapir's per-type list
    answers for the current database and a run that has just made a sheet is
    standing in a layout.

    The whole model's list leaves 2D elements out in Archicad 26 -- the
    promo sample's lot, a polyline on ``Site Boundary``, was not in it, and
    the run said there was no site (D240) -- so the polylines and fills of
    Tapir's own lists are read as well. Those answer for the window in front,
    which is why the stacked run reads the outline first, while the plan the
    person left in front still is.
    """
    response = connection.run_tapir("GetAttributesByType", {"attributeType": "Layer"})
    indexes = {
        a.get("index")
        for a in (response or {}).get("attributes") or []
        if isinstance(a, dict) and str(a.get("name", "")).casefold() == layer_name.casefold()
    }
    if not indexes:
        return []
    listed = connection.run_official("API.GetAllElements")
    elements = list((listed.get("elements") if isinstance(listed, dict) else None) or [])
    seen = {
        str((e.get("elementId") or {}).get("guid", "")) for e in elements if isinstance(e, dict)
    }
    for kind in ("PolyLine", "Hatch"):
        try:
            found = connection.run_tapir("GetElementsByType", {"elementType": kind})
        except ArchicadError:
            continue
        for element in (found or {}).get("elements") or []:
            guid = str(((element or {}).get("elementId") or {}).get("guid", ""))
            if guid and guid not in seen:
                seen.add(guid)
                elements.append(element)
    rings: list[list[tuple[float, float]]] = []
    for start in range(0, len(elements or []), 500):
        batch = (elements or [])[start : start + 500]
        details = connection.run_tapir("GetDetailsOfElements", {"elements": batch})
        for row in (details or {}).get("detailsOfElements") or []:
            if not isinstance(row, dict) or row.get("layerIndex") not in indexes:
                continue
            if row.get("type") not in ("Slab", "Hatch", "PolyLine", "Mesh"):
                continue
            d = row.get("details") or {}
            for key in ("polygonOutline", "polygonCoordinates", "coordinates"):
                points = [
                    (float(p["x"]), float(p["y"]))
                    for p in d.get(key) or []
                    if isinstance(p, dict) and "x" in p and "y" in p
                ]
                if len(points) >= 3:
                    rings.append(points)
                    break
    return rings


def _open(ring: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """A ring without its closing point, and without a point repeated in a row.

    The add-on closes every contour itself, and Archicad refuses a fill with a
    zero-length edge -- which is what a ring that already ends where it began
    becomes: a slab's ``polygonOutline`` does, and so did the first legend
    swatch drawn on the sample project, refused with -2130313102 (D143).
    """
    points: list[tuple[float, float]] = []
    for point in ring:
        if not points or math.dist(point, points[-1]) > 1e-9:
            points.append(point)
    while len(points) > 1 and math.dist(points[0], points[-1]) <= 1e-9:
        points.pop()
    return points


def _rgb(colour: tuple[int, int, int]) -> dict[str, float]:
    return {"red": colour[0] / 255.0, "green": colour[1] / 255.0, "blue": colour[2] / 255.0}


#: The legend's swatch and spacing, in millimetres on paper.
SWATCH_MM = (12.0, 6.0)
ROW_STEP_MM = 9.0
TEXT_MM = 2.5
TITLE_MM = 3.5


def _in_colour(rgb: tuple[int, int, int]) -> dict[str, Any]:
    return {"foregroundColour": _rgb(rgb), "backgroundColour": _rgb(rgb)}


def _dashes(left: float, bottom: float, width: float, height: float) -> list[list[dict[str, Any]]]:
    """A swatch's dashed diagonals, each dash a thin four-cornered outline.

    Lines at 45 degrees every 1.2 mm across, in dashes of 1.6 mm with 0.7 mm
    between and every other line half a step on, kept inside the swatch.
    """
    step, on, off, half = 1.7 * MM, 1.6 * MM, 0.7 * MM, 0.065 * MM
    diagonal = math.sqrt(0.5)
    out: list[list[dict[str, Any]]] = []
    for number in range(1, int((width + height) / step) + 1):
        # The line y = x + height - number * step, from the swatch's corner.
        shift = height - number * step
        start = max(0.0, -shift)
        length = (min(width, height - shift) - start) / diagonal
        at = -(on + off) / 2.0 if number % 2 else 0.0
        while at < length:
            a, b = max(at, 0.0), min(at + on, length)
            at += on + off
            if b - a < 0.3 * MM:
                continue
            ends = [(start + t * diagonal, start + t * diagonal + shift) for t in (a, b)]
            side = half * diagonal
            (ax, ay), (bx, by) = ends
            corners = [
                (ax - side, ay + side),
                (bx - side, by + side),
                (bx + side, by - side),
                (ax + side, ay - side),
            ]
            out.append(
                [
                    {
                        "x": left + min(max(x, 0.0), width),
                        "y": bottom + min(max(y, 0.0), height),
                    }
                    for x, y in corners
                ]
            )
    return out


def draw_legend_and_outline(
    connection: ArchicadConnection,
    layout_database_id: str,
    *,
    title: str,
    rows: Sequence[tuple[str, tuple[int, int, int]]],
    cells: Sequence[tuple[float, float, float, float]],
    window: PlanWindow | None,
    scale: float,
    rings: Sequence[Sequence[tuple[float, float]]] = (),
    outline_pen: int | None = None,
    title_block_mm: float,
    row_edges: Sequence[int | None] = (),
    edge_line: int | None = None,
    row_hatches: Sequence[tuple[int, tuple[int, int, int]] | None] = (),
) -> tuple[int, int]:
    """The legend beside the title block, and the site over every drawing.

    ``rows`` are the legend's words and the exact colour each is printed in.
    ``row_edges`` is, row for row, the pen its swatch is edged in or ``None``
    for no edge, and ``edge_line`` the line type of those edges: a row whose
    shadow is outlined on the plans shows that outline in the legend.
    ``row_hatches`` is, row for row, the fill type and the colour of its
    lines for a row drawn hatched, over the row's own colour; with no edge
    beside it, the lines are drawn as fills of that exact colour.
    ``cells`` are the sheet's filled cells, in layout metres, each holding a
    drawing whose window centre is at the cell's centre at ``scale``;
    ``rings`` are the boundary in project metres, drawn in ``outline_pen``
    with the project's empty fill, so only the contour shows. Returns the
    legend rows and the outlines drawn.
    """
    enter_layout(connection, layout_database_id)
    clear_layout(connection, layout_database_id)
    sheet: LayoutSheet
    sheet, _ = layout_sheet(connection, layout_database_id)
    left, top = legend_beside(sheet, cells, title_block_mm=title_block_mm)
    solid = attribute_index(connection, "Fill", ("Solid Fill", "Solid", "Foreground"))
    swatch_w, swatch_h = SWATCH_MM[0] * MM, SWATCH_MM[1] * MM
    fills: list[dict[str, Any]] = []
    # The words' pen and anchor are given, never left to the Text tool: its
    # pen was a light blue on the sample and its anchor set each row's words
    # above their swatch (D253).
    ink = ink_pen(connection, layout=True)
    written: dict[str, Any] = {"justification": "Left"}
    if ink is not None:
        written["pen"] = ink
    texts: list[dict[str, Any]] = [
        {
            "coordinate": {"x": left, "y": top, "z": 0.0},
            "text": title,
            "height": TITLE_MM * MM,
            "anchor": "LeftTop",
            **written,
        }
    ]
    for number, (words, colour) in enumerate(rows, start=1):
        y = top - number * ROW_STEP_MM * MM
        # Open: the add-on closes every contour itself, and a repeated first
        # point is a zero-length edge Archicad refuses the fill for.
        box = [
            {"x": left, "y": y - swatch_h},
            {"x": left + swatch_w, "y": y - swatch_h},
            {"x": left + swatch_w, "y": y},
            {"x": left, "y": y},
        ]
        fill: dict[str, Any] = {
            "contours": [{"points": box}],
            "layerIndex": ARCHICAD_LAYER_INDEX,
            "determination": "drafting",
            "fillPen": 1,
            "contourPen": 0,
            "foregroundColour": _rgb(colour),
            "backgroundColour": _rgb(colour),
            "showArea": False,
        }
        if solid is not None:
            fill["fillIndex"] = solid
        hatch = row_hatches[number - 1] if number <= len(row_hatches) else None
        if hatch is not None:
            fill["fillIndex"] = hatch[0]
            fill["foregroundColour"] = _rgb(hatch[1])
        edge = row_edges[number - 1] if number <= len(row_edges) else None
        strokes: list[dict[str, Any]] = []
        if hatch is not None and edge is None:
            # No pen of the layout's has the hatch's colour (a black and white
            # pen set), and a hatch's lines go by pen: the plain swatch, with
            # its dashes as fills of their own, which carry any colour.
            fill["foregroundColour"] = _rgb(colour)
            if solid is not None:
                fill["fillIndex"] = solid
            strokes = [
                {**fill, "contours": [{"points": dash}], **_in_colour(hatch[1])}
                for dash in _dashes(left, y - swatch_h, swatch_w, swatch_h)
            ]
        elif hatch is not None:
            # A hatch's lines go by pen alone: given a colour over the pen,
            # a PDF saved from the sheet draws them black. The edge's pen is
            # the same colour's.
            fill["fillPen"] = edge
            del fill["foregroundColour"]
        if edge is not None:
            fill["contourPen"] = edge
            if edge_line is not None:
                fill["lineTypeIndex"] = edge_line
        fills += [fill, *strokes]
        # Hung by the middle of its left side, level with the swatch's middle.
        texts.append(
            {
                "coordinate": {
                    "x": left + swatch_w + 4 * MM,
                    "y": y - swatch_h / 2.0,
                    "z": 0.0,
                },
                "text": words,
                "height": TEXT_MM * MM,
                "anchor": "LeftMiddle",
                **written,
            }
        )

    outlines = 0
    empty = attribute_index(connection, "Fill", ("Empty Fill", "Empty", "Background"))
    # Continuous, named: a fill given no line type takes the Fill tool's (D146).
    continuous = attribute_index(connection, "Line", ("Solid Line", "Solid", "Continuous"))
    if rings and window is not None and outline_pen is not None and empty is not None:
        cx, cy = window.centre
        for x0, y0, x1, y1 in cells:
            mid_x, mid_y = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            for ring in rings:
                points = [
                    {"x": mid_x + (x - cx) / scale, "y": mid_y + (y - cy) / scale}
                    for x, y in _open(ring)
                ]
                if len(points) < 3:
                    continue
                fills.append(
                    {
                        "contours": [{"points": points}],
                        "layerIndex": ARCHICAD_LAYER_INDEX,
                        "determination": "drafting",
                        "fillIndex": empty,
                        "fillPen": outline_pen,
                        "backgroundPen": 0,
                        "contourPen": outline_pen,
                        "showArea": False,
                        **({"lineTypeIndex": continuous} if continuous is not None else {}),
                    }
                )
                outlines += 1
    if fills:
        connection.run_loriini("CreateFills", {"fills": fills})
    create_texts(connection, texts, layer_index=ARCHICAD_LAYER_INDEX, heights_in_metres=True)
    _to_the_top(connection)
    return len(rows), outlines


#: The highest display level. The drawings are brought to the front as they
#: are stacked, which puts them at this level; a fill drawn on the sheet after
#: them still lands at its tool's own level, 6, and the site outline drawn
#: over a plan was under the plan's opaque lowest drawing, invisible (D143).
TOP_LEVEL = 14


def all_on_top(connection: ArchicadConnection, guids: Sequence[str]) -> bool:
    """Whether every one of these elements is at the top display level already.

    Asked before drawings are brought to the front. Bringing forward what is
    at the top already makes Archicad put up a warning -- *Cannot bring some
    element(s) any closer. Top stack level reached.* -- and wait for its OK,
    once a drawing, while the run and everything queued after it stands
    still: a second run onto a sheet the first had stacked (Darlinghurst, 11
    November 2026). Drawings at the top keep the order the first run gave
    them, so there is nothing to bring. ``False`` when it cannot be read.
    """
    if not guids:
        return True
    try:
        answer = connection.run_tapir(
            "GetDetailsOfElements",
            {"elements": [{"elementId": {"guid": guid}} for guid in guids]},
        )
    except ArchicadError:
        return False
    rows = (answer or {}).get("detailsOfElements") if isinstance(answer, dict) else None
    if not isinstance(rows, list) or len(rows) != len(guids):
        return False
    return all(isinstance(row, dict) and row.get("drawIndex") == TOP_LEVEL for row in rows)


def _to_the_top(connection: ArchicadConnection) -> None:
    """Every fill and text on the current layout to the top display level,
    after the drawings, so the outline lies over the plans. Tapir moves an
    element a level at a time to the one asked for; moved last, these sit
    above the drawings already there."""
    asked: list[dict[str, Any]] = []
    for kind in ("Hatch", "Text"):
        found = connection.run_tapir("GetElementsByType", {"elementType": kind})
        elements = found.get("elements") if isinstance(found, dict) else None
        asked += [
            {"elementId": element["elementId"], "details": {"drawIndex": TOP_LEVEL}}
            for element in elements or []
            if isinstance(element, dict) and "elementId" in element
        ]
    if asked:
        connection.run_tapir("SetDetailsOfElements", {"elementsWithDetails": asked})


#: How far a layout's pen may be from a hatch's colour and still draw it.
NEAR_ENOUGH = 40.0


def pen_near(pens: Sequence[Pen], rgb: tuple[int, int, int]) -> int | None:
    """The pen nearest a colour, or ``None`` where that is another colour."""
    index = nearest_pen(pens, rgb)
    found = next((pen.rgb for pen in pens if pen.index == index), None)
    return index if found is not None and math.dist(found, rgb) <= NEAR_ENOUGH else None


def nearest_pen(pens: Sequence[Pen], rgb: tuple[int, int, int]) -> int | None:
    """The pen nearest a colour, for the outline."""
    if not pens:
        return None
    return min(
        pens, key=lambda pen: sum((a - b) ** 2 for a, b in zip(pen.rgb, rgb, strict=True))
    ).index
