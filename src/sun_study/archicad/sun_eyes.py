"""Sun eye views: the 3D window aimed along the sun, one view per hour.

The office's solar penetration diagram is made by hand like this: aim the 3D
window along the sun for one hour, save a view, make a 3D Document from it,
repeat for every hour from 9am to 3pm, then place the documents on a layout.
Aimed by hand, the views are a few tenths of a degree off; aimed here they are
exact, and the sun on each is Archicad's own, computed from the date.

Two halves, and both are needed. The **projection** is the add-on's: Tapir has
no command for it, which is the whole reason ``archicad-addon/`` exists. Every
other setting on the view -- layers, the yellow-glazing override, the
renovation filter, the 3D style, the scale -- is Tapir's ``SetViewSettings``,
exactly as for the shadow diagrams.

Which frame the bearing is in
-----------------------------
A sun bearing is a *true* bearing. Archicad's 3D window works in the
*project's* frame, which on the reference project is turned 41 degrees. The
add-on takes the project-frame bearing, so the turn is made here, once, from
the north angle the project itself reports. Getting this wrong does not fail:
it draws a complete, plausible diagram of the building lit from the wrong
side. ``docs/addon.md`` records the measurement that settled the convention.

What a view and a document keep
-------------------------------
Measured on a live Archicad 26: a view saved from the aimed 3D window carries
its own projection and its own sun date, and a 3D Document made with
``CreateDocumentFrom3D`` carries the projection it was made with. So seven
views made in a row are seven hours, not seven copies of the last one.

Neither can be deleted or re-aimed through the API. A view or document that
already exists under a run's name is kept as it is and reported, which is
what makes a second run safe: it fills gaps rather than piling up copies.
"""

from __future__ import annotations

import collections
import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from sun_study.archicad import naming
from sun_study.archicad.clock import sun_date
from sun_study.archicad.connection import ArchicadConnection, ArchicadError
from sun_study.archicad.layout import (
    MM_PER_M,
    LayoutReport,
    LayoutSheet,
    _drawings_by_name,
    layout_from_views,
    layout_sheet,
    remove_stale_layouts,
)
from sun_study.archicad.read import GeoLocation, layer_names, zones
from sun_study.archicad.series import database_of
from sun_study.archicad.sheeting import (
    DEFAULT_SHEET_MODE,
    cells_for,
    sheet_chunks,
    sheet_title,
)
from sun_study.archicad.views import (
    ModelSource,
    StoreyView,
    _by_name_under,
    _check,
    ensure_layer_combination,
    ensure_view_folder,
    three_d_sources,
    views_for_sources,
)
from sun_study.core.solar import solar_position

__all__ = [
    "DEFAULT_SHEETS",
    "DOCUMENT_SCALE",
    "TITLE_BLOCK_MM",
    "SunEye",
    "SunEyeSettings",
    "aim",
    "drawn_at",
    "make_sun_eye_documents",
    "make_sun_eye_sheets",
    "make_sun_eye_views",
    "mend_document_filters",
    "place_on_sheets",
    "place_stacks_on_sheets",
    "planned_renovation_filter",
    "sheet_cells_for",
    "sheet_groups",
    "sheet_positions_for",
    "show_every_storey",
    "sun_eye_layer_combination",
    "sun_eyes",
]

#: The scale the office's own sun view 3D Documents carry. A view of the 3D
#: window is at 1:1 and means nothing on a sheet; a document is a drawing.
#: 1:200 was tried on the way, when the drawings were still 59 mm stamps and
#: the scale looked like the reason; with each clipped to its cell the
#: practice asked for 1:500 back, which shows the street around the building.
DOCUMENT_SCALE = 500.0

#: How close to straight overhead the add-on counts as overhead, as the sine
#: of the altitude's complement: ``OVERHEAD_TOLERANCE`` in its Projection.cpp,
#: which ``drawn_at`` has to agree with to the letter.
OVERHEAD_TOLERANCE = 1.7e-4

#: How the hours are dealt onto sheets. Two puts 9am to noon on one and the
#: afternoon on the next, which reads as a morning and an afternoon; the
#: other modes are ``sheeting``'s.
DEFAULT_SHEETS = DEFAULT_SHEET_MODE

#: Between a drawing's clip frame and the edge of its cell, in millimetres.
#: Room for the drawing title Archicad puts under each.
CELL_GAP_MM = 20.0

#: The strip down the right of the practice's masters that the title block
#: occupies. Archicad reports a layout's margins and nothing about its master,
#: so a drawing tiled to the page edge runs under the title block; measured
#: 115 mm clears it on the `DA` masters with a margin (D187).
TITLE_BLOCK_MM = 115.0

#: The name a run gives its things, after the tool's prefix.
WORD = "Sun View"
#: The folder and the sheets: the views as a set.
SET_WORD = "Sun Views"


@dataclass(frozen=True)
class SunEye:
    """Where the sun is at one instant, in both frames."""

    when: dt.datetime
    """Timezone-aware local time."""

    true_bearing_deg: float
    """Clockwise from true north: what an architect reads off a site plan."""

    project_bearing_deg: float
    """Clockwise from the project's +Y axis: what the add-on takes."""

    altitude_deg: float

    clock_minutes: int | None = None
    """Archicad's clock -- the project location's time zone, in minutes east
    of Greenwich -- or ``None`` for an add-on that cannot report it (D135)."""

    @property
    def label(self) -> str:
        """``21 Jun 09:00`` -- the instant, as a human names it."""
        return self.when.strftime("%d %b %H:%M").lstrip("0")

    @property
    def stamp(self) -> str:
        """``0900`` -- the instant, as a reference ID can carry it."""
        return self.when.strftime("%H%M")

    def sun_for_archicad(self) -> dict[str, Any]:
        """The date the add-on hands Archicad to compute its own sun from.

        A date rather than angles, on purpose: Archicad then works the sun out
        from the project's own georeferencing, and a disagreement with this
        tool's astronomy becomes visible on the drawing instead of being
        hidden by writing our answer into both sides. The hour is in
        Archicad's own clock where the add-on can say what that is (D135).
        """
        return sun_date(self.when, self.clock_minutes)


def sun_eyes(
    geo: GeoLocation,
    *,
    date: dt.date,
    hours: Sequence[int | dt.time],
    timezone: str,
    clock_minutes: int | None = None,
) -> list[SunEye]:
    """The sun at each whole hour, in the project's frame as well as true.

    Hours when the sun is below the horizon are left out rather than drawn:
    a sun eye view from under the ground is not a diagram of anything.
    ``clock_minutes`` is Archicad's clock, carried onto every eye for the
    date it hands over (``clock.read_archicad_clock``, D135).
    """
    zone = ZoneInfo(timezone)
    times = [
        dt.datetime.combine(date, hour if isinstance(hour, dt.time) else dt.time(hour), tzinfo=zone)
        for hour in hours
    ]
    if not times:
        return []
    position = solar_position(times, geo.latitude_deg, geo.longitude_deg)

    # Archicad reports north as the angle of its +Y axis; a bearing is
    # measured from that axis. Same arithmetic as the shadow drawings' frame
    # turn, kept in one line so the two cannot drift apart.
    project_plus_y = (270.0 + math.degrees(geo.north_radians)) % 360.0

    found: list[SunEye] = []
    for when, bearing, altitude in zip(
        times, position.azimuth_deg, position.elevation_deg, strict=True
    ):
        if altitude <= 0.0:
            continue
        found.append(
            SunEye(
                when=when,
                true_bearing_deg=float(bearing) % 360.0,
                project_bearing_deg=(float(bearing) - project_plus_y) % 360.0,
                altitude_deg=float(altitude),
                clock_minutes=clock_minutes,
            )
        )
    return found


@dataclass(frozen=True)
class SunEyeSettings:
    """What a sun eye view is pinned to, beyond its projection.

    Read off the office's own Solar Penetration Diagrams and corrected by the
    practice. The override is the one that paints the glazing; the filter is
    the project's planned state; the layer combination hides the zones, which
    are bodies in 3D and would otherwise sit inside the glazing the diagram is
    meant to show through.
    """

    layer_combination: str
    graphic_override: str = ""
    """None by default (D156): the office's was "Sun Eye Views"."""
    renovation_filter_guid: str | None = None
    model_view_options: str | None = None
    pen_set: str | None = None
    d3_style: str | None = "OpenGL Shading with Contours with Shadows"
    document_scale: float = DOCUMENT_SCALE

    def for_view(self, *, of_document: bool) -> dict[str, Any]:
        """Tapir's ``viewSettings`` for a view of the 3D window or of a document.

        A 3D style belongs to a view of the 3D window and not to a document,
        which has its own drawing settings; the office's documents carry none
        and Tapir would refuse one.
        """
        settings: dict[str, Any] = {
            "layerCombination": self.layer_combination,
            "rotation": 0,
            "structureDisplay": "EntireStructure",
        }
        if self.graphic_override:
            settings["graphicOverrideCombination"] = self.graphic_override
        if self.renovation_filter_guid:
            settings["renovationFilterGuid"] = {"guid": self.renovation_filter_guid}
        if self.model_view_options:
            settings["modelViewOptions"] = self.model_view_options
        if self.pen_set:
            settings["penSetName"] = self.pen_set
        if of_document:
            settings["drawingScale"] = int(self.document_scale)
        else:
            settings["drawingScale"] = 1
            if self.d3_style:
                settings["d3styleName"] = self.d3_style
        return settings


def sun_eye_layer_combination(
    connection: ArchicadConnection,
    *,
    base: str,
    name: str | None = None,
) -> tuple[str, list[str]]:
    """``base`` with every layer that carries a zone hidden.

    Measured from the zones rather than listed by name: on the reference
    project thirteen layers carry zones, and only four of them are called
    ``Zone``. Returns the combination's name and the layers it hid.
    """
    names = layer_names(connection)
    counted = collections.Counter(
        names.get(zone.layer_index, "")
        for zone in zones(connection)
        if zone.layer_index is not None
    )
    hidden = sorted(layer for layer in counted if layer)
    combination = ensure_layer_combination(
        connection, name or naming.named(SET_WORD), show=[], hide=hidden, base=base
    )
    return combination, hidden


def planned_renovation_filter(connection: ArchicadConnection) -> str | None:
    """The renovation filter most of the project's views carry.

    Tapir can carry a filter's GUID onto a view but cannot name one, so the
    planned state is found by looking at what the project already shows: on
    the reference project 749 of 1,043 views share one filter, and it is the
    one the office's own solar penetration documents use. ``None`` when the
    View Map is empty.
    """
    counted: collections.Counter[str] = collections.Counter()
    for entry in _view_settings(connection):
        guid = ((entry or {}).get("renovationFilterGuid") or {}).get("guid")
        if guid:
            counted[str(guid)] += 1
    return counted.most_common(1)[0][0] if counted else None


def overrides_in_views(connection: ArchicadConnection) -> tuple[str, ...]:
    """Every graphic override combination the project's saved views use.

    The fallback for an add-on without ``GetGraphicOverrideCombinations``:
    Tapir can read a view's override by name and cannot list the project's,
    so the views are where the names are found. An override no view uses is
    missed, which is why the add-on's list is preferred.
    """
    names = {
        str((entry or {}).get("graphicOverrideCombination") or "").strip()
        for entry in _view_settings(connection)
    }
    return tuple(sorted(name for name in names if name))


def _view_settings(connection: ArchicadConnection) -> list[dict[str, Any]]:
    """Tapir's settings for every view in the View Map, in chunks."""
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "PublicViewMap"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        return []

    identifiers: list[dict[str, Any]] = []

    def walk(node: dict[str, Any], depth: int = 0) -> None:
        if depth > 32:
            return
        if node.get("type") not in (None, "FolderItem") and node.get("navigatorItemId"):
            identifiers.append(node["navigatorItemId"])
        for wrapper in node.get("children") or []:
            child = (wrapper or {}).get("navigatorItem") if isinstance(wrapper, dict) else None
            walk(child if isinstance(child, dict) else wrapper, depth + 1)

    walk(root.get("rootItem", root))

    found: list[dict[str, Any]] = []
    for start in range(0, len(identifiers), 200):
        chunk = identifiers[start : start + 200]
        settings = connection.run_tapir(
            "GetViewSettings", {"navigatorItemIds": [{"navigatorItemId": i} for i in chunk]}
        )
        for entry in settings.get("viewSettings", []) if isinstance(settings, dict) else []:
            if isinstance(entry, dict):
                found.append(entry)
    return found


def drawn_at(
    bearing_deg: float, altitude_deg: float, point: tuple[float, float, float]
) -> tuple[float, float]:
    """Where a model point lands on a sun view's drawing, in model metres (D241).

    The add-on aims every view by a matrix of its own with no translation
    (``Projection.cpp``): the drawing's x runs along the view's right, its y
    along its up, and the project origin is the drawing's origin. The right
    is the world's up crossed with the eye -- the unit vector from the model
    toward the camera at ``bearing_deg`` in the project frame and
    ``altitude_deg`` -- and the up is the eye crossed with the right, so for
    a bearing b and an altitude a::

        right = (-cos b, sin b, 0)
        up    = (-sin a sin b, -sin a cos b, cos a)

    Straight overhead the bearing fixes nothing and the add-on puts north at
    the top: right is +x, up is +y.
    """
    bearing = math.radians(bearing_deg)
    altitude = math.radians(altitude_deg)
    x, y, z = point
    if abs(math.sin(altitude)) > 1.0 - OVERHEAD_TOLERANCE:
        return x, (y if altitude > 0 else -y)
    right = -math.cos(bearing) * x + math.sin(bearing) * y
    up = (
        -math.sin(altitude) * (math.sin(bearing) * x + math.cos(bearing) * y)
        + math.cos(altitude) * z
    )
    return right, up


def aim(connection: ArchicadConnection, eye: SunEye) -> None:
    """Point the 3D window along the sun, and set its sun to the same instant."""
    response = connection.run_loriini(
        "SetProjection",
        {
            "viewAzimuth": eye.project_bearing_deg,
            "viewAltitude": eye.altitude_deg,
            "sun": eye.sun_for_archicad(),
        },
    )
    if not isinstance(response, dict) or not response.get("success"):
        raise ArchicadError(f"SetProjection for {eye.label} answered {response!r}")


def show_every_storey(connection: ArchicadConnection) -> str:
    """Take the storey filter off the 3D window. Returns what to say, or "".

    A saved 3D view keeps the filter it was made under, so a window filtered
    to one storey bakes half a model into every sun view and says nothing
    about it. That bites here in particular: the context model is homed on the
    storey nearest level zero, while the building stands on the ground storey
    and the ones above, so a single-storey filter can never show both.

    Nothing in Tapir reaches the "Filter Elements in 3D" dialog --
    ``SetViewSettings`` carries the layer combination, the renovation filter,
    the 3D style and the pen set, and no storey range -- so this is the
    add-on's own command. An add-on built before it simply does not have it,
    and the run goes on with whatever the project is set to rather than
    stopping: the views are still made, and were made that way until now.
    """
    try:
        answer = connection.run_loriini("Set3DFilter", {"allStories": True})
    except ArchicadError as error:
        if "not have the registered" not in str(error):
            raise
        return (
            "the installed Loriini add-on has no Set3DFilter, so the 3D window keeps "
            "whatever storey filter the project is set to; a view filtered to one "
            "storey carries half the model"
        )
    if isinstance(answer, dict) and answer.get("allStories"):
        return ""
    return f"the 3D storey filter would not come off: {answer!r}"


def mend_document_filters(connection: ArchicadConnection) -> tuple[int, int, str]:
    """Take the storey filter off the 3D Documents this tool has made.

    Returns ``(mended, looked at, what to say)``.

    Setting the window is not enough. ``API_DocumentFrom3DType`` carries an
    ``API_3DFilterAndCutSettings`` of its own -- the first field of the struct
    -- so a document made while the window was filtered to storeys 1..10 goes
    on converting those ten for ever, however the window is set afterwards.

    And it cannot be remade: a 3D Document can be neither re-aimed nor deleted
    through the API, so a run that finds one keeps it. Measured on the Bondi
    file, 15 September 2026 -- ``DeleteNavigatorItems`` reports success and all
    twenty-one are still there. Changing each in place is the only mend there
    is short of a person deleting them by hand.
    """
    documents = [
        source
        for source in three_d_sources(connection)
        if source.kind == "DocumentFrom3DItem" and source.name.startswith(f"{naming.prefix()} ")
    ]
    if not documents:
        return 0, 0, ""
    mended = 0
    for source in documents:
        database_id = database_of(connection, source.identifier)
        if not database_id:
            continue
        try:
            answer = connection.run_loriini(
                "Set3DFilter", {"allStories": True, "databaseId": {"guid": database_id}}
            )
        except ArchicadError as error:
            if "not have the registered" not in str(error):
                raise
            return (
                0,
                len(documents),
                (
                    "the installed Loriini add-on has no Set3DFilter, so the documents already "
                    "in the project keep the storey filter they were made under"
                ),
            )
        if isinstance(answer, dict) and answer.get("allStories"):
            mended += 1
    if mended == len(documents):
        return mended, len(documents), ""
    return (
        mended,
        len(documents),
        f"{len(documents) - mended} of {len(documents)} documents kept their storey filter",
    )


def _view_name(eye: SunEye, *, of_document: bool) -> str:
    kind = f"{WORD} Document" if of_document else WORD
    return naming.named(f"{kind} {eye.label}")


def make_sun_eye_views(
    connection: ArchicadConnection,
    eyes: Sequence[SunEye],
    *,
    settings: SunEyeSettings,
    folder: str | None = None,
    skipped: list[tuple[str, str]] | None = None,
) -> list[tuple[SunEye, StoreyView, bool]]:
    """One view of the 3D window per instant, aimed and pinned.

    Aim, then save, one instant at a time: the view takes the projection the
    window has at the moment it is made. Returns each view with whether it was
    already there, because an existing view keeps the aim it was saved with.

    An instant Archicad refuses is left out and the rest are made (D224):
    given ``skipped``, each one left out is added to it with the reason.
    """
    if not eyes:
        return []
    home = folder or naming.named(SET_WORD)
    live = next((s for s in three_d_sources(connection) if s.kind == "AxonometryItem"), None)
    if live is None:
        raise ArchicadError("The Project Map has no 3D window item to save a view of.")

    already = _by_name_under(connection, "PublicViewMap", home)
    parent = ensure_view_folder(connection, home)

    made: list[tuple[SunEye, StoreyView, bool]] = []
    for eye in eyes:
        name = _view_name(eye, of_document=False)
        reused = name in already
        if not reused:
            try:
                aim(connection, eye)
                response = connection.run_tapir(
                    "CreateViewsInViewMap",
                    {
                        "viewsData": [
                            {
                                "navigatorItemId": {"guid": live.identifier},
                                "name": name,
                                "parentNavigatorItemId": {"guid": parent},
                            }
                        ]
                    },
                )
                created = _check(response, "CreateViewsInViewMap")
                identifier = str((created[0].get("navigatorItemId") or {}).get("guid", ""))
                if not identifier:
                    raise ArchicadError(f"CreateViewsInViewMap returned no id for {name!r}")
            except ArchicadError as error:
                if skipped is None:
                    raise
                skipped.append((eye.label, str(error)))
                continue
            already[name] = identifier
        made.append((eye, StoreyView(0, name, already[name]), reused))
    if not made:
        return made

    _check(
        connection.run_tapir(
            "SetViewSettings",
            {
                "navigatorItemIdsWithViewSettings": [
                    {
                        "navigatorItemId": {"guid": view.navigator_id},
                        "viewSettings": settings.for_view(of_document=False),
                    }
                    for _, view, _ in made
                ]
            },
        ),
        "SetViewSettings",
    )
    return made


def make_sun_eye_documents(
    connection: ArchicadConnection,
    eyes: Sequence[SunEye],
    *,
    settings: SunEyeSettings,
    folder: str | None = None,
    skipped: list[tuple[str, str]] | None = None,
) -> list[tuple[SunEye, StoreyView, bool]]:
    """One 3D Document per instant, each with its own projection, and a view of each.

    The document is what goes on a sheet: a drawing with its own settings,
    at a scale, rather than the live window. A document that already exists
    under the run's name is kept, since nothing can re-aim or delete it.

    An instant Archicad refuses is left out and the rest are made (D224):
    given ``skipped``, each one left out is added to it with the reason.
    """
    if not eyes:
        return []
    home = folder or naming.named(f"{WORD} Documents")
    existing = {s.name: s for s in three_d_sources(connection) if s.kind == "DocumentFrom3DItem"}

    # A document fills its surfaces with one pen's colour, which no override
    # shows through: with one asked for, each surface takes its own.
    painted: dict[str, Any] = (
        {"uncutSurfaces": {"fill": True, "fillType": "materialNotShaded"}}
        if settings.graphic_override
        else {}
    )
    sources: list[tuple[ModelSource, str]] = []
    reused: list[bool] = []
    kept: list[SunEye] = []
    for eye in eyes:
        name = naming.named(f"{WORD} {eye.label}")
        if name in existing:
            try:
                if painted:
                    connection.run_loriini(
                        "SetDocumentFrom3D",
                        {
                            "databaseId": {
                                "guid": database_of(connection, existing[name].identifier)
                            },
                            **painted,
                        },
                    )
            except ArchicadError as error:
                if skipped is None:
                    raise
                skipped.append((eye.label, str(error)))
                continue
            sources.append((existing[name], _view_name(eye, of_document=True)))
            reused.append(True)
            kept.append(eye)
            continue
        try:
            response = connection.run_loriini(
                "CreateDocumentFrom3D",
                {
                    "name": name,
                    "referenceId": f"SE{eye.stamp}",
                    "viewAzimuth": eye.project_bearing_deg,
                    "viewAltitude": eye.altitude_deg,
                    "sun": eye.sun_for_archicad(),
                    **painted,
                },
            )
            identifier = (
                str(((response or {}).get("databaseId") or {}).get("guid", ""))
                if isinstance(response, dict)
                else ""
            )
            if not identifier:
                raise ArchicadError(f"CreateDocumentFrom3D for {eye.label} answered {response!r}")
            item = _document_item(connection, name)
        except ArchicadError as error:
            if skipped is None:
                raise
            skipped.append((eye.label, str(error)))
            continue
        reused.append(False)
        kept.append(eye)
        sources.append((item, _view_name(eye, of_document=True)))
    if not sources:
        return []

    views = views_for_sources(
        connection,
        sources,
        combination=settings.layer_combination,
        folder=home,
        drawing_scale=settings.document_scale,
    )
    _check(
        connection.run_tapir(
            "SetViewSettings",
            {
                "navigatorItemIdsWithViewSettings": [
                    {
                        "navigatorItemId": {"guid": view.navigator_id},
                        "viewSettings": settings.for_view(of_document=True),
                    }
                    for view in views
                ]
            },
        ),
        "SetViewSettings",
    )
    return list(zip(kept, views, reused, strict=True))


def sheet_groups(
    made: Sequence[tuple[SunEye, StoreyView, bool]],
    *,
    sheets: str = DEFAULT_SHEETS,
    stem: str | None = None,
) -> list[tuple[str, list[tuple[str, str]]]]:
    """The documents dealt onto sheets, each sheet named by the hours on it.

    ``(layout name, [(navigator id, drawing name), ...])`` per sheet, in the
    shape ``layout_from_views`` takes. Seven documents in two is a morning
    sheet and an afternoon sheet -- ``09:00-12:00`` and ``13:00-15:00`` --
    rather than seven stamps on one; one sheet keeps the plain name; a
    sheet each is named for its hour.
    """
    stem = stem or naming.named(SET_WORD)
    chunks = sheet_chunks(len(made), sheets)
    groups: list[tuple[str, list[tuple[str, str]]]] = []
    for start, stop in chunks:
        chunk = made[start:stop]
        labels = [f"{eye.when:%H:%M}" for eye, _, _ in chunk]
        name = stem if len(chunks) == 1 else f"{stem} {sheet_title(labels)}"
        groups.append((name, [(view.navigator_id, view.name) for _, view, _ in chunk]))
    return groups


def sheet_cells_for(
    sheet: LayoutSheet,
    count: int,
    *,
    title_block_mm: float = TITLE_BLOCK_MM,
    gap_mm: float = CELL_GAP_MM,
    aspect: float | None = None,
) -> list[tuple[float, float, float, float]]:
    """Equal cells on the page, as ``(xMin, yMin, xMax, yMax)`` in metres.

    The page less the title block strip is cut into equal cells, as many
    across as lets what they hold be drawn largest, fewest wasted cells after
    that. ``aspect`` is the width over the height of what the cells will
    hold; without it, it is taken as square. Four drawings are two by two,
    not three and one; three plans of a square site are two by two with one
    cell empty, not three tall strips that hold it at half the size (D143);
    and seven sun eye views on an A1 are three by three, seven in two cells
    empty, not seven strips across (D200). Wasted cells first -- the rule
    before D200 when no shape was given -- made every prime count a row of
    strips, since only one row or one column wastes nothing. Layout
    coordinates run upward from the bottom-left corner, so the first cell is
    put at the top by counting down from the page height rather than up from
    zero. Each cell is shrunk by ``gap_mm`` on every side, which is where the
    drawing's title goes.
    """
    if count <= 0:
        return []
    left, _, width, height = sheet.usable
    width = max(width - title_block_mm, 1.0)
    shape = aspect or 1.0

    def fit(columns: int) -> tuple[float, int]:
        rows = -(-count // columns)
        held = min((width / columns) / shape, height / rows)
        return (-round(held, 1), columns * rows - count)

    columns = min(range(1, count + 1), key=fit)
    rows = -(-count // columns)
    cell_w, cell_h = width / columns, height / rows
    cells: list[tuple[float, float, float, float]] = []
    for index in range(count):
        x0 = left + (index % columns) * cell_w
        y1 = sheet.bottom_mm + height - (index // columns) * cell_h
        cells.append(
            (
                (x0 + gap_mm) / MM_PER_M,
                (y1 - cell_h + gap_mm) / MM_PER_M,
                (x0 + cell_w - gap_mm) / MM_PER_M,
                (y1 - gap_mm) / MM_PER_M,
            )
        )
    return cells


def sheet_positions_for(
    sheet: LayoutSheet, count: int, *, title_block_mm: float = TITLE_BLOCK_MM
) -> list[tuple[float, float]]:
    """The centres of ``sheet_cells_for``, in metres."""
    cells = sheet_cells_for(sheet, count, title_block_mm=title_block_mm, gap_mm=0.0)
    return [((x0 + x1) / 2.0, (y0 + y1) / 2.0) for x0, y0, x1, y1 in cells]


def arrange_drawings(
    connection: ArchicadConnection,
    layout_database_id: str,
    placements: Sequence[tuple[str, tuple[float, float, float, float]]],
    *,
    stack: bool = False,
    transparent: Sequence[bool] | None = None,
    offset: tuple[float, float] = (0.0, 0.0),
    pen_table_index: int | None = None,
    offsets: Sequence[tuple[float, float]] | None = None,
) -> int:
    """Put each drawing's origin at the centre of a cell and clip it to the cell.

    ``placements`` is ``(drawing element guid, (xMin, yMin, xMax, yMax))`` in
    metres on the layout. Returns how many the add-on arranged. ``stack``
    has the add-on bring them to the front in the order given as well, so a
    cell that holds two reads bottom to top; sent only when asked, since an
    add-on built before it refuses a field it does not know. ``transparent``
    is a flag per placement for the drawing's own transparent background --
    every drawing above the lowest of a stacked cell (D142) -- sent only when
    given, for the same reason. ``offset`` moves every drawing's origin off
    its cell's centre, in layout metres, so a window of the plan that is not
    around the model origin is what sits in the middle of the cell (D143);
    the clip stays the cell. ``pen_table_index`` prints every drawing in that
    pen table, since a drawing of a 3D Document otherwise prints in the
    model's active one whatever its view pins (D143); sent only when given.
    ``offsets``, one per placement, moves each drawing further still: a sun
    view's point of interest lands somewhere else on every hour's (D241).

    The origin rather than the centre of the content, and a clip rather than a
    free frame, because of what a drawing of a 3D Document is: the whole site
    model, projected. Freed, it swamps the sheet; its origin is the projected
    model origin, which on a site modelled around it is the building. The
    placeholder frame Tapir leaves is centred there too, only 59 mm wide --
    "almost there, just expand it", as the practice put it.
    """
    if not placements:
        return 0
    if transparent is not None and len(transparent) != len(placements):
        raise ValueError(f"{len(transparent)} transparency flags for {len(placements)} drawings")
    if offsets is not None and len(offsets) != len(placements):
        raise ValueError(f"{len(offsets)} offsets for {len(placements)} drawings")
    dx, dy = offset
    own = list(offsets) if offsets is not None else [(0.0, 0.0)] * len(placements)
    drawings: list[dict[str, Any]] = [
        {
            "guid": guid,
            "x": (x0 + x1) / 2.0 + dx + ox,
            "y": (y0 + y1) / 2.0 + dy + oy,
            "frame": {"xMin": x0, "yMin": y0, "xMax": x1, "yMax": y1},
        }
        for (guid, (x0, y0, x1, y1)), (ox, oy) in zip(placements, own, strict=True)
    ]
    if transparent is not None:
        for drawing, clear in zip(drawings, transparent, strict=True):
            drawing["transparentBackground"] = bool(clear)
    if pen_table_index is not None:
        for drawing in drawings:
            drawing["penTableIndex"] = int(pen_table_index)
    asked: dict[str, Any] = {
        "layoutDatabaseId": {"guid": layout_database_id},
        "drawings": drawings,
        "anchor": "origin",
        "frameRelativeToOrigin": False,
        "autoUpdate": True,
    }
    # Imported here: plan_sheet lays its cells out with this module's own.
    from sun_study.archicad.plan_sheet import all_on_top

    if stack and not all_on_top(connection, [str(one["guid"]) for one in drawings]):
        asked["stack"] = True
    response = connection.run_loriini("ArrangeDrawings", asked)
    if not isinstance(response, dict) or not response.get("success"):
        raise ArchicadError(f"ArrangeDrawings answered {response!r}")
    failures = response.get("failures") or []
    if failures:
        raise ArchicadError(
            f"ArrangeDrawings could not change {len(failures)} drawings: {failures}"
        )
    return int(response.get("arranged", 0))


def make_sun_eye_sheets(
    connection: ArchicadConnection,
    made: Sequence[tuple[SunEye, StoreyView, bool]],
    *,
    scale: float,
    sheets: str = DEFAULT_SHEETS,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    centre: tuple[float, float, float] | None = None,
) -> tuple[list[LayoutReport], list[str]]:
    """The documents on sheets, and any earlier sun eye sheet removed.

    A layout *can* be deleted, unlike a view, and a sheet whose name no longer
    matches its hours -- the single sheet a first run made, say -- is worse
    than none: it stays in the Layout Book beside the current ones, looking
    equally current. So every sun eye sheet not about to be remade is removed
    first, and the names of those removed are returned for the run to say.

    Placing is Tapir's and arranging is the add-on's. ``CreateDrawings`` puts
    each drawing down clipped to a placeholder frame and anchored by a corner,
    and Tapir can change nothing about it afterwards; ``ArrangeDrawings`` then
    frees the frame, anchors each by its centre and puts it at the centre of
    its cell. Without the add-on the sheet is still made, and said to be the
    rough one.

    ``centre`` is the model point each cell is centred on -- the site's,
    in project metres. A drawing's origin is the project origin projected,
    which is the building only on a site modelled around it; on one
    georeferenced away from it (the promo sample's building is 450 m off)
    the cells showed the neighbours by the origin and no building at all.
    Each drawing is moved by that point as its own view projects it
    (``drawn_at``), since every hour looks from a different side (D241).
    ``None`` keeps the origin in the middle, as before.
    """
    groups = sheet_groups(made, sheets=sheets)
    offsets: dict[str, tuple[float, float]] = {}
    if centre is not None:
        for eye, view, _ in made:
            across, up = drawn_at(eye.project_bearing_deg, eye.altitude_deg, centre)
            offsets[view.name] = (-across / scale, -up / scale)
    cells = cells_for(sheet_chunks(len(made), sheets))
    wanted = {name for name, _ in groups}
    stem = naming.named(SET_WORD)

    removed = remove_stale_layouts(connection, stem, wanted)
    reports = place_on_sheets(
        connection,
        groups,
        cells=cells,
        scale=scale,
        master_layout=master_layout,
        title_block_mm=title_block_mm,
        offsets=offsets,
    )
    return reports, removed


def place_on_sheets(
    connection: ArchicadConnection,
    groups: Sequence[tuple[str, Sequence[tuple[str, str]]]],
    *,
    cells: int,
    scale: float,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    offset: tuple[float, float] = (0.0, 0.0),
    aspect: float | None = None,
    offsets: Mapping[str, tuple[float, float]] | None = None,
) -> list[LayoutReport]:
    """Each group of document views onto its layout, one to a cell.

    ``groups`` is ``(layout name, [(navigator id, drawing name), ...])``, as
    ``sheet_groups`` deals them; ``cells`` is how many cells the fullest
    sheet has, so every sheet of a set shares one grid. Shared by the sun
    views and the shadow plans, which are both 3D Documents dealt by hour.
    ``offsets`` moves a drawing, by its name, further off its cell's centre
    than the shared ``offset``, in layout metres (D241).
    """
    reports: list[LayoutReport] = []
    for name, views in groups:
        report = layout_from_views(
            connection, list(views), layout_name=name, scale=scale, master_layout=master_layout
        )
        reports.append(report)
        if not report.database_id:
            continue
        sheet, _ = layout_sheet(connection, report.database_id)
        placed = _drawings_by_name(connection, report.database_id)
        # The grid of the fullest sheet, whatever this one holds: an afternoon
        # of three drawings sits in the morning's two-by-two with one cell
        # empty, not in a row of three at a different size.
        grid = sheet_cells_for(sheet, cells, title_block_mm=title_block_mm, aspect=aspect)[
            : len(views)
        ]
        placements = [
            (str(placed[drawing_name]["elementId"]["guid"]), cell)
            for (_, drawing_name), cell in zip(views, grid, strict=True)
            if drawing_name in placed
        ]
        own = (
            [
                (offsets or {}).get(drawing_name, (0.0, 0.0))
                for (_, drawing_name), _ in zip(views, grid, strict=True)
                if drawing_name in placed
            ]
            if offsets
            else None
        )
        arrange_drawings(connection, report.database_id, placements, offset=offset, offsets=own)
    return reports


def place_stacks_on_sheets(
    connection: ArchicadConnection,
    groups: Sequence[tuple[str, Sequence[Sequence[tuple[str, str]]]]],
    *,
    cells: int,
    scale: float,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    transparent_above_lowest: bool = False,
    offset: tuple[float, float] = (0.0, 0.0),
    pen_table_index: int | None = None,
    aspect: float | None = None,
) -> list[LayoutReport]:
    """Each group of piled views onto its layout, a pile to a cell.

    ``groups`` is ``(layout name, [[(navigator id, drawing name), ...] per
    cell])``, each cell's list bottom to top, as the stacked shadow plans deal
    them. Every drawing of a cell has its origin at the cell's centre and its
    frame clipped to the cell, as ``place_on_sheets`` does with one, and the
    add-on then brings them to the front in order, so the last of a pile lies
    over the rest. ``transparent_above_lowest`` gives every drawing but the
    lowest of each pile a transparent background; ``offset`` and
    ``pen_table_index`` are ``arrange_drawings``'s, ``aspect``
    ``sheet_cells_for``'s.
    """
    reports: list[LayoutReport] = []
    for name, piles in groups:
        flat = [view for pile in piles for view in pile]
        report = layout_from_views(
            connection,
            flat,
            layout_name=name,
            scale=scale,
            master_layout=master_layout,
            cells=max(cells, len(piles)),
        )
        reports.append(report)
        if not report.database_id:
            continue
        sheet, _ = layout_sheet(connection, report.database_id)
        placed = _drawings_by_name(connection, report.database_id)
        grid = sheet_cells_for(sheet, cells, title_block_mm=title_block_mm, aspect=aspect)[
            : len(piles)
        ]
        placements: list[tuple[str, tuple[float, float, float, float]]] = []
        clear: list[bool] = []
        for pile, cell in zip(piles, grid, strict=True):
            for position, (_, drawing_name) in enumerate(pile):
                if drawing_name in placed:
                    placements.append((str(placed[drawing_name]["elementId"]["guid"]), cell))
                    clear.append(position > 0)
        arrange_drawings(
            connection,
            report.database_id,
            placements,
            stack=True,
            transparent=clear if transparent_above_lowest else None,
            offset=offset,
            pen_table_index=pen_table_index,
        )
    return reports


def _document_item(connection: ArchicadConnection, name: str) -> ModelSource:
    """The Project Map item of a document just created, found by its name.

    The add-on answers with the database's own id and the navigator carries a
    different one, so the item is looked up rather than derived.
    """
    for source in three_d_sources(connection):
        if source.kind == "DocumentFrom3DItem" and source.name == name:
            return source
    raise ArchicadError(f"The 3D Document {name!r} was created but is not in the Project Map.")
