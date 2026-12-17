"""Putting the drawn result on a sheet, without anybody placing a drawing.

``draw`` colours the floor plan. That is the analysis made visible, but it is
not yet a deliverable: a plan lives in the Project Map, and what gets issued is
a Layout with a Drawing on it at a stated scale. Doing that by hand is four
clicks per storey, and a study that has to be re-run after every massing change
is exactly where four clicks per storey stops being free.

The chain, all of it Tapir
--------------------------
Archicad will not let a Hatch be created into a chosen database -- ``CreateHatches``
draws into whatever is active -- so the fills cannot simply be made "in the
worksheet". The supported route is the navigator one, and it is better anyway
because the Drawing stays *linked*: re-run the study, the plan updates, and the
sheet updates with it.

===================================  =======  =====================================
``GetNavigatorItemTree``             1.1.7    Find the storeys, and the masters
``CloneProjectMapItemToViewMap``     1.1.7    Give each one a View to place
``CreateLayout``                     1.4.0    The sheet
``CreateDrawings``                   1.4.0    The plan on the sheet, at a scale
``GetLayoutSettings``                1.1.7    The sheet size, to arrange them in
===================================  =======  =====================================

Storeys are matched by ``prefix``, which for a Story item is the floor number
as a string -- the same number ``DrawReport.storeys`` reports. Matching by name
would break on any project whose storeys are not called what the tool guessed.

A Layout needs a master
-----------------------
``CreateLayout``'s published schema requires only ``layoutName``. Its
implementation refuses that: without ``masterLayoutName`` or
``masterNavigatorItemId`` it fails with ``APIERR_BADPARS`` (-2130313112),
"Either masterLayoutName or masterNavigatorItemId must be provided". So the
master is looked up rather than left out, in the Layout Book, where masters
come back as ``MasterLayoutItem``.

Which master is a judgement call and the run always says which one it made.
An office keeps dozens -- the reference project has 71 -- and they are not
interchangeable: a title block sized for A3 lands a 1:200 plan off the sheet.
Preference goes to one whose name states the scale being drawn at, which is
how practices name them ("A1 - VERTICAL 1:200"), then to the first in the
book. ``--master-layout`` settles it by hand, and settles it by the *words* in
the name rather than the name exactly, because "A1 no scale" is what a person
types for ``DA A1 - VERTICAL - No Scale``.

A master decides a sheet and cannot be changed after
----------------------------------------------------
Layouts are reused by name, and nothing in the add-on changes an existing
layout's master: there is no ``SetMasterLayout``, and ``SetLayoutSettings``
carries no master field. So ``--master-layout`` reaches a sheet the run makes
and never one it finds, and the report says which happened rather than
reporting a master that was chosen and not used.

What this deliberately does not do
----------------------------------
It does not touch an existing layout's contents, and it does not delete
anything. A sheet may carry a title block, notes and a revision history that
nobody wants regenerated; re-running adds a Drawing to a *new* layout rather
than rebuilding an old one. Cleaning up is a person's decision, and the run
says which layouts it made so there is something to clean up *by*.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sun_study.archicad import naming
from sun_study.archicad.connection import (
    ArchicadConnection,
    ArchicadError,
    CommandFailedError,
    activate,
)

__all__ = [
    "AT_END",
    "AT_START",
    "DEFAULT_LAYOUT_SCALE",
    "DEFAULT_SHEET",
    "LAYOUT_MINIMUM_TAPIR_VERSION",
    "MM_PER_M",
    "NO_OVERRIDES",
    "SUBSET_PATH",
    "BookEntry",
    "Filing",
    "LayoutReport",
    "LayoutSheet",
    "NavigatorItem",
    "Tiling",
    "book_entries",
    "choose_master",
    "clear_of_title_block",
    "clone_into_view_folder",
    "file_under_subset",
    "find_subset",
    "layout_from_views",
    "layout_results",
    "layout_sheet",
    "master_layouts",
    "project_map",
    "set_plain_view_settings",
    "sheet_positions",
    "storey_items",
    "subset_matches",
    "subset_paths",
    "subset_sheets",
    "tile_positions",
    "title_block_strips",
    "update_drawings",
    "view_extents",
]

#: ``CreateLayout`` and ``CreateDrawings`` both arrived here. Gated separately,
#: like drawing is, so wanting numbers does not require a sheet-capable add-on.
LAYOUT_MINIMUM_TAPIR_VERSION = (1, 4, 0)

#: 1:200 suits an apartment-building floor plate on A1. Tried at 1:500, which
#: fits more per sheet and was wrong: annotation is sized in millimetres *on
#: paper*, so shrinking the plan by two and a half leaves the labels exactly as
#: big and they swamp the drawing. Plan and labels have to shrink together and
#: only the plan can. Stated rather than inherited from the view, because a
#: diagram issued at "whatever scale the view happened to be on" is not a
#: drawing anybody can measure off.
DEFAULT_LAYOUT_SCALE = 200.0

#: What ``CreateDrawings`` takes in its ``scale`` field: a magnification, where
#: 1.0 is 100%. Not a scale denominator, which is what it looks like and what
#: an earlier version passed -- a Drawing asked for at "200" arrived at
#: 20000% and ran off the sheet.
DRAWING_MAGNIFICATION = 1.0

#: The angle every Drawing is created at: square to the sheet. Asked for at
#: creation because that is the one moment it holds. Left out, a Drawing
#: takes the angle the project gives it -- 349.55 degrees on Tweed Heads,
#: 279.9 on Randwick -- and nothing after can be relied on to take it back:
#: writing ``angle`` changes the field and leaves the frame where it stood,
#: and ``RotateElements`` needs a saved layout, which a Teamwork project
#: never gives a run (Tweed Heads, 21 October 2026, every sheet tilted).
DRAWING_ANGLE = 0.0


@dataclass(frozen=True)
class NavigatorItem:
    """One entry in a navigator tree."""

    identifier: str
    name: str
    kind: str
    """``StoryItem``, ``FolderItem``, ``LayoutItem`` and so on."""
    prefix: str
    """For a Story item, the floor number as a string. Empty otherwise."""

    @property
    def storey_index(self) -> int | None:
        """The floor number, when this is a storey and the prefix parses."""
        if self.kind != "StoryItem":
            return None
        try:
            return int(self.prefix)
        except ValueError:
            return None


@dataclass(frozen=True)
class LayoutSheet:
    """A layout's page, in millimetres, and the part of it that can be drawn on."""

    width_mm: float
    height_mm: float
    left_mm: float = 0.0
    top_mm: float = 0.0
    right_mm: float = 0.0
    bottom_mm: float = 0.0
    title_block_measured: bool = False
    """Whether the margins already keep clear of the master's own title block,
    measured off the master (``clear_of_title_block``). Without that measure
    the studies keep the right-hand strip the practice's own DA masters
    carry, ``TITLE_BLOCK_MM``; with it, they keep nothing more."""

    @property
    def usable(self) -> tuple[float, float, float, float]:
        """``(x, y, width, height)`` of the area inside the margins.

        ``y`` is the top margin, for the callers that measure down from the
        top. A layout's own coordinates run up from the bottom-left, so where
        a drawing goes is measured from ``bottom_mm``."""
        width = max(self.width_mm - self.left_mm - self.right_mm, 1.0)
        height = max(self.height_mm - self.top_mm - self.bottom_mm, 1.0)
        return self.left_mm, self.top_mm, width, height

    def grid(self, count: int) -> list[tuple[float, float]]:
        """``count`` positions, tiled across the usable area, row by row.

        Placed at cell centres. A row of drawings at a fixed spacing was the
        first implementation and it walks straight off the page: six storeys
        at 420 mm is 2.5 m of sheet, so five of the six plans were outside an
        A1 and the sheet looked empty. Nobody wants the tool's arrangement
        anyway -- they want their own -- but it has to start on the paper.
        """
        if count <= 0:
            return []
        x0, _, width, height = self.usable
        y0 = self.bottom_mm
        columns = max(1, math.ceil(math.sqrt(count * width / height)))
        rows = max(1, math.ceil(count / columns))
        cell_w, cell_h = width / columns, height / rows
        return [
            (
                x0 + (index % columns + 0.5) * cell_w,
                y0 + (index // columns + 0.5) * cell_h,
            )
            for index in range(count)
        ]


#: Used when Archicad will not say how big the sheet is. A1 landscape, which
#: is the common case for a plan at 1:200, and the run says it assumed it.
DEFAULT_SHEET = LayoutSheet(width_mm=841.0, height_mm=594.0)


@dataclass(frozen=True)
class LayoutReport:
    """What was placed, and on what."""

    layout_name: str
    drawings_placed: int
    storeys: tuple[int, ...]
    scale: float
    missing_storeys: tuple[int, ...]
    """Storeys that carry fills but have no Project Map item to place."""

    database_id: str = ""
    """The layout's own database, which is what finishing it needs: measuring,
    straightening and tiling all happen inside it."""

    master_name: str = ""
    """The master layout the sheet was built on. Always reported: it decides
    the sheet size and the title block, and nothing else in the run says it."""

    sheet: LayoutSheet | None = None
    """The page the drawings were arranged on, once it is known."""

    sheet_assumed: bool = False
    """Whether that page is what Archicad said, or what this fell back to."""

    reused: bool = False
    """Whether the layout already existed, rather than being made by this run.

    Worth saying out loud, because it is the difference between what was asked
    for and what is on the paper. A layout is reused by name -- making a second
    of the same name is worse -- and nothing in the add-on can change an
    existing layout's master, so ``--master-layout`` has no effect on one.
    """

    @property
    def complete(self) -> bool:
        return not self.missing_storeys

    def describe(self) -> str:
        lines = [
            f"placed {self.drawings_placed} drawings at 1:{self.scale:g} on layout "
            f"{self.layout_name!r}"
            + (f", on master {self.master_name!r}" if self.master_name and not self.reused else "")
        ]
        if self.reused:
            lines.append(
                "  the layout already existed and was reused, so it is on whatever "
                "master it was made on -- which may or may not be the one asked for, "
                "and cannot be read back. Nothing here can change an existing "
                "layout's master; delete the layout to rebuild it."
            )
        if self.storeys:
            shown = ", ".join(str(storey) for storey in self.storeys)
            lines.append(f"  storey index {shown}, one drawing each")
        if self.sheet is not None:
            size = f"{self.sheet.width_mm:g} x {self.sheet.height_mm:g} mm"
            lines.append(
                f"  arranged on a {size} sheet"
                + (", which Archicad would not state and was assumed" if self.sheet_assumed else "")
            )
        if self.missing_storeys:
            shown = ", ".join(str(storey) for storey in self.missing_storeys)
            lines.append(
                f"  no Project Map storey found for index {shown}, so those fills "
                f"are drawn but not on a sheet"
            )
        lines.append("  the drawings are linked, so re-running the study updates the sheet")
        return "\n".join(lines)


def layout_sheet(connection: ArchicadConnection, database_id: str) -> tuple[LayoutSheet, bool]:
    """One layout's page size and margins, and whether they had to be assumed.

    Not fatal when it cannot be read. The fills are already drawn by this
    point and a sheet with its drawings stacked in the wrong place beats no
    sheet at all, so a page that will not describe itself falls back to A1 and
    the run says which it used.
    """
    try:
        response = connection.run_tapir(
            "GetLayoutSettings", {"layoutDatabaseIds": [{"databaseId": {"guid": database_id}}]}
        )
    except ArchicadError:
        return DEFAULT_SHEET, True

    rows = response.get("layoutSettings") if isinstance(response, dict) else None
    first = rows[0] if isinstance(rows, list) and rows else None
    if not isinstance(first, dict):
        return DEFAULT_SHEET, True
    try:
        sheet = LayoutSheet(
            width_mm=float(first["horizontalSize"]),
            height_mm=float(first["verticalSize"]),
            left_mm=float(first.get("leftMargin", 0.0)),
            top_mm=float(first.get("topMargin", 0.0)),
            right_mm=float(first.get("rightMargin", 0.0)),
            bottom_mm=float(first.get("bottomMargin", 0.0)),
        )
    except (KeyError, TypeError, ValueError):
        return DEFAULT_SHEET, True
    if sheet.width_mm <= 0 or sheet.height_mm <= 0:
        return DEFAULT_SHEET, True
    return sheet, False


#: How near the edge of the drawable page a master's drawing has to stand to
#: be taken as a strip along it -- a title block, a scale bar on it -- in mm.
TITLE_BLOCK_EDGE_MM = 10.0
#: What is kept between the title block and the nearest plan, in mm.
TITLE_BLOCK_GAP_MM = 6.0


def title_block_strips(
    sheet: LayoutSheet, boxes: Sequence[tuple[float, float, float, float]]
) -> tuple[float, float, float, float]:
    """``(left, top, right, bottom)``: how far in from each margin the master's
    own drawings reach, in mm -- the strip every sheet on it has to keep clear.

    ``boxes`` are the master's drawings, ``(x_min, y_min, x_max, y_max)`` in mm
    up from the page's bottom-left. A box across half the page or more and
    standing on an edge is a strip along that edge: the A1 title block along
    the foot of the sample's master, or the column down the right of the
    practice's DA masters. A smaller box standing on a strip already found --
    the scale bar on top of the title block -- widens it. Anything else on
    the master, and a "strip" deeper than two fifths of the page, which is a
    border round the whole sheet and not a title block, is not kept clear.
    """
    left0, right0 = sheet.left_mm, sheet.width_mm - sheet.right_mm
    bottom0, top0 = sheet.bottom_mm, sheet.height_mm - sheet.top_mm
    wide, high = max(right0 - left0, 1.0), max(top0 - bottom0, 1.0)
    edge = TITLE_BLOCK_EDGE_MM
    on_page = [
        (x0, y0, x1, y1)
        for x0, y0, x1, y1 in boxes
        if x1 > left0 and x0 < right0 and y1 > bottom0 and y0 < top0 and x1 > x0 and y1 > y0
    ]
    left = top = right = bottom = 0.0
    for x0, y0, x1, y1 in on_page:
        if x1 - x0 >= 0.5 * wide:
            if y0 - bottom0 <= edge:
                bottom = max(bottom, y1 - bottom0)
            elif top0 - y1 <= edge:
                top = max(top, top0 - y0)
        if y1 - y0 >= 0.5 * high:
            if right0 - x1 <= edge:
                right = max(right, right0 - x0)
            elif x0 - left0 <= edge:
                left = max(left, x1 - left0)
    # What stands on a strip widens it, a few times over for a stack.
    near = 3.0
    for _ in range(3):
        for x0, y0, x1, y1 in on_page:
            small_across = x1 - x0 < 0.5 * wide
            small_up = y1 - y0 < 0.5 * high
            if bottom and small_across and y0 <= bottom0 + bottom + near and y1 > bottom0 + bottom:
                bottom = y1 - bottom0
            if top and small_across and y1 >= top0 - top - near and y0 < top0 - top:
                top = top0 - y0
            if right and small_up and x1 >= right0 - right - near and x0 < right0 - right:
                right = right0 - x0
            if left and small_up and x0 <= left0 + left + near and x1 > left0 + left:
                left = x1 - left0

    def kept(depth: float, across: float) -> float:
        if depth <= 0.0 or depth > 0.4 * across:
            return 0.0
        return depth + TITLE_BLOCK_GAP_MM

    return kept(left, wide), kept(top, high), kept(right, wide), kept(bottom, high)


def clear_of_title_block(
    connection: ArchicadConnection, sheet: LayoutSheet, master_item: str
) -> LayoutSheet:
    """The sheet with its margins taken in past the master's title block.

    Measured, not assumed. The studies kept a 115 mm strip down the right,
    which is where the practice's DA masters put the title block -- and on a
    master with the block along the foot, as the A1 of the promo sample has,
    every sheet's bottom row of plans was dealt over it (17 December 2026).
    The master's own drawings say where it is: ``Loriini.GetDrawings`` reads
    a master as it reads any layout.

    The sheet as it was, unmarked, when the master will not say -- the add-on
    is too old, or the title block is not a Drawing -- so the strip the
    studies have always kept still stands.
    """
    if not master_item:
        return sheet
    try:
        answer = connection.run_tapir(
            "GetDatabaseIdFromNavigatorItemId",
            {"navigatorItemIds": [{"navigatorItemId": {"guid": master_item}}]},
        )
        databases = answer.get("databases") if isinstance(answer, dict) else None
        database = (
            ((databases[0] or {}).get("databaseId") or {}).get("guid")
            if isinstance(databases, list) and databases
            else None
        )
        if not database:
            return sheet
        found = connection.run_loriini("GetDrawings", {"layoutDatabaseId": {"guid": database}})
    except ArchicadError:
        return sheet
    rows = found.get("drawings") if isinstance(found, dict) else None
    boxes: list[tuple[float, float, float, float]] = []
    for row in rows if isinstance(rows, list) else ():
        bounds = row.get("bounds") if isinstance(row, dict) else None
        if not isinstance(bounds, dict):
            continue
        try:
            boxes.append(
                (
                    float(bounds["xMin"]) * MM_PER_M,
                    float(bounds["yMin"]) * MM_PER_M,
                    float(bounds["xMax"]) * MM_PER_M,
                    float(bounds["yMax"]) * MM_PER_M,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    left, top, right, bottom = title_block_strips(sheet, boxes)
    if not (left or top or right or bottom):
        return sheet
    return replace(
        sheet,
        left_mm=sheet.left_mm + left,
        top_mm=sheet.top_mm + top,
        right_mm=sheet.right_mm + right,
        bottom_mm=sheet.bottom_mm + bottom,
        title_block_measured=True,
    )


def master_layouts(connection: ArchicadConnection) -> tuple[NavigatorItem, ...]:
    """Every master layout in the Layout Book, in book order."""
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "LayoutBook"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        raise ArchicadError(f"GetNavigatorItemTree returned no Layout Book: {response!r}")
    return tuple(item for item in _walk(root) if item.kind == "MasterLayoutItem")


#: How to ask somebody which master to build the sheets on, when nobody named
#: one: handed the project's masters by name, it answers with one of them, or
#: ``None`` for no answer. Set by the command line when there is a person at
#: the terminal; left unset for the window, which asks before it starts, and
#: for an agent, which is told the list and asks its person.
MasterAsker = Callable[[Sequence[str]], str | None]
ask_master: MasterAsker | None = None


def choose_master(masters: Sequence[NavigatorItem], wanted: str | None) -> NavigatorItem:
    """Which master to build the sheet on, and it is never a guess.

    A named one is honoured or the run stops with the list, because a master
    named slightly wrong would otherwise fall back to an arbitrary sheet and
    the study would come out on a title block for something else. Unnamed,
    the person is asked. Nothing is picked for them by name or by position in
    the book: every office names its masters its own way, and the first in
    the book was an A4 cover the one time it was trusted (asked 17 October
    2026).
    """
    if not masters:
        raise ArchicadError(
            "The project has no master layouts, and CreateLayout cannot make a "
            "Layout without one. Add a master in the Layout Book, or run "
            "without --sheet."
        )
    if wanted:
        return _master_named(masters, wanted)
    answer = ask_master([master.name for master in masters]) if ask_master else None
    if answer:
        return _master_named(masters, answer)
    names = "\n".join(f"    {master.name}" for master in masters)
    raise ArchicadError(
        "Which master layout should the sheets go on? Run again with "
        f"--master-layout and one of the project's:\n{names}"
    )


def _words(name: str) -> set[str]:
    """A master layout's name as the set of words in it, punctuation gone.

    Office master names are punctuated every way there is -- ``DA A1 -
    VERTICAL - No Scale`` sits beside ``DA A1 - VERTICAL COVER/NO SCALE`` in
    the same book -- and which separator went where is not something anybody
    reproduces correctly from memory.
    """
    return {word for word in re.split(r"[^0-9a-z]+", name.casefold()) if word}


def _master_named(masters: Sequence[NavigatorItem], wanted: str) -> NavigatorItem:
    """The master the name asks for, exactly or unambiguously.

    An exact name wins outright. Failing that the name is read as the words it
    contains: every master carrying all of them is a candidate, and the one
    carrying the fewest *extra* words is the answer. ``A1 no scale`` then
    finds ``A1 - VERTICAL NO SCALE`` without anybody reproducing the dashes.

    What this replaces was exact-match-or-nothing, and it failed in the worst
    way available: a name that was nearly right printed all seventy-one of the
    project's masters and stopped, so the spelling that would have worked was
    somewhere in a wall of text that had already scrolled past.

    A tie is not resolved. Two masters equally close to what was asked for is
    a question only the person can answer, and either choice would put the
    study on a title block meant for something else.
    """
    tidy = " ".join(wanted.split()).casefold()
    for master in masters:
        if " ".join(master.name.split()).casefold() == tidy:
            return master

    asked = _words(wanted)
    carrying = [master for master in masters if asked <= _words(master.name)] if asked else []
    if carrying:
        fewest = min(len(_words(master.name) - asked) for master in carrying)
        closest = [master for master in carrying if len(_words(master.name) - asked) == fewest]
        if len(closest) == 1:
            return closest[0]
        tied = "\n    ".join(master.name for master in closest)
        raise ArchicadError(
            f"{wanted!r} fits {len(closest)} master layouts equally well:"
            f"\n    {tied}\nName one of them in full."
        )

    available = "\n    ".join(master.name for master in masters)
    raise ArchicadError(f"No master layout is called {wanted!r}. The project has:\n    {available}")


def project_map(connection: ArchicadConnection) -> tuple[NavigatorItem, ...]:
    """Every item in the Project Map, flattened.

    The tree nests arbitrarily -- storeys can sit inside folders -- and nothing
    here cares about the shape, only about finding storeys. Flattening keeps
    the recursion in one place.
    """
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "ProjectMap"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        raise ArchicadError(f"GetNavigatorItemTree returned no tree: {response!r}")
    return tuple(_walk(root))


def _walk(item: dict[str, Any], depth: int = 0) -> Iterator[NavigatorItem]:
    """Depth-first, with a bound. A cycle here would hang the run."""
    if depth > 32:
        return
    identifier = (item.get("navigatorItemId") or {}).get("guid")
    if identifier:
        yield NavigatorItem(
            identifier=str(identifier),
            name=str(item.get("name", "")),
            kind=str(item.get("type", "")),
            prefix=str(item.get("prefix", "")),
        )
    for wrapper in item.get("children") or []:
        child = (wrapper or {}).get("navigatorItem") if isinstance(wrapper, dict) else None
        if isinstance(child, dict):
            yield from _walk(child, depth + 1)


def storey_items(
    connection: ArchicadConnection, storeys: Sequence[int]
) -> tuple[dict[int, NavigatorItem], tuple[int, ...]]:
    """The Project Map storey for each floor index, and the ones not found.

    Matched on the floor number rather than the name. Storey names are a
    practice's own business -- "Level 08", "L08", "8" -- and a tool that
    guesses at them finds nothing on the first project that names them
    differently.
    """
    by_index = {
        item.storey_index: item for item in project_map(connection) if item.storey_index is not None
    }
    found = {storey: by_index[storey] for storey in storeys if storey in by_index}
    missing = tuple(storey for storey in storeys if storey not in by_index)
    return found, missing


def layout_from_views(
    connection: ArchicadConnection,
    views: Sequence[tuple[str, str]],
    *,
    layout_name: str,
    scale: float = DEFAULT_LAYOUT_SCALE,
    master_layout: str | None = None,
    cells: int | None = None,
    keep_clear_mm: float = 0.0,
    measure_title_block: bool = False,
) -> LayoutReport:
    """Put one Drawing per given View onto a new Layout.

    With ``measure_title_block`` the sheet is cleared of the master's own
    title block where the master shows it (``clear_of_title_block``), and the
    report's ``sheet`` says so. Asked for by the sheets that place their
    plans from that sheet afterwards -- the solar analysis's -- and left off
    for the rest, which keep a title block strip of their own.

    ``views`` is ``(navigator id, drawing name)``, already made and already
    pinned to whatever layer combination the sheet is supposed to show. That
    is the difference between this and ``layout_results``: this places views
    somebody else has prepared, so a sheet titled 09:00 shows the 09:00 layer
    and nothing else.

    ``cells`` lays the sheet out as one carrying that many drawings, when it
    is more than there are: the second sheet of a split set takes the first
    cells of the first sheet's grid, so the two read alike.

    ``keep_clear_mm`` is taken off the right of the page before the drawings
    are dealt, for what goes beside them -- a schedule, in the column by the
    title block. The report's ``sheet`` is still the whole page.
    """
    connection.require_tapir_at_least(
        LAYOUT_MINIMUM_TAPIR_VERSION, because="CreateLayout and CreateDrawings"
    )
    if not views:
        return LayoutReport(layout_name, 0, (), scale, ())

    master = choose_master(master_layouts(connection), master_layout)
    existing = _layout_named(connection, layout_name)
    layout = existing if existing is not None else _create_layout(connection, layout_name, master)
    sheet, assumed = layout_sheet(connection, layout)
    if measure_title_block and not assumed:
        sheet = clear_of_title_block(connection, sheet, master.identifier)
    dealt = replace(sheet, right_mm=sheet.right_mm + keep_clear_mm) if keep_clear_mm else sheet

    # The drawing's size on the sheet is its view's extent at the drawing's
    # scale: 77 m at 1:500 is 154 mm. Falling back to the page grid only where
    # a view will not say what it covers.
    # A view covering 53 m drawn at 1:200 is 0.266 m on the sheet. In metres,
    # because that is what a Drawing's position is measured in.
    extents = view_extents(connection, [identifier for identifier, _ in views])
    count = max(cells or 0, len(views))
    if extents:
        widest = max(width for width, _ in extents.values()) / scale
        tallest = max(height for _, height in extents.values()) / scale
        positions = sheet_positions(dealt, count, (widest, tallest))[: len(views)]
    else:
        positions = [(x / MM_PER_M, y / MM_PER_M) for x, y in dealt.grid(count)][: len(views)]

    # Only what is not already on the sheet. A Drawing made from a 3D view or
    # a 3D Document is created at a placeholder extent -- 59 mm square on this
    # project -- and takes its true size only when Archicad regenerates it,
    # which happens when somebody opens the layout. ``UpdateDrawings`` would
    # force it and needs Archicad 27. So deleting and re-placing on every run
    # would reset every drawing to the placeholder and the tiling could never
    # use a real size; leaving them alone lets a second run arrange them
    # properly once they have settled. Plan drawings do not have this
    # problem and are unaffected either way.
    already = _drawings_by_name(connection, layout)
    drawings = [
        {
            "navigatorItemId": {"guid": identifier},
            "layoutDatabaseId": {"guid": layout},
            "name": name,
            "position": {"x": x, "y": y},
            # 1.0, not the scale: this field is the Drawing's *magnification*,
            # and the scale belongs to the view. Passing 200 here put the
            # drawing on the sheet at 20000%.
            "scale": DRAWING_MAGNIFICATION,
        }
        for (identifier, name), (x, y) in zip(views, positions, strict=True)
        if name not in already
    ]
    if drawings:
        _check_each(_create_drawings(connection, drawings), "elements", "CreateDrawings")

    return LayoutReport(
        layout_name=layout_name,
        drawings_placed=len(drawings) + len(already),
        storeys=(),
        scale=scale,
        missing_storeys=(),
        database_id=layout,
        master_name=master.name,
        sheet=sheet,
        sheet_assumed=assumed,
        reused=existing is not None,
    )


def layout_results(
    connection: ArchicadConnection,
    storeys: Sequence[int],
    *,
    layout_name: str,
    scale: float = DEFAULT_LAYOUT_SCALE,
    master_layout: str | None = None,
    zoom: tuple[float, float, float, float] | None = None,
) -> LayoutReport:
    """Put one linked Drawing per storey onto a Layout.

    ``storeys`` comes straight from ``DrawReport.storeys``, so the sheet shows
    exactly the plans that carry fills and no others.

    The placing itself is ``layout_from_views``, which is the whole point of
    this being three lines. Both paths made sheets, only one of them was ever
    corrected, and the one left behind had every fault the other had been
    fixed for: positions in millimetres sent to a field measured in metres,
    which put a drawing meant for x = 140 mm at x = 140 m; the scale sent as
    the Drawing's magnification, which put a floor plan on the sheet 187
    metres across; and no second pass, so all eighteen sat at the project's
    own north, 279.9 degrees off upright. Nobody had noticed because the sheet
    that was wrong and the sheet that was right came out of the same run.
    """
    connection.require_tapir_at_least(
        LAYOUT_MINIMUM_TAPIR_VERSION, because="CreateLayout and CreateDrawings"
    )
    if not storeys:
        return LayoutReport(layout_name, 0, (), scale, ())

    items, missing = storey_items(connection, storeys)
    if not items:
        return LayoutReport(layout_name, 0, (), scale, missing)

    ordered = sorted(items)
    views = _clone_to_view_map(connection, [items[storey] for storey in ordered])
    _pin_view(connection, views, scale, zoom)
    placed = layout_from_views(
        connection,
        [
            (view, f"{naming.GROUP_WORD} -- storey {storey}")
            for storey, view in zip(ordered, views, strict=True)
        ],
        layout_name=layout_name,
        scale=scale,
        master_layout=master_layout,
    )
    return replace(placed, storeys=tuple(ordered), missing_storeys=missing)


#: Archicad's built-in graphic override combination, the one that overrides
#: nothing.
NO_OVERRIDES = "No Overrides"


def set_plain_view_settings(
    connection: ArchicadConnection,
    identifiers: Sequence[str],
    settings: dict[str, Any],
) -> Any:
    """``SetViewSettings`` on every view, with no graphic override in force.

    A view is made with the graphic override combination of the window in
    front, and a study's fills print in their own pens only under none. With
    '05 Sketch / Marketing' on the plan when the run began, every patch and
    every apartment fill of a solar analysis came out black (D242). The site
    analysis met the same thing first and pins the same thing.

    A project that calls the empty combination something else -- Archicad in
    another language -- refuses the name; the settings then go without it,
    as they did before. Returns the answer of whichever call was kept, for
    the caller to check as it always has.
    """

    def send(extra: dict[str, Any]) -> Any:
        return connection.run_tapir(
            "SetViewSettings",
            {
                "navigatorItemIdsWithViewSettings": [
                    {"navigatorItemId": {"guid": guid}, "viewSettings": {**settings, **extra}}
                    for guid in identifiers
                ]
            },
        )

    try:
        answer = send({"graphicOverrideCombination": NO_OVERRIDES})
    except ArchicadError:
        return send({})
    results = answer.get("executionResults") if isinstance(answer, dict) else None
    refused = isinstance(results, list) and any(
        isinstance(one, dict) and ("error" in one or one.get("success") is False) for one in results
    )
    return send({}) if refused else answer


def _pin_view(
    connection: ArchicadConnection,
    views: Sequence[str],
    scale: float,
    zoom: tuple[float, float, float, float] | None,
) -> None:
    """Put the study's scale and extent on the views, so the drawings match.

    Without the scale the Drawing inherits whatever the storey happens to be
    saved at -- 1:100 on the reference project, where the study asks for 1:200
    -- and the report's "placed 6 drawings at 1:200" is a sentence about
    something that did not happen.

    Without the extent it inherits the storey's saved zoom, which is wherever
    somebody last left the screen. On a fresh copy of the reference project
    that was the whole site: the drawings came out more than eight times the
    page and the sheet pass had to reduce them to 11.7% to fit, which it said
    was the wrong scale for the sheet and was right. The other sheets pin an
    extent already; this is the same fix, in the path that missed it.

    Not fatal. A clone follows its Project Map source and a project could
    refuse this; a sheet at the wrong scale still beats no sheet, and the
    fitting pass measures what is actually there either way.
    """
    if not views:
        return
    settings: dict[str, Any] = {"drawingScale": int(scale)}
    if zoom is not None:
        x_min, y_min, x_max, y_max = zoom
        settings["zoom"] = {"xMin": x_min, "yMin": y_min, "xMax": x_max, "yMax": y_max}
        settings["saveZoom"] = True
        # A clone comes with "ignore saved zoom" on, and with it on the zoom
        # above is saved and never used: the drawing is the whole storey,
        # out to the last line of the site context, and on the sample
        # project the sheet pass shrank five plans to a row of specks along
        # a line 300 m long (D242).
        settings["ignoreSavedZoom"] = False
    try:
        set_plain_view_settings(connection, views, settings)
    except ArchicadError:
        return


def view_extents(
    connection: ArchicadConnection, views: Sequence[str]
) -> dict[str, tuple[float, float]]:
    """Each view's saved zoom, as the width and height it covers in metres.

    This is how a drawing's size on the sheet is known *before* it exists.
    Measuring the placed drawing would be better and is not possible: a layout
    created in this session cannot be read back from -- ``GetDetailsOfElements``
    answers with a per-element error even after ``ChangeWindow`` reports
    success -- the same materialisation limit that stops a freshly created
    worksheet being activated. Anything that needs the real bounds has to wait
    for a later session, and a sheet cannot.
    """
    if not views:
        return {}
    response = connection.run_tapir(
        "GetViewSettings",
        {"navigatorItemIds": [{"navigatorItemId": {"guid": guid}} for guid in views]},
    )
    rows = response.get("viewSettings") if isinstance(response, dict) else None
    if not isinstance(rows, list) or len(rows) != len(views):
        return {}

    extents: dict[str, tuple[float, float]] = {}
    for guid, row in zip(views, rows, strict=True):
        zoom = (row or {}).get("zoom") if isinstance(row, dict) else None
        if not isinstance(zoom, dict):
            continue
        try:
            width = float(zoom["xMax"]) - float(zoom["xMin"])
            height = float(zoom["yMax"]) - float(zoom["yMin"])
        except (KeyError, TypeError, ValueError):
            continue
        if width > 0 and height > 0:
            extents[guid] = (width, height)
    return extents


#: Layout coordinates are in **metres**, while ``GetLayoutSettings`` reports
#: the page size in millimetres. Mixing the two put a drawing meant for
#: x = 200 mm at x = 200 m -- a quarter of a kilometre off a sheet 0.841 m
#: wide, which is exactly how far the first sheets landed.
MM_PER_M = 1000.0


@dataclass(frozen=True)
class Tiling:
    """An arrangement of equal drawings on a sheet, and what it cost to fit."""

    positions: list[tuple[float, float]]
    """Drawing centres, in metres, reading left to right and top to bottom."""

    columns: int
    rows: int

    fit: float = 1.0
    """What the drawings must be multiplied by to fit the page, at most 1.

    Below 1 the arrangement is of drawings *this much smaller* than the ones
    measured, and the caller has to shrink them before the positions mean
    anything. Above-1 is never returned: a drawing that fits is left alone
    rather than blown up to fill the paper.
    """

    @property
    def fits(self) -> bool:
        return self.fit >= 1.0


def tile_positions(
    sheet: LayoutSheet,
    count: int,
    tile_m: tuple[float, float],
    gap_m: float = 0.012,
) -> Tiling:
    """Arrange ``count`` drawings of a known size on a page, in **metres**.

    ``sheet`` is taken in millimetres because that is how Archicad reports it,
    and converted once, here. Everything that comes back is in metres, which
    is the unit a Drawing's position is given in.

    Two failures are behind the shape of this. The first version divided the
    *page* into as many cells as there were drawings, so six storey plans on
    an A1 got cells 280 mm wide and the second row ran off the bottom. The
    version after it sized the grid from the drawings, which is right, but
    chose the number of columns from the page **width alone** -- so six band
    diagrams 197 mm tall were laid out in a single column 1,254 mm long on a
    594 mm page, and four of the six were off the paper.

    So every arrangement from one column to one row is considered, and each is
    asked the same two questions: does the block fit, and how much of the page
    does it waste. What fits and wastes least wins; a block shaped like the
    page beats a long strip of the same area. Nothing fits, the closest does,
    and ``fit`` says how much the drawings have to shrink -- which is a real
    answer for a 3D view, whose drawing came out 1,429 mm wide on an A1 and
    could not be tiled at any spacing.
    """
    if count <= 0:
        return Tiling([], 0, 0)
    left_mm, _, wide_mm, high_mm = sheet.usable
    # Up from the bottom margin, as a layout's y runs. The top margin stood
    # here, which is the same number only on a page whose two margins match:
    # with the title block along the foot of the master taken into the bottom
    # margin, the plans were dealt over it (the promo sample, 17 December 2026).
    x0, y0 = left_mm / MM_PER_M, sheet.bottom_mm / MM_PER_M
    usable_w, usable_h = wide_mm / MM_PER_M, high_mm / MM_PER_M
    width, height = max(tile_m[0], 1e-6) + gap_m, max(tile_m[1], 1e-6) + gap_m

    page_shape = usable_w / usable_h if usable_h > 0 else 1.0
    # Fit first, then the fewest wasted cells, then the block that sits on the
    # page most like the page itself. Rounded, so that two arrangements within
    # a thousandth of each other are settled by the cells they waste and not
    # by floating-point noise.
    ranked = sorted(
        (
            (
                -round(min(1.0, usable_w / (columns * width), usable_h / (rows * height)), 3),
                columns * rows - count,
                abs(math.log((columns * width) / (rows * height) / page_shape)),
                columns,
            )
            for columns, rows in (
                (columns, -(-count // columns)) for columns in range(1, count + 1)
            )
        )
    )
    columns = ranked[0][3]
    rows = -(-count // columns)
    fit = min(1.0, usable_w / (columns * width), usable_h / (rows * height))
    block_w, block_h = columns * width * fit, rows * height * fit

    # The block is centred, so a page with room to spare does not leave the
    # drawings bunched into a corner with the title block empty beside them.
    left = x0 + max(0.0, (usable_w - block_w) / 2.0)
    top = y0 + max(0.0, (usable_h - block_h) / 2.0)

    return Tiling(
        positions=[
            (
                left + (index % columns + 0.5) * width * fit,
                # Rows read downward from the top of the block.
                top + block_h - (index // columns + 0.5) * height * fit,
            )
            for index in range(count)
        ],
        columns=columns,
        rows=rows,
        fit=fit,
    )


def sheet_positions(
    sheet: LayoutSheet,
    count: int,
    tile_m: tuple[float, float],
    gap_m: float = 0.012,
) -> list[tuple[float, float]]:
    """``tile_positions``, for the callers that only want the centres."""
    return tile_positions(sheet, count, tile_m, gap_m).positions


def clone_into_view_folder(
    connection: ArchicadConnection,
    sources: Sequence[str],
    folder: str | None = None,
    parent: str | None = None,
) -> Any:
    """``CloneProjectMapItemToViewMap`` of these Project Map items, into a
    folder of this tool's own in the View Map. The raw answer.

    Never to the View Map root (D201). A clone made there brings its source's
    ancestry with it, and for a worksheet or a storey that ancestry is the
    project itself: Archicad makes a new set named for the project at the
    top of the View Map and the whole map that was there goes inside it, one
    level down. Darlinghurst, 7 December 2026, had four ``DARLINGHURST`` sets
    each inside the last, one per worksheet a run had cloned, with the
    office's own views at the bottom. ``CreateViewsInViewMap`` met the same
    thing with storeys and was given a folder for it; this is that, for the
    clones. ``folder`` defaults to the run's group folder,
    ``<prefix> Solar Analysis``, made if it is not there, inside ``parent``
    when there is one (D221).

    An add-on whose Tapir predates the field refuses ``parentNavigatorItemId``
    outright; it is asked again without, which is the old behaviour.
    """
    # views imports this module, so it is reached for here, not at the top.
    from sun_study.archicad.views import ensure_view_folder

    home = ensure_view_folder(connection, folder or naming.named(naming.GROUP_WORD), parent=parent)
    try:
        return connection.run_tapir(
            "CloneProjectMapItemToViewMap",
            {
                "viewsData": [
                    {"navigatorItemId": {"guid": source}, "parentNavigatorItemId": {"guid": home}}
                    for source in sources
                ]
            },
        )
    except CommandFailedError as error:
        if "parentNavigatorItemId" not in str(error):
            raise
    return connection.run_tapir(
        "CloneProjectMapItemToViewMap",
        {"viewsData": [{"navigatorItemId": {"guid": source}} for source in sources]},
    )


def _clone_to_view_map(connection: ArchicadConnection, items: Sequence[NavigatorItem]) -> list[str]:
    """A View Map clone per storey, because a Drawing is placed from a View.

    Clones rather than independent views: a clone follows its Project Map
    source, so a storey renamed later stays consistent with the sheet.
    """
    response = clone_into_view_folder(connection, [item.identifier for item in items])
    cloned = _check_each(response, "navigatorItems", "CloneProjectMapItemToViewMap")
    identifiers = [str((entry.get("navigatorItemId") or {}).get("guid", "")) for entry in cloned]
    if len(identifiers) != len(items) or not all(identifiers):
        raise ArchicadError(
            f"CloneProjectMapItemToViewMap returned {len(identifiers)} views for "
            f"{len(items)} storeys; the lists must be parallel."
        )
    return identifiers


def _create_layout(connection: ArchicadConnection, name: str, master: NavigatorItem) -> str:
    """A new Layout of this name on this master.

    Callers look for an existing one first and reuse it, because
    ``CreateLayout`` will happily make a second sheet of the same name and the
    Layout Book then carries two of everything -- one current, one from the
    last run, indistinguishable in the navigator.
    """
    response = connection.run_tapir(
        "CreateLayout",
        {
            "layoutsData": [
                {
                    "layoutName": name,
                    "masterNavigatorItemId": {"guid": master.identifier},
                }
            ]
        },
    )
    databases = _check_each(response, "databases", "CreateLayout")
    first = databases[0] if databases else {}
    identifier = (first.get("databaseId") or {}).get("guid")
    if not identifier:
        raise ArchicadError(f"CreateLayout returned no database id: {response!r}")
    return str(identifier)


#: How a subset is written in full: the subsets it is in, outermost first,
#: then its own name -- ``STATE SIGNIFICANT DEVELOPMENT APPLICATION > SHADOW
#: DIAGRAMS``. A name alone is not an address: one project's book has a
#: ``UNIT TYPES`` under the DA and another under Marketing (D202).
SUBSET_PATH = " > "

#: Where in their subset the sheets go when no sheet is named to follow: at
#: the end, after everything the subset already holds.
AT_END = "end"

#: Before everything the subset already holds.
AT_START = "start"


@dataclass(frozen=True)
class BookEntry:
    """One item of the Layout Book, and where it sits."""

    identifier: str
    name: str
    kind: str
    """``SubSetItem``, ``LayoutItem``, ``BookItem`` and so on."""

    number: str
    """The ID the Layout Book shows -- ``SSDA 401`` -- which for a sheet in a
    numbered subset is worked out from where it sits."""

    parent: str
    """The navigator id of the item it is in."""

    path: tuple[str, ...]
    """The subsets it is in, outermost first; a subset's own name last."""

    @property
    def label(self) -> str:
        """A sheet as it is offered and reported: ``SSDA 401: SUN EYE VIEW DIAGRAMS``."""
        return f"{self.number.strip()}: {self.name}" if self.number.strip() else self.name

    @property
    def where(self) -> str:
        """A subset written out in full."""
        return SUBSET_PATH.join(self.path)


def book_entries(root: dict[str, Any]) -> list[BookEntry]:
    """Every item of a Layout Book tree, depth first, in the book's own order.

    The root and the book itself are walked through and not counted in a
    path: every subset is under the one book, and its name is the project's,
    not a place anybody files a sheet.
    """
    found: list[BookEntry] = []

    def walk(node: dict[str, Any], parent: str, path: tuple[str, ...], depth: int) -> None:
        if depth > 32:
            return
        identifier = str((node.get("navigatorItemId") or {}).get("guid") or "")
        kind = str(node.get("type", ""))
        name = str(node.get("name", ""))
        here = (*path, name.strip()) if kind == "SubSetItem" else path
        if identifier:
            found.append(
                BookEntry(
                    identifier=identifier,
                    name=name,
                    kind=kind,
                    number=str(node.get("uiId") or ""),
                    parent=parent,
                    path=here,
                )
            )
        for wrapper in node.get("children") or []:
            child = wrapper.get("navigatorItem") if isinstance(wrapper, dict) else None
            if isinstance(child, dict):
                walk(child, identifier, here, depth + 1)

    walk(root, "", (), 0)
    return found


def subset_paths(entries: Sequence[BookEntry]) -> tuple[str, ...]:
    """Every subset written out in full, in the book's own order, once each."""
    return tuple(
        dict.fromkeys(entry.where for entry in entries if entry.kind == "SubSetItem" and entry.path)
    )


def subset_sheets(entries: Sequence[BookEntry], where: str) -> tuple[str, ...]:
    """The sheets directly in one subset, in order, as they are offered."""
    subset, _ = find_subset(entries, where)
    if subset is None:
        return ()
    return tuple(
        entry.label
        for entry in entries
        if entry.parent == subset.identifier and entry.kind == "LayoutItem"
    )


def _plain(text: str) -> str:
    """A name with its case and spacing left out, for comparing."""
    return " ".join(text.split()).casefold()


def _steps(where: str) -> tuple[str, ...]:
    return tuple(_plain(step) for step in where.split(SUBSET_PATH.strip()) if step.strip())


def subset_matches(paths: Sequence[str], wanted: str) -> list[int]:
    """Which of these subsets ``wanted`` names, by their places in ``paths``.

    ``wanted`` is a subset written out in full, or the end of one -- down to
    the subset's own name alone. Written out in full it is the subsets of
    exactly that path; otherwise every subset whose path ends so. Case and
    spacing are not read: ``WATERPROOFING PLANS `` has a trailing space in one
    office's book, and nobody types it.
    """
    asked = _steps(wanted)
    if not asked:
        return []
    steps = [_steps(where) for where in paths]
    whole = [index for index, these in enumerate(steps) if these == asked]
    return whole or [index for index, these in enumerate(steps) if these[-len(asked) :] == asked]


def find_subset(
    entries: Sequence[BookEntry], wanted: str
) -> tuple[BookEntry | None, tuple[str, ...]]:
    """The subset ``wanted`` names, or ``None`` and every subset it might mean.

    Found by :func:`subset_matches`, and only when one subset answers. A name
    two subsets share answers with both, for the run to say so: filing a
    sheet into whichever came first is how an issued set gets a stranger in
    it.
    """
    subsets = [entry for entry in entries if entry.kind == "SubSetItem" and entry.path]
    hits = subset_matches([entry.where for entry in subsets], wanted)
    if len(hits) == 1:
        return subsets[hits[0]], ()
    return None, tuple(subsets[index].where for index in hits)


def _anchor(children: Sequence[BookEntry], after: str) -> tuple[str | None, str, bool]:
    """What the first sheet is moved in after, said in words, and whether
    ``after`` was found.

    ``None`` is the start of the subset. ``after`` is :data:`AT_END`,
    :data:`AT_START`, or a sheet of the subset's by its label, its ID or its
    name -- the name only when one sheet there has it. One that is not there
    puts the sheets at the end, and the run says so.
    """
    asked = _plain(after)
    last = children[-1].identifier if children else None
    if asked in ("", AT_END):
        return last, "at the end", True
    if asked == AT_START:
        return None, "at the start", True
    sheets = [entry for entry in children if entry.kind == "LayoutItem"]
    for spelling in ("label", "number", "name"):
        hits = [entry for entry in sheets if _plain(getattr(entry, spelling)) == asked]
        if len(hits) == 1:
            return hits[0].identifier, f"after {hits[0].label}", True
    return last, "at the end", False


@dataclass(frozen=True)
class Filing:
    """What filing the sheets into a subset did."""

    subset: str
    moved: tuple[str, ...]
    already: tuple[str, ...]
    """Sheets that were in the subset already -- a rerun, and nothing to do."""

    missing: tuple[str, ...]
    """Sheets the Layout Book does not hold. Named rather than counted."""

    no_such_subset: bool = False

    flag: str = "--layout-subset"
    """The option the caller took the subset's name from, so the advice
    names the flag that command has: ``shadow-plans`` says ``--subset``."""

    ambiguous: tuple[str, ...] = ()
    """Every subset the name could mean, when it could mean more than one."""

    place: str = ""
    """Where in the subset the moved sheets went, in words."""

    numbers: tuple[str, ...] = ()
    """The IDs the moved sheets have now, read back off the book."""

    after_missing: str = ""
    """The sheet they were to follow, when the subset has no such sheet."""

    out_of_place: bool = False
    """Archicad filed them in the subset and somewhere else in it than asked."""

    @property
    def refused(self) -> bool:
        """Nothing was filed, because the subset could not be told."""
        return self.no_such_subset or bool(self.ambiguous)

    def describe(self) -> str:
        if self.ambiguous:
            return (
                f"  {len(self.ambiguous)} subsets are called {self.subset!r} -- "
                + "; ".join(repr(where) for where in self.ambiguous)
                + f" -- so the sheets were left at the book root. Name the one with "
                f"{self.flag} and its full path."
            )
        if self.no_such_subset:
            return (
                f"  no subset called {self.subset!r} in the Layout Book, so the "
                f"sheets were left at the book root. Make the subset, or name an "
                f"existing one with {self.flag}."
            )
        done = len(self.moved) + len(self.already)
        if not done:
            return f"  nothing to file under {self.subset!r}"
        said = f"  filed {done} sheet(s) under {self.subset!r}"
        if self.moved and self.place:
            said += f", {self.place}"
        if self.numbers:
            said += f" (now {', '.join(self.numbers)})"
        if self.already:
            said += f"; {len(self.already)} already there and left where they are"
        if self.missing:
            said += f"; not in the Layout Book: {', '.join(self.missing)}"
        if self.after_missing:
            said += (
                f". WARNING: no one sheet in the subset is {self.after_missing!r} -- "
                f"none is, or several are -- so they went at the end; name it by its ID"
            )
        if self.out_of_place:
            said += (
                ". WARNING: Archicad put them elsewhere in the subset than asked; "
                "check their order and numbers"
            )
        return said


def _book(connection: ArchicadConnection) -> dict[str, Any] | None:
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "LayoutBook"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    return root if isinstance(root, dict) else None


def remove_stale_layouts(
    connection: ArchicadConnection, stem: str, keep: Collection[str]
) -> list[str]:
    """Delete the tool's layouts under ``stem`` that this run is not remaking.

    A layout *can* be deleted, unlike a view, and a sheet whose name no
    longer matches its drawings -- the ``(1 of 2)`` a split run made, once
    the set is on one sheet -- is worse than none: it stays in the Layout
    Book beside the current ones, looking equally current. Returns the names
    of what went, for the run to say.
    """
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "LayoutBook"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        return []
    wanted = set(keep)
    stale = [
        item
        for item in _walk(root)
        if item.kind == "LayoutItem" and item.name.startswith(stem) and item.name not in wanted
    ]
    if not stale:
        return []
    connection.run_tapir(
        "DeleteNavigatorItems",
        {"navigatorItemIds": [{"navigatorItemId": {"guid": item.identifier}} for item in stale]},
    )
    return [item.name for item in stale]


def file_under_subset(
    connection: ArchicadConnection,
    names: Sequence[str],
    subset: str,
    *,
    flag: str = "--layout-subset",
    after: str = AT_END,
) -> Filing:
    """Move these Layouts into a subset of the Layout Book, at a place in it.

    Two commands, because the obvious one does not work. ``CreateLayout``
    accepts a ``parentNavigatorItemId`` -- the schema takes it without
    complaint and answers with a database id -- and puts the sheet at the book
    root regardless. Measured: the layout came back under ``SAMPLE``, not
    under the subset asked for. ``MoveNavigatorItem`` does the job, taking
    ``navigatorItemIdToMove`` and ``parentNavigatorItemId``, so a sheet is made
    first and filed second.

    ``subset`` is found by :func:`find_subset`: written out in full, or by the
    end of its path as long as only one subset ends so. ``after`` is where in
    it: :data:`AT_END`, :data:`AT_START`, or after one of its sheets, by its
    label, ID or name. The sheets go in in the order given, each after the one
    before, so a run's sheets stand together and in order. The end is the
    default because in a numbered subset a sheet's number is its place, and
    ``MoveNavigatorItem`` without a neighbour puts the sheet first: every
    sheet already issued from the subset would be renumbered by one more
    (D202). A sheet already in the subset -- a rerun -- is left where it is.

    Verified by reading the book back rather than by the ``{"success": true}``
    each move answers with, which is the same reason every other write in this
    package is read back. The read also gives the sheets' new numbers.

    A subset that is not there is reported, not created: the Layout Book is the
    practice's own structure, and inventing a subset in it is a bigger decision
    than a sun study gets to make on its own. Nor is a name two subsets share
    guessed between.
    """
    wanted = list(dict.fromkeys(names))
    if not wanted:
        return Filing(subset=subset, moved=(), already=(), missing=(), flag=flag)

    root = _book(connection)
    if root is None:
        raise ArchicadError("The Layout Book would not answer; cannot file the sheets.")
    before = book_entries(root)

    target, could_be = find_subset(before, subset)
    if target is None:
        return Filing(
            subset=subset,
            moved=(),
            already=(),
            missing=tuple(wanted),
            no_such_subset=not could_be,
            ambiguous=could_be,
            flag=flag,
        )

    # A name the book holds twice is the copy already in the subset, a rerun;
    # failing that the last, as it always was.
    sheets: dict[str, BookEntry] = {}
    for entry in before:
        if entry.kind != "LayoutItem" or entry.name not in wanted:
            continue
        held = sheets.get(entry.name)
        if held is None or held.parent != target.identifier:
            sheets[entry.name] = entry
    missing = tuple(name for name in wanted if name not in sheets)
    already = tuple(
        name for name in wanted if name in sheets and sheets[name].parent == target.identifier
    )
    moving = [sheets[name] for name in wanted if name in sheets and name not in already]
    leaving = {entry.identifier for entry in moving}
    children = [
        entry
        for entry in before
        if entry.parent == target.identifier and entry.identifier not in leaving
    ]
    first, place, found = _anchor(children, after)

    previous = first
    for entry in moving:
        parameters: dict[str, Any] = {
            "navigatorItemIdToMove": {"guid": entry.identifier},
            "parentNavigatorItemId": {"guid": target.identifier},
        }
        if previous is not None:
            parameters["previousNavigatorItemId"] = {"guid": previous}
        connection.run_tapir("MoveNavigatorItem", parameters)
        previous = entry.identifier

    after_root = _book(connection)
    now = {entry.identifier: entry for entry in (book_entries(after_root) if after_root else [])}
    stuck = [
        entry.name
        for entry in moving
        if entry.identifier not in now or now[entry.identifier].parent != target.identifier
    ]
    if stuck:
        raise ArchicadError(
            f"{len(stuck)} sheet(s) would not move into {target.where!r}: {', '.join(stuck)}. "
            f"MoveNavigatorItem reported success and the Layout Book still holds "
            f"them elsewhere."
        )
    order = [key for key, entry in now.items() if entry.parent == target.identifier]
    start = order.index(first) + 1 if first in order else 0
    in_order = order[start : start + len(moving)] == [entry.identifier for entry in moving]
    return Filing(
        subset=target.where,
        moved=tuple(entry.name for entry in moving),
        already=already,
        missing=missing,
        flag=flag,
        place=place if moving else "",
        numbers=tuple(
            now[entry.identifier].number for entry in moving if now[entry.identifier].number.strip()
        ),
        after_missing="" if found or not moving else after,
        out_of_place=bool(moving) and not in_order,
    )


def _layout_named(connection: ArchicadConnection, name: str) -> str | None:
    """The database of an existing Layout with this name, if there is one."""
    try:
        response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "LayoutBook"})
    except ArchicadError:
        return None
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        return None

    found: list[dict[str, Any]] = []

    def walk(node: dict[str, Any]) -> None:
        if str(node.get("name", "")) == name and str(node.get("type", "")) == "LayoutItem":
            found.append(node)
        for wrapper in node.get("children") or []:
            child = (wrapper or {}).get("navigatorItem") if isinstance(wrapper, dict) else None
            walk(child if isinstance(child, dict) else wrapper)

    walk(root.get("rootItem", root))
    if not found:
        return None
    try:
        answer = connection.run_tapir(
            "GetDatabaseIdFromNavigatorItemId",
            {"navigatorItemIds": [{"navigatorItemId": found[0]["navigatorItemId"]}]},
        )
    except ArchicadError:
        return None
    databases = answer.get("databases") if isinstance(answer, dict) else None
    if not isinstance(databases, list) or not databases:
        return None
    identifier = (databases[0].get("databaseId") or {}).get("guid")
    return str(identifier) if identifier else None


def _create_drawings(connection: ArchicadConnection, drawings: list[dict[str, Any]]) -> Any:
    """``CreateDrawings``, and any drawing it refused asked for again on its own.

    On a Teamwork project (Darlinghurst, Archicad 26, 7 December 2026) a
    request placing several drawings of 3D Documents came back with every
    item refused as ``APIERR_BADPARS`` and nothing on the sheet, four times
    in a row, while the same drawings asked for one to a request were placed
    every time, about 25 s each. Why the batch is refused is not known; the
    payload was the same either way. So a refused item is asked for once
    more by itself, and only what is still refused after that is reported.
    An item that was placed is never asked for again, so a sheet does not
    get a drawing twice.
    """
    response = _create_drawings_once(connection, drawings)
    items = response.get("elements") if isinstance(response, dict) else None
    if len(drawings) < 2 or not isinstance(items, list) or len(items) != len(drawings):
        return response
    refused = [index for index, item in enumerate(items) if _refused(item)]
    if not refused:
        return response
    answered = list(items)
    for index in refused:
        again = _create_drawings_once(connection, [drawings[index]])
        alone = again.get("elements") if isinstance(again, dict) else None
        if isinstance(alone, list) and len(alone) == 1:
            answered[index] = alone[0]
    return {**response, "elements": answered}


def _refused(item: Any) -> bool:
    """Whether one slot of a per-item answer is an error."""
    return isinstance(item, dict) and "error" in item


def _create_drawings_once(connection: ArchicadConnection, drawings: list[dict[str, Any]]) -> Any:
    """``CreateDrawings``, every drawing asked for at ``DRAWING_ANGLE``.

    An add-on built before 21 October 2026 closes the item to fields it does
    not list, and refuses ``angle`` outright -- before creating anything -- so
    it is asked again without, and its drawings are straightened after the
    save as they always were.
    """
    try:
        return connection.run_tapir(
            "CreateDrawings",
            {"drawingsData": [{**drawing, "angle": DRAWING_ANGLE} for drawing in drawings]},
        )
    except CommandFailedError as error:
        if "angle" not in str(error):
            raise
    return connection.run_tapir("CreateDrawings", {"drawingsData": drawings})


def update_drawings(connection: ArchicadConnection, database_id: str) -> str | None:
    """Have Archicad redraw every Drawing on a sheet now. ``None``, or why not.

    A Drawing of a 3D Document is not redrawn when the document's settings
    change, and opening the layout does not do it either: measured on the
    sample project (D142), a stacked sheet kept showing its documents as the
    run before had set them until ``UpdateDrawings`` was asked for. Best
    effort, since Tapir's command needs Archicad 27: a sheet that cannot be
    refreshed is still the right sheet the first time it is made, and a rerun
    says so instead of failing.
    """
    placed = _drawings_by_name(connection, database_id)
    if not placed:
        return None
    try:
        connection.run_tapir(
            "UpdateDrawings",
            {"elements": [{"elementId": drawing["elementId"]} for drawing in placed.values()]},
        )
    except ArchicadError as error:
        return (
            f"the drawings could not be redrawn ({error}); a sheet an earlier run made "
            f"shows that run's documents until each drawing is updated by hand"
        )
    return None


def one_title_per_pile(
    connection: ArchicadConnection,
    database_id: str,
    piles: Sequence[Sequence[tuple[str, str]]],
) -> str | None:
    """Only the top drawing of each pile keeps its title. ``None``, or why not.

    ``piles`` is a sheet's cells as ``place_stacks_on_sheets`` takes them,
    ``(navigator id, drawing name)`` bottom to top. Every drawing of a stacked
    cell sits on the same frame, so each one's title landed on the same spot
    and the names printed over each other (D148). The drawings under the top
    one are given no title -- a title library part index of 0, which is how
    Graphisoft's own example removes one -- and are left out of the sheet's
    drawing numbering, so the titles that remain count 1, 2, 3 across the
    sheet. A top drawing with no title, one that was under another on an
    earlier run, is given the title the others wore. Best effort, like
    ``update_drawings``: overlapping titles are untidy, not wrong.
    """
    placed = _drawings_with_details(connection, database_id)
    stacked = [[placed[name] for _, name in pile if name in placed] for pile in piles]
    titles = [
        index
        for pile in stacked
        for _, details in pile
        if isinstance(index := details.get("titleLibraryPartIndex"), int) and index > 0
    ]
    worn = titles[0] if titles else None
    changes: list[dict[str, Any]] = []
    for pile in stacked:
        for position, (element, details) in enumerate(pile):
            index = details.get("titleLibraryPartIndex")
            has_title = isinstance(index, int) and index > 0
            if position == len(pile) - 1:
                if not has_title and worn is not None:
                    wanted: dict[str, Any] = {"titleLibraryPartIndex": worn, "isInNumbering": True}
                else:
                    continue
            elif has_title or details.get("isInNumbering"):
                wanted = {"titleLibraryPartIndex": 0, "isInNumbering": False}
            else:
                continue
            changes.append(
                {"elementId": element["elementId"], "details": {"typeSpecificDetails": wanted}}
            )
    if not changes:
        return None
    try:
        response = connection.run_tapir("SetDetailsOfElements", {"elementsWithDetails": changes})
    except ArchicadError as error:
        return f"the drawings' titles could not be set ({error}); each cell shows every title"
    results = response.get("executionResults") if isinstance(response, dict) else None
    refused = [
        one for one in results or [] if isinstance(one, dict) and one.get("success") is False
    ]
    if refused:
        return (
            f"{len(refused)} of the drawings' titles could not be set; "
            f"those cells show more than one"
        )
    return None


def _drawings_by_name(connection: ArchicadConnection, database_id: str) -> dict[str, Any]:
    """The Drawings already on a sheet, keyed by the name they were given."""
    return {
        name: element
        for name, (element, _) in _drawings_with_details(connection, database_id).items()
    }


def _drawings_with_details(
    connection: ArchicadConnection, database_id: str
) -> dict[str, tuple[Any, dict[str, Any]]]:
    """The Drawings on a sheet with what Tapir reads of each, keyed by name."""
    activate(connection, database_id, "Layout")
    found = connection.run_tapir("GetElementsByType", {"elementType": "Drawing"})
    elements = found.get("elements") if isinstance(found, dict) else None
    if not isinstance(elements, list) or not elements:
        return {}
    try:
        response = connection.run_tapir("GetDetailsOfElements", {"elements": elements})
    except ArchicadError:
        return {}
    rows = response.get("detailsOfElements") if isinstance(response, dict) else None
    if not isinstance(rows, list) or len(rows) != len(elements):
        return {}
    out: dict[str, tuple[Any, dict[str, Any]]] = {}
    for element, row in zip(elements, rows, strict=True):
        details = (row or {}).get("details") if isinstance(row, dict) else None
        if isinstance(details, dict) and details.get("customName"):
            out[str(details["customName"])] = (element, details)
    return out


def _check_each(response: Any, key: str, command: str) -> list[dict[str, Any]]:
    """The per-item results, with any per-item error raised.

    These commands report failures inside a successful response, one slot per
    input -- the same shape ``draw._create`` guards against. A sheet missing
    one storey silently is worse than no sheet: the missing plan reads as a
    storey with no apartments.
    """
    items = response.get(key) if isinstance(response, dict) else None
    if not isinstance(items, list):
        raise ArchicadError(f"{command} returned no {key}: {response!r}")
    for entry in items:
        if isinstance(entry, dict) and "error" in entry:
            error = entry["error"] or {}
            raise ArchicadError(
                f"{command} failed for one item: "
                f"{error.get('message', 'no message')} (code {error.get('code')})"
            )
    return [entry for entry in items if isinstance(entry, dict)]
