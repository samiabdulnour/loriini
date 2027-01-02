"""The study drawing the office actually issues, drawn onto the floor plan.

What it draws, per apartment, for one instant
---------------------------------------------
* the **sun patch** on the floor, as merged grid cells;
* the **outline** of the assessed area, so the patch is read against the flat
  it belongs to rather than against the whole plate;
* a **label on a leader**, carrying the lit area of the room and of the private
  open space at that instant, and the day's verdict.

That is the reference deliverable's own language, read off its drawings rather
than invented here. It replaces the earlier diagram -- one flat colour per
apartment for the whole day -- which answers "did this flat pass" and nothing
about where the sun actually was.

Why it goes on the floor plan
-----------------------------
Because the plan linework is already there. The worksheet series
(``archicad/series.py``) has no plan under it: it is a contact sheet of the
whole day, deliberately abstract. This is the opposite trade -- one instant,
in place, over the drawing everybody already recognises -- so one layer per
instant keeps them separable and lets a layer combination pick the moment.

The coordinate problem, and how it is checked
---------------------------------------------
The patch is computed in the *export's* world frame and drawn in Archicad's
*project* frame. Those differ by a rotation whenever the export is
north-aligned, so the patch is fitted onto the project with
``core.geometry.fit_plan_transform`` over one pair per apartment -- its
centroid as the export sees it against its outline's centroid as Archicad
does -- and the fit's residual is checked before anything is drawn. A patch
drawn through a bad transform lands on the wrong flat at the wrong angle and
looks entirely plausible, which is why the residual is a refusal and not a
warning.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import numpy.typing as npt

from sun_study.archicad.connection import ArchicadConnection, ArchicadError
from sun_study.archicad.draw import (
    DRAWING_MINIMUM_TAPIR_VERSION,
    SUN_RGB,
    BandStyle,
    LayerState,
    clear_layer,
    coloured,
    create_hatches,
    ensure_layer,
    heavy_ink_pen,
    place_texts,
)
from sun_study.archicad.ids import (
    NOT_GROUPED,
    NOT_STAMPED,
    SOLAR,
    GroupReport,
    StampReport,
    combined,
    fill_id,
    group_by_value,
    stamp_in_order,
)
from sun_study.archicad.paper import PaperSink
from sun_study.archicad.read import ArchicadZone
from sun_study.core.edges import on_lattice, traced_regions
from sun_study.core.geometry import PlanTransform, rotation_about_z
from sun_study.core.patches import (
    Ring,
    contours_on_lattice,
    contours_to_an_edge,
    drawable_contours,
)

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

__all__ = [
    "MAX_FIT_RESIDUAL_M",
    "OUTLINE_STYLE",
    "PATCH_STYLE",
    "CellGroup",
    "MeasuredFill",
    "PenetrationReport",
    "PlanInstant",
    "box_centre",
    "draw_cell_groups",
    "draw_penetration",
    "fit_to_plan",
    "zone_label",
]

#: How far the fitted transform may be out before the drawing is refused.
#:
#: A patch is drawn at 250 mm resolution, so a fit good to a quarter of a cell
#: is beyond anything the drawing can express. Half a metre is generous by that
#: standard and still far below the width of the smallest room, which is the
#: scale at which a patch would start landing in the wrong one.
MAX_FIT_RESIDUAL_M = 0.5

#: The patch. The same amber the office's own studies use for sun on a surface.
PATCH_STYLE = BandStyle("in sun", float("inf"), fill_pen=124, rgb=SUN_RGB)

#: What the layer of a banded plan's key is called, after the plan's own.
KEY_SUFFIX = " Key"

#: The assessed area's outline. Green, as the reference drawings have it.
OUTLINE_STYLE = BandStyle("assessed", float("inf"), fill_pen=28, rgb=(79, 154, 30))

#: The thickest the line round the ground a communal study measures may be.
EDGE_MM = 0.5

#: A piece left by cutting to that line that is too small to draw.
SLIVER_M2 = 1e-4


@dataclass(frozen=True)
class CellGroup:
    """One band of floor cells to draw as a single colour, with its figures.

    The area and share travel with the group because they belong in the
    legend, and a legend computed separately from the fills it labels is a
    legend that can disagree with them.
    """

    label: str
    mask: BoolArray
    style: BandStyle
    area_m2: float = 0.0
    share: float = 0.0


@dataclass(frozen=True)
class PlanInstant:
    """One moment of the day, ready to draw."""

    label: str
    """As it appears on the drawing, e.g. ``21 Jun 12:00``."""
    lit: BoolArray
    """Per floor cell, whether the sun reached it at this instant."""

    lit_at: Callable[[FloatArray], BoolArray] | None = None
    """The same question at a point the grid never sampled, if it can be asked.

    A patch drawn from ``lit`` alone can only run along cell edges, and its
    real edge is a window reveal projected across the floor -- a straight line
    at whatever angle the glazing and the sun make between them. Given this,
    the edge is found by bisecting against the geometry instead of stepping
    round the grid. ``None`` on a run that cannot answer, and the patch is
    then drawn on cell edges as it always was.
    """


@dataclass(frozen=True)
class MeasuredFill:
    """One patch fill on the plan, and the group it was drawn for."""

    element: dict[str, Any]
    label: str


@dataclass(frozen=True)
class PenetrationReport:
    """What was drawn, and what could not be."""

    instants: tuple[str, ...]
    layers: tuple[str, ...]
    patches: int
    outlines: int
    labels: int
    removed: int
    fit_residual_m: float
    fit_pairs: int
    unmatched: tuple[str, ...]
    storeys: tuple[int, ...]
    hidden_layers: tuple[str, ...]
    stamped: StampReport = NOT_STAMPED
    """The Element IDs written onto the fills, so a Schedule can total them."""

    grouped: GroupReport = NOT_GROUPED
    """One Archicad Group per category."""

    on_paper: bool = False
    """Handed to a ``PaperSink`` for the sheet step, and not yet anywhere in
    Archicad: the counts are what *will* be drawn on the layouts."""

    measured: tuple[MeasuredFill, ...] = ()
    """Every patch fill made on the plan, with the group it was drawn for --
    what ``cos_schedule`` writes the hour and the share onto. Empty on paper,
    where nothing is in the model for a schedule to list."""

    def fills_of(self, label: str) -> tuple[MeasuredFill, ...]:
        """The fills drawn for one ``CellGroup``, by its label."""
        return tuple(fill for fill in self.measured if fill.label == label)

    @property
    def complete(self) -> bool:
        return not self.unmatched and not self.hidden_layers

    def describe(self) -> str:
        lines = [
            f"drew {self.patches} patch fills, {self.outlines} assessed-area "
            f"outlines and {self.labels} labels for {len(self.instants)} instant(s)"
            + (f", replacing {self.removed} from a previous run" if self.removed else "")
        ]
        if self.on_paper:
            lines[0] = (
                f"prepared {self.patches} patch fills, {self.outlines} assessed-area "
                f"outlines and {self.labels} labels for {len(self.instants)} instant(s), "
                f"to be drawn on the sheets and not on the floor plan"
            )
        else:
            lines.append(f"  one layer per instant: {', '.join(self.layers)}")
        if self.storeys:
            shown = ", ".join(str(storey) for storey in sorted(self.storeys))
            lines.append(f"  on storey index {shown}")
        lines.append(
            f"  patch fitted onto the project frame from {self.fit_pairs} apartments, "
            f"residual {self.fit_residual_m * 1000:.0f} mm"
        )
        if self.fit_pairs < 3:
            lines.append(
                "    two pairs fit perfectly by construction, so that residual "
                "confirms nothing. Check one patch against its room by eye."
            )
        if self.unmatched:
            lines.append(
                f"  {len(self.unmatched)} assessed apartments had no zone to draw on: "
                + ", ".join(self.unmatched[:5])
            )
        if self.hidden_layers:
            lines.append(
                "  THE LAYER IS HIDDEN, so none of this is on screen: "
                + ", ".join(self.hidden_layers)
            )
        return "\n".join(lines)


def box_centre(points: FloatArray) -> list[float]:
    """The centre of a plan bounding box.

    Used on both sides of the fit rather than a mean of vertices or of cells.
    A mean is weighted by how the points happen to be distributed -- an
    outline with three vertices along one wall and one along the other pulls
    towards the crowded side, and a grid of floor cells does not -- so two
    means of the same room, taken differently, are not the same point. A box
    centre is a property of the extent alone, which is the thing both frames
    agree about.
    """
    flat = np.asarray(points, dtype=np.float64)[:, :2]
    return [
        float((flat[:, 0].min() + flat[:, 0].max()) / 2.0),
        float((flat[:, 1].min() + flat[:, 1].max()) / 2.0),
    ]


#: Above this many pairs the leave-one-out diagnosis is not attempted. It is
#: quadratic, and past a few hundred Zones the answer it gives is never "one
#: Zone moved" anyway -- a disagreement spread that wide is the frames being
#: out of step, which is what `describe_disagreement` then says.
LEAVE_ONE_OUT_LIMIT = 400


def fit_to_plan(
    export_extents: Mapping[str, FloatArray],
    zones: Mapping[str, ArchicadZone],
    *,
    turn_deg: float,
) -> PlanTransform:
    """Place the export's frame onto the project's, from matched apartments.

    One pair per apartment: the centre of its extent as the export has it,
    against the centre of its Archicad outline. Both describe the same flat,
    so what is left after placing it is the transform being wrong rather than
    the building having moved.

    **The export is turned before either box is taken**, and that is not a
    detail. A bounding box is axis-aligned in whichever frame it is measured,
    so the same apartment boxed in a north-aligned export and again in a
    project rotated 41 degrees from it has two different centres -- further
    apart the longer the flat is. Measured on Kogarah: boxing each in its own
    frame left 0.805 m of residual and the drawing was refused, correctly and
    for a reason that had nothing to do with the model; boxing both in the
    project's frame leaves a median of nothing and a mean of 12 mm.

    ``turn_deg`` is the angle between the frames, and it is *stated* rather
    than fitted -- both sides say where north is, Archicad through its
    georeferencing and the export through ``IfcSite``. Fitting it from these
    pairs would be fitting to points that carry the very error being corrected
    for.

    ``export_extents`` must describe the *dwelling* and nothing else. Passing
    the apartment's floor cells instead looks equivalent and is not: those
    include the balcony, which sits on one side of the flat and drags the
    centre with it by a different amount for every apartment. On the reference
    project that alone left 2.96 m of residual.
    """
    turn = rotation_about_z(turn_deg)[:2, :2]
    source: list[list[float]] = []
    target: list[list[float]] = []
    keys: list[str] = []
    for apartment, zone in zones.items():
        extent = export_extents.get(apartment)
        if not zone.outline or extent is None or not len(extent):
            continue
        turned = np.asarray(extent, dtype=np.float64)[:, :2] @ turn.T
        source.append(box_centre(turned))
        target.append(box_centre(np.array(zone.outline, dtype=np.float64)))
        keys.append(zone_label(zone, apartment))

    if len(source) < 2:
        raise ArchicadError(
            f"Only {len(source)} apartment(s) could be paired between the export "
            f"and the project, and a plan transform needs two. Without it the "
            f"patch cannot be placed on the floor plan at all."
        )

    # The shift is the median of what is left, not the mean: one apartment
    # matched to the wrong Zone moves a median by one place in the ordering
    # and a mean by its whole error.
    gaps = np.array(target) - np.array(source)
    offset = np.median(gaps, axis=0)
    per_pair = np.linalg.norm(gaps - offset, axis=1)

    # Leave-one-out, so a refusal can name the Zone rather than guess at it.
    # This path built its own PlanTransform and left `without_each_m` empty,
    # which sent `describe_disagreement` down the branch that blames the pair
    # count -- telling a reader that 1,359 pairs was "too few to tell" and to
    # put *more* Zones in the export. It is the one piece of advice that
    # cannot help. Each refit is a median of the same gaps with one row
    # dropped, so the diagnosis costs a sort per pair and nothing on the wire.
    #
    # Skipped above a few hundred pairs: the cost is quadratic and the answer
    # is not worth it at that size, since a disagreement spread over hundreds
    # of Zones is never one Zone's fault. `describe_disagreement` says which
    # of the two it is rather than pretending the count was the problem.
    without_each: tuple[float, ...] = ()
    if 4 <= len(gaps) <= LEAVE_ONE_OUT_LIMIT:
        without_each = tuple(
            float(np.median(np.linalg.norm(rest - np.median(rest, axis=0), axis=1)))
            for rest in (np.delete(gaps, drop, axis=0) for drop in range(len(gaps)))
        )

    return PlanTransform(
        rotation=turn,
        offset=offset,
        rmse_m=float(np.median(per_pair)),
        per_pair_m=tuple(float(x) for x in per_pair),
        without_each_m=without_each,
        keys=tuple(keys),
    )


def zone_label(zone: ArchicadZone, fallback: str) -> str:
    """How a zone should be named in a message a person has to act on.

    Its number and name, because that is what is on the plan in front of them
    and what the Zone dialog shows. The IFC GlobalId is the join key and means
    nothing to a reader, so it is the last resort rather than the first.
    """
    parts = [part for part in (zone.number, zone.name) if part]
    return " ".join(parts) if parts else fallback


def draw_penetration(
    connection: ArchicadConnection,
    *,
    instants: Sequence[PlanInstant],
    positions: FloatArray,
    parent_ids: Sequence[str],
    spacing_m: float,
    zone_by_apartment: dict[str, str],
    zones: Sequence[ArchicadZone],
    export_extents: Mapping[str, FloatArray],
    annotations: Mapping[str, Sequence[str]],
    layer_prefix: str,
    patch_style: BandStyle = PATCH_STYLE,
    outline_style: BandStyle = OUTLINE_STYLE,
    fill_index: int | None = None,
    patch_outline: bool = False,
    caption_height_mm: float = 2.5,
    turn_deg: float = 0.0,
    paper: PaperSink | None = None,
) -> PenetrationReport:
    """Draw the patch, the outline and the label for each instant.

    ``annotations`` gives the text lines for each apartment, already formatted
    -- what goes in them is a domain decision and belongs upstream, not here.
    ``export_extents`` gives each apartment's plan extent as the export has
    it, which is what the frames are fitted on. See ``fit_to_plan``.

    ``paper`` takes the elements instead of the floor plan. Nothing is then
    created here at all -- no layer, no fill, no ID -- and the sheet step draws
    what was handed over once it knows where each plan sits on its layout.
    See ``archicad.paper``.
    """
    connection.require_tapir_at_least(
        DRAWING_MINIMUM_TAPIR_VERSION, "CreateHatches, which draws the patch,"
    )
    if not instants:
        raise ArchicadError("No instants to draw.")

    by_guid = {zone.guid: zone for zone in zones}
    matched = {
        apartment: by_guid[guid] for apartment, guid in zone_by_apartment.items() if guid in by_guid
    }
    unmatched = tuple(sorted(set(zone_by_apartment) - set(matched)))
    transform = fit_to_plan(export_extents, matched, turn_deg=turn_deg)
    if transform.rmse_m > MAX_FIT_RESIDUAL_M:
        raise ArchicadError(
            f"The export and the project disagree about where the apartments "
            f"are: fitting one onto the other leaves {transform.rmse_m:.2f} m of "
            f"residual, over the {MAX_FIT_RESIDUAL_M:g} m limit. A patch drawn "
            f"through that lands on the wrong flat and still looks plausible. "
            f"The usual cause is a stale export, or apartments matched to the "
            f"wrong zones.\n" + transform.describe_disagreement(MAX_FIT_RESIDUAL_M)
        )

    patches = outlines = labels = removed = 0
    layers: list[str] = []
    hidden: list[str] = []
    storeys: set[int] = set()
    tagged: list[StampReport] = []
    gathered: list[GroupReport] = []

    for instant in instants:
        layer = _layer_for(connection, f"{layer_prefix} {instant.label}", paper)
        layers.append(f"{layer_prefix} {instant.label}")
        if layer.hidden:
            hidden.append(f"{layer_prefix} {instant.label}")
        if paper is None:
            removed += clear_layer(connection, layer.index)

        fills: list[dict[str, Any]] = []
        # One ID per fill, in the same order. Only the patches are tagged:
        # the outlines and labels are not area anybody totals.
        patch_ids: list[str] = []
        #: Grouped per *instant*, not per apartment: the ID has to name the
        #: flat so a schedule can break down by it, but a group per flat is
        #: one group each and no use to anybody selecting a drawing.
        patch_groups: list[str] = []
        lines: list[dict[str, Any]] = []
        texts: list[dict[str, Any]] = []

        for apartment, zone in matched.items():
            mine = np.array([parent == apartment for parent in parent_ids])
            # An apartment with no floor cells still gets its outline and its
            # label: it is being assessed, and leaving it off the drawing
            # entirely would read as a flat nobody looked at rather than one
            # with no sun on it.
            if mine.any():
                here = positions[mine]
                shapes = _contours(here, instant.lit[mine], spacing_m, instant.lit_at)
                for shape in shapes:
                    fills.append(
                        _patch_fill(
                            shape, transform, patch_style, layer, zone, fill_index, patch_outline
                        )
                    )
                    patch_ids.append(fill_id(SOLAR, instant.label, apartment))
                    patch_groups.append(fill_id(SOLAR, instant.label))
                patches += len(shapes)

            if zone.outline:
                lines.append(_outline(zone, outline_style, layer))
                outlines += 1

            text = annotations.get(apartment)
            if text:
                texts.append(_label(zone, text, caption_height_mm, layer))
                labels += 1
            if zone.storey_index is not None:
                storeys.add(zone.storey_index)

        if paper is not None:
            paper.add(layer.name, fills=fills, polylines=lines, texts=texts, outline=patch_outline)
            continue
        made = _create_fills(connection, fills, outline=patch_outline)
        tagged.append(stamp_in_order(connection, made, patch_ids))
        if len(made) == len(patch_groups):
            gathered.append(group_by_value(connection, list(zip(made, patch_groups, strict=True))))
        _create(connection, "CreatePolylines", "polylinesData", lines)
        _texts_on(connection, texts, layer)

    return PenetrationReport(
        instants=tuple(instant.label for instant in instants),
        layers=tuple(layers),
        patches=patches,
        outlines=outlines,
        labels=labels,
        removed=removed,
        fit_residual_m=transform.rmse_m,
        fit_pairs=len(matched),
        unmatched=unmatched,
        storeys=tuple(sorted(storeys)),
        hidden_layers=tuple(hidden),
        stamped=combined(tagged),
        grouped=_one_group_report(gathered),
        on_paper=paper is not None,
    )


def draw_cell_groups(
    connection: ArchicadConnection,
    *,
    groups: Sequence[CellGroup],
    positions: FloatArray,
    parent_ids: Sequence[str],
    spacing_m: float,
    zone_by_apartment: dict[str, str],
    zones: Sequence[ArchicadZone],
    export_extents: Mapping[str, FloatArray],
    layer_name: str,
    title: str = "",
    caption_height_mm: float = 2.5,
    on_storey: int | None = None,
    max_residual_m: float = MAX_FIT_RESIDUAL_M,
    turn_deg: float = 0.0,
    fill_index: int | None = None,
    outline: bool = True,
    paper: PaperSink | None = None,
    areas: FloatArray | None = None,
    edge: bool = False,
) -> PenetrationReport:
    """Draw floor cells grouped by band, one colour each, plus a legend.

    ``areas`` is each cell's own area, parallel to ``positions``. With it,
    and cells in more than one Zone, the legend beside a plan is that Zone's
    own: its areas, and each as a share of that Zone. Without it every legend
    carries the groups' figures, which are the whole study's.

    ``edge`` draws a black line round each measured Zone, on the study's
    layer, so the plan says which ground the colours are about (D253).

    ``paper`` takes the fills instead of the floor plan, as it does for
    ``draw_penetration`` -- and then there is no legend, because the sheet
    carries the same figures as a table beside the plan, once, rather than in
    the model beside the building on every storey.

    ``max_residual_m`` is how far the fitted frame may be out before this
    refuses. The default is right for a sun patch inside a room, where half a
    metre is most of the way to the wrong one. It is settable because the
    right number depends on what is being drawn and on how the project models
    its Zones: an IFC space solid is the net room volume while an Archicad
    Zone is the polygon somebody drew, so their centres differ by a few
    hundred millimetres on some projects however good the frame is -- and a
    band across a 35 m terrace can carry that where a patch in a bedroom
    cannot.

    ``on_storey`` draws every cell on one storey instead of grouping them by
    apartment. That is what open ground needs: it belongs to no dwelling, and
    the storey it appears on is the one whose level it sits at.

    This is the whole-day picture -- how long the sun was on each piece of
    floor, banded -- where ``draw_penetration`` draws one instant. Both put
    fills on the storey the apartment is on, through the same fitted
    transform, so the two can be laid over each other.
    """
    connection.require_tapir_at_least(
        DRAWING_MINIMUM_TAPIR_VERSION, "CreateHatches, which draws the bands,"
    )
    if not groups:
        raise ArchicadError("No bands to draw.")

    by_guid = {zone.guid: zone for zone in zones}
    matched = {
        apartment: by_guid[guid] for apartment, guid in zone_by_apartment.items() if guid in by_guid
    }
    unmatched = tuple(sorted(set(zone_by_apartment) - set(matched)))
    transform = fit_to_plan(export_extents, matched, turn_deg=turn_deg)
    if transform.rmse_m > max_residual_m:
        # "Zones", not "apartments". This path fits on whatever Zones the two
        # sides share -- for a communal study that is mostly flats borrowed to
        # place the drawing, and none of them is what is being measured. A
        # message about apartments sent a reader looking at the wrong thing.
        raise ArchicadError(
            f"The export and the project disagree about where the Zones are: "
            f"fitting {len(transform.per_pair_m)} of them leaves "
            f"{transform.rmse_m:.2f} m of residual, over the "
            f"{max_residual_m:g} m limit. This is a plan check and not a "
            f"vertical one -- height is discarded before fitting -- and it is "
            f"relative: a whole export shifted or rotated fits perfectly, so "
            f"what this measures is the Zones disagreeing with each other.\n"
            + transform.describe_disagreement(max_residual_m)
        )

    layer = _layer_for(connection, layer_name, paper)
    removed = clear_layer(connection, layer.index) if paper is None else 0

    fills: list[dict[str, Any]] = []
    band_ids: list[str] = []
    #: The group each fill was drawn for, parallel to ``fills``.
    drawn_for: list[str] = []
    storeys: set[int] = set()
    parents = np.asarray(parent_ids)
    edged: dict[str, list[list[Ring]]] = {}

    def shapes_of(parent: str, own: BoolArray, number: int) -> Sequence[Ring]:
        """One group's shapes on one Zone, cut to its line where that is drawn."""
        zone = matched.get(parent)
        if not edge or zone is None or len(zone.outline) < 3:
            lit = np.asarray(groups[number].mask, dtype=bool)
            return contours_on_lattice(positions[own], lit[own], spacing_m)
        if parent not in edged:
            edged[parent] = _cut_to_the_edge(
                positions[own],
                [np.asarray(group.mask, dtype=bool)[own] for group in groups],
                spacing_m,
                zone,
                transform,
            )
        return edged[parent][number]

    if on_storey is not None:
        anywhere = next(iter(matched.values()), None)
        for number, group in enumerate(groups):
            wanted = np.asarray(group.mask, dtype=bool)
            if not wanted.any() or anywhere is None:
                continue
            flat = replace(anywhere, storey_index=on_storey)
            for shape in (
                shape
                for parent in dict.fromkeys(parent_ids)
                if (own := parents == parent)[wanted].any()
                for shape in shapes_of(parent, own, number)
            ):
                fills.append(
                    _patch_fill(shape, transform, group.style, layer, flat, fill_index, outline)
                )
                band_ids.append(fill_id(SOLAR, group.label))
                drawn_for.append(group.label)
            storeys.add(on_storey)

    for number, group in enumerate(groups) if on_storey is None else ():
        for apartment, zone in matched.items():
            own = parents == apartment
            mine = own & np.asarray(group.mask, dtype=bool)
            if not mine.any():
                continue
            for shape in shapes_of(apartment, own, number):
                fills.append(
                    _patch_fill(shape, transform, group.style, layer, zone, fill_index, outline)
                )
                band_ids.append(fill_id(SOLAR, group.label))
                drawn_for.append(group.label)
            if zone.storey_index is not None:
                storeys.add(zone.storey_index)

    from sun_study.archicad.site_analysis import SOLID_LINES, attribute_index

    lines: list[dict[str, Any]] = []
    for apartment, zone in matched.items() if edge else ():
        if not zone.outline or not (parents == apartment).any():
            continue
        flat = zone if on_storey is None else replace(zone, storey_index=on_storey)
        line = _outline(flat, OUTLINE_STYLE, layer)
        solid = attribute_index(connection, "Line", SOLID_LINES)
        if solid is not None:
            line["lineTypeIndex"] = solid
        pen = heavy_ink_pen(connection, layout=paper is not None, most_mm=EDGE_MM)
        if pen is not None:
            line["linePenIndex"] = pen
        lines.append(line)

    if paper is not None:
        paper.add(layer_name, fills=fills, polylines=lines, outline=outline)
        return PenetrationReport(
            instants=(title or layer_name,),
            layers=(layer_name,),
            patches=len(fills),
            outlines=len(lines),
            labels=0,
            removed=0,
            fit_residual_m=transform.rmse_m,
            fit_pairs=len(matched),
            unmatched=unmatched,
            storeys=tuple(sorted(storeys)),
            hidden_layers=(),
            on_paper=True,
        )

    texts: list[dict[str, Any]] = []
    # The key on a layer of its own, beside the study's. A sheet frames the
    # measured ground and carries the figures in a table, so its views leave
    # this layer off; on the study's own layer the key was cut by the frame.
    key_layer = ensure_layer(connection, f"{layer_name}{KEY_SUFFIX}")
    removed += clear_layer(connection, key_layer.index)
    legend_fills, legend_texts = _band_legend(
        groups,
        _legend_origin(matched.values()),
        key_layer,
        storeys,
        title,
        caption_height_mm,
        by_zone=_zone_figures(groups, matched, parent_ids, areas, on_storey),
    )
    # The legend swatches go in the same request and are left untagged: a
    # schedule totalling every fill whose ID contains SOLAR must not add seven
    # legend squares to the assessed area.
    measured = len(fills)
    fills.extend(legend_fills)
    texts.extend(legend_texts)

    made = _create_fills(connection, fills, outline=outline)
    if lines:
        # After the fills, so the line lies over their edge.
        _create(connection, "CreatePolylines", "polylinesData", lines)
    stamped = stamp_in_order(connection, made[:measured], band_ids)
    grouped = (
        group_by_value(connection, list(zip(made[:measured], band_ids, strict=True)))
        if len(made) >= measured
        else NOT_GROUPED
    )
    _texts_on(connection, texts, key_layer)
    # Paired positionally, as the IDs are, and for the same reason: the order
    # of the answer is the only link between a fill and its group.
    measured_fills = (
        tuple(MeasuredFill(element, label) for element, label in zip(made, drawn_for, strict=False))
        if len(made) >= measured
        else ()
    )

    return PenetrationReport(
        instants=(title or layer_name,),
        layers=(layer_name,),
        patches=len(fills) - len(legend_fills),
        outlines=len(lines),
        labels=len(texts),
        removed=removed,
        fit_residual_m=transform.rmse_m,
        fit_pairs=len(matched),
        unmatched=unmatched,
        storeys=tuple(sorted(storeys)),
        hidden_layers=(layer_name,) if layer.hidden else (),
        stamped=stamped,
        grouped=grouped,
        measured=measured_fills,
    )


def _layer_for(connection: ArchicadConnection, name: str, paper: PaperSink | None) -> LayerState:
    """The study's layer -- or, on paper, only its name.

    The elements are built the same either way and name a layer by index, so
    the paper route needs *a* layer to hand them. It must not be a real one:
    not creating layers in somebody's project is half of what drawing on the
    sheet is for, and the index is dropped before anything reaches Archicad.
    """
    if paper is None:
        return ensure_layer(connection, name)
    return LayerState(identifier="", name=name, index=0)


def _legend_origin(zones: Any) -> tuple[float, float]:
    """Just clear of the apartments, so the key does not land on the plan."""
    outlines = [point for zone in zones for point in zone.outline]
    if not outlines:
        return (0.0, 0.0)
    return (max(x for x, _ in outlines) + 4.0, max(y for _, y in outlines))


@dataclass(frozen=True)
class ZoneFigures:
    """One Zone's own share of each group, for the legend beside its plan."""

    storey: int | None
    name: str
    total_m2: float
    area_m2: tuple[float, ...]
    """Per group, in the groups' order."""


def _zone_figures(
    groups: Sequence[CellGroup],
    matched: Mapping[str, ArchicadZone],
    parent_ids: Sequence[str],
    areas: FloatArray | None,
    on_storey: int | None,
) -> list[ZoneFigures]:
    """Each Zone's own areas, when the cells lie in more than one.

    Empty for one Zone, or with no cell areas given: the groups' own figures
    are then that Zone's, or all there is. Two communal spaces on two storeys
    each had the whole study's figures beside them -- 1023 m2 beside a
    terrace of half that -- which no plan of one of them shows (Penrith, 16
    November 2026).
    """
    if areas is None:
        return []
    parents = np.asarray(parent_ids)
    found: list[ZoneFigures] = []
    for apartment, zone in matched.items():
        mine = parents == apartment
        if not mine.any():
            continue
        found.append(
            ZoneFigures(
                storey=on_storey if on_storey is not None else zone.storey_index,
                name=" ".join(part for part in (zone.number, zone.name) if part).strip(),
                total_m2=float(areas[mine].sum()),
                area_m2=tuple(
                    float(areas[mine & np.asarray(group.mask, dtype=bool)].sum())
                    for group in groups
                ),
            )
        )
    return found if len(found) > 1 else []


def _band_legend(
    groups: Sequence[CellGroup],
    origin: tuple[float, float],
    layer: LayerState,
    storeys: Sequence[int] | set[int],
    title: str,
    height_mm: float,
    swatch_m: float = 1.2,
    step_m: float = 1.8,
    by_zone: Sequence[ZoneFigures] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Swatches and their figures, in the reference deliverable's own form.

    Every band carries its area and its share, because that is what the
    legend of a solar study is actually for -- the drawing shows where, the
    legend says how much. Drawn on **every** storey the fills landed on, so a
    plan of any one of them carries its own key rather than referring to a
    sheet somebody has to find.

    ``by_zone`` makes it a key per Zone, on the Zone's storey, with the
    Zone's own areas and each as a share of that Zone; several on one storey
    stand one under the other, each headed by its Zone.
    """
    x, y = origin
    fills: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    # A legend on every storey the fills reached, so each plan carries its own
    # key. Where nothing landed anywhere, one copy with no storey at all.
    whole = [(group.area_m2, group.share) for group in groups]
    blocks: list[tuple[int | None, str, list[tuple[float, float]]]]
    if by_zone:
        blocks = [
            (
                one.storey,
                f"{one.name}   {one.total_m2:.1f} m²".strip(),
                [(area, area / one.total_m2 if one.total_m2 else 0.0) for area in one.area_m2],
            )
            for one in by_zone
        ]
    else:
        on: list[int | None] = [int(storey) for storey in sorted(storeys)] or [None]
        blocks = [(storey, "", whole) for storey in on]
    #: How far down a storey's keys have got: a second Zone's stands under the first.
    used: dict[int | None, float] = {}
    for storey, heading, figures in blocks:
        top = y - used.get(storey, 0.0)
        used[storey] = used.get(storey, 0.0) + (len(groups) + (4 if heading else 3)) * step_m
        if title:
            entry: dict[str, Any] = {
                "coordinate": {"x": x, "y": top + step_m, "z": 0.0},
                "text": title,
                "height": height_mm * 1.4,
                "justification": "Left",
            }
            if storey is not None:
                entry["floorIndex"] = storey
            texts.append(entry)
        if heading:
            named: dict[str, Any] = {
                "coordinate": {"x": x, "y": top, "z": 0.0},
                "text": heading,
                "height": height_mm,
                "justification": "Left",
            }
            if storey is not None:
                named["floorIndex"] = storey
            texts.append(named)
            top -= step_m

        for row, (group, (area_m2, share)) in enumerate(zip(groups, figures, strict=True)):
            bottom = top - row * step_m
            fill: dict[str, Any] = {
                "coordinates": [
                    {"x": x, "y": bottom},
                    {"x": x + swatch_m, "y": bottom},
                    {"x": x + swatch_m, "y": bottom + swatch_m},
                    {"x": x, "y": bottom + swatch_m},
                ],
                "layerIndex": layer.index,
                "fillPenIndex": group.style.fill_pen,
                "fillBackgroundPenIndex": group.style.background_pen,
                "contourPenIndex": group.style.fill_pen,
                **coloured(group.style),
                "showArea": False,
            }
            label: dict[str, Any] = {
                "coordinate": {"x": x + swatch_m * 1.4, "y": bottom, "z": 0.0},
                "text": f"{group.label}   {area_m2:.1f} m²   {share:.1%}",
                "height": height_mm,
                "justification": "Left",
            }
            if storey is not None:
                fill["floorInd"] = storey
                label["floorIndex"] = storey
            fills.append(fill)
            texts.append(label)
    return fills, texts


def _contours(
    positions: FloatArray,
    lit: BoolArray,
    spacing_m: float,
    lit_at: Callable[[FloatArray], BoolArray] | None = None,
) -> list[Ring]:
    """The shapes to draw for one set of lit cells. See ``patches``.

    Kept as a name here because every call site in this module reads better
    for it, and because what it does -- outlines where they are safe, tiled
    rectangles where a hole would otherwise be filled in -- is a decision this
    module made first and now shares with the shadow drawings.
    """
    if lit_at is not None:
        # A room's grid is cut to the room, so it is a subset of a lattice
        # rather than a rectangle and has to be put back on one before the
        # boundary can be walked.
        placed = on_lattice(positions, lit, spacing_m)
        if placed is not None:
            grid, mask, shape = placed
            traced = traced_regions(grid, mask, shape, inside_at=lit_at)
            if traced:
                return traced
    return drawable_contours(positions, lit, spacing_m)


def _cut_to_the_edge(
    positions: FloatArray,
    groups: Sequence[BoolArray],
    spacing_m: float,
    zone: ArchicadZone,
    transform: PlanTransform,
) -> list[list[Ring]]:
    """Each group's shapes on one Zone, meeting its outline and not past it.

    In the export's frame, as ``_patch_fill`` takes them. Cells are whole
    squares, so along an edge off the grid they stop short of it or stand over
    it, which shows once the edge is drawn.
    """
    from shapely.geometry import Polygon

    # A rotation's transpose is its inverse.
    plan = np.array(zone.outline, dtype=np.float64)[:, :2]
    back = (plan - transform.offset) @ transform.rotation
    ground = Polygon(back).buffer(0)

    def crosses(corners: FloatArray) -> BoolArray:
        return np.array([ground.boundary.intersects(Polygon(box)) for box in corners], dtype=bool)

    def pieces(ring: Sequence[tuple[float, float]]) -> list[Ring]:
        cut = Polygon(ring).buffer(0).intersection(ground)
        return [
            tuple((float(x), float(y)) for x, y in one.exterior.coords[:-1])
            for one in getattr(cut, "geoms", [cut])
            if one.geom_type == "Polygon" and one.area > SLIVER_M2
        ]

    return [
        [piece for ring in rings for piece in pieces(ring)]
        for rings in contours_to_an_edge(positions, groups, spacing_m, crosses)
    ]


def _patch_fill(
    ring: Sequence[tuple[float, float]],
    transform: PlanTransform,
    style: BandStyle,
    layer: LayerState,
    zone: ArchicadZone,
    fill_index: int | None = None,
    outline: bool = True,
) -> dict[str, Any]:
    """One patch outline, moved into the project's own frame.

    ``fill_index`` is the project's own fill attribute -- a percentage fill,
    so the plan underneath is read *through* the patch rather than covered by
    it. Left ``None``, the Fill tool's current default is used, which is
    whatever the last person to draw a fill happened to leave it on.

    ``outline`` off asks for no contour at all. Tapir's ``CreateHatches``
    cannot express that -- it has a contour pen and no switch -- so the
    nearest it could manage was drawing the contour in the fill's own pen and
    hoping it disappeared, which against a 20% fill it does not: the patch
    gets a solid edge in the pen the pattern is drawn in. The add-on's
    ``CreateFills`` reaches the field, so the contour can simply be turned off.
    """
    corners = transform.apply(np.array(ring, dtype=np.float64))
    data: dict[str, Any] = {
        "coordinates": [{"x": float(x), "y": float(y)} for x, y in corners],
        "layerIndex": layer.index,
        "fillPenIndex": style.fill_pen,
        "fillBackgroundPenIndex": style.background_pen,
        **coloured(style),
        # Explicitly off. A Fill inherits the Fill tool's current default, and
        # on a real project that default has "Show Area Text" on -- so every
        # patch cell arrives with its own square-metre figure printed across
        # it, which at 250 mm resolution is thousands of numbers over the plan.
        "showArea": False,
    }
    if outline:
        data["contourPenIndex"] = style.fill_pen
    if fill_index is not None:
        data["fillIndex"] = fill_index
    if zone.storey_index is not None:
        data["floorInd"] = zone.storey_index
    return data


#: Tapir's key names for a hatch, against the add-on's for the same field.
#: Only the spelling differs; every one of these means the same thing to
#: Archicad, which is why one dict can be sent either way.
def _outline(zone: ArchicadZone, style: BandStyle, layer: LayerState) -> dict[str, Any]:
    """The assessed area, drawn as a line rather than a fill.

    A fill would cover the plan under it; the whole point of drawing on the
    floor plan is that the plan stays readable through it.
    """
    data: dict[str, Any] = {
        "coordinates": [{"x": x, "y": y} for x, y in (*zone.outline, zone.outline[0])],
        "layerIndex": layer.index,
        "linePenIndex": style.fill_pen,
    }
    if zone.storey_index is not None:
        data["floorInd"] = zone.storey_index
    return data


def _label(
    zone: ArchicadZone, lines: Sequence[str], height_mm: float, layer: LayerState
) -> dict[str, Any]:
    """The annotation block, placed at the apartment's own centroid.

    Not on a leader: ``CreateLabels`` refuses an associative label on a Zone
    here (-2130312912 = ``APIERR_HIDDENLAY`` -- the Label tool's default for
    that parent type sits on a hidden layer; see ``docs/archicad.md``), and
    a leader whose end is computed from nothing but a centroid points somewhere
    arbitrary anyway. Text in the middle of the flat it describes is
    unambiguous, and moving it is one drag.
    """
    outline = np.array(zone.outline, dtype=np.float64)
    data: dict[str, Any] = {
        "coordinate": {
            "x": float(outline[:, 0].mean()),
            "y": float(outline[:, 1].mean()),
            "z": 0.0,
        },
        "text": "\n".join(lines),
        "height": height_mm,
        "justification": "Center",
    }
    if zone.storey_index is not None:
        data["floorIndex"] = zone.storey_index
    return data


def _create_fills(
    connection: ArchicadConnection, data: list[dict[str, Any]], *, outline: bool
) -> list[dict[str, Any]]:
    """Create the patch fills: ``draw.create_hatches``, which draws each in
    its own colour and, with ``outline`` off, without a contour -- both
    through the add-on, which is the only route to either."""
    return create_hatches(connection, data, outline=outline)


def _create(
    connection: ArchicadConnection, command: str, key: str, data: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Run a create command in batches, failing on any per-element error.

    Returns what was made, because a Text has to be moved onto its layer
    afterwards -- ``CreateTexts`` accepts no layer at all.
    """
    made: list[dict[str, Any]] = []
    if not data:
        return made
    for start in range(0, len(data), 500):
        response = connection.run_tapir(command, {key: data[start : start + 500]})
        elements = response.get("elements") if isinstance(response, dict) else None
        if not isinstance(elements, list):
            raise ArchicadError(f"{command} returned no element list: {response!r}")
        for entry in elements:
            if isinstance(entry, dict) and "error" in entry:
                error = entry["error"] or {}
                raise ArchicadError(
                    f"{command} failed for one item: "
                    f"{error.get('message', 'no message')} (code {error.get('code')})"
                )
        made.extend(entry for entry in elements if isinstance(entry, dict) and "elementId" in entry)
    return made


def _texts_on(
    connection: ArchicadConnection, data: list[dict[str, Any]], layer: LayerState
) -> None:
    """Create texts and put them on the study's layer, not the Text tool's.

    Without the move the labels land on whatever the Text tool defaults to --
    ``05 | Dims/Notes.DA`` on the reference project, an office annotation layer
    for the drawing set. That is wrong twice over: the study's annotation is
    mixed into somebody else's layer, and it is outside what the next run
    clears, so switching the study's layer off leaves the labels on the plan.
    """
    place_texts(connection, data, layer.index)


def _one_group_report(reports: list[GroupReport]) -> GroupReport:
    """Several passes of grouping, as one line in the run's report."""
    if not reports:
        return NOT_GROUPED
    return GroupReport(
        groups=sum(report.groups for report in reports),
        elements=sum(report.elements for report in reports),
        problem="; ".join(sorted({r.problem for r in reports if r.problem})[:3]),
    )
