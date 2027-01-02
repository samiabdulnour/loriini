"""The shadow diagram drawn flat: Archicad's shadows, read out and drawn as fills.

The stacked shadow plans (``shadow_plans``, D142) put a 3D Document per legend
row and hour on the sheet, the rows of an hour laid over one another. That is
Archicad's own shadow in the legend's colours, and it is also three or four
live documents in every cell: seven hours of four rows is twenty-eight on one
layout, each one the whole site with its sun shadows worked out again whenever
the sheet is redrawn. On a real project the sheet did not open.

So the documents are kept as what casts the shadow and taken off the sheet.
Each one is placed on a working layout, a few at a time; the add-on reads
what the drawing draws (``GetDrawingPrimitives``), and the shadow is in it as
fills in the shadow's pen -- thousands of pieces, one for every surface the
shadow falls on. The pieces of a row are merged into its shadow, each row is
cut back to the ground no row above it already shades -- the split the stack
made by the order of its drawings -- and the result is drawn as plain fills
in one worksheet, an hour beside the next. The sheet then holds a drawing of
that worksheet in each cell and, over it, one document with no shadows for
the buildings and the streets.

A row that might be built is outlined as well: its own whole shadow, cast by
a set of documents that show it without the buildings around it, dashed,
over the fills -- so the reader sees how far the proposal's shadow reaches
where it falls on ground the neighbours already shade.

That outline is the shadow on bare ground, and a neighbour's roof catches
the shadow short of where the ground would: asked for (``roofs``), the
outline is the shadow where it falls instead (``fallen_shadow``) -- the
edge of what the row adds on the roofs, the ground's edge in the streets.

Measured on a tower in Darlinghurst, 10 November 2026, Archicad 26: a
document's drawing is read in a second and a half, eight thousand pieces
become twenty to sixty polygons, and seven hours of two rows are some six
hundred fills where the stack was fourteen documents.
"""

from __future__ import annotations

import colorsys
import datetime as dt
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from shapely import make_valid, set_precision
from shapely.errors import GEOSException
from shapely.geometry import Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from sun_study.archicad import naming
from sun_study.archicad.connection import ArchicadConnection, ArchicadError, CommandFailedError
from sun_study.archicad.draw import clear_layer, ensure_layer, pen_table
from sun_study.archicad.layout import (
    LayoutReport,
    clone_into_view_folder,
    ink_titles,
    layout_from_views,
    layout_sheet,
    one_title_per_pile,
    remove_stale_layouts,
    update_drawings,
)
from sun_study.archicad.plan_sheet import (
    PlanWindow,
    all_on_top,
    draw_legend_and_outline,
    nearest_pen,
)
from sun_study.archicad.series import ensure_model_database
from sun_study.archicad.shadow_plans import (
    LEGEND_TITLE,
    OVERHEAD_DEG,
    PLAN_WORD,
    SET_WORD,
    STACK_SURFACES,
    MadePlan,
    ShadowPlan,
    ShadowPlanSettings,
    _dealt,
    _sheet_stem,
    make_shadow_plans,
    run_folder,
)
from sun_study.archicad.sheeting import DEFAULT_SHEET_MODE
from sun_study.archicad.sheets import LEGEND_COLUMN_MM, TITLE_BLOCK_MM
from sun_study.archicad.site_analysis import attribute_index, ensure_worksheet
from sun_study.archicad.sun_eyes import sheet_cells_for
from sun_study.archicad.views import (
    StoreyView,
    ensure_layer_combination,
    layer_names,
    three_d_sources,
    views_for_sources,
)
from sun_study.core.shadow import ShadowInstant, ShadowSeries

__all__ = [
    "DEFAULT_HATCH",
    "DOCUMENTS_READ_FROM",
    "FLAT_LABEL",
    "SOLID_FILLS",
    "EveryHour",
    "FlatReport",
    "FlatRow",
    "band_word",
    "documents_readable",
    "draw_flat_worksheet",
    "drawable",
    "every_hour_series",
    "fallen_shadow",
    "fill_bands",
    "make_base_document",
    "make_flat_sheets",
    "make_roofs_document",
    "merged",
    "onto_design",
    "outline_colour",
    "outline_colours",
    "outline_rings",
    "own_shadow",
    "read_roofs",
    "read_shadows",
    "scenario_outlines",
    "seen_of_each",
    "shadow_pieces",
    "smaller_above",
    "stood_on_every_hour",
    "window_a_cell_shows",
    "without_holes",
]

#: The word the flat sheets, their worksheet and their layer carry after
#: ``Shadow Plans``, so a project keeps the stacked sheets beside them.
FLAT_LABEL = "Flat"
#: The working layout the documents are read on, and the base document.
STAGING_LABEL = "Working"
BASE_LABEL = "BASE"
#: What a row's documents without the buildings around it are called.
ALONE_WORD = "ALONE"
#: The document of what stands and nothing under it, and its combination.
ROOFS_LABEL = "ROOFS"

#: Pieces of one shadow meet along the edges of the surfaces they fall on,
#: and not always to the last decimal: grown by this and shrunk again, two
#: pieces a hair apart are one.
SEAM_M = 0.002
#: A vertex nearer than this to the line through its neighbours is dropped.
SIMPLIFY_M = 0.02
#: The grid every outline is drawn on. Archicad refuses a fill whose outline
#: it reads as crossing itself, and a vertex a fraction of a millimetre off a
#: line does: of 629 outlines valid to the geometry library, 75 were refused
#: as they were and 13 on this grid.
GRID_M = 0.001
#: The least shadow worth a fill, and the least worth an outline.
LEAST_M2 = 0.25
LEAST_OUTLINED_M2 = 4.0
#: A document drawn over less than this share of the plan's window, both
#: across and up, is cut short (D248): the Darlinghurst documents of 18
#: December 2026 drew 54 x 39 m of a 256 x 237 m window.
CUT_SHARE = 0.5
#: A shadow that loses more than this on its way to the fills -- slivers
#: and the grid take a few square metres at most -- is said, not drawn short
#: in silence.
SHORT_M2 = 5.0
SHORT_SHARE = 0.002
#: How far an outline Archicad still refuses is drawn inside itself: enough
#: to part a hole from the edge it touches, far too little to see at 1:500.
HAIR_M = 0.004
#: How deep ``without_holes`` cuts before it hands back what it has.
CUTS_DEEP = 6
#: Fills in one ``CreateFills``, and polylines in one ``CreatePolylines``.
BATCH = 200
#: Parts of a row's own shadow nearer than twice this are one part.
JOIN_M = 1.5
#: How far past its own shadow a row's added shadow is still believed: the
#: two come from two documents, and do not agree to the millimetre.
REACH_MARGIN_M = 2.0
#: A strip of shadow narrower than twice this is no part of an outline: two
#: documents of one hour leave such strips along the shadows they share.
SLIVER_M = 0.3
#: What the rows under the designed one are outlined and hatched in, nearest
#: the designed row first: Lorikeet's green, orange, red and violet (D189),
#: the palette the hours of sun are drawn in, so a sheet of the tool's is one
#: set of colours. The designed row keeps its own blue. Asked 16 November
#: 2026; before it they were a magenta, a soft orange, a green and a dark red.
OTHER_OUTLINES: tuple[tuple[int, int, int], ...] = (
    (79, 154, 30),
    (255, 160, 30),
    (255, 90, 61),
    (133, 144, 238),
)
#: The fill a compared row is drawn in when none is named for it: dashed
#: lines in the colour of its outline over its own blue, which is how the
#: office tells its envelopes apart (13 November 2026).
DEFAULT_HATCH: tuple[str, ...] = ("Dashed", "Dashed Fill")
#: The fill named for a row that is to have no hatch.
SOLID_FILLS: tuple[str, ...] = ("Solid Fill", "Solid", "Foreground")
#: An outline is a line to be read at 1:500 and smaller, not a survey.
OUTLINE_SIMPLIFY_M = 0.15
#: The gap between one hour's plan and the next in the worksheet, as a share
#: of the plan's width, and the least it is in metres.
GAP_SHARE = 0.25
GAP_LEAST_M = 20.0
#: Where the first working drawing's origin goes on the working layout, and
#: how far apart they are put, in metres of paper. Nobody reads that sheet.
WORKING_ORIGIN_M = (0.3, 0.3)

Ring = list[tuple[float, float]]


@dataclass(frozen=True)
class FlatRow:
    """One row of the legend, as the documents that cast it.

    ``documents`` show the row with everything that stands, so their shadow
    is the whole shadow with the row built; ``alone`` show the row without
    the buildings around it, for a row that might be built, and their shadow
    is the outline. Both are by hour, in the hours' order. ``hatch`` is the
    index of the fill type the row is drawn in when it is not the solid
    one: three envelopes in three pale blues are not told apart on paper,
    and a hatch is. Its lines are the colour of the row's outline, over the
    row's legend colour.
    """

    label: str
    rgb: tuple[int, int, int]
    shadow_pen: int
    documents: tuple[MadePlan, ...]
    alone: tuple[MadePlan, ...] = ()
    hatch: int | None = None
    outline: tuple[int, int, int] | None = None
    """The colour of its outline and its hatch, from ``scenario_outlines``;
    ``None`` is by its place among the rows given."""


@dataclass(frozen=True)
class FlatReport:
    """What a flat run drew, for the run to say."""

    worksheet: str
    fills: int
    outlines: int
    refused_m2: float
    sheets: tuple[LayoutReport, ...]
    removed: tuple[str, ...]
    notes: tuple[str, ...]

    def describe(self) -> str:
        lines = [
            f"  worksheet {self.worksheet!r}: {self.fills} fills and {self.outlines} dashed "
            "outlines, an hour beside the next"
        ]
        if self.refused_m2 > 0.5:
            lines.append(
                f"    {self.refused_m2:.0f} m2 of shadow could not be drawn: Archicad refused "
                "its outline every way it was offered"
            )
        lines.extend(report.describe() for report in self.sheets)
        return "\n".join(lines)


#: The first Archicad that draws a 3D Document's drawing when a run asks it
#: to (UpdateDrawings). Before it the drawing is drawn only when somebody
#: opens its layout, so read off a layout nobody opened it holds nothing
#: (D240), and the every-hour drawing, which reads the design's shadow out of
#: the documents, cannot be made from them (D244).
DOCUMENTS_READ_FROM = 27


def documents_readable(version: int | None) -> bool:
    """Whether a run can read the shadow out of a 3D Document in this Archicad.

    ``None`` -- a version that would not be read -- is taken as readable,
    which is what the runs did before they asked.
    """
    return version is None or version >= DOCUMENTS_READ_FROM


@dataclass(frozen=True)
class EveryHour:
    """The every-hour drawing asked of a run of the documents: the designed
    row's own shadow at every hour, as fills on the floor plan.

    ``only`` makes that drawing and no diagram; ``colour`` is red or blue;
    ``storey`` is the storey whose plan it is drawn on; ``scale``, its
    drawing's scale, or None to fit its shadows to the sheet (D229).
    """

    only: bool = False
    colour: str = "red"
    storey: int = 0
    scale: float | None = None


# -- geometry: nothing here asks Archicad anything ---------------------------


def every_hour_series(
    label: str,
    plans: Sequence[Any],
    alone: Mapping[tuple[str, dt.datetime], BaseGeometry],
) -> ShadowSeries:
    """The designed row's own shadow at every hour, as the series the
    every-hour drawing is drawn from (``shadows.draw_shadow_series``).

    The drawing was Loriini's own cast of the massing; this is the same
    drawing from Archicad's shadow, read out of the documents that show the
    row alone -- one outline an hour, in project metres. ``plans`` are the
    hours (``when`` and ``label``). Each hour's shadow runs from the
    building, which is the ground every hour's shadow covers, towards the
    middle of that hour's shadow; that way is where the hour is written, at
    the shadow's tip.
    """
    shadows = {plan.when: own_shadow(alone.get((label, plan.when), Polygon())) for plan in plans}
    common: BaseGeometry = Polygon()
    for shadow in shadows.values():
        if shadow.is_empty:
            continue
        common = shadow if common.is_empty else common.intersection(shadow)
    instants: list[ShadowInstant] = []
    for plan in plans:
        shadow = shadows[plan.when]
        runs: tuple[float, float] | None = None
        if not shadow.is_empty and not common.is_empty:
            dx = shadow.centroid.x - common.centroid.x
            dy = shadow.centroid.y - common.centroid.y
            far = (dx * dx + dy * dy) ** 0.5
            if far > 0.5:
                runs = (dx / far, dy / far)
        rings = tuple(
            tuple((float(x), float(y)) for x, y in ring) for ring in outline_rings(shadow)
        )
        instants.append(
            ShadowInstant(
                moment=plan.when,
                label=plan.label,
                regions={},
                areas_m2={label: float(shadow.area)},
                below_horizon=False,
                outlines={label: rings},
                shadow_direction=runs,
            )
        )
    return ShadowSeries(
        instants=tuple(instants),
        sources=(),
        spacing_m=0.0,
        datum_m=0.0,
        sample_count=0,
        permanently_dark_share=0.0,
    )


def shadow_pieces(
    polygons: Sequence[Mapping[str, Any]],
    pen: int | None,
    *,
    origin: tuple[float, float],
    scale: float,
) -> list[Polygon]:
    """The shadow's pieces among a drawing's polygons, in project metres.

    A drawing of a 3D Document draws each fill twice over, a solid polygon and
    the border of its hatch; the shadow is the solid ones filled in the
    shadow's pen. ``origin`` is where the drawing's own origin sits on the
    layout and ``scale`` the 500 of 1:500, which is all that lies between the
    paper and the project: a document seen from overhead is the plan. With
    no ``pen``, every solid polygon in a pen: all the document draws a
    surface on, and not the drawing's own ground, which comes first, the
    size of its frame, in no pen (-1).
    """
    ox, oy = origin
    pieces: list[Polygon] = []
    for one in polygons:
        if not one.get("solid"):
            continue
        if one.get("fillPen") != pen if pen is not None else int(one.get("fillPen") or 0) < 0:
            continue
        xy = one.get("xy") or []
        points = [
            ((x - ox) * scale, (y - oy) * scale) for x, y in zip(xy[0::2], xy[1::2], strict=True)
        ]
        rings: list[Ring] = []
        start = 0
        for end in one.get("ends") or [len(points)]:
            rings.append(points[start:end])
            start = end
        if not rings or len(rings[0]) < 4:
            continue
        shape: BaseGeometry = Polygon(rings[0], [ring for ring in rings[1:] if len(ring) >= 4])
        if not shape.is_valid:
            shape = make_valid(shape)
        pieces.extend(_polygons(shape, least=0.0))
    return pieces


def _polygons(shape: BaseGeometry, *, least: float = LEAST_M2) -> list[Polygon]:
    """The polygons of a geometry worth keeping, whatever kind it is.

    Into every level of it: a collection can hold a multipolygon. One
    snapped to the grid does whenever a polygon of it parts at a neck
    thinner than the grid, and only its top level was looked into, so the
    parted polygon was dropped whole -- 2,600 m2 of the existing shadow at
    13:00 on Darlinghurst, 17 December 2026, where casting onto the design's
    roofs (D246) had left the shadow a collection with stray lines in it.
    """
    if shape.is_empty:
        return []
    return [one for one in _flattened(shape) if isinstance(one, Polygon) and one.area > least]


def _flattened(shape: BaseGeometry) -> Iterator[BaseGeometry]:
    if hasattr(shape, "geoms"):
        for one in shape.geoms:
            yield from _flattened(one)
    else:
        yield shape


def polygonal(shape: BaseGeometry) -> BaseGeometry:
    """Only the area of a shadow: the lines and points an overlay leaves
    where two shapes touch are no shadow, and a collection that carries them
    is one every later step has to be careful with (D246)."""
    if shape.is_empty or isinstance(shape, Polygon) or shape.geom_type == "MultiPolygon":
        return shape
    parts = _polygons(shape, least=0.0)
    if not parts:
        return Polygon()
    return parts[0] if len(parts) == 1 else unary_union(parts)


def _overlaid(how: str, one: BaseGeometry, other: BaseGeometry) -> BaseGeometry:
    """``one.difference(other)``, ``.intersection`` or ``.union``, and again
    on the grid when the geometry library gives up.

    Two shadows merged from thousands of pieces each share edges a hair
    apart, and now and then the library cannot say which hole belongs to
    which shell ("unable to assign free hole to a shell": a whole run of the
    Darlinghurst sheet stopped on it after a quarter of an hour's reading,
    13 November 2026). Snapped to the millimetre grid, both are sound and
    the answer differs by nothing that is drawn.
    """
    try:
        return getattr(one, how)(other)
    except GEOSException:
        return getattr(set_precision(make_valid(one), GRID_M), how)(
            set_precision(make_valid(other), GRID_M)
        )


def merged(pieces: Sequence[Polygon], window: PlanWindow | None = None) -> BaseGeometry:
    """One shadow from its pieces, cut to the window of the plan."""
    if not pieces:
        return Polygon()
    whole = unary_union([piece.buffer(SEAM_M, join_style="mitre") for piece in pieces])
    whole = whole.buffer(-SEAM_M, join_style="mitre").simplify(SIMPLIFY_M)
    if window is not None:
        whole = _overlaid(
            "intersection", whole, box(window.x_min, window.y_min, window.x_max, window.y_max)
        )
    return polygonal(whole if whole.is_valid else make_valid(whole))


def seen_of_each(bottom_to_top: Sequence[tuple[str, BaseGeometry]]) -> dict[str, BaseGeometry]:
    """What is seen of each row: its shadow where no row above it casts one.

    The order is the stack's, bottom to top -- the rows that might be built in
    the order named, then what stands from the last named to the first -- and
    the split is the one the stack made by laying its drawings in that order,
    made here by subtracting, so the fills never lie over one another.
    """
    seen: dict[str, BaseGeometry] = {}
    above: BaseGeometry = Polygon()
    for label, shadow in reversed(list(bottom_to_top)):
        seen[label] = shadow if above.is_empty else _overlaid("difference", shadow, above)
        above = shadow if above.is_empty else _overlaid("union", above, shadow)
    return seen


def fill_bands(
    bottom_to_top: Sequence[str], live: Collection[str]
) -> tuple[tuple[int | str, ...], tuple[tuple[str, ...], ...]]:
    """The cell's levels bottom to top, and the rows drawn as fills by band.

    ``bottom_to_top`` is the stack's rows in drawing order, ``live`` the rows
    asked to stay live (D219). The rows drawn as fills are cut into bands at
    the live rows, each band a worksheet of its own (D220), so a live row
    keeps its place in the stack wherever it is: the options as fills, the
    design live over them, the context as fills over that. Returns the
    levels -- a band's index for its worksheet, a live row's label for its
    documents -- and each band's rows, bottom to top.
    """
    asked = {label.casefold() for label in live}
    order: list[int | str] = []
    bands: list[tuple[str, ...]] = []
    band: list[str] = []
    for label in bottom_to_top:
        if label.casefold() not in asked:
            band.append(label)
            continue
        if band:
            order.append(len(bands))
            bands.append(tuple(band))
            band = []
        order.append(label)
    if band:
        order.append(len(bands))
        bands.append(tuple(band))
    return tuple(order), tuple(bands)


def band_word(order: Sequence[int | str], band: int) -> str:
    """What a band's worksheet and drawings carry after the day's name.

    Nothing for the top band, whose worksheet is named as the one worksheet
    always was; ``UNDER <ROW>`` for a band under a live row, after the live
    row right above it.
    """
    at = order.index(band)
    above = [level for level in order[at + 1 :] if isinstance(level, str)]
    later = [level for level in order[at + 1 :] if isinstance(level, int)]
    if not later:
        return ""
    return f" UNDER {above[0].upper()}"


def smaller_above(
    bottom_to_top: Sequence[tuple[str, BaseGeometry]], own_m2: Mapping[str, float]
) -> list[tuple[str, BaseGeometry]]:
    """The stack with the rows that might be built put largest lowest.

    ``own_m2`` is the area of each such row's own shadow. A row is seen only
    where no row above it casts a shadow, so an envelope lying under a
    taller proposal is covered by it altogether and the reader has its
    outline and nothing else; the smaller over the larger, both are seen.
    The rows change places among themselves only: what stands keeps its
    place over them all.
    """
    stack = list(bottom_to_top)
    places = [index for index, (label, _) in enumerate(stack) if label in own_m2]
    ranked = sorted((stack[index] for index in places), key=lambda one: -own_m2[one[0]])
    for index, one in zip(places, ranked, strict=True):
        stack[index] = one
    return stack


def outline_colours(rows: Sequence[FlatRow]) -> dict[str, tuple[int, int, int]]:
    """What each row with a shadow of its own is outlined in, by its label.

    ``rows`` are bottom to top as named. The designed row -- the topmost of
    them -- is outlined in its legend colour at full strength; the rows
    under it are every one a pale blue in the legend, which at full strength
    is the same blue, so each takes a colour of its own instead.
    """
    colours: dict[str, tuple[int, int, int]] = {}
    for depth, row in enumerate(reversed([row for row in rows if row.alone])):
        colours[row.label] = row.outline or (
            outline_colour(row.rgb)
            if depth == 0
            else OTHER_OUTLINES[(depth - 1) % len(OTHER_OUTLINES)]
        )
    return colours


def scenario_outlines(
    scenarios: Sequence[tuple[str, tuple[int, int, int]]],
) -> dict[str, tuple[int, int, int]]:
    """What each row that might be built is outlined and hatched in, by label.

    ``scenarios`` are label and legend colour, bottom to top, the designed
    row last. Settled over all of them, whether a row is drawn as fills or
    kept live: counted over the fills alone, the row under a live design took
    the design's own blue (D253).
    """
    return {
        label: outline_colour(rgb)
        if depth == 0
        else OTHER_OUTLINES[(depth - 1) % len(OTHER_OUTLINES)]
        for depth, (label, rgb) in enumerate(reversed(scenarios))
    }


def drawable(shape: BaseGeometry) -> list[Polygon]:
    """A shadow as the polygons Archicad is offered: on the grid, each turned
    the one way, the slivers left out."""
    if shape.is_empty:
        return []
    return [orient(one, 1.0) for one in _polygons(set_precision(shape, GRID_M))]


def without_holes(part: Polygon, depth: int = 0) -> list[Polygon]:
    """A polygon cut through its holes, so no piece has one.

    The last thing tried for an outline Archicad refuses: it is cut along a
    line through each hole, across and then up, and a hole a cut passes
    through is a notch in the piece either side.
    """
    if not part.interiors or depth >= CUTS_DEEP:
        return [part]
    x0, y0, x1, y1 = part.bounds
    across = depth % 2 == 0
    middles = [Polygon(hole).representative_point() for hole in part.interiors]
    cuts = sorted({round(middle.x if across else middle.y, 3) for middle in middles})
    edges = [(x0 if across else y0) - 1.0, *cuts, (x1 if across else y1) + 1.0]
    pieces: list[Polygon] = []
    for low, high in pairwise(edges):
        strip = box(low, y0 - 1.0, high, y1 + 1.0) if across else box(x0 - 1.0, low, x1 + 1.0, high)
        for one in drawable(part.intersection(strip)):
            pieces.extend(without_holes(one, depth + 1))
    return pieces


def outline_rings(shape: BaseGeometry) -> list[Ring]:
    """The outer edge of each part of a shadow, closed, for a dashed line.

    The outside only: a courtyard the shadow leaves lit is a hole in the
    fill, and a second dashed ring inside the first reads as another
    building's shadow.
    """
    rings: list[Ring] = []
    for part in _polygons(
        set_precision(shape.simplify(SIMPLIFY_M), GRID_M), least=LEAST_OUTLINED_M2
    ):
        rings.append([(float(x), float(y)) for x, y in part.exterior.coords])
    return rings


def own_shadow(shape: BaseGeometry) -> BaseGeometry:
    """A row's own shadow from what its document alone draws: the largest
    part, whole, and nothing else.

    The document shows the row on the bare ground, so its shadow is one
    shape reaching from the building. What else is in the shadow's pen is
    the ground's own doing -- a road set into the terrain was drawn dark at
    every hour of the day, the same shape each time, a block from the
    building -- and the row's shadow on its own roofs, which is inside the
    building. So the parts are joined where they all but touch, the largest
    is kept, and the lit courts inside it are filled: one outline.
    """
    if shape.is_empty:
        return Polygon()
    closed = shape.buffer(JOIN_M, join_style="mitre").buffer(-JOIN_M, join_style="mitre")
    parts = _polygons(closed, least=LEAST_OUTLINED_M2)
    if not parts:
        return Polygon()
    largest = max(parts, key=lambda part: part.area)
    whole = Polygon(largest.exterior).simplify(OUTLINE_SIMPLIFY_M)
    # On the grid here, and the largest again: snapped, a shape that narrows
    # to a point parts there, and the outline was two rings touching.
    snapped = _polygons(set_precision(whole, GRID_M), least=0.0)
    return max(snapped, key=lambda part: part.area) if snapped else Polygon()


def stood_on_every_hour(reaches: Sequence[BaseGeometry]) -> BaseGeometry:
    """The ground every hour's own shadow covers, which is the building's.

    A row's own shadow runs from the building whatever the hour, so what the
    hours share is where it stands -- and a little beside it at midday,
    which an outline is none the worse for.
    """
    common: BaseGeometry = Polygon()
    for reach in reaches:
        if reach.is_empty:
            continue
        common = reach if common.is_empty else common.intersection(reach)
    return common


def fallen_shadow(
    reach: BaseGeometry,
    with_row: BaseGeometry,
    standing: BaseGeometry,
    roofs: BaseGeometry,
    building: BaseGeometry | None = None,
) -> BaseGeometry:
    """A row's shadow where it falls, for its outline: on the neighbours'
    roofs as on the ground.

    ``reach`` is the row's own shadow on bare ground (``own_shadow``), and a
    roof catches the shadow nearer the building than the ground under it
    would, so over the buildings that outline runs on across roofs the sun
    is still on. Here the shadow is put together from what the documents
    drew. What the row adds to the shadow of what stands (``with_row`` less
    ``standing``) is its shadow wherever the sun was, roof or street, so a
    lit roof is left out and the outline steps back to the shadow's edge on
    it. In the shade of what stands no document says where the row's shadow
    is: on the ground it is the ground's reach, and that is kept; on a roof
    (``roofs``, where the neighbours stand) it is not known and is left
    out. ``building`` is where the row itself stands, kept so the outline
    still starts from it. The parts are closed and their lit courts filled,
    as an own shadow's are; a scrap two documents left between them is not
    outlined.
    """
    if reach.is_empty:
        return Polygon()
    added = _overlaid(
        "intersection",
        _overlaid("difference", with_row, standing),
        reach.buffer(REACH_MARGIN_M),
    )
    under = _overlaid("difference", _overlaid("intersection", reach, standing), roofs)
    whole = _overlaid("union", added, under)
    if building is not None and not building.is_empty:
        whole = _overlaid("union", whole, building)
    whole = whole.buffer(-SLIVER_M, join_style="mitre").buffer(
        SLIVER_M + JOIN_M, join_style="mitre"
    )
    whole = whole.buffer(-JOIN_M, join_style="mitre")
    kept = [
        Polygon(part.exterior).simplify(OUTLINE_SIMPLIFY_M)
        for part in _polygons(whole, least=LEAST_OUTLINED_M2)
    ]
    if not kept:
        return Polygon()
    return unary_union(_polygons(set_precision(unary_union(kept), GRID_M), least=0.0))


def outline_colour(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """The colour a row is outlined in: its legend colour at full strength.

    The legend's colours are pale, to be read through; an outline is a line,
    and a line in a pale colour is lost on the fill it runs across. The hue
    is kept, so the proposal's outline is the blue of its fill and a second
    row's is its own; a grey, which has no hue, is drawn dark.
    """
    hue, _lightness, saturation = colorsys.rgb_to_hls(*(channel / 255.0 for channel in rgb))
    if saturation < 0.05:
        return (60, 60, 60)
    red, green, blue = colorsys.hls_to_rgb(hue, 0.42, 1.0)
    return (round(red * 255), round(green * 255), round(blue * 255))


def window_a_cell_shows(
    window: PlanWindow, cell_mm: tuple[float, float], scale: float
) -> PlanWindow:
    """The part of the window a cell of the sheet shows at this scale: the
    cell's size about the window's centre, and never more than the window."""
    cx, cy = window.centre
    half_w = min(window.width, cell_mm[0] / 1000.0 * scale) / 2.0
    half_h = min(window.height, cell_mm[1] / 1000.0 * scale) / 2.0
    return PlanWindow(cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def hour_pitch(window: PlanWindow) -> float:
    """How far one hour's plan is from the next in the worksheet, in metres."""
    return window.width + max(window.width * GAP_SHARE, GAP_LEAST_M)


# -- the documents ------------------------------------------------------------


def make_base_document(
    connection: ArchicadConnection, *, settings: ShadowPlanSettings
) -> StoreyView:
    """The one document with no shadows, and the view of it the sheets place.

    Overhead, north up, its surfaces left as outlines: the buildings and the
    streets every cell of a flat sheet shows over its fills. One, for every
    hour, since nothing in it moves with the sun. Found by its name on a
    second run, since a document cannot be deleted.
    """
    name = naming.named(f"{PLAN_WORD} {BASE_LABEL}")
    sources = {s.name: s for s in three_d_sources(connection) if s.kind == "DocumentFrom3DItem"}
    if name not in sources:
        connection.run_loriini(
            "CreateDocumentFrom3D",
            {
                "name": name,
                "referenceId": "SPBASE",
                "viewAzimuth": 0.0,
                "viewAltitude": OVERHEAD_DEG,
                "sunShadows": False,
                "fillUncutSurfaces": False,
            },
        )
        sources = {s.name: s for s in three_d_sources(connection) if s.kind == "DocumentFrom3DItem"}
        if name not in sources:
            raise ArchicadError(f"The 3D Document {name!r} was made but is not in the Project Map.")
    views = views_for_sources(
        connection,
        [(sources[name], name)],
        combination=settings.layer_combination,
        folder=naming.named(f"{SET_WORD} {FLAT_LABEL}"),
        drawing_scale=settings.scale,
        parent_folder=run_folder(),
    )
    connection.run_tapir(
        "SetViewSettings",
        {
            "navigatorItemIdsWithViewSettings": [
                {
                    "navigatorItemId": {"guid": views[0].navigator_id},
                    "viewSettings": settings.for_view(),
                }
            ]
        },
    )
    return views[0]


# -- reading the shadows out --------------------------------------------------


def _drawings(connection: ArchicadConnection, layout: str) -> dict[str, dict[str, Any]]:
    answer = connection.run_loriini("GetDrawings", {"layoutDatabaseId": {"guid": layout}})
    return {str(one.get("name", "")): one for one in (answer or {}).get("drawings") or []}


def _arrange(
    connection: ArchicadConnection,
    layout: str,
    drawings: Sequence[Mapping[str, Any]],
    *,
    stack: bool = False,
) -> None:
    """Each drawing's own origin put at its ``x`` and ``y`` and clipped to its
    ``frame``, in layout metres."""
    asked: dict[str, Any] = {
        "layoutDatabaseId": {"guid": layout},
        "drawings": [dict(one) for one in drawings],
        "anchor": "origin",
        "frameRelativeToOrigin": False,
        "autoUpdate": True,
    }
    if stack and not all_on_top(connection, [str(one["guid"]) for one in drawings]):
        asked["stack"] = True
    answer = connection.run_loriini("ArrangeDrawings", asked)
    failures = (answer or {}).get("failures") if isinstance(answer, dict) else None
    if not isinstance(answer, dict) or not answer.get("success") or failures:
        raise ArchicadError(f"ArrangeDrawings answered {answer!r}")


def read_shadows(
    connection: ArchicadConnection,
    rows: Sequence[FlatRow],
    *,
    scale: float,
    window: PlanWindow,
    master_layout: str | None = None,
    say: Callable[[str], None] | None = None,
) -> tuple[
    dict[tuple[str, dt.datetime], BaseGeometry], dict[tuple[str, dt.datetime], BaseGeometry]
]:
    """Every row's shadow at every hour, and every outlined row's own.

    An hour at a time: that hour's documents are placed on the working
    layout, each clipped to the window of the plan, read, and taken off
    again, so the layout never holds more than one hour's -- the sheet that
    held them all is the one that would not open. Returns the shadows with
    what stands and the shadows alone, each by row and instant, in project
    metres.
    """
    name = naming.named(f"{SET_WORD} {STAGING_LABEL}")
    whole: dict[tuple[str, dt.datetime], BaseGeometry] = {}
    alone: dict[tuple[str, dt.datetime], BaseGeometry] = {}
    hours = sorted({one.plan.when for row in rows for one in (*row.documents, *row.alone)})
    for when in hours:
        wanted: list[tuple[FlatRow, MadePlan, bool]] = []
        for row in rows:
            wanted += [(row, one, False) for one in row.documents if one.plan.when == when]
            wanted += [(row, one, True) for one in row.alone if one.plan.when == when]
        views = [
            (
                one.view.navigator_id,
                f"{row.label}{' ' + ALONE_WORD if apart else ''} {one.plan.stamp}",
            )
            for row, one, apart in wanted
        ]
        layout, placed, origins = _staged(
            connection, views, name=name, scale=scale, window=window, master_layout=master_layout
        )
        first = next(
            (
                drawing
                for (_, _, apart), (_, drawing) in zip(wanted, views, strict=True)
                if not apart
            ),
            None,
        )
        if when == hours[0] and first is not None:
            answer = connection.run_loriini(
                "GetDrawingPrimitives",
                {"layoutDatabaseId": {"guid": layout}, "drawing": placed[first]["guid"]},
            )
            cut = cut_short((answer or {}).get("box"), scale=scale, window=window)
            if cut is not None:
                _unstaged(connection, layout, placed, views, name=name, word="the check", say=say)
                ensure_model_database(connection)
                raise ArchicadError(documents_cut_message(cut, window))
        for (row, _one, apart), (_, drawing_name) in zip(wanted, views, strict=True):
            answer = connection.run_loriini(
                "GetDrawingPrimitives",
                {
                    "layoutDatabaseId": {"guid": layout},
                    "drawing": placed[drawing_name]["guid"],
                    "pens": [row.shadow_pen],
                },
            )
            pieces = shadow_pieces(
                (answer or {}).get("polygons") or [],
                row.shadow_pen,
                origin=origins[drawing_name],
                scale=scale,
            )
            shadow = merged(pieces, window)
            (alone if apart else whole)[(row.label, when)] = shadow
            if say:
                say(
                    f"    {drawing_name:<34} {len(pieces):>6} pieces, "
                    f"{len(_polygons(shadow)):>3} polygons, {shadow.area:>9,.0f} m2"
                )
        _unstaged(connection, layout, placed, views, name=name, word=f"{when:%H:%M}", say=say)
    ensure_model_database(connection)
    return whole, alone


def cut_short(
    box: Mapping[str, Any] | None, *, scale: float, window: PlanWindow
) -> tuple[float, float] | None:
    """How much of the plan a document draws, in metres, when it is far less
    than the window; ``None`` when it fills it, or nothing says.

    Every document is clipped to the window of the plan, which is kept
    within what the rows show, so a whole one is drawn edge to edge. One
    that draws a patch of it was made from a 3D window showing a marquee or
    a selection, or cut by 3D Cutting Planes: Archicad makes a document from
    the 3D window as it stands, and the document keeps the cut (D248).
    """
    if not isinstance(box, Mapping):
        return None
    try:
        width = (float(box["xMax"]) - float(box["xMin"])) * scale
        height = (float(box["yMax"]) - float(box["yMin"])) * scale
    except (KeyError, TypeError, ValueError):
        return None
    if width < CUT_SHARE * window.width and height < CUT_SHARE * window.height:
        return width, height
    return None


def documents_cut_message(cut: tuple[float, float], window: PlanWindow) -> str:
    width, height = cut
    return (
        f"The 3D Documents draw only {width:,.0f} x {height:,.0f} m of the "
        f"{window.width:,.0f} x {window.height:,.0f} m plan, so their shadows would be "
        "wrong. Archicad makes a 3D Document from the 3D window as it stands, and the "
        "3D window was showing a marquee or a selection, or was cut by 3D Cutting Planes. "
        "In the 3D window choose View > Elements in 3D View > Show All in 3D and turn "
        "3D Cutting Planes off. The documents keep their cut, so delete this run's "
        "documents in the Project Map, or run under another layer prefix, and run again. "
        "Nothing was drawn."
    )


def _staged(
    connection: ArchicadConnection,
    views: Sequence[tuple[str, str]],
    *,
    name: str,
    scale: float,
    window: PlanWindow,
    master_layout: str | None,
) -> tuple[str, dict[str, dict[str, Any]], dict[str, tuple[float, float]]]:
    """These views placed on the working layout, each clipped to the window
    of the plan: the layout, its drawings by name, and where each one's own
    origin was put."""
    report = layout_from_views(
        connection, list(views), layout_name=name, scale=scale, master_layout=master_layout
    )
    layout = report.database_id
    placed = _drawings(connection, layout)
    spacing = window.width / scale + 0.05
    origins: dict[str, tuple[float, float]] = {}
    arranged: list[dict[str, Any]] = []
    for index, (_, drawing_name) in enumerate(views):
        ox = WORKING_ORIGIN_M[0] + index * spacing
        oy = WORKING_ORIGIN_M[1]
        origins[drawing_name] = (ox, oy)
        arranged.append(
            {
                "guid": placed[drawing_name]["guid"],
                "x": ox,
                "y": oy,
                "frame": {
                    "xMin": ox + window.x_min / scale,
                    "yMin": oy + window.y_min / scale,
                    "xMax": ox + window.x_max / scale,
                    "yMax": oy + window.y_max / scale,
                },
            }
        )
    _arrange(connection, layout, arranged)
    return layout, placed, origins


def _unstaged(
    connection: ArchicadConnection,
    layout: str,
    placed: Mapping[str, Mapping[str, Any]],
    views: Sequence[tuple[str, str]],
    *,
    name: str,
    word: str,
    say: Callable[[str], None] | None,
) -> None:
    """Done with: the working drawings come off the layout again."""
    try:
        connection.run_loriini(
            "SetCurrentDatabase", {"databaseId": {"guid": layout}, "windowType": "Layout"}
        )
        connection.run_tapir(
            "DeleteElements",
            {"elements": [{"elementId": {"guid": placed[n]["guid"]}} for _, n in views]},
        )
    except ArchicadError as error:
        if say:
            say(f"    the working drawings of {word} are still on {name!r}: {error}")


def make_roofs_document(
    connection: ArchicadConnection,
    plan: ShadowPlan,
    *,
    settings: ShadowPlanSettings,
    standing: Sequence[str],
    base: str,
    label: str = ROOFS_LABEL,
) -> MadePlan:
    """A document of what stands with nothing under it: no terrain, no
    street, no row that might be built.

    ``label`` names it apart from the neighbours' own: the design's
    footprint is read off one of these too, ``standing`` then being the
    design's layers and ``settings`` its renovation filter (D246).

    Whatever it draws a surface on is a neighbour seen from overhead, which
    is all that tells a roof from the ground in a plan read out of a
    drawing. Its combination is ``base`` with the ``standing`` layers on and
    every other layer of the project off. One hour's document is enough: the
    roofs do not move with the sun.
    """
    shown = {layer.casefold() for layer in standing}
    combination = ensure_layer_combination(
        connection,
        naming.named(f"{SET_WORD} {label}"),
        show=list(standing),
        hide=[name for name in layer_names(connection) if name.casefold() not in shown],
        base=base,
    )
    made, _said = make_shadow_plans(
        connection,
        [plan],
        settings=replace(
            settings,
            layer_combination=combination,
            fill_uncut_surfaces=None,
            uncut_surfaces=dict(STACK_SURFACES),
        ),
        set_label=label,
    )
    return made[0]


def read_roofs(
    connection: ArchicadConnection,
    roofs: MadePlan | None,
    *,
    scale: float,
    window: PlanWindow,
    master_layout: str | None = None,
    say: Callable[[str], None] | None = None,
    label: str = ROOFS_LABEL,
) -> BaseGeometry:
    """Where the neighbours stand, in project metres: every surface the
    roofs document draws, lit or shaded, as one shape. With no document --
    nothing stands -- nowhere. ``label`` is the document's, as made."""
    if roofs is None:
        return Polygon()
    name = naming.named(f"{SET_WORD} {STAGING_LABEL}")
    views = [(roofs.view.navigator_id, label)]
    layout, placed, origins = _staged(
        connection, views, name=name, scale=scale, window=window, master_layout=master_layout
    )
    answer = connection.run_loriini(
        "GetDrawingPrimitives",
        {"layoutDatabaseId": {"guid": layout}, "drawing": placed[label]["guid"]},
    )
    pieces = shadow_pieces(
        (answer or {}).get("polygons") or [], None, origin=origins[label], scale=scale
    )
    shape = merged(pieces, window)
    if say:
        say(
            f"    {label:<34} {len(pieces):>6} pieces, "
            f"{len(_polygons(shape)):>3} polygons, {shape.area:>9,.0f} m2"
        )
    _unstaged(connection, layout, placed, views, name=name, word="the roofs", say=say)
    ensure_model_database(connection)
    return shape


def onto_design(
    whole: Mapping[tuple[str, dt.datetime], BaseGeometry],
    alone: Mapping[tuple[str, dt.datetime], BaseGeometry],
    *,
    design: str,
    footprint: BaseGeometry,
    receives: str,
    cut: Sequence[str],
    hours: Sequence[dt.datetime],
) -> tuple[dict[tuple[str, dt.datetime], BaseGeometry], dict[dt.datetime, float]]:
    """The rows drawn as fills with what stands cast onto the design kept live
    over them, not onto the ground under it (D246).

    A row's documents show it without the design, so the shadow a neighbour
    throws across the site lies on the ground the design stands on, and the
    row's fill covered the design's roofs whole. Here every row in ``cut``
    is taken off the design's ``footprint``, and ``receives`` -- what stands,
    the first source -- is given back the shadow that falls on the design's
    roofs: the design's own documents (``whole[design]``, what stands and the
    design together) within the footprint, less the design's shadow on its
    own lower roofs (``alone[design]``, the design on bare ground). The
    design's own shadow is the live document's. Returns the rows' shadows,
    and the square metres given back to ``receives`` at each hour.
    """
    out = dict(whole)
    on_roofs: dict[dt.datetime, float] = {}
    if footprint.is_empty or footprint.area < LEAST_M2:
        return out, on_roofs
    for when in hours:
        for label in cut:
            key = (label, when)
            if key in out and not out[key].is_empty:
                out[key] = polygonal(_overlaid("difference", out[key], footprint))
        with_design = whole.get((design, when))
        if with_design is None or (receives, when) not in out:
            continue
        falls = polygonal(_overlaid("intersection", with_design, footprint))
        own = alone.get((design, when))
        if own is not None and not own.is_empty:
            falls = polygonal(_overlaid("difference", falls, own))
        on_roofs[when] = falls.area
        if not falls.is_empty:
            out[(receives, when)] = polygonal(_overlaid("union", out[(receives, when)], falls))
    return out, on_roofs


# -- drawing them flat --------------------------------------------------------


def _fill(part: Polygon, rgb: tuple[int, int, int], *, layer: int, solid: int | None,
          dx: float, dy: float, element_id: str,
          lines: tuple[int, int, int] | None = None,
          pen: int | None = None) -> dict[str, Any]:  # fmt: skip
    colour = {"red": rgb[0] / 255.0, "green": rgb[1] / 255.0, "blue": rgb[2] / 255.0}
    front = lines or rgb
    foreground = {"red": front[0] / 255.0, "green": front[1] / 255.0, "blue": front[2] / 255.0}
    rings = [list(part.exterior.coords)[:-1], *(list(hole.coords)[:-1] for hole in part.interiors)]
    data: dict[str, Any] = {
        "contours": [
            {"points": [{"x": x + dx, "y": y + dy} for x, y in ring]}
            for ring in rings
            if len(ring) >= 3
        ],
        "layerIndex": layer,
        "determination": "drafting",
        "showArea": False,
        "contourPen": 0,
        "foregroundColour": foreground,
        "backgroundColour": colour,
        "elementId": element_id,
    }
    if solid is not None:
        data["fillIndex"] = solid
    if pen is not None:
        # A hatch's lines go by pen and by pen alone. Given a colour over
        # the pen, the screen drew them in it and a PDF saved from the sheet
        # drew them black, pen named or not; by pen alone, with the
        # background still a colour, both agree (five ways tried side by
        # side on the Darlinghurst sheet, 11 November 2026).
        data["fillPen"] = pen
        del data["foregroundColour"]
    return data


def _draw_all(connection: ArchicadConnection, fills: Sequence[dict[str, Any]]) -> list[int]:
    """Draw these fills; the positions of the ones Archicad refused.

    A batch is one undo step and is taken back whole when one fill in it is
    refused, so a refused batch is halved down to the fill that is.
    """
    refused: list[int] = []

    def send(start: int, stop: int) -> None:
        if start >= stop:
            return
        try:
            connection.run_loriini("CreateFills", {"fills": list(fills[start:stop])})
        except CommandFailedError as error:
            if "not have the registered" in str(error):
                raise
            if stop - start == 1:
                refused.append(start)
                return
            middle = (start + stop) // 2
            send(start, middle)
            send(middle, stop)

    for start in range(0, len(fills), BATCH):
        send(start, min(start + BATCH, len(fills)))
    return refused


def draw_flat_worksheet(
    connection: ArchicadConnection,
    rows: Sequence[FlatRow],
    hours: Sequence[dt.datetime],
    whole: Mapping[tuple[str, dt.datetime], BaseGeometry],
    alone: Mapping[tuple[str, dt.datetime], BaseGeometry],
    *,
    name: str,
    window: PlanWindow,
    say: Callable[[str], None] | None = None,
    roofs: BaseGeometry | None = None,
    fill: Collection[str] | None = None,
    outline: bool = True,
) -> tuple[str, int, int, float]:
    """One day's hours as fills in one worksheet, an hour beside the next.

    ``rows`` are bottom to top, and the rows with a shadow of their own are
    put, hour by hour, the smaller over the larger (``smaller_above``). Hour
    ``n`` is drawn with the window's centre
    at ``(n x hour_pitch, 0)``, which is where the sheets look for it. Each
    row is filled where no row above it casts a shadow, in its legend colour
    and no contour; each row with a shadow of its own is outlined, dashed, in
    that colour darker -- by its own shadow on bare ground, or, given the
    ``roofs`` the neighbours stand on, by its shadow where it falls
    (``fallen_shadow``). The layer is cleared first, so a second run draws
    over nothing. Returns the worksheet's Project Map id, the fills and the
    outlines drawn, and the square metres Archicad would not draw.

    ``fill`` is the labels of one band (D220): only its rows are filled here,
    each cut back by the band's rows above it -- what lies over the band is
    another drawing in the cell. ``outline`` off leaves the dashed outlines
    to the top band's worksheet, so they are drawn over every band. The rows
    not filled still count for the outlines and for what stands.
    """
    _, navigator_id, _ = ensure_worksheet(connection, name, say=say)
    layer = ensure_layer(connection, naming.named(f"{SET_WORD}.{FLAT_LABEL}"))
    solid = attribute_index(connection, "Fill", SOLID_FILLS)
    dashed = attribute_index(connection, "Line", ("Dashed", "Dashed Line", "Dash"))
    try:
        pens = pen_table(connection)
    except ArchicadError:
        pens = ()
    cx, cy = window.centre
    pitch = hour_pitch(window)

    outline_of = outline_colours(rows)
    buildings: dict[str, BaseGeometry] = {}
    if roofs is not None:
        buildings = {
            row.label: stood_on_every_hour(
                [
                    own_shadow(alone[(row.label, when)])
                    for when in hours
                    if (row.label, when) in alone
                ]
            )
            for row in rows
            if row.alone
        }

    parts: list[tuple[Polygon, FlatRow, float, float, str]] = []
    lines: list[dict[str, Any]] = []
    short: list[str] = []
    for position, when in enumerate(hours):
        dx, dy = position * pitch - cx, -cy
        present = [
            (row.label, whole[(row.label, when)])
            for row in rows
            if (row.label, when) in whole and (fill is None or row.label in fill)
        ]
        reaches = {
            row.label: own_shadow(alone[(row.label, when)])
            for row in rows
            if (row.label, when) in alone
        }
        seen = seen_of_each(
            smaller_above(present, {label: reach.area for label, reach in reaches.items()})
        )
        standing: BaseGeometry = Polygon()
        if roofs is not None:
            for one in rows:
                if not one.alone and (one.label, when) in whole:
                    standing = _overlaid("union", standing, whole[(one.label, when)])
        for row in rows:
            added = seen.get(row.label, Polygon())
            reach = reaches.get(row.label)
            if fill is not None and row.label not in fill:
                added = Polygon()
            if reach is not None and not reach.is_empty:
                # A row that might be built adds shadow only where its own
                # shadow reaches. Two documents of one hour do not draw the
                # shadows they share piece for piece alike, and the scraps
                # between them were filled in the row's colour a street away.
                added = _overlaid("intersection", added, reach.buffer(REACH_MARGIN_M))
            offered = drawable(added)
            gone = added.area - sum(part.area for part in offered)
            if gone > max(SHORT_M2, SHORT_SHARE * added.area):
                # Said rather than left out: a shadow that loses area on its
                # way to the fills is a sheet with a hole in it (D246).
                short.append(f"{row.label} {when:%H:%M} {gone:,.0f} m2")
            for part in offered:
                parts.append((part, row, dx, dy, f"{row.label} {when:%H:%M}"))
            if reach is None or not outline:
                continue
            pen = nearest_pen(pens, outline_of[row.label])
            edge = reach
            if roofs is not None:
                edge = fallen_shadow(
                    reach,
                    whole.get((row.label, when), Polygon()),
                    standing,
                    roofs,
                    buildings.get(row.label),
                )
            for ring in outline_rings(edge):
                line: dict[str, Any] = {
                    "coordinates": [{"x": x + dx, "y": y + dy} for x, y in ring],
                    "layerIndex": layer.index,
                }
                if pen is not None:
                    line["linePenIndex"] = pen
                if dashed is not None:
                    line["lineTypeIndex"] = dashed
                lines.append(line)

    def as_fills(
        these: Sequence[tuple[Polygon, FlatRow, float, float, str]],
    ) -> list[dict[str, Any]]:
        return [
            _fill(
                part,
                row.rgb,
                layer=layer.index,
                solid=solid if row.hatch is None else row.hatch,
                dx=dx,
                dy=dy,
                element_id=word,
                lines=None if row.hatch is None else outline_of.get(row.label, (60, 60, 60)),
                pen=None
                if row.hatch is None
                else nearest_pen(pens, outline_of.get(row.label, (60, 60, 60))),
            )
            for part, row, dx, dy, word in these
        ]

    if short and say:
        say(f"    lost on the way to the fills, and not drawn: {', '.join(short)}")
    # Cleared only now, with everything worked out: a run that stops on its
    # geometry leaves the last run's drawing as it was.
    clear_layer(connection, layer.index)
    drawn = len(parts)
    refused = [parts[index] for index in _draw_all(connection, as_fills(parts))]
    drawn -= len(refused)
    lost = 0.0
    if refused:
        # A hair inside itself first, which parts an outline that touches
        # itself; then cut through its holes; and what is refused even so is
        # said, in square metres, rather than left out in silence.
        smaller = [
            (one, row, dx, dy, word)
            for part, row, dx, dy, word in refused
            for one in drawable(part.buffer(-HAIR_M, join_style="mitre"))
        ]
        still = [smaller[index] for index in _draw_all(connection, as_fills(smaller))]
        drawn += len(smaller) - len(still)
        cut = [
            (one, row, dx, dy, word)
            for part, row, dx, dy, word in still
            for one in without_holes(part)
        ]
        last = [cut[index] for index in _draw_all(connection, as_fills(cut))]
        drawn += len(cut) - len(last)
        lost = sum(part.area for part, *_ in last)
        if say:
            say(
                f"    {len(refused)} outlines Archicad refused as they were: "
                f"{len(smaller) - len(still)} drawn a hair smaller, {len(cut) - len(last)} "
                f"pieces cut through their holes"
            )
    for start in range(0, len(lines), BATCH):
        connection.run_tapir("CreatePolylines", {"polylinesData": lines[start : start + BATCH]})
    return navigator_id, drawn, len(lines), lost


# -- the sheets ----------------------------------------------------------------


def _worksheet_view(connection: ArchicadConnection, worksheet_item: str, name: str) -> str:
    """The View Map's view of the worksheet, made once and found after.

    Made in the flat set's own folder, beside the base document's view: a
    worksheet cloned to the View Map root wrapped the whole map in a new
    project set each time (D201).
    """
    tree = connection.run_official(
        "API.GetNavigatorItemTree", {"navigatorTreeId": {"type": "ViewMap"}}
    )
    root = ((tree or {}).get("navigatorTree") or {}).get("rootItem") or {}

    def find(node: Mapping[str, Any]) -> str:
        item = node.get("navigatorItem", node)
        if item.get("type") == "WorksheetItem" and str(item.get("name", "")) == name:
            return str((item.get("navigatorItemId") or {}).get("guid", ""))
        for child in item.get("children") or []:
            found = find(child)
            if found:
                return found
        return ""

    found = find(root)
    if found:
        return found
    made = clone_into_view_folder(
        connection,
        [worksheet_item],
        folder=naming.named(f"{SET_WORD} {FLAT_LABEL}"),
        parent=run_folder(),
    )
    items = (made or {}).get("navigatorItems") or []
    guid = str(((items[0] if items else {}).get("navigatorItemId") or {}).get("guid", ""))
    if not guid:
        raise ArchicadError(f"No view could be made of the worksheet {name!r}: {made!r}")
    return guid


def make_flat_sheets(
    connection: ArchicadConnection,
    hours: Sequence[MadePlan],
    worksheets: Mapping[str, Sequence[tuple[str, str]]],
    base: StoreyView,
    *,
    sheets: str = DEFAULT_SHEET_MODE,
    scale: float,
    window: PlanWindow,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    legend: Sequence[tuple[str, tuple[int, int, int]]] = (),
    rings: Sequence[Sequence[tuple[float, float]]] = (),
    outline_pen: int | None = None,
    aspect: float | None = None,
    legend_outlines: Sequence[tuple[int, int, int] | None] = (),
    legend_hatches: Sequence[int | None] = (),
    live: Sequence[tuple[str, Sequence[MadePlan]]] = (),
    order: Sequence[int | str] = (0,),
    pen_table_index: int | None = None,
) -> tuple[list[LayoutReport], list[str], list[str]]:
    """The flat worksheets on their sheets: in each cell a drawing of the
    day's worksheet, and the base document over it.

    ``live`` is the rows kept live (D219), each ``(label, documents)``, and
    ``order`` the cell's levels bottom to top as ``fill_bands`` gives them:
    a band's index for that band's worksheet, a live row's label for its
    documents of the hour (D220). They are stacked as the combined sheets
    stack them, every drawing above the lowest with a clear background, the
    documents printed in ``pen_table_index`` when there is one and redrawn
    once placed. The base document stays on top of them all.

    ``hours`` are one row's documents, for the hours and their captions;
    ``worksheets`` is each day's worksheets, one a band bottom to top, as
    ``(Project Map id, name)``, by the day's words (``JUNE 21``). Dealt as
    the stacked sheets are, named *Shadow | Shadow Plans Flat - JUNE 21*; a
    worksheet's drawing is put so that hour's plan is in the cell, the base
    document's so the window's centre is, its background clear, and only it
    keeps a title. The legend
    and the site are drawn as on a combined sheet; ``legend_outlines`` is,
    row for row of the legend, the colour its shadow is outlined in on the
    plans or ``None``, and the swatch is edged in it, dashed;
    ``legend_hatches`` is, row for row, the fill type a hatched row is drawn
    in, and its swatch is hatched alike. ``aspect`` is the shape
    the cells were dealt for, when it is not the window's own. Returns the sheets, the
    earlier flat sheets removed, and anything worth saying.
    """
    dealt, cells = _dealt(list(hours), sheets=sheets, set_label=FLAT_LABEL)
    removed = remove_stale_layouts(connection, _sheet_stem(FLAT_LABEL), {name for name, _ in dealt})
    clear_of = title_block_mm + (LEGEND_COLUMN_MM if legend else 0.0)
    pitch = hour_pitch(window)
    cx, cy = window.centre
    place: dict[dt.datetime, int] = {}
    count: dict[str, int] = {}
    for one in hours:
        day = one.plan.when.strftime("%B %d").upper()
        place[one.plan.when] = count.get(day, 0)
        count[day] = count.get(day, 0) + 1
    views_of: dict[str, list[str]] = {}
    for day, bands in worksheets.items():
        views_of[day] = [_worksheet_view(connection, item, name) for item, name in bands]
    connection.run_tapir(
        "SetViewSettings",
        {
            "navigatorItemIdsWithViewSettings": [
                {"navigatorItemId": {"guid": view}, "viewSettings": {"drawingScale": int(scale)}}
                for views in views_of.values()
                for view in views
            ]
        },
    )

    edges: list[int | None] = []
    dashed: int | None = None
    if any(legend_outlines):
        dashed = attribute_index(connection, "Line", ("Dashed", "Dashed Line", "Dash"))
        try:
            pens = pen_table(connection)
        except ArchicadError:
            pens = ()
        edges = [nearest_pen(pens, rgb) if rgb else None for rgb in legend_outlines]

    reports: list[LayoutReport] = []
    said: list[str] = []
    # Each live row's document by hour, and the cell's levels bottom to top:
    # a band's worksheet (its index), a live row (its label), the base
    # document ("").
    by_hour = {label: {made.plan.when: made for made in documents} for label, documents in live}
    levels: list[int | str] = [*order, ""]

    def pile_of(one: MadePlan) -> list[tuple[str, str, int | str]]:
        """The cell's drawings bottom to top: view, drawing name, level."""
        pile: list[tuple[str, str, int | str]] = []
        for level in levels:
            if isinstance(level, int):
                day = one.plan.when.strftime("%B %d").upper()
                pile.append(
                    (
                        views_of[day][level],
                        f"{one.plan.caption} SHADOWS{band_word(order, level)}",
                        level,
                    )
                )
            elif level == "":
                pile.append((base.navigator_id, one.plan.caption, ""))
            elif (found := by_hour[level].get(one.plan.when)) is not None:
                pile.append((found.view.navigator_id, f"{one.plan.caption} {level.upper()}", level))
        return pile

    for name, on_sheet in dealt:
        stacked = [pile_of(one) for one in on_sheet]
        piles = [[(view, drawing) for view, drawing, _ in pile] for pile in stacked]
        report = layout_from_views(
            connection,
            [view for pile in piles for view in pile],
            layout_name=name,
            scale=scale,
            master_layout=master_layout,
            cells=max(cells, len(piles)),
        )
        reports.append(report)
        if not report.database_id:
            continue
        sheet, _ = layout_sheet(connection, report.database_id)
        grid = sheet_cells_for(
            sheet,
            cells,
            title_block_mm=clear_of,
            aspect=aspect if aspect is not None else window.aspect,
        )[: len(piles)]
        placed = _drawings(connection, report.database_id)
        arranged: list[dict[str, Any]] = []
        # Level by level, so the add-on brings each cell's drawings to the
        # front bottom to top.
        for level in levels:
            for one, pile, (x0, y0, x1, y1) in zip(on_sheet, stacked, grid, strict=True):
                frame = {"xMin": x0, "yMin": y0, "xMax": x1, "yMax": y1}
                mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
                at = next((index for index, entry in enumerate(pile) if entry[2] == level), None)
                if at is None or pile[at][1] not in placed:
                    continue
                worksheet = isinstance(level, int)
                drawing: dict[str, Any] = {
                    "guid": placed[pile[at][1]]["guid"],
                    # A document's origin is the project's; a worksheet's
                    # is the first hour's window centre.
                    "x": mx - place[one.plan.when] * pitch / scale
                    if worksheet
                    else mx - cx / scale,
                    "y": my if worksheet else my - cy / scale,
                    "frame": frame,
                    "transparentBackground": at > 0,
                }
                if not worksheet and level and pen_table_index is not None:
                    # A drawing of a 3D Document prints in the model's pen
                    # table whatever its view pins (D143); the fills are drawn
                    # in their own colours.
                    drawing["penTableIndex"] = int(pen_table_index)
                arranged.append(drawing)
        _arrange(connection, report.database_id, arranged, stack=True)
        notes = [
            one_title_per_pile(connection, report.database_id, piles),
            ink_titles(connection, report.database_id),
        ]
        if by_hour:
            # A drawing of a 3D Document keeps showing what its document was
            # until it is redrawn, as on the combined sheets.
            notes.append(update_drawings(connection, report.database_id))
        for note in notes:
            if note and note not in said:
                said.append(note)
        if not legend and not rings:
            continue
        try:
            draw_legend_and_outline(
                connection,
                report.database_id,
                title=LEGEND_TITLE,
                rows=legend,
                cells=grid,
                window=window,
                scale=scale,
                rings=rings,
                outline_pen=outline_pen,
                title_block_mm=title_block_mm,
                row_edges=edges,
                edge_line=dashed,
                row_hatches=[
                    (hatch, legend_outlines[index] or (60, 60, 60))
                    if hatch is not None and index < len(legend_outlines)
                    else None
                    for index, hatch in enumerate(legend_hatches)
                ],
            )
        except ArchicadError as error:
            note = f"the legend and the site outline could not be drawn on the sheet: {error}"
            if note not in said:
                said.append(note)
    ensure_model_database(connection)
    return reports, removed, said


def worksheet_name(day: str) -> str:
    """``Shadow | Shadow Plans Flat - JUNE 21``: a day's worksheet, named as
    its sheet is."""
    return f"{_sheet_stem(FLAT_LABEL)}{day}"
