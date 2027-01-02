"""The context analysis, site analysis and development summary, drawn into
worksheets of the open project.

What the office's ``au-site-analysis`` generator prints to an A1 PDF, this
draws as native Archicad elements -- fills with the legend's own colours,
polylines and texts -- into a worksheet per sheet, at true ground scale in
the project's own coordinate frame, with a view of each at the sheet's scale
in the View Map. Everything lands on layers under the tool's prefix, so it
can be switched off or purged as a group, and a rerun clears the worksheet
before it draws.

Where the site lands
--------------------
A bundle is in longitude and latitude. The project has an origin and a north
angle -- ``GetGeoLocation`` -- so a point on the ground has one place in the
project frame: projected to the MGA grid, moved so the project origin's own
grid position is zero, then turned so true north sits where the project says
it does. The turn is the same one the sun eye views make in the other
direction (``docs/addon.md``); getting it wrong draws a plausible site facing
the wrong way, which is why ``Frame`` is tested against a hand-worked case.

A project whose location was never set -- a city preset, 11 km off -- would
put the site 11 km from the model. That is reported, and ``anchor="site"``
puts the site's centre at the project origin instead, which is the right
answer for a project that has nothing in it yet.

Why a worksheet, and what it costs
----------------------------------
The add-on's ``CreateWorksheet`` makes one and enters it in the same call, so
the run can draw into it; Tapir's own cannot (D33). ``CreateFills`` takes an
RGB directly, so the legend's colours arrive without pen matching (D82);
polylines and texts are Tapir's, and a text takes no layer, so each is moved
after it is made (D60). Nothing here is overlaid on the model: the worksheet
is a drawing of the neighbourhood, to be placed on a sheet or traced over.
"""

from __future__ import annotations

import base64
import math
import textwrap
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import Any

from sun_study import asking
from sun_study.archicad import naming
from sun_study.archicad.connection import ArchicadConnection, ArchicadError
from sun_study.archicad.draw import (
    Pen,
    _looks_like,
    active_pen_table_id,
    create_texts,
    ensure_layer,
    pen_table,
    place_texts,
    write_pen_table,
)
from sun_study.archicad.layout import (
    MM_PER_M,
    LayoutSheet,
    _create_layout,
    _drawings_by_name,
    _walk,
    choose_master,
    layout_from_views,
    layout_sheet,
    master_layouts,
)
from sun_study.archicad.read import GeoLocation
from sun_study.archicad.series import _worksheets, clear_database, database_of
from sun_study.archicad.sheets import ARCHICAD_LAYER_INDEX
from sun_study.archicad.sun_eyes import TITLE_BLOCK_MM
from sun_study.archicad.views import (
    ModelSource,
    StoreyView,
    ensure_layer_combination,
    views_for_sources,
)
from sun_study.site import curate, marks, sources, terrain
from sun_study.site import theme as themes
from sun_study.site.arcgis import rings_of
from sun_study.site.envelope import ADG_SEPARATION, Envelope
from sun_study.site.geo import (
    Point,
    convex_hull,
    lonlat_to_mercator,
    lonlat_to_mga,
    mercator_to_lonlat,
    mga_to_lonlat,
    mga_zone,
    point_in_ring,
    point_in_rings,
    polyline_length,
    ring_area,
    ring_centroid,
)
from sun_study.site.geocode import site_address_of
from sun_study.site.ground import Ground
from sun_study.site.imagery import toned
from sun_study.site.pipeline import (
    MAP_HEIGHT_MM,
    MAP_WIDTH_MM,
    ContextBundle,
    SiteBundle,
    SummaryBundle,
)
from sun_study.site.trees import ESTIMATED, NOMINAL, NOMINAL_CANOPY_M, Tree

__all__ = [
    "CONTEXT_WORD",
    "SITE_WORD",
    "SUMMARY_WORD",
    "Drawing",
    "Fit",
    "Frame",
    "LayoutReport",
    "Row",
    "WorksheetNotEnteredError",
    "WorksheetReport",
    "context_drawing",
    "draw_context",
    "draw_site",
    "draw_summary",
    "ensure_worksheet",
    "frame_for",
    "site_drawing",
    "summary_drawing",
    "summary_rows",
]

#: The words the three sheets are filed under, after the tool's prefix.
CONTEXT_WORD = "Context Analysis"
SITE_WORD = "Site Analysis"
SUMMARY_WORD = "Summary of Controls"

#: The View Map folder every sheet's view goes in.
FOLDER_WORD = "Site Analysis"

# Text heights, in millimetres on paper. A text keeps its paper size in any
# view, so these are what the sheet prints at whatever scale it is placed.
TITLE_MM = 3.0
LEGEND_MM = 3.0
STREET_MM = 3.0
LABEL_MM = 3.0
#: A stop or station roundel: radius, and the letter in it.
ROUNDEL_MM = 3.0
ROUNDEL_TEXT_MM = 3.0
#: The white double-headed band a street name sits in.
BAND_MM = 5.5
#: Spacing of the heritage hatch lines, on paper.
HATCH_MM = 2.5
#: Spacing of a category's texture lines, on paper: finer than the
#: heritage hatch, so a textured tint reads as a tone and not as stripes.
TEXTURE_MM = 2.0
#: How strongly a texture's ink is laid on its own ground on a paper sheet,
#: the rest of the way being the ground's tint. The generator draws it at 0.8
#: in a line a fifth of a millimetre wide, which a browser thins to a grey;
#: Archicad draws every line a full pixel, so the same ink read as stripes
#: over stripes (D233).
TEXTURE_STRENGTH = 0.4
#: And for a white building's hairline in its ground's ink.
ROOF_EDGE_STRENGTH = 0.6
#: The same for the faint cadastre: the generator's is the road ink at half.
LOT_STRENGTH = 0.5
#: A white road's border: the rule grey this strong, and how far outside the
#: white strip it runs, metres, so the strips of the roads it meets cut it.
ROAD_EDGE_STRENGTH = 0.85
ROAD_EDGE_OUT_M = 0.1
#: A category's own hatch, and a ground's dots: their pens, mm.
PATTERN_PEN_MM = 0.22
GROUND_DOT_MM = 0.5
#: A zone's outline where every zone is hatched in one ink, and a dotted
#: contour's pen, as the generator draws them, mm.
ZONE_EDGE_MM = 0.6
CONTOUR_DOT_MM = 0.7
#: A texture's lean as the angle of its lines in the drawing, from +x
#: anticlockwise: falling to the right (the generator's usual one, the
#: opposite way to the heritage hatch), rising, flat or upright (D227).
LEAN_DEG = {"fall": 135.0, "rise": 45.0, "flat": 0.0, "up": 90.0}
#: The 4x4 ordered (Bayer) dither: each cell's threshold, so a density of k
#: keeps about k of the cells, evenly spread (the generator's ``dither.ts``).
BAYER4 = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)
#: Round dots cover less of their cell than squares do: the dither keeps
#: more of them for the same weight.
DOT_DENSE = 1.15
#: The dotted line type's period on paper, as ``_line_fills`` draws it: a
#: field of dots in rows of it is spaced from this.
DOT_PERIOD_MM = 1.2
#: The shortest polyline Archicad is sent, in the database's own metres --
#: ground on a worksheet, paper on a layout. Archicad refuses one about a
#: tenth of a millimetre long, and one refusal costs the whole sheet (D225).
SHORTEST_LINE_M = 0.0005
#: The shortest hatch or texture stroke kept, on paper: a line that only
#: grazes a corner of an area is cut to a sliver nobody would see (D225).
SHORTEST_STROKE_MM = 0.2
#: The road reserve a street is drawn as on paper, by the register's function
#: hierarchy (1 a motorway, 6 a local street, 7 and beyond a lane), in metres.
RESERVE_M = {1: 30.0, 2: 24.0, 3: 20.0, 4: 16.0, 5: 12.0, 6: 10.0}
#: What a line of capitals takes per character, as a share of its height:
#: measured on the first layout legend (24 October 2026), where 41 capitals
#: at 3 mm ran 96 mm. The placer's 0.6 is a fair mean for mixed lettering;
#: a legend is all capitals and ran past the sheet's margin at it.
CAPS_WIDTH = 0.85
#: The climate marks' pen on paper, as the generator draws Heron's (PEN_W).
MARK_PEN_MM = 0.7
#: Canary's plain sun: its disc's radius and the weight of its line, mm.
CANARY_SUN_MM = 3.6
CANARY_SUN_LINE_MM = 1.0
#: A numbered place's disc on the map, and the key's smaller one, radius on
#: paper: the map's is the roundels' size, so every dot on the map is one size.
PLACE_MM = 3.4
KEY_MM = 2.9
#: The foot of the legend column the master's title block takes, on paper;
#: the key is cut to what is left above it.
LEGEND_FOOT_MM = 90.0
#: The legend column on a layout: its gap from the map field, on paper, and
#: the width the key is measured against (the title block's, less the gap).
LEGEND_GAP_MM = 8.0
#: The widest the legend is on a layout.
LEGEND_MOST_MM = 105.0
LEGEND_COLUMN_MM = 92.0
#: How far inside the map field a hole is cut, in metres on the ground.
HOLE_INSET_M = 0.3
#: How far a loop split off a pinched ring is parted from the vertex it shared.
PINCH_PART_M = 0.05
#: The prevailing winds the site sheet draws: the bearing each blows from, and its name.
WINDS = (
    (50.0, "NE SUMMER\nSEA BREEZE"),
    (150.0, "S & SE COOL\nSUMMER WIND"),
    (235.0, "W & SW\nWINTER WINDS"),
)
SMALL_MM = 3.0
#: The data credit under the map. Smaller than everything else on the sheet
#: on purpose: it is a statement of provenance, read once by whoever sends
#: the drawing out, and it must not compete with the drawing for a reader
#: who is looking at the buildings.
CREDIT_MM = 2.0
NEIGHBOUR_MM = 3.0
SUN_MM = 3.0

INK = "#111111"
SITE_RED = "#e30613"
DIMENSION_BLUE = "#2456c4"
WIND_BLUE = "#2f9fd6"
SUN_YELLOW = "#feefab"
CADASTRE_GREY = "#6f6f6f"
ROAD_GREY = "#8a8a8a"
#: The neighbouring buildings on the site sheet, filled so they read as masses.
BUILDING_GREY = "#d9d9d9"
#: The future context: what the controls would allow next door, drawn in a
#: colour nothing existing is drawn in.
FUTURE_MAGENTA = "#c2189a"
RAIL_BLACK = "#3b3b3b"
TRAM_PINK = "#d5006d"
BUS_BLUE = "#2f7fd6"
WALK_5 = "#e6007e"
WALK_10 = "#b5379b"
CONTOUR_BROWN = "#a07c3f"
NOISE_BLUE = "#3b4fd8"
TREE_GREEN = "#7dbb57"
TREE_EDGE = "#4e8c33"
TRUNK_GREEN = "#2f5e20"
HYDRANT_BLUE = "#1f78d1"
LAMP_YELLOW = "#f0c020"
POLE_GREY = "#333333"
PARKING_PLUM = "#9b5b6e"
DRIVEWAY_YELLOW = "#f5e400"
UTILITY = {"power": "#f2c200", "water": "#2f7fd6", "sewer": "#7db87d", "gas": "#e6007e"}


# -- the frame ---------------------------------------------------------------


@dataclass(frozen=True)
class Frame:
    """Longitude and latitude to the project's own coordinates, in metres."""

    zone: int
    """The MGA zone everything is projected in."""
    origin: Point
    """The grid easting and northing that lands at the project origin."""
    plus_y_bearing_deg: float
    """Compass bearing of the project's +Y axis, as ``GeoLocation`` gives it."""
    convergence_deg: float = 0.0
    """Grid convergence at the origin: the grid bearing of true north.

    MGA's grid north is not true north -- they differ by about a degree at
    Sydney, more further from the zone's central meridian. The project's north
    angle is a true bearing, because the sun is worked from it, so a grid
    vector is turned by the convergence as well as by the project's angle.
    Without this a survey on the grid and a sun study would face different
    ways by that degree.
    """

    def project(self, lon: float, lat: float) -> Point:
        east, north = lonlat_to_mga(lon, lat, self.zone)
        de, dn = east - self.origin[0], north - self.origin[1]
        turn = math.radians(self.plus_y_bearing_deg + self.convergence_deg)
        return (
            de * math.cos(turn) - dn * math.sin(turn),
            de * math.sin(turn) + dn * math.cos(turn),
        )

    def unproject(self, x: float, y: float) -> tuple[float, float]:
        """Longitude and latitude of a point given in the project frame."""
        turn = math.radians(self.plus_y_bearing_deg + self.convergence_deg)
        de = x * math.cos(turn) + y * math.sin(turn)
        dn = -x * math.sin(turn) + y * math.cos(turn)
        return mga_to_lonlat(self.origin[0] + de, self.origin[1] + dn, self.zone)

    def turned_and_moved(self, delta_deg: float, shift: Point) -> Frame:
        """The frame whose projection is this one's, turned by ``delta_deg``
        anticlockwise about the origin and then moved by ``shift`` metres."""
        turn = math.radians(self.plus_y_bearing_deg + self.convergence_deg + delta_deg)
        de = shift[0] * math.cos(turn) + shift[1] * math.sin(turn)
        dn = -shift[0] * math.sin(turn) + shift[1] * math.cos(turn)
        return Frame(
            self.zone,
            (self.origin[0] - de, self.origin[1] - dn),
            self.plus_y_bearing_deg + delta_deg,
            self.convergence_deg,
        )

    def direction(self, bearing_deg: float) -> Point:
        """A unit vector along a compass bearing, in the project frame."""
        turn = math.radians(bearing_deg - self.plus_y_bearing_deg)
        return (math.sin(turn), math.cos(turn))

    def ring(self, ring: Iterable[Point]) -> list[Point]:
        return [self.project(lon, lat) for lon, lat in ring]


#: How far a drawn boundary may turn the context away from the project's
#: north before the run says so. A boundary traced by hand is out by a
#: degree or so either way; a survey placed as delivered, north up, in a
#: project whose north is turned is out by the whole of that turn -- 15
#: degrees on the Parramatta project where a context came in north up
#: under a north of 105 (23 October 2026).
FIT_TURN_NOTICE_DEG = 2.0


@dataclass(frozen=True)
class Fit:
    """How the fetched site had to move to land on the boundary drawn in the file."""

    frame: Frame
    turn_deg: float
    """Anticlockwise, from the unfitted frame."""
    shift: Point
    """Metres, in the project frame, after the turn."""
    residual_m: float
    """Mean distance from the drawn boundary's corners to the fitted lot's edge."""
    drawn_points: int

    def describe(self) -> str:
        return (
            f"turned {self.turn_deg:+.2f} deg and moved ({self.shift[0]:+.1f}, "
            f"{self.shift[1]:+.1f}) m to sit on the {self.drawn_points} boundary points "
            f"drawn in the file; residual {self.residual_m:.2f} m"
        )

    def turned_from_north(self, source: str) -> str | None:
        """What to say when this fit turned the context away from the
        project's north, or ``None`` when the turn is a drawing's tolerance.

        The fit wins over the north by design -- the drawing is where the
        model was drawn -- but silently it reads as the north being ignored,
        and the usual cause is a survey nobody turned to the project's north.
        ``source`` says which drawing: ``"on 'Site Boundary'"``.
        """
        if abs(self.turn_deg) <= FIT_TURN_NOTICE_DEG:
            return None
        return (
            f"the boundary {source} turns the context {self.turn_deg:+.1f} deg from the "
            "project's north: the context follows that drawing, not the north. If it is a "
            "survey placed as delivered, north up, turn it to the project's north, or skip "
            "the fit (--fit-layer none; in the window, Drawn boundary: ignore it)."
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "zone": self.frame.zone,
            "origin": list(self.frame.origin),
            "plus_y_bearing_deg": self.frame.plus_y_bearing_deg,
            "convergence_deg": self.frame.convergence_deg,
            "turn_deg": self.turn_deg,
            "shift": list(self.shift),
            "residual_m": self.residual_m,
            "drawn_points": self.drawn_points,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Fit:
        return cls(
            frame=Frame(
                int(data["zone"]),
                (float(data["origin"][0]), float(data["origin"][1])),
                float(data["plus_y_bearing_deg"]),
                float(data.get("convergence_deg", 0.0)),
            ),
            turn_deg=float(data["turn_deg"]),
            shift=(float(data["shift"][0]), float(data["shift"][1])),
            residual_m=float(data["residual_m"]),
            drawn_points=int(data.get("drawn_points", 0)),
        )


def _edge_bearing(hull: Sequence[Point]) -> float:
    """Direction of the hull's longest side, in degrees, folded to [0, 180)."""
    best, angle = -1.0, 0.0
    for a, b in zip(hull, [*hull[1:], hull[0]], strict=True):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length > best:
            best, angle = length, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0
    return angle


def _turn_about_origin(points: Iterable[Point], degrees: float) -> list[Point]:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def _distance_to_ring(point: Point, ring: Sequence[Point]) -> float:
    best = math.inf
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx * dx + dy * dy
        t = (
            0.0
            if length2 == 0.0
            else max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length2))
        )
        best = min(best, math.hypot(a[0] + t * dx - point[0], a[1] + t * dy - point[1]))
    return best


def fit_frame(frame: Frame, site_rings: Sequence[Sequence[Point]], drawn: Sequence[Point]) -> Fit:
    """Turn and move ``frame`` so the site's fetched boundary lands on the
    boundary drawn in the file.

    Both boundaries are taken by their convex hulls -- the drawn one may be a
    handful of corner markers, a polyline, a fill, or all three -- and the
    turn is the difference of their longest sides, the shift the difference
    of their centroids after that turn. A site is not a circle: its longest
    side says which way it faces, whatever else was drawn.

    ``site_rings`` are in longitude and latitude; ``drawn`` in project metres.
    """
    ours = convex_hull(p for ring in site_rings for p in frame.ring(ring))
    theirs = convex_hull(drawn)
    if len(ours) < 3 or len(theirs) < 3:
        raise ValueError("a boundary fit needs three points on each side")
    delta = (_edge_bearing(theirs) - _edge_bearing(ours) + 90.0) % 180.0 - 90.0
    turned = _turn_about_origin(ours, delta)
    c_ours, c_theirs = ring_centroid(turned), ring_centroid(theirs)
    shift = (c_theirs[0] - c_ours[0], c_theirs[1] - c_ours[1])
    landed = [(x + shift[0], y + shift[1]) for x, y in turned]
    residual = sum(_distance_to_ring(p, landed) for p in theirs) / len(theirs)
    return Fit(
        frame=frame.turned_and_moved(delta, shift),
        turn_deg=delta,
        shift=shift,
        residual_m=residual,
        drawn_points=len(theirs),
    )


#: Where the project origin may be put on the site: its centre, or one of
#: its corners as the drawing reads them, bottom-left being south-west on a
#: north-up frame and the left end of the long boundary on a squared one.
ORIGIN_CHOICES: tuple[str, ...] = ("centre", "bottom-left", "bottom-right", "top-left", "top-right")


def placed_frame(
    frame: Frame,
    site_rings: Sequence[Sequence[Point]],
    *,
    square: bool = False,
    origin_at: str = "centre",
) -> Frame:
    """The site-anchored frame, turned and moved the way the office sets a
    site up: ``square`` turns it so the site's longest boundary runs along
    +X, and ``origin_at`` names the corner of the site that is the project
    origin, the centre being where ``frame_for`` already put it.

    Asked for on 8 October 2026: a model is drawn with its long frontage
    level on the screen and its origin on a corner of the site, not on an
    address's centroid, and the context should come in to match. The turn
    is the one the boundary fit makes (``fit_frame``), applied to the site's
    own convex hull; a corner is the hull's vertex furthest that way, taken
    after the turn so "bottom-left" means what the drawing shows.

    The project's north follows the turn: ``plus_y_bearing_deg`` is the
    bearing to write into Project Location, or the sun is wrong by the turn.
    """
    if origin_at not in ORIGIN_CHOICES:
        raise ValueError(f"origin_at must be one of {ORIGIN_CHOICES}, not {origin_at!r}")
    placed = frame
    hull = convex_hull(p for ring in site_rings for p in placed.ring(ring))
    if square and len(hull) >= 2:
        delta = -((_edge_bearing(hull) + 90.0) % 180.0 - 90.0)
        placed = placed.turned_and_moved(delta, (0.0, 0.0))
        hull = convex_hull(p for ring in site_rings for p in placed.ring(ring))
    if origin_at != "centre" and hull:
        furthest: dict[str, Callable[[Point], float]] = {
            "bottom-left": lambda p: p[0] + p[1],
            "bottom-right": lambda p: p[1] - p[0],
            "top-left": lambda p: p[0] - p[1],
            "top-right": lambda p: -p[0] - p[1],
        }
        corner = min(hull, key=furthest[origin_at])
        placed = placed.turned_and_moved(0.0, (-corner[0], -corner[1]))
    return placed


def frame_for(
    geo: GeoLocation | None,
    *,
    site_centre: tuple[float, float],
    anchor: str = "location",
    north: str = "true",
) -> Frame:
    """Where the site lands: on the project's own georeferencing, or at its origin.

    ``anchor="location"`` uses ``GetGeoLocation`` for both the origin and
    north. ``anchor="site"`` puts the site's centre at ``(0, 0)`` and keeps
    the project's north when it has one, north-up otherwise -- for a project
    that has nothing in it yet and no location set.

    ``north="true"`` takes the project's north angle as a true bearing, which
    is what Archicad means by it; ``north="grid"`` takes it as an MGA grid
    bearing, which is what it is in a file whose north was typed from the
    survey plan, and skips the convergence.
    """
    if north not in ("true", "grid"):
        raise ValueError(f"north must be 'true' or 'grid', not {north!r}")
    zone = mga_zone(site_centre[0])
    bearing = geo.project_north_bearing_deg if geo is not None else 0.0
    if anchor == "site":
        lon, lat = site_centre
    elif anchor != "location":
        raise ValueError(f"anchor must be 'location' or 'site', not {anchor!r}")
    elif geo is None:
        raise ValueError("anchor='location' needs the project's geolocation")
    else:
        lon, lat = geo.longitude_deg, geo.latitude_deg
    origin = lonlat_to_mga(lon, lat, zone)
    # The convergence, measured rather than looked up: the grid bearing of a
    # short step due north from the origin.
    step = lonlat_to_mga(lon, lat + 1e-4, zone)
    convergence = math.degrees(math.atan2(step[0] - origin[0], step[1] - origin[1]))
    return Frame(zone, origin, bearing, convergence if north == "true" else 0.0)


# -- what gets drawn -----------------------------------------------------------


def _clean_ring(ring: Sequence[Point]) -> list[Point]:
    """The ring without its closing point or any repeated vertex.

    The add-on appends the closing point itself, and a polygon handed to
    Archicad with a zero-length edge is refused rather than repaired.
    """
    out: list[Point] = []
    for point in ring:
        if not out or math.hypot(point[0] - out[-1][0], point[1] - out[-1][1]) > 1e-6:
            out.append((float(point[0]), float(point[1])))
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-6:
        out.pop()
    return out


#: How far, in metres, a turn-back may stray from its own line and still be a
#: spike: a tenth of a millimetre, below anything a sheet shows.
SPIKE_M = 1e-4


def _despiked(ring: list[Point]) -> list[Point]:
    """The ring less every vertex where its outline turns straight back on
    itself: a spike of no width, which Archicad refuses (D232).

    Cutting a long zone to the sheet's window makes them: Sutherland-Hodgman
    runs the cut along the window's edge to its corner and back down the same
    edge, and the corner is left as the tip of a spike. A vertex is a tip when
    both its neighbours lie the same way from it, the nearer within
    ``SPIKE_M`` of the line to the farther. Taking it away joins its
    neighbours, which may make one of them a tip in turn, so the ring is
    walked until none is left. A vertex the outline merely passes straight
    through is kept: it is not a fault.
    """
    pts = list(ring)
    changed = True
    while changed and len(pts) >= 3:
        changed = False
        i = 0
        while i < len(pts) and len(pts) >= 3:
            n = len(pts)
            (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[(i + 1) % n]
            ux, uy, vx, vy = ax - bx, ay - by, cx - bx, cy - by
            lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
            if lu > 0.0 and lv > 0.0 and ux * vx + uy * vy > 0.0:
                # the nearer neighbour's distance from the line to the farther
                off = abs(ux * vy - uy * vx) / max(lu, lv)
                if off < SPIKE_M:
                    del pts[i]
                    changed = True
                    continue
            i += 1
    return pts if len(pts) >= 3 else []


def _polygons(
    rings: Sequence[Sequence[Point]], floor_m2: float = 1e-4
) -> list[tuple[list[Point], list[list[Point]]]]:
    """Sort a feature's rings into polygons: ``(outer, holes)`` each.

    A cadastral or zoning feature arrives as every ring of a multipolygon in
    one list, outers and holes together, and a fill given a "hole" that lies
    outside its outer contour is refused (``APIERR_IRREGULARPOLY`` on the Kogarah
    run, for the first zoning polygon with two parts). So the rings are
    placed by containment, largest first: a ring inside an outer is that
    outer's hole, unless it sits inside one of its holes already, in which
    case it is an island and an outer of its own.

    A ring under ``floor_m2`` is a sliver and is dropped: a square centimetre
    of ground by default, and less on paper, where the drawing's own unit is
    a metre of sheet and a 3 mm disc is a quarter of that (D138). A spike is
    taken off every ring first, as Archicad refuses the fill that has one
    (D232).
    """
    cleaned = [
        ring
        for ring in (_despiked(_clean_ring(r)) for r in rings)
        if len(ring) >= 3 and abs(ring_area(ring)) > floor_m2
    ]
    cleaned.sort(key=lambda ring: -abs(ring_area(ring)))
    polygons: list[tuple[list[Point], list[list[Point]]]] = []
    for ring in cleaned:
        probe = ring_centroid(ring) if point_in_ring(*ring_centroid(ring), ring) else ring[0]
        placed = False
        for outer, holes in polygons:
            if not point_in_ring(probe[0], probe[1], outer):
                continue
            if any(point_in_ring(probe[0], probe[1], hole) for hole in holes):
                continue
            holes.append(ring)
            placed = True
            break
        if not placed:
            polygons.append((ring, []))
    return polygons


#: The parts whose lettering is the sheet's and not the map's, so a theme's
#: text scale leaves it alone.
UNSCALED_PARTS = frozenset({"Frame", "Legend", "Table"})

#: Which of a sheet's five layers each part of the drawing goes on.
LAYER_GROUPS: dict[str, dict[str, str]] = {
    CONTEXT_WORD: {
        "Aerial": "Aerial",
        "Zoning": "Land Use",
        "Institutions": "Land Use",
        "Railway": "Land Use",
        "Heritage": "Land Use",
        "Site": "Land Use",
        "Streets": "Land Use",
        "Buildings": "Land Use",
        "Cadastre": "Lines",
        "Roads": "Lines",
        "Bus routes": "Lines",
        "Walking catchment": "Lines",
        "Bus stops": "Labels",
        "Stations": "Labels",
        "Labels": "Labels",
        "Road names": "Labels",
        "Frame": "Sheet",
        "Legend": "Sheet",
    },
    SITE_WORD: {
        "Aerial": "Aerial",
        "Site": "Site",
        "Site lots": "Site",
        "Dimensions": "Site",
        "Levels": "Site",
        "Cadastre": "Context",
        "Zoning": "Context",
        "Heritage": "Context",
        "Contours": "Context",
        "Roads": "Context",
        "Buildings": "Context",
        "Future": "Context",
        "Noise": "Furniture",
        "Traffic": "Furniture",
        "Utilities": "Furniture",
        "Parking": "Furniture",
        "Access": "Furniture",
        "Trees": "Furniture",
        "Services": "Furniture",
        "Bus stops": "Furniture",
        "Neighbours": "Furniture",
        "Road names": "Furniture",
        "Sun path": "Sheet",
        "Winds": "Sheet",
        "Climate": "Sheet",
        "Frame": "Sheet",
        "Legend": "Sheet",
    },
    SUMMARY_WORD: {"Table": "Table"},
}


def _hatch_segments(
    rings: Sequence[Sequence[Point]],
    spacing_m: float,
    angle_deg: float = 45.0,
    shortest: float = SHORTEST_LINE_M,
) -> list[tuple[Point, Point]]:
    """Parallel lines across a polygon with holes, clipped to it.

    Worked in a frame turned so the lines are horizontal: each line crosses
    the polygon's edges at an even number of points, and the crossings in
    pairs are what lies inside -- the even-odd rule, which handles a hole
    and a concave outline alike.

    A piece shorter than ``shortest`` is left out: a line that only grazes
    a corner of the area is cut to a sliver, and Archicad refuses one about
    a tenth of a millimetre long (D225).
    """
    a = math.radians(angle_deg)
    c, sn = math.cos(a), math.sin(a)

    def turn(pt: Point) -> Point:
        return (pt[0] * c + pt[1] * sn, -pt[0] * sn + pt[1] * c)

    def back(pt: Point) -> Point:
        return (pt[0] * c - pt[1] * sn, pt[0] * sn + pt[1] * c)

    edges: list[tuple[Point, Point]] = []
    for ring in rings:
        turned = [turn(pt) for pt in ring]
        edges.extend(zip(turned, [*turned[1:], turned[0]], strict=True))
    if not edges or spacing_m <= 0:
        return []
    ys = [pt[1] for edge in edges for pt in edge]
    segments: list[tuple[Point, Point]] = []
    y = min(ys) + spacing_m / 2.0
    top = max(ys)
    while y < top:
        crossings: list[float] = []
        for (x1, y1), (x2, y2) in edges:
            if (y1 > y) != (y2 > y):
                crossings.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        crossings.sort()
        for left, right in zip(crossings[0::2], crossings[1::2], strict=False):
            if right - left >= shortest:
                segments.append((back((left, y)), back((right, y))))
        y += spacing_m
    return segments


def _dither(
    ring: Sequence[Point], cell: float, density: Callable[[float, float], float]
) -> list[Point]:
    """The centres of the cells of a grid ``cell`` across, from the origin,
    that fall inside the ring and that the 4x4 ordered dither keeps at the
    density ``density`` gives each (0 to 1): row by row, the crossings in
    pairs being what lies inside."""
    if len(ring) < 3 or cell <= 0:
        return []
    ys = [pt[1] for pt in ring]
    edges = list(zip(ring, [*ring[1:], ring[0]], strict=True))
    out: list[Point] = []
    for gy in range(math.ceil(min(ys) / cell - 0.5), math.floor(max(ys) / cell - 0.5) + 1):
        cy = (gy + 0.5) * cell
        xs = sorted(
            x1 + (cy - y1) * (x2 - x1) / (y2 - y1)
            for (x1, y1), (x2, y2) in edges
            if (y1 > cy) != (y2 > cy)
        )
        for a, b in zip(xs[0::2], xs[1::2], strict=False):
            gx = math.ceil(a / cell - 0.5)
            while (gx + 0.5) * cell < b:
                cx = (gx + 0.5) * cell
                if (BAYER4[(gy & 3) * 4 + (gx & 3)] + 0.5) / 16 < density(cx, cy):
                    out.append((cx, cy))
                gx += 1
    return out


@dataclass
class Fill:
    layer: str
    rings: list[list[Point]]
    colour: str
    contour: str | None = None
    element_id: str = ""
    wash: bool = False
    """A percentage fill with a clear background, so what is under it shows
    through -- the zoning over the aerial, as the office's sheets have it."""
    hatch: bool = False
    """A diagonal hatch with a clear background: the heritage items."""
    weight_mm: float | None = None
    """The contour's pen weight."""
    dashed: bool = False
    """The contour dashed: a size the sheet draws without having it recorded."""
    part: str = ""
    """Which part of the drawing it belongs to: the legend's can be taken off."""


@dataclass
class Figure:
    """A picture placed on the drawing: a JPEG on disk, its bottom-left corner,
    its size on the ground and its turn, in project metres and radians."""

    layer: str
    path: str
    at: Point
    width_m: float
    height_m: float
    angle_rad: float = 0.0
    name: str = ""


@dataclass
class Line:
    layer: str
    points: list[Point]
    colour: str = INK
    dashed: bool = False
    weight_mm: float | None = None
    dotted: bool = False
    part: str = ""


@dataclass
class Text:
    layer: str
    text: str
    at: Point
    height_mm: float
    angle_rad: float = 0.0
    justification: str = "Center"
    colour: str = INK
    part: str = ""


@dataclass
class Drawing:
    """One sheet's worth of elements, in project metres, before any Archicad call.

    Built by the pure ``*_drawing`` functions so a test can count and place
    without a licence; ``_flush`` is what turns it into commands.
    """

    scale: float
    word: str
    fills: list[Fill] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)
    figures: list[Figure] = field(default_factory=list)
    pictures_as: str = "figure"
    """``figure`` or ``drawing``: what the orthophoto is placed as. A Figure
    is a picture on the sheet; a Drawing has a frame, a ratio and a row in
    the Drawing Manager. Neither links to the file (D92)."""
    text_scale: float = 1.0
    """Multiplies every text height on the map: a theme can run its lettering
    larger. The sheet's own words -- the title, the legend, the credit -- keep
    their size, which is the sheet's and not the theme's."""
    legend: tuple[str, list[Row]] | None = None
    """The legend's title and rows, as ``_legend`` drew them: a layout draws
    them again in its own column, at its own size (D138)."""

    def without(self, parts: frozenset[str]) -> Drawing:
        """The same drawing with the elements of these parts taken off."""
        return replace(
            self,
            fills=[f for f in self.fills if f.part not in parts],
            lines=[line for line in self.lines if line.part not in parts],
            texts=[t for t in self.texts if t.part not in parts],
            figures=list(self.figures),
        )

    def mm(self, value: float) -> float:
        """Millimetres on paper at this drawing's scale, as ground metres."""
        return value * self.scale / 1000.0

    def layer(self, part: str) -> str:
        """The layer a part goes on: one of five per sheet.

        Every element carries its meaning as its ID, so a layer per data
        class was bookkeeping nobody needed; five is what a person switches
        on and off -- the photo, the land use, the lines, the labels, the
        sheet furniture.
        """
        group = LAYER_GROUPS.get(self.word, {}).get(part, part)
        return naming.layer(group, self.word)

    def fill(
        self,
        part: str,
        rings: Sequence[Sequence[Point]],
        colour: str,
        *,
        contour: str | None = None,
        element_id: str = "",
        wash: bool = False,
        hatch: bool = False,
        weight_mm: float | None = None,
        dashed: bool = False,
        texture: str | None = None,
        texture_colour: str | None = None,
        texture_lean: str = "fall",
        texture_step_mm: float | None = None,
        texture_weight_mm: float | None = None,
        pattern: themes.Hatch | None = None,
    ) -> None:
        """A fill, with what is drawn on it as the drawing's own lines.

        ``hatch`` empties it and hatches it as the heritage items are;
        ``pattern`` empties it and draws a category's own hatch in the
        contour's ink (D227); ``texture`` lays a category's texture over it.
        """
        # An ID on every fill, so a schedule or a Find & Select can pick the
        # railway, the heritage items or the wash out of six thousand fills:
        # the legend meaning where the caller gives one, the layer's part
        # otherwise.
        identifier = element_id or f"SA {part.upper()}"
        # A square centimetre of ground, or a tenth of a millimetre square of
        # paper, whichever is less: the same sliver at any scale.
        floor = min(1e-4, self.mm(0.1) ** 2)
        for outer, holes in _polygons(rings, floor):
            if hatch:
                # The lines of the hatch are the drawing's own, so their
                # spacing is the sheet's and not a fill attribute's: a fill
                # pattern scaled for 1:100 reads solid at 1:3000.
                for segment in _hatch_segments(
                    [outer, *holes], self.mm(HATCH_MM), shortest=self._shortest_stroke()
                ):
                    self.lines.append(
                        Line(
                            self.layer(part),
                            list(segment),
                            contour or colour,
                            False,
                            0.18,
                            part=part,
                        )
                    )
            if pattern is not None:
                self._texture(
                    part,
                    [outer, *holes],
                    pattern.kind,
                    contour or colour,
                    lean=pattern.lean,
                    step_mm=pattern.step_mm,
                    weight_mm=PATTERN_PEN_MM,
                )
            if texture:
                self._texture(
                    part,
                    [outer, *holes],
                    texture,
                    texture_colour or contour or colour,
                    lean=texture_lean,
                    step_mm=texture_step_mm,
                    weight_mm=texture_weight_mm,
                )
            self.fills.append(
                Fill(
                    self.layer(part),
                    [outer, *holes],
                    colour,
                    contour,
                    identifier,
                    wash,
                    hatch or pattern is not None,
                    weight_mm,
                    dashed,
                    part,
                )
            )

    def _shortest_stroke(self) -> float:
        """The shortest hatch stroke kept, in the drawing's metres: a fifth
        of a millimetre on paper, and never under what Archicad takes."""
        return max(SHORTEST_LINE_M, self.mm(SHORTEST_STROKE_MM))

    def _texture(
        self,
        part: str,
        rings: Sequence[Sequence[Point]],
        texture: str,
        colour: str,
        *,
        lean: str = "fall",
        step_mm: float | None = None,
        weight_mm: float | None = None,
    ) -> None:
        """A category's texture as the drawing's own lines over its fill: a
        hatch, a cross-hatch, or rows of dots -- a hatch in the dotted line
        type, which is what Archicad has in place of a dot pattern that keeps
        its size on paper.

        A hatch falls to the right, as the generator's does, the opposite way
        to the heritage hatch, so a heritage item in a textured zone shows two
        textures crossing (D227); a category's own hatch can lean otherwise
        and set its own spacing (``LEAN_DEG``)."""
        # Dots are the lightest of the three, so their rows are wider apart
        # and their pen finer: a dotted hatch as close as a lined one reads as
        # a second set of stripes.
        dots = texture == "dots"
        spacing = self.mm(step_mm or TEXTURE_MM * (1.6 if dots else 1.0))
        if texture == "cross":
            angles: tuple[float, ...] = (45.0, 135.0)
        elif dots:
            angles = (45.0,)
        else:
            angles = (LEAN_DEG.get(lean, LEAN_DEG["fall"]),)
        weight = weight_mm if weight_mm is not None else (0.1 if dots else 0.13)
        for angle in angles:
            for segment in _hatch_segments(rings, spacing, angle, shortest=self._shortest_stroke()):
                self.lines.append(
                    Line(self.layer(part), list(segment), colour, False, weight, dots, part)
                )

    def dot_field(
        self,
        part: str,
        rings: Sequence[Sequence[Point]],
        colour: str,
        density: float,
        cell_mm: float,
    ) -> None:
        """A ground as a field of dots in ``colour``, about ``density`` of a
        grid of ``cell_mm`` kept, as the generator's dithered grounds are
        (D227): rows of the dotted line type, spaced so the dots per square
        millimetre match. A dot per cell would be a fill each, and a context
        sheet's grounds would run to hundreds of thousands of them."""
        k = max(0.05, min(1.0, density))
        spacing = cell_mm * cell_mm / (k * DOT_PERIOD_MM)
        for segment in _hatch_segments(
            rings, self.mm(spacing), 0.0, shortest=self._shortest_stroke()
        ):
            self.lines.append(
                Line(self.layer(part), list(segment), colour, False, GROUND_DOT_MM, True, part)
            )

    def bitmap(
        self,
        part: str,
        ring: Sequence[Point],
        cell_mm: float,
        density: Callable[[float, float], float] | float,
        colour: Callable[[float, float], str] | str,
        element_id: str,
    ) -> int:
        """A shape filled as a bitmap of round dots: the cells of a grid of
        ``cell_mm`` square to the page whose centres fall in the ring, kept by
        the ordered dither at the density ``density`` gives each, each a small
        disc of its colour -- the generator's climate bitmaps (D227). Returns
        how many dots."""
        cell = self.mm(cell_mm)
        radius = cell * 0.4
        count = 0
        at = density if callable(density) else (lambda _x, _y, k=density: k)
        for cx, cy in _dither(ring, cell, at):
            ink = colour(cx, cy) if callable(colour) else colour
            disc = [
                (cx + radius * math.cos(math.pi * k / 3), cy + radius * math.sin(math.pi * k / 3))
                for k in range(6)
            ]
            self.fills.append(
                Fill(self.layer(part), [disc], ink, ink, element_id, weight_mm=0.1, part=part)
            )
            count += 1
        return count

    def figure(
        self,
        part: str,
        path: str,
        at: Point,
        width_m: float,
        height_m: float,
        *,
        angle_rad: float = 0.0,
        name: str = "",
    ) -> None:
        if width_m > 0 and height_m > 0:
            self.figures.append(
                Figure(self.layer(part), path, at, width_m, height_m, angle_rad, name)
            )

    def moved(self, dx: float, dy: float) -> Drawing:
        """The same drawing, every coordinate shifted."""
        out = Drawing(self.scale, self.word)
        for fill in self.fills:
            out.fills.append(
                replace(fill, rings=[[(x + dx, y + dy) for x, y in ring] for ring in fill.rings])
            )
        for line in self.lines:
            out.lines.append(replace(line, points=[(x + dx, y + dy) for x, y in line.points]))
        for text in self.texts:
            out.texts.append(replace(text, at=(text.at[0] + dx, text.at[1] + dy)))
        if self.figures:
            raise ValueError("a drawing with figures is not moved")
        return out

    def line(
        self,
        part: str,
        points: Sequence[Point],
        *,
        colour: str = INK,
        dashed: bool = False,
        weight_mm: float | None = None,
        closed: bool = False,
        dotted: bool = False,
    ) -> None:
        pts = list(points)
        if closed and pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        if len(pts) >= 2:
            self.lines.append(Line(self.layer(part), pts, colour, dashed, weight_mm, dotted, part))

    def stroke(
        self,
        part: str,
        points: Sequence[Point],
        *,
        colour: str,
        width_mm: float,
        dash_mm: tuple[float, float] | None = None,
        dots_mm: float | None = None,
        closed: bool = False,
        element_id: str = "",
    ) -> None:
        """A heavy line as the fills that draw it, ``width_mm`` wide on paper:
        whole, in dashes of ``dash_mm`` (on, off), or as round dots every
        ``dots_mm``.

        A polyline's weight is its pen's, and Archicad shows a pen's weight
        only with True Line Weight on, so a sun path meant 1.3 mm wide stood
        on the screen as a hairline (D233). A fill is as wide as it is drawn."""
        pts = list(points)
        if closed and pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        for piece in _stroke_fills(
            pts,
            self.mm(width_mm),
            (self.mm(dash_mm[0]), self.mm(dash_mm[1])) if dash_mm else None,
            self.mm(dots_mm) if dots_mm else None,
        ):
            self.fills.append(
                Fill(
                    self.layer(part), [piece], colour, colour, element_id, weight_mm=0.1, part=part
                )
            )

    def text(
        self,
        part: str,
        text: str,
        at: Point,
        *,
        height_mm: float,
        angle_rad: float = 0.0,
        justification: str = "Center",
        colour: str = INK,
    ) -> None:
        if text:
            scale = 1.0 if part in UNSCALED_PARTS else self.text_scale
            self.texts.append(
                Text(
                    self.layer(part),
                    text,
                    at,
                    height_mm * scale,
                    angle_rad,
                    justification,
                    colour,
                    part,
                )
            )

    def circle(
        self,
        part: str,
        centre: Point,
        radius_m: float,
        *,
        colour: str = INK,
        fill: str | None = None,
        dashed: bool = False,
        segments: int = 24,
        weight_mm: float | None = None,
        wash: bool = False,
        element_id: str = "",
        dotted: bool = False,
    ) -> None:
        ring = [
            (
                centre[0] + radius_m * math.cos(2 * math.pi * i / segments),
                centre[1] + radius_m * math.sin(2 * math.pi * i / segments),
            )
            for i in range(segments)
        ]
        if fill is not None:
            self.fill(
                part,
                [ring],
                fill,
                contour=colour,
                weight_mm=weight_mm,
                wash=wash,
                dashed=dashed,
                element_id=element_id,
            )
        else:
            self.line(
                part,
                ring,
                colour=colour,
                dashed=dashed,
                closed=True,
                weight_mm=weight_mm,
                dotted=dotted,
            )

    @property
    def layers(self) -> list[str]:
        return sorted(
            {
                *(f.layer for f in self.fills),
                *(line.layer for line in self.lines),
                *(t.layer for t in self.texts),
                *(g.layer for g in self.figures),
            }
        )


class Placer:
    """Keeps labels off each other: a label that collides is nudged outward
    through rings of candidates rather than dropped, and dropped only when
    every candidate still overlaps."""

    def __init__(self) -> None:
        self.boxes: list[tuple[float, float, float, float]] = []

    def reserve(self, x: float, y: float, w: float, h: float) -> None:
        self.boxes.append((x - w / 2, y - h / 2, w, h))

    def reserve_along(self, x: float, y: float, w: float, h: float, angle: float) -> None:
        """A turned label's room: small boxes along it, since one box round
        the whole would keep a large triangle either side of it empty."""
        count = max(1, math.ceil(w / h))
        for i in range(count):
            off = ((i + 0.5) / count - 0.5) * w
            self.reserve(x + off * math.cos(angle), y + off * math.sin(angle), h, h)

    def reserve_ring(self, ring: Sequence[Point]) -> None:
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        self.reserve(
            (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)
        )

    def free(self, x: float, y: float, w: float, h: float, gap: float) -> bool:
        ax, ay = x - w / 2, y - h / 2
        return not any(
            ax < bx + bw + gap and ax + w + gap > bx and ay < by + bh + gap and ay + h + gap > by
            for bx, by, bw, bh in self.boxes
        )

    def place(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        step: float,
        max_radius: float,
        angle: float = 0.0,
    ) -> Point | None:
        width = abs(w * math.cos(angle)) + abs(h * math.sin(angle))
        height = abs(w * math.sin(angle)) + abs(h * math.cos(angle))
        gap = step / 4
        if self.free(x, y, width, height, gap):
            self.reserve(x, y, width, height)
            return (x, y)
        radius = step
        while radius <= max_radius:
            for degrees in range(0, 360, 30):
                nx = x + radius * math.cos(math.radians(degrees))
                ny = y + radius * math.sin(math.radians(degrees))
                if self.free(nx, ny, width, height, gap):
                    self.reserve(nx, ny, width, height)
                    return (nx, ny)
            radius += step
        return None


def _text_width_m(drawing: Drawing, text: str, height_mm: float) -> float:
    longest = max((len(line) for line in text.split("\n")), default=0)
    return drawing.mm(longest * height_mm * drawing.text_scale * 0.6)


#: How far a letter of the sheets' typeface carries the line, in heights of a
#: capital: Arial's own widths over its capitals, by kind of letter.
_LETTER = {**dict.fromkeys("0123456789", 0.78), **dict.fromkeys(" .,:;/I", 0.39), "-": 0.47}


def _letters_width_m(drawing: Drawing, text: str, height_mm: float) -> float:
    """The width a label is drawn at, its letters counted one by one.

    ``_text_width_m`` takes every letter for 0.6 of its height, which suits
    the street bands that were drawn to it and is a quarter short for a line
    of capitals: "2 STOREY" prints 20 mm wide and was given 14, so neighbours
    on narrow lots ran into each other (Surry Hills, 2 January 2027).
    """
    longest = max(
        (sum(_LETTER.get(letter, 0.95) for letter in line) for line in text.split("\n")),
        default=0.0,
    )
    return drawing.mm(longest * height_mm * drawing.text_scale)


def _text_height_m(drawing: Drawing, text: str, height_mm: float) -> float:
    return drawing.mm(height_mm * 1.5) * max(1, text.count("\n") + 1)


def _wrapped(label: str, width: int = 14) -> str:
    """A place name on two or three lines, as the office sets it: ``ST GEORGE
    / HOSPITAL`` rather than one long line across the parcel."""
    words = label.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return "\n".join(lines)


def _roundel(
    drawing: Drawing,
    part: str,
    at: Point,
    letter: str,
    colour: str,
    meaning: str,
    *,
    solid: bool = False,
) -> None:
    """A letter in a circle: the office's stop and station symbol. A thin ring
    on white with the letter in the ring's colour, or a solid disc with the
    letter knocked out in white."""
    ring = [
        (
            at[0] + drawing.mm(ROUNDEL_MM) * math.cos(2 * math.pi * i / 24),
            at[1] + drawing.mm(ROUNDEL_MM) * math.sin(2 * math.pi * i / 24),
        )
        for i in range(24)
    ]
    drawing.fill(
        part,
        [ring],
        colour if solid else "#ffffff",
        contour=colour,
        weight_mm=0.2 if solid else 0.35,
        element_id=f"SA {meaning}",
    )
    drawing.text(part, letter, at, height_mm=ROUNDEL_TEXT_MM, colour="#ffffff" if solid else colour)


def _band(
    drawing: Drawing, part: str, centre: Point, angle: float, length_m: float, height_m: float
) -> None:
    """The white double-headed arrow a street name is set in."""
    dx, dy = math.cos(angle), math.sin(angle)
    nx, ny = -dy, dx
    half, head, hh = length_m / 2, height_m * 0.9, height_m / 2
    cx, cy = centre
    tip_l = (cx - dx * half, cy - dy * half)
    tip_r = (cx + dx * half, cy + dy * half)
    body_l = (cx - dx * (half - head), cy - dy * (half - head))
    body_r = (cx + dx * (half - head), cy + dy * (half - head))
    ring = [
        tip_l,
        (body_l[0] + nx * hh, body_l[1] + ny * hh),
        (body_r[0] + nx * hh, body_r[1] + ny * hh),
        tip_r,
        (body_r[0] - nx * hh, body_r[1] - ny * hh),
        (body_l[0] - nx * hh, body_l[1] - ny * hh),
    ]
    drawing.fill(
        part, [ring], "#ffffff", contour="#555555", weight_mm=0.2, element_id="SA STREET NAME BAND"
    )


def _along(points: Sequence[Point]) -> float:
    """The angle of the middle segment, kept readable: in (-90, 90] degrees."""
    if len(points) < 2:
        return 0.0
    i = len(points) // 2
    (ax, ay), (bx, by) = points[max(0, i - 1)], points[min(i, len(points) - 1)]
    if (ax, ay) == (bx, by) and len(points) > 2:
        (ax, ay), (bx, by) = points[0], points[-1]
    angle = math.atan2(by - ay, bx - ax)
    if angle > math.pi / 2:
        angle -= math.pi
    if angle <= -math.pi / 2:
        angle += math.pi
    return angle


def _midpoint(points: Sequence[Point]) -> Point:
    i = len(points) // 2
    (ax, ay), (bx, by) = points[max(0, i - 1)], points[min(i, len(points) - 1)]
    return ((ax + bx) / 2, (ay + by) / 2)


#: The map field as it is drawn: ``fit_the_map`` cuts it to the page.
_map_width_mm = MAP_WIDTH_MM
_map_height_mm = MAP_HEIGHT_MM


def fit_the_map(title_block_mm: float) -> None:
    """Draw for the field an A1 has room for beside ``title_block_mm``.

    The sheet trims a wider map to its room, and the north point and the wind
    notes in the map's corners went with it. Asked before there is a layout,
    so the page is taken as an A1 with 35 mm of margins across it and 30 mm
    down it.
    """
    global _map_width_mm, _map_height_mm
    _map_width_mm = min(MAP_WIDTH_MM, max(841.0 - 35.0 - title_block_mm, 200.0))
    _map_height_mm = min(MAP_HEIGHT_MM, 594.0 - 30.0)


def _map_rectangle(bundle: ContextBundle | SiteBundle, frame: Frame) -> list[Point]:
    """The bundle's own extent as the project sees it: four corners,
    anticlockwise. North-up on the ground, so turned in a turned frame; the
    model's square, which is what still asks for it."""
    e = bundle.extent
    corners = [(e.xmin, e.ymin), (e.xmax, e.ymin), (e.xmax, e.ymax), (e.xmin, e.ymax)]
    return [frame.project(*mercator_to_lonlat(x, y)) for x, y in corners]


def _sheet_field(bundle: ContextBundle | SiteBundle, frame: Frame) -> list[Point]:
    """The sheet's map field, as the project sees it: four corners, anticlockwise.

    Square to the project, because the page is: the layout frames the
    drawing by a rectangle along the project's axes, centred where the
    bundle's centre lands (``place_on_layout``). It was the bundle's
    north-up extent until 11 November 2026, which is the same rectangle
    only while the project's north is up the page; on a project squared to
    its site the two crossed, and the sheet printed with its corners bare.
    """
    cx, cy = frame.project(*bundle.centre_lonlat)
    half_w = _map_width_mm * bundle.scale / 1000.0 / 2.0
    half_h = _map_height_mm * bundle.scale / 1000.0 / 2.0
    return [
        (cx - half_w, cy - half_h),
        (cx + half_w, cy - half_h),
        (cx + half_w, cy + half_h),
        (cx - half_w, cy + half_h),
    ]


def _fetched_field(bundle: ContextBundle | SiteBundle, frame: Frame) -> list[Point]:
    """The part of the sheet's field there is data for: the field cut to
    the window the bundle was fetched for.

    The whole field when the fetch allowed for the turn (``turned_window``).
    A bundle fetched for the north-up field alone and drawn on a turned page
    has none for the corners, and what it has is cut to a clean edge here
    rather than left to end wherever each source's features happened to.
    """
    field = _sheet_field(bundle, frame)
    e = bundle.window
    corners = [(e.xmin, e.ymin), (e.xmax, e.ymin), (e.xmax, e.ymax), (e.xmin, e.ymax)]
    cut = _clip_ring(field, [frame.project(*mercator_to_lonlat(x, y)) for x, y in corners])
    return cut or field


def _map_point(bundle: ContextBundle | SiteBundle, frame: Frame, x_mm: float, y_mm: float) -> Point:
    """A point given in sheet millimetres from the map field's top-left."""
    (left, _), _, (_, top), _ = _sheet_field(bundle, frame)
    return (left + x_mm * bundle.scale / 1000.0, top - y_mm * bundle.scale / 1000.0)


def _street_labels(
    drawing: Drawing,
    frame: Frame,
    roads: Sequence[Any],
    placer: Placer,
    *,
    part: str,
    height_mm: float,
    arrows: bool,
    ink: str = INK,
) -> None:
    """One label per street name, on its longest piece, along the road.

    A street gets a double-headed arrow under its name; a laneway a plain
    label -- the distinction the office's sheets make, and it matters: the
    rear lane is often the widest thing on the site sheet after the street.
    """
    best: dict[str, tuple[float, list[Point], int, int | None]] = {}
    for road in roads:
        points = frame.ring(road.coords)
        length = polyline_length(points)
        current = best.get(road.name)
        hierarchy = min(current[2] if current else 9, road.hierarchy)
        lanes = (
            road.lanes
            if current is None or current[3] is None
            else max(current[3], road.lanes or 0)
        )
        if current is None or length > current[0]:
            best[road.name] = (length, points, hierarchy, lanes)
        else:
            best[road.name] = (current[0], current[1], hierarchy, lanes)

    for name, (length, points, hierarchy, lanes) in best.items():
        label = curate.short_street_name(name)
        width = _text_width_m(drawing, label, height_mm)
        banded = arrows and not curate.is_laneway(hierarchy, lanes, name)
        band_length = width + drawing.mm(BAND_MM * 2.6)
        if length < (band_length if banded else width) * 0.9:
            continue
        angle = _along(points)
        mx, my = _midpoint(points)
        spot = placer.place(
            mx,
            my,
            band_length if banded else width,
            drawing.mm(BAND_MM if banded else height_mm * 1.5),
            step=drawing.mm(4),
            max_radius=drawing.mm(12),
            angle=angle,
        )
        if spot is None:
            continue
        if banded:
            _band(drawing, part, spot, angle, band_length, drawing.mm(BAND_MM))
        drawing.text(part, label, spot, height_mm=height_mm, angle_rad=angle, colour=ink)


@dataclass(frozen=True)
class Row:
    """One legend row: a swatch and what it means.

    ``kind`` is ``fill``, ``dashed fill``, ``wash``, ``dashed wash``, ``hatch``
    (an empty fill with the hatch lines in the contour's ink), ``line``,
    ``dashed``, ``dotted``, ``dots`` (a white ground with a field of dots in
    the colour, as a dotted ground is drawn), ``bitmap`` (the swatch filled
    with the dither's dots, as a climate band is), ``text`` (the label's own
    lettering, the way
    ``SB 30.48`` is explained on the site sheet), ``disc`` (a solid disc in the
    colour with ``mark`` knocked out in white) or ``ring`` (a white disc in a
    ring of the colour, ``mark`` in it). ``key`` puts the row in the key under
    the legend: a numbered place or a station, set tighter.
    """

    kind: str
    colour: str
    contour: str | None
    label: str
    texture: str | None = None
    texture_colour: str | None = None
    mark: str | None = None
    key: bool = False
    pattern: themes.Hatch | None = None
    """With ``hatch``: the category's own hatch, in place of the heritage one."""
    lean: str = "fall"
    """The texture's lean."""
    density: float = 0.5
    """With ``dots`` or ``bitmap``: how many of the cells are kept."""
    cell_mm: float = 0.7
    """With ``dots`` or ``bitmap``: the grid's cell."""


#: The office's marks a legend row can show, by name.
SYMBOLS = {"SUN": marks.SUN, "WIND": marks.WIND, "RAY_SUN": marks.RAY_SUN, "ARROW": marks.ARROW}


def _legend(
    drawing: Drawing,
    rows: Sequence[Row],
    origin: Point,
    *,
    title: str,
    width_mm: float | None = None,
) -> None:
    """Swatches and labels in a column, hanging from ``origin``, the key's
    numbered places under them.

    ``width_mm`` is the column's width on paper; a label that would run past
    it is broken onto a second line. Without it nothing is broken, which is
    the worksheet's case: its legend has the whole of the paper beside the map.
    """
    drawing.legend = (title, list(rows))
    mm = drawing.mm
    x, top = origin
    swatch_w, swatch_h = mm(16), mm(6.5)
    keys = sum(1 for row in rows if row.key)
    # Past two dozen entries the key's rows tighten, as the generator's do.
    many = keys > 24
    key_size = LEGEND_MM * (0.9 if many else 1.0)
    key_pitch = 5.4 if many else 6.6

    def chars(indent_mm: float, size: float) -> int | None:
        if width_mm is None:
            return None
        return max(12, int((width_mm - indent_mm) / (size * CAPS_WIDTH)))

    drawing.text("Legend", title, (x, top + mm(6)), height_mm=LEGEND_MM * 1.4, justification="Left")
    y = top
    keyed = False
    for item in rows:
        size = key_size if item.key else LEGEND_MM
        indent = 9.0 if item.key else 19.0
        wrap = chars(indent, size)
        label = "\n".join(textwrap.wrap(item.label, wrap)) if wrap else item.label
        lines = label.count("\n") + 1
        if item.key and not keyed:
            keyed = True
            y -= mm(12)
            drawing.text(
                "Legend", "KEY", (x, y + mm(5)), height_mm=LEGEND_MM * 1.2, justification="Left"
            )
        y -= mm(key_pitch if item.key else 10.0)
        middle = y + swatch_h / 2
        if item.kind in ("fill", "dashed fill", "wash", "dashed wash", "hatch"):
            drawing.fill(
                "Legend",
                [[(x, y), (x + swatch_w, y), (x + swatch_w, y + swatch_h), (x, y + swatch_h)]],
                item.colour,
                contour=item.contour or item.colour,
                wash="wash" in item.kind,
                hatch=item.kind == "hatch" and item.pattern is None,
                pattern=item.pattern if item.kind == "hatch" else None,
                dashed=item.kind.startswith("dashed"),
                texture=item.texture,
                texture_colour=item.texture_colour,
                texture_lean=item.lean,
            )
        elif item.kind == "dots":
            box = [(x, y), (x + swatch_w, y), (x + swatch_w, y + swatch_h), (x, y + swatch_h)]
            drawing.fill(
                "Legend",
                [box],
                "#ffffff",
                contour=item.contour or "#999999",
                weight_mm=0.5 if item.contour else 0.2,
                texture=item.texture,
                texture_colour=item.texture_colour,
                texture_lean=item.lean,
            )
            drawing.dot_field("Legend", [box], item.colour, item.density, item.cell_mm)
        elif item.kind == "bitmap":
            box = [(x, y), (x + swatch_w, y), (x + swatch_w, y + swatch_h), (x, y + swatch_h)]
            drawing.bitmap(
                "Legend",
                box,
                item.cell_mm,
                item.density,
                item.colour,
                "SA LEGEND",
            )
        elif item.kind in ("line", "dashed", "dotted"):
            drawing.line(
                "Legend",
                [(x, middle), (x + swatch_w, middle)],
                colour=item.colour,
                dashed=item.kind == "dashed",
                dotted=item.kind == "dotted",
                weight_mm=0.5,
            )
        elif item.kind in ("disc", "ring"):
            radius = mm(KEY_MM if item.key else ROUNDEL_MM)
            centre = (x + radius + mm(0.5), middle)
            solid = item.kind == "disc"
            drawing.circle(
                "Legend",
                centre,
                radius,
                colour=item.colour,
                fill=item.colour if solid else "#ffffff",
                weight_mm=0.2 if solid else 0.35,
                element_id="SA LEGEND",
            )
            if item.mark:
                drawing.text(
                    "Legend",
                    item.mark,
                    centre,
                    height_mm=size * (0.85 if len(item.mark) > 1 else 1.0),
                    colour="#ffffff" if solid else item.colour,
                )
        elif item.kind == "wave":
            top_edge: list[Point] = []
            bottom_edge: list[Point] = []
            steps = 36
            for i in range(steps + 1):
                u = (swatch_w - mm(2.0)) * i / steps
                yc = middle + mm(0.6) * math.sin(u / mm(2.6))
                w = mm(1.05 + 0.25 * math.sin(u / mm(1.7)))
                top_edge.append((x + mm(1.0) + u, yc + w))
                bottom_edge.append((x + mm(1.0) + u, yc - w))
            drawing.fill(
                "Legend",
                [[*top_edge, *bottom_edge[::-1]]],
                "#ffffff",
                contour=item.colour,
                weight_mm=0.3,
                element_id="SA LEGEND",
            )
        elif item.kind == "zigzag":
            drawing.line(
                "Legend",
                [(x + mm(1.0 + i * 1.4), middle + mm(1.3 if i % 2 else -1.3)) for i in range(11)],
                colour=item.colour,
                weight_mm=0.5,
            )
        elif item.kind == "outline":
            # A white outline on the grey of the photograph it stands on.
            drawing.fill(
                "Legend",
                [[(x, y), (x + swatch_w, y), (x + swatch_w, y + swatch_h), (x, y + swatch_h)]],
                item.contour or "#a8a8a8",
                contour=item.contour or "#a8a8a8",
            )
            inset = mm(1.6)
            drawing.line(
                "Legend",
                [
                    (x + inset, y + inset),
                    (x + swatch_w - inset, y + inset),
                    (x + swatch_w - inset, y + swatch_h - inset),
                    (x + inset, y + swatch_h - inset),
                ],
                colour=item.colour,
                closed=True,
                weight_mm=0.35,
            )
        elif item.kind == "sun":
            centre = (x + swatch_w / 2, middle)
            drawing.circle(
                "Legend",
                centre,
                mm(1.9),
                colour=item.contour or item.colour,
                fill=item.colour,
                weight_mm=0.25,
                element_id="SA LEGEND",
            )
            for k in range(8):
                a = k * math.pi / 4
                drawing.line(
                    "Legend",
                    [
                        (centre[0] + mm(2.5) * math.cos(a), centre[1] + mm(2.5) * math.sin(a)),
                        (centre[0] + mm(3.2) * math.cos(a), centre[1] + mm(3.2) * math.sin(a)),
                    ],
                    colour=item.contour or item.colour,
                    weight_mm=0.25,
                )
        elif item.kind == "arrow":
            ring = marks.sketch_arrow(
                (x + mm(1.0), middle),
                (1.0, 0.0),
                swatch_w - mm(2.0),
                bow=mm(0.5),
                w0=mm(0.5),
                w1=mm(1.1),
                head=mm(4.0),
            )
            drawing.fill(
                "Legend",
                [ring],
                item.colour,
                contour=item.contour or item.colour,
                weight_mm=0.25,
                element_id="SA LEGEND",
            )
        elif item.kind == "symbol" and item.mark in SYMBOLS:
            for outer, holes in marks.polygons(
                SYMBOLS[item.mark], swatch_h / 2, (x + swatch_w / 2, middle)
            ):
                drawing.fill(
                    "Legend",
                    [outer, *holes],
                    item.colour,
                    contour=item.contour or item.colour,
                    element_id="SA LEGEND",
                )
        else:
            # The label's own lettering, set small enough to stay in its swatch.
            sample = item.colour.split("\n")
            longest = max((len(line) for line in sample), default=1) or 1
            fitted = min(LEGEND_MM, 16.0 / (longest * CAPS_WIDTH))
            drawing.text("Legend", item.colour, (x, middle), height_mm=fitted, justification="Left")
        drawing.text(
            "Legend",
            label,
            (x + mm(indent), middle - mm((lines - 1) * size * 1.3 / 2)),
            height_mm=size,
            justification="Left",
        )
        y -= mm((lines - 1) * size * 1.3)


def _furniture_of_sheet(
    drawing: Drawing,
    bundle: ContextBundle | SiteBundle,
    frame: Frame,
    *,
    title: str,
) -> Point:
    """Frame, title and north point. Returns where the legend should start."""
    corners = _sheet_field(bundle, frame)
    drawing.line("Frame", corners, colour=INK, weight_mm=0.35, closed=True)
    right = max(x for x, _ in corners)
    top = max(y for _, y in corners)
    left = min(x for x, _ in corners)
    drawing.text(
        "Frame",
        f"{title}   1:{bundle.scale:g}   {site_address_of(bundle.matched) or bundle.address}",
        (left, top + drawing.mm(8)),
        height_mm=TITLE_MM,
        justification="Left",
    )
    # North point: a line along true north, inside the top-right corner.
    nx, ny = frame.direction(0.0)
    base = (right - drawing.mm(30), top - drawing.mm(40))
    tip = (base[0] + nx * drawing.mm(20), base[1] + ny * drawing.mm(20))
    drawing.line("Frame", [base, tip], colour=INK, weight_mm=0.5)
    drawing.circle("Frame", base, drawing.mm(3), colour=INK)
    drawing.text(
        "Frame", "N", (tip[0] + nx * drawing.mm(4), tip[1] + ny * drawing.mm(4)), height_mm=LABEL_MM
    )
    _credit(drawing, bundle, corners)
    return (right + drawing.mm(15), top)


def _credit_lines(credit: str, width_mm: float) -> list[str]:
    """The credit broken into lines that fit ``width_mm`` of paper.

    0.55 of the text height is about what this lettering averages per
    character; erring narrow costs a second line, which is cheap, while
    erring wide runs the credit off the sheet, which is not.
    """
    return textwrap.wrap(credit, max(40, int(width_mm / (CREDIT_MM * 0.55))))


def _credit(drawing: Drawing, bundle: ContextBundle | SiteBundle, corners: Sequence[Point]) -> None:
    """Whose data this sheet is drawn from, along the foot of the map.

    Under the frame rather than in the legend: the legend says what a colour
    means and is read while looking at the map, and this is read once, by
    whoever sends the sheet out. It is the standard place for a credit on a
    map, which is the other reason.

    What it names is what the bundle actually holds -- see ``sources_used``.
    Every fetch but the site's own fails soft, so crediting the full list
    would put OpenStreetMap on a sheet whose Overpass mirrors were all down
    that morning, and a credit is a statement about where a line came from.
    """
    line = sources.credit_line(sources.named(bundle.sources_used()))
    if not line:  # pragma: no cover - a bundle with nothing in it at all
        return
    left = min(x for x, _ in corners)
    bottom = min(y for _, y in corners)
    # Measured off the frame rather than assumed to be the A1 map field: the
    # width in ground metres divided by a paper millimetre is the width in
    # paper millimetres, whatever scale this sheet chose for itself.
    width_mm = (max(x for x, _ in corners) - left) / drawing.mm(1.0)
    for row, part in enumerate(_credit_lines(line, width_mm)):
        drawing.text(
            "Frame",
            part,
            (left, bottom - drawing.mm(6) - row * drawing.mm(CREDIT_MM * 1.6)),
            height_mm=CREDIT_MM,
            justification="Left",
            colour=CADASTRE_GREY,
        )


def _aerial(
    drawing: Drawing,
    bundle: ContextBundle | SiteBundle,
    frame: Frame,
    *,
    grey: bool = False,
    veil: float = 0.0,
    keep: Sequence[Sequence[Point]] = (),
    keep_grey: bool = False,
) -> bool:
    """The orthophoto tiles as Figures, under everything else. True if any.

    A tile is north-up in Web Mercator; in the project frame it is turned by
    the frame's angle and sized by its corners' distances on the ground, so
    it lands under the cadastre it was fetched with.

    A theme that wants the photograph in grey, or washed back toward white,
    has it toned first (``imagery.toned``): a copy beside the tile, the
    polygons in ``keep`` -- the site, in longitude and latitude -- left in
    their own colours. Archicad can neither tone a Figure nor mask one, and
    a white wash over the whole photo cannot leave the site out of it.
    With ``keep_grey`` the kept polygons are spared the veil but not the
    grey: Heron's photograph is grey everywhere, the site's too (D227).
    """
    aerial = bundle.aerial
    if aerial is None or not aerial.tiles:
        return False
    e = bundle.window
    keep_xy = [[lonlat_to_mercator(lon, lat) for lon, lat in ring] for ring in keep]
    placed = 0
    for tile in aerial.tiles:
        x0 = e.xmin + e.width * tile.left
        x1 = x0 + e.width * tile.width
        y1 = e.ymax - e.height * tile.top
        y0 = y1 - e.height * tile.height
        sw = frame.project(*mercator_to_lonlat(x0, y0))
        se = frame.project(*mercator_to_lonlat(x1, y0))
        nw = frame.project(*mercator_to_lonlat(x0, y1))
        path = Path(aerial.folder) / tile.file
        if not path.is_file():
            continue
        if grey or veil > 0.0:
            px_w = max(1, round(aerial.px_width * tile.width))
            px_h = max(1, round(aerial.px_height * tile.height))
            pixels = [
                [((x - x0) / (x1 - x0) * px_w, (y1 - y) / (y1 - y0) * px_h) for x, y in ring]
                for ring in keep_xy
            ]
            path = toned(path, grey=grey, veil=veil, keep=pixels, keep_grey=keep_grey)
        drawing.figure(
            "Aerial",
            str(path),
            sw,
            math.dist(sw, se),
            math.dist(sw, nw),
            angle_rad=math.atan2(se[1] - sw[1], se[0] - sw[0]),
            name=tile.file,
        )
        placed += 1
    return placed > 0


def _reserve_m(hierarchy: int) -> float:
    return RESERVE_M.get(hierarchy, 6.0)


def _buffered(points: Sequence[Point], half: float) -> list[Point]:
    """A polyline widened to a strip: offset to both sides, mitred at each
    bend (the mitre clamped at twice the width, so a sharp turn does not
    throw a spike), and rounded at each end."""
    pts = [pt for i, pt in enumerate(points) if i == 0 or pt != points[i - 1]]
    if len(pts) < 2 or half <= 0:
        return []
    n = len(pts)
    left: list[Point] = []
    right: list[Point] = []
    for i, (x, y) in enumerate(pts):
        if 0 < i < n - 1:
            ax, ay = x - pts[i - 1][0], y - pts[i - 1][1]
            bx, by = pts[i + 1][0] - x, pts[i + 1][1] - y
            la, lb = math.hypot(ax, ay) or 1.0, math.hypot(bx, by) or 1.0
            ua, ub = (ax / la, ay / la), (bx / lb, by / lb)
            sx, sy = ua[0] + ub[0], ua[1] + ub[1]
            sl = math.hypot(sx, sy)
            if sl < 1e-9:
                dx, dy, k = ua[0], ua[1], 1.0
            else:
                dx, dy = sx / sl, sy / sl
                k = max(0.5, ua[0] * dx + ua[1] * dy)
        else:
            (px, py), (qx, qy) = (pts[0], pts[1]) if i == 0 else (pts[-2], pts[-1])
            length = math.hypot(qx - px, qy - py) or 1.0
            dx, dy, k = (qx - px) / length, (qy - py) / length, 1.0
        nx, ny = -dy, dx
        off = half / k
        left.append((x + nx * off, y + ny * off))
        right.append((x - nx * off, y - ny * off))

    def cap(centre: Point, out: tuple[float, float]) -> list[Point]:
        ox, oy = out
        nx, ny = -oy, ox
        return [
            (
                centre[0] + half * (math.cos(t) * ox + math.sin(t) * nx),
                centre[1] + half * (math.cos(t) * oy + math.sin(t) * ny),
            )
            for t in (math.radians(d) for d in (60, 30, 0, -30, -60))
        ]

    (sx0, sy0), (sx1, sy1) = pts[0], pts[1]
    l0 = math.hypot(sx1 - sx0, sy1 - sy0) or 1.0
    (ex0, ey0), (ex1, ey1) = pts[-2], pts[-1]
    l1 = math.hypot(ex1 - ex0, ey1 - ey0) or 1.0
    return [
        *left,
        *cap(pts[-1], ((ex1 - ex0) / l1, (ey1 - ey0) / l1)),
        *right[::-1],
        *cap(pts[0], ((sx0 - sx1) / l0, (sy0 - sy1) / l0)),
    ]


def _clip_edge(ring: Sequence[Point], a: Point, b: Point, anticlockwise: bool) -> list[Point]:
    """What of a ring lies on the inner side of one edge of a convex window,
    the crossings cut in."""
    (ax, ay), (bx, by) = a, b
    ex, ey = bx - ax, by - ay

    def inside(pt: Point) -> bool:
        cross = ex * (pt[1] - ay) - ey * (pt[0] - ax)
        return cross >= 0 if anticlockwise else cross <= 0

    def crossing(p: Point, q: Point) -> Point:
        dx, dy = q[0] - p[0], q[1] - p[1]
        denominator = dx * ey - dy * ex
        if abs(denominator) < 1e-12:
            return q
        t = ((ax - p[0]) * ey - (ay - p[1]) * ex) / denominator
        return (p[0] + dx * t, p[1] + dy * t)

    kept: list[Point] = []
    previous = ring[-1]
    for current in ring:
        if inside(current):
            if not inside(previous):
                kept.append(crossing(previous, current))
            kept.append(current)
        elif inside(previous):
            kept.append(crossing(previous, current))
        previous = current
    return kept


def _clip_ring(ring: Sequence[Point], window: Sequence[Point]) -> list[Point]:
    """The part of a ring inside a convex window (Sutherland-Hodgman): each
    edge of the window in turn keeps what lies on its inner side and cuts the
    crossings. Empty when nothing is inside."""
    out = [pt for i, pt in enumerate(ring) if i == 0 or pt != ring[i - 1]]
    n = len(window)
    anticlockwise = ring_area(list(window)) > 0
    for k in range(n):
        if len(out) < 3:
            return []
        out = _clip_edge(out, window[k], window[(k + 1) % n], anticlockwise)
    return out if len(out) >= 3 else []


def _self_crossing(ring: Sequence[Point]) -> bool:
    """Whether any two edges of the ring cross; a fill Archicad refuses."""

    def orient(p: Point, q: Point, r: Point) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    n = len(ring)
    edges = [(ring[i], ring[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        a, b = edges[i]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = edges[j]
            if orient(a, b, c) * orient(a, b, d) < 0 and orient(c, d, a) * orient(c, d, b) < 0:
                return True
    return False


def _strips(points: Sequence[Point], half: float) -> list[list[Point]]:
    """A road as white fills: the one mitred strip where it holds, or, where a
    tight bend makes that strip cross itself, a rectangle per segment and a
    disc at each joint -- more fills, none refused."""
    ring = _buffered(points, half)
    if not ring:
        return []
    if not _self_crossing(ring):
        return [ring]
    out: list[list[Point]] = []
    pts = [pt for i, pt in enumerate(points) if i == 0 or pt != points[i - 1]]
    for (ax, ay), (bx, by) in pairwise(pts):
        length = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = -(by - ay) / length * half, (bx - ax) / length * half
        out.append([(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)])
    for x, y in pts:
        out.append(
            [
                (x + half * math.cos(math.pi * k / 6), y + half * math.sin(math.pi * k / 6))
                for k in range(12)
            ]
        )
    return out


def _clipped(rings: Sequence[Sequence[Point]], window: Sequence[Point]) -> list[list[Point]]:
    """Rings cut to the map field, so a zone that runs a kilometre past the
    sheet ends at its edge; a ring left with nothing inside is dropped.

    A hole is cut to a window a hand's width inside the field instead, so
    that where both it and its outer ran past the sheet the hole still sits
    strictly inside the outer's cut edge: Archicad refuses a fill whose hole
    touches its contour, and a few centimetres of wash at the sheet's edge
    is cheaper than the fill.
    """
    outers = [_clip_ring(ring, window) for ring in rings]
    outers = [ring for ring in outers if ring]
    if len(outers) < 2:
        return [loop for ring in outers for loop in _loops(ring)]
    cx = sum(x for x, _ in window) / len(window)
    cy = sum(y for _, y in window) / len(window)
    inset = []
    for x, y in window:
        dx, dy = cx - x, cy - y
        length = math.hypot(dx, dy) or 1.0
        inset.append((x + dx / length * HOLE_INSET_M * 1.5, y + dy / length * HOLE_INSET_M * 1.5))
    out: list[list[Point]] = []
    for ring in outers:
        # Probed at its centroid: a cut ring's first point may sit on the
        # outer's own cut edge, which is neither inside nor out.
        probe = ring_centroid(ring)
        size = abs(ring_area(ring))
        in_other = any(
            other is not ring
            and abs(ring_area(other)) > size
            and point_in_ring(probe[0], probe[1], other)
            for other in outers
        )
        if in_other:
            out.extend(_loops(_clip_ring(ring, inset)))
        else:
            out.extend(_loops(ring))
    return out


#: Metres to a cell of the grid ``_cut_under`` finds its polygons through.
CUT_CELL_M = 50.0
#: The shortest stretch ``_cut_under`` keeps: a millimetre of ground.
CUT_SLIVER_M = 0.001


def _shows(drawing: Drawing, part: str, field: Sequence[Point]) -> bool:
    """Whether any of ``part`` stands on the sheet: what is asked for reaches
    past the page, and a legend names only what a reader can find."""
    points = [
        *(pt for line in drawing.lines if line.part == part for pt in line.points),
        *(pt for fill in drawing.fills if fill.part == part for ring in fill.rings for pt in ring),
    ]
    return any(point_in_ring(x, y, list(field)) for x, y in points)


def _cut_under(lines: Sequence[Line], polygons: Sequence[Sequence[Sequence[Point]]]) -> list[Line]:
    """``lines`` with every stretch that runs inside one of ``polygons`` taken
    out, each polygon an outer ring and its holes.

    How a white fill covers what is under it. Archicad draws every polyline
    over every fill whatever order they are made in -- a fill's display order
    is 6 and a polyline's 9 -- so a building drawn white over the cadastre
    had each lot line and each texture line of its zone drawn across its roof
    (D155). Cutting the lines is what leaves the roof white; what is drawn
    after the buildings, the transport and the labels, is not passed here.
    """
    if not polygons:
        return list(lines)
    boxes: list[tuple[float, float, float, float]] = []
    grid: dict[tuple[int, int], list[int]] = {}
    for index, rings in enumerate(polygons):
        xs = [x for ring in rings for x, _ in ring]
        ys = [y for ring in rings for _, y in ring]
        box = (min(xs), min(ys), max(xs), max(ys))
        boxes.append(box)
        for i in range(math.floor(box[0] / CUT_CELL_M), math.floor(box[2] / CUT_CELL_M) + 1):
            for j in range(math.floor(box[1] / CUT_CELL_M), math.floor(box[3] / CUT_CELL_M) + 1):
                grid.setdefault((i, j), []).append(index)

    def inside(x: float, y: float, rings: Sequence[Sequence[Point]]) -> bool:
        return sum(point_in_ring(x, y, ring) for ring in rings) % 2 == 1

    def covered(a: Point, b: Point) -> list[tuple[float, float]]:
        """The stretches of ``a``-``b`` inside a polygon, as fractions of it."""
        lo_x, hi_x = min(a[0], b[0]), max(a[0], b[0])
        lo_y, hi_y = min(a[1], b[1]), max(a[1], b[1])
        near: set[int] = set()
        for i in range(math.floor(lo_x / CUT_CELL_M), math.floor(hi_x / CUT_CELL_M) + 1):
            for j in range(math.floor(lo_y / CUT_CELL_M), math.floor(hi_y / CUT_CELL_M) + 1):
                near.update(grid.get((i, j), ()))
        dx, dy = b[0] - a[0], b[1] - a[1]
        spans: list[tuple[float, float]] = []
        for index in near:
            x0, y0, x1, y1 = boxes[index]
            if x1 < lo_x or x0 > hi_x or y1 < lo_y or y0 > hi_y:
                continue
            rings = polygons[index]
            cuts = [0.0, 1.0]
            for ring in rings:
                for p, q in zip(ring, [*ring[1:], ring[0]], strict=True):
                    ex, ey = q[0] - p[0], q[1] - p[1]
                    denominator = dx * ey - dy * ex
                    if abs(denominator) < 1e-12:
                        continue
                    t = ((p[0] - a[0]) * ey - (p[1] - a[1]) * ex) / denominator
                    u = ((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / denominator
                    if 0.0 < t < 1.0 and 0.0 <= u <= 1.0:
                        cuts.append(t)
            cuts.sort()
            for t0, t1 in pairwise(cuts):
                if t1 - t0 < 1e-9:
                    continue
                middle = (t0 + t1) / 2
                if inside(a[0] + dx * middle, a[1] + dy * middle, rings):
                    spans.append((t0, t1))
        return spans

    out: list[Line] = []

    def keep(line: Line, piece: list[Point]) -> None:
        """The piece, without a point on top of the one before it, if any of
        it is left: a cut that lands a hair from a corner leaves a stretch of
        no length, and Archicad refuses the polyline it would make."""
        points: list[Point] = []
        for point in piece:
            if not points or math.dist(points[-1], point) >= CUT_SLIVER_M:
                points.append(point)
        if len(points) >= 2:
            out.append(replace(line, points=points))

    for line in lines:
        piece: list[Point] = []
        for a, b in pairwise(line.points):
            spans = sorted(covered(a, b))
            t = 0.0
            for t0, t1 in spans:
                if t0 > t:
                    start = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                    if not piece:
                        piece.append(start)
                    piece.append((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0))
                keep(line, piece)
                piece = []
                t = max(t, t1)
            if t < 1.0:
                if not piece:
                    piece.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                piece.append(b)
        keep(line, piece)
    return out


def _loops(ring: Sequence[Point]) -> list[list[Point]]:
    """A ring that comes back through a point it has already passed, split
    there into the loops it is made of; a loop with no area dropped. Cutting
    a concave polygon to a window can pinch it so, and Archicad refuses a
    fill whose contour touches itself."""
    if not ring:
        return []
    ring = _pinched(ring)
    out: list[list[Point]] = []
    stack: list[Point] = []
    seen: dict[tuple[float, float], int] = {}
    for pt in ring:
        key = (round(pt[0], 3), round(pt[1], 3))
        at = seen.get(key)
        if at is not None:
            loop = stack[at:]
            if len(loop) >= 3 and abs(ring_area(loop)) > 1e-3:
                out.append(loop)
            for dropped in loop:
                seen.pop((round(dropped[0], 3), round(dropped[1], 3)), None)
            stack = stack[:at]
        seen[key] = len(stack)
        stack.append(pt)
    if len(stack) >= 3 and abs(ring_area(stack)) > 1e-3:
        out.append(stack)
    return _parted(out)


def _pinched(ring: Sequence[Point], tolerance: float = PINCH_PART_M) -> list[Point]:
    """A ring that comes back within a hair of itself -- a vertex within
    ``tolerance`` of an edge it is not on -- made to touch there exactly, the
    vertex snapped onto the edge and the edge given that point, so the loops
    can be split at it. Archicad refuses the near miss as it refuses the
    touch, and a cut polygon makes both."""
    pts = list(ring)
    # Walks round the ring, each taking every near-touch in order, until one
    # finds none. It used to take the first near-touch, start again from the
    # top, and give up after eight: the long SP2 zone cut to the Marrickville
    # sheet had more than eight, and one left over was the spike Archicad
    # refused (D232). A vertex just snapped is tried again, as it may touch a
    # second edge too; the next walk catches an earlier vertex that a snap
    # brought near an edge it had passed. A budget keeps a vertex between two
    # edges from being moved to and fro for ever.
    for _ in range(4):
        budget = 2 * len(pts) + 8
        snaps = 0
        i = 0
        again = 0
        while i < len(pts) and snaps < budget:
            n = len(pts)
            px, py = pts[i]
            snapped = False
            for j in range(n):
                if j in (i, (i - 1) % n):
                    continue
                (ax, ay), (bx, by) = pts[j], pts[(j + 1) % n]
                dx, dy = bx - ax, by - ay
                l2 = dx * dx + dy * dy
                if l2 < 1e-12:
                    continue
                t = ((px - ax) * dx + (py - ay) * dy) / l2
                if t <= 0.0 or t >= 1.0:
                    continue
                qx, qy = ax + dx * t, ay + dy * t
                if math.hypot(px - qx, py - qy) < tolerance:
                    pts[i] = (qx, qy)
                    pts.insert(j + 1, (qx, qy))
                    if j + 1 <= i:
                        i += 1
                    snaps += 1
                    snapped = True
                    break
            if snapped and again < 2:
                again += 1
                continue
            again = 0
            i += 1
        if not snaps:
            break
    return pts


def _parted(loops: list[list[Point]]) -> list[list[Point]]:
    """Loops that still share a vertex -- the pinch they were split at --
    parted there: the smaller loop's copy of it is moved a few centimetres
    toward its own centroid, so a loop that becomes a hole no longer touches
    its outer. A sibling moved the same way loses nothing."""
    where: dict[tuple[float, float], list[tuple[int, int]]] = {}
    for i, loop in enumerate(loops):
        for j, (x, y) in enumerate(loop):
            where.setdefault((round(x, 3), round(y, 3)), []).append((i, j))
    for shared in where.values():
        if len({i for i, _ in shared}) < 2:
            continue
        largest = max(shared, key=lambda ij: abs(ring_area(loops[ij[0]])))[0]
        for i, j in shared:
            if i == largest:
                continue
            cx, cy = ring_centroid(loops[i])
            x, y = loops[i][j]
            length = math.hypot(cx - x, cy - y) or 1.0
            step = min(PINCH_PART_M, length / 2)
            loops[i][j] = (x + (cx - x) / length * step, y + (cy - y) / length * step)
    return loops


def _sheet_mm(bundle: ContextBundle | SiteBundle, frame: Frame, at: Point) -> tuple[float, float]:
    """A project point in sheet millimetres from the map field's top-left."""
    (left, _), _, (_, top), _ = _sheet_field(bundle, frame)
    return ((at[0] - left) / bundle.scale * 1000.0, (top - at[1]) / bundle.scale * 1000.0)


def _along_ring(points: Sequence[Point], count: int, phase: float) -> list[Point]:
    """``count`` points spaced evenly round a ring by its own length, the
    first ``phase`` of the way round."""
    ring = [*points, points[0]] if points and points[0] != points[-1] else list(points)
    total = polyline_length(ring)
    if total <= 0 or count <= 0:
        return []
    wanted = [((phase + k / count) % 1.0) * total for k in range(count)]
    out: list[Point] = []
    for target in sorted(wanted):
        run = 0.0
        for (ax, ay), (bx, by) in pairwise(ring):
            seg = math.hypot(bx - ax, by - ay)
            if run + seg >= target and seg > 0:
                t = (target - run) / seg
                out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
                break
            run += seg
    return out


def _lep_label(code: str, lay_class: object) -> str:
    """A zone keyed by code and name, as the ePlanning legend has it."""
    name = str(lay_class or "").strip().upper()
    if name and not name.startswith(code.upper()):
        return f"{code.upper()} {name}"
    return name or curate.zone_label(code) or code.upper()


def _lep_order(code: str) -> int:
    keys = list(themes.LEP_ZONE_FILL)
    c = code.upper()
    return keys.index(c) if c in keys else len(keys)


def _rail(
    drawing: Drawing, part: str, lines: Sequence[list[Point]], t: themes.Theme, weight_mm: float
) -> None:
    """Heavy rail: a plain line, the dark line with white sleeper dashes, or
    a dotted line in the rail colour, as the theme has it."""
    for points in lines:
        if t.rail_line == "dotted":
            drawing.line(part, points, colour=t.rail, dotted=True, weight_mm=weight_mm)
            continue
        drawing.line(part, points, colour=t.rail, weight_mm=weight_mm)
        if t.rail_line == "sleepers":
            drawing.line(part, points, colour="#ffffff", dashed=True, weight_mm=weight_mm * 0.6)


def _catchments(
    drawing: Drawing, bundle: ContextBundle, frame: Frame, t: themes.Theme
) -> list[Row]:
    """The walking catchments in the theme's style, and their legend rows."""
    rows: list[Row] = []
    style = t.isochrone
    part = "Walking catchment"
    for isochrone in bundle.isochrones:
        minutes = isochrone.minutes
        colour = t.walk5 if minutes <= 5 else t.walk10
        label = {5: "400m (5-MIN WALK)", 10: "800m (10-MIN WALK)"}.get(
            minutes, f"{minutes}-MIN WALK"
        )
        rings = [frame.ring(r) for r in isochrone.rings]
        for points in rings:
            drawing.line(
                part,
                points,
                colour=colour,
                dashed=style == "dashed",
                dotted=style == "dotted",
                weight_mm={"dashed": 0.5, "dotted": 0.6, "walkers": 0.7, "labelled": 0.45}.get(
                    style, 0.6
                ),
                closed=True,
            )
        if rings:
            outer = max(rings, key=lambda r: abs(ring_area(r)))
            if style == "walkers":
                for at in _along_ring(outer, 4, 0.15 if minutes <= 5 else 0.6):
                    drawing.circle(
                        part,
                        at,
                        drawing.mm(3.4),
                        colour=colour,
                        fill=colour,
                        element_id="SA WALKER",
                    )
            else:
                i = max(range(len(outer)), key=lambda k: outer[k][1])
                top = outer[i]
                along = style in ("dotted", "labelled")
                text = (
                    f"{minutes} MIN · {minutes * 80}M"
                    if style == "labelled"
                    else f"{minutes} MIN"
                    if style == "dotted"
                    else label
                )
                angle = _along([outer[i - 1], top, outer[(i + 1) % len(outer)]]) if along else 0.0
                drawing.text(
                    part,
                    text,
                    (top[0], top[1] + drawing.mm(3)),
                    height_mm=STREET_MM,
                    angle_rad=angle,
                    colour=colour if along else INK,
                )
        kind = "dashed" if style == "dashed" else "dotted" if style == "dotted" else "line"
        rows.append(Row(kind, colour, None, label))
    return rows


def _category_row(
    cat: themes.Category, *, on_paper: bool, wash: bool, dots_mm: float | None = None
) -> Row:
    if dots_mm and on_paper and cat.id != "water":
        ink = _dot_ink(cat)
        return Row(
            "dots",
            ink,
            cat.stroke,
            cat.label,
            None if cat.texture == "dots" else cat.texture,
            cat.hatch_colour if cat.texture and cat.texture != "dots" else None,
            density=themes.ground_density(cat.fill, ink, cat.opacity),
            cell_mm=dots_mm,
        )
    return Row(
        "fill" if on_paper or not wash else "wash",
        cat.on_paper() if on_paper else cat.fill,
        cat.stroke,
        cat.label,
        cat.texture,
        cat.hatch_colour if cat.texture else None,
    )


def _dot_ink(cat: themes.Category) -> str:
    """A dotted ground's dots: the family's strong colour (the generator's
    ``dotInk``)."""
    return cat.figure or cat.stroke or cat.texture_colour or cat.fill


def _less(rings: Sequence[Sequence[Point]], hole: Sequence[Point]) -> list[list[Point]]:
    """A feature's rings with ``hole`` taken out of them: as they were where
    it misses them, a hole in the one it lies inside, and cut along it where
    it crosses an edge -- a site across two zones takes its part out of each.
    """
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    cut = Polygon(hole).buffer(0)
    shapes = [Polygon(outer, holes).buffer(0) for outer, holes in _polygons(rings, 0.0)]
    whole = unary_union([shape for shape in shapes if not shape.is_empty])
    if cut.is_empty or not whole.intersects(cut):
        return [list(ring) for ring in rings]
    left = whole.difference(cut)
    out: list[list[Point]] = []
    for part in getattr(left, "geoms", [left]):
        if part.is_empty or part.geom_type != "Polygon":
            continue
        out.append([(float(x), float(y)) for x, y in part.exterior.coords[:-1]])
        out.extend([(float(x), float(y)) for x, y in inner.coords[:-1]] for inner in part.interiors)
    return out


def _grown(rings: Sequence[Sequence[Point]], by: float) -> list[list[Point]]:
    """The rings grown outward by ``by`` with round corners: a white contour
    round a shape, drawn as a fill under it, since a line over a fill would
    cover the fill's own edge."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    shapes = [Polygon(ring).buffer(0) for ring in rings if len(ring) >= 3]
    grown = unary_union([shape for shape in shapes if not shape.is_empty]).buffer(by, 8)
    parts = getattr(grown, "geoms", [grown])
    return [[(float(x), float(y)) for x, y in part.exterior.coords[:-1]] for part in parts]


# -- the context analysis ------------------------------------------------------


@dataclass
class Place:
    """A numbered place on the context sheet: an institution or a park."""

    number: int
    name: str
    category: str
    at: Point


def _station_name(name: str) -> str:
    upper = name.upper().strip()
    return (
        upper.removesuffix("RAILWAY STATION").strip() + " TRAIN STATION"
        if upper.endswith("RAILWAY STATION")
        else upper
    )


def _stations(
    bundle: ContextBundle, frame: Frame, field: Sequence[Point], centre: Point
) -> list[tuple[Any, str, Point]]:
    """The stations on the map with their roundel's letter: ``T``, or ``T1``,
    ``T2``... nearest the site first where there is more than one, and the
    light rail's ``L`` the same way, so the key says which is which."""
    on_map = []
    for station in bundle.stations:
        at = frame.project(station.lon, station.lat)
        if point_in_ring(at[0], at[1], list(field)):
            on_map.append((station, at))
    on_map.sort(key=lambda pair: math.dist(pair[1], centre))
    out: list[tuple[Any, str, Point]] = []
    for tram in (False, True):
        group = [
            (station, at)
            for station, at in on_map
            if ("LIGHT RAIL" in station.name.upper() or "TRAM" in station.name.upper()) == tram
        ]
        letter = "L" if tram else "T"
        for i, (station, at) in enumerate(group, start=1):
            out.append((station, f"{letter}{i}" if len(group) > 1 else letter, at))
    return out


def _places(
    bundle: ContextBundle, frame: Frame, field: Sequence[Point], t: themes.Theme
) -> list[Place]:
    """Every institution and park inside the map field, numbered: the
    institutions in the legend's category order, then the open spaces, each
    name once, as the generator orders them."""
    order = [cat.id for cat in t.categories]
    candidates: list[tuple[int, int, str, str, Point]] = []
    for institution in bundle.institutions:
        rings = [frame.ring(r) for r in institution.rings]
        if not rings:
            continue
        largest = max(rings, key=lambda r: abs(ring_area(r)))
        rank = order.index(institution.category) if institution.category in order else len(order)
        candidates.append((0, rank, institution.name, institution.category, ring_centroid(largest)))
    for point in bundle.complexes:
        if point.category:
            rank = order.index(point.category) if point.category in order else len(order)
            candidates.append(
                (0, rank, point.name, point.category, frame.project(point.lon, point.lat))
            )
    for area in bundle.park_areas:
        if area.area_m2 >= 2000:
            candidates.append((1, 0, area.name, "openSpace", frame.project(area.lon, area.lat)))
    for point in bundle.park_points:
        candidates.append((1, 0, point.name, "openSpace", frame.project(point.lon, point.lat)))
    candidates.sort(key=lambda c: (c[0], c[1], c[2].upper()))
    places: list[Place] = []
    seen: set[str] = set()
    ring = list(field)
    for _group, _rank, name, category, at in candidates:
        key = name.upper().strip()
        if not key or key in seen or not point_in_ring(at[0], at[1], ring):
            continue
        seen.add(key)
        places.append(Place(len(places) + 1, key, category, at))
    return places


def _key_height_mm(rows: Sequence[Row], count: int) -> float:
    """What the key's rows take of the column, on paper, as ``_legend`` sets them."""
    many = count > 24
    size = LEGEND_MM * (0.9 if many else 1.0)
    pitch = 5.4 if many else 6.6
    wrap = max(12, int((LEGEND_COLUMN_MM - 9.0) / (size * CAPS_WIDTH)))
    return sum(pitch + (len(textwrap.wrap(row.label, wrap)) - 1) * size * 1.3 for row in rows)


def _within_the_column(
    places: list[Place], rows: Sequence[Row], stations: Sequence[Row], centre: Point
) -> list[Place]:
    """The places the legend column has room to key. Past that, the places
    nearest the site are kept and the rest go, from the map as well as the
    key -- a sheet about a site names what is around it -- and the kept ones
    are numbered again in their order."""
    budget = _map_height_mm - 30.0 - LEGEND_FOOT_MM - 12.0 - 10.0 * len(rows) - 12.0
    count = len(places) + len(stations)

    def row(place: Place) -> Row:
        return Row("disc", "", None, place.name, mark=str(place.number), key=True)

    if _key_height_mm([*map(row, places), *stations], count) <= budget:
        return places
    used = _key_height_mm(stations, count)
    keep: set[int] = set()
    for place in sorted(places, key=lambda p: math.dist(p.at, centre)):
        height = _key_height_mm([row(place)], count)
        if used + height > budget:
            break
        used += height
        keep.add(id(place))
    kept = [p for p in places if id(p) in keep]
    return [replace(p, number=i) for i, p in enumerate(kept, start=1)]


def _spread(places: list[Place], gap: float) -> None:
    """Two places on one block -- a centre and its clinic -- put their discs
    on top of each other; each such pair is pushed apart along the line
    between them until the discs just clear, a few passes for a cluster."""
    for _ in range(4):
        for i, a in enumerate(places):
            for b in places[i + 1 :]:
                dx, dy = b.at[0] - a.at[0], b.at[1] - a.at[1]
                d = math.hypot(dx, dy) or 0.01
                short = gap - d
                if short <= 0:
                    continue
                ux, uy = dx / d * short / 2, dy / d * short / 2
                a.at = (a.at[0] - ux, a.at[1] - uy)
                b.at = (b.at[0] + ux, b.at[1] + uy)


def context_drawing(
    bundle: ContextBundle, frame: Frame, theme: str | themes.Theme | None = None
) -> Drawing:
    """The context sheet as elements: zoning wash, institutions, transport,
    walking catchments, labels, the site on top, and a legend of what is there.

    ``theme`` is the house style it is drawn in (``site.theme``): the palette,
    the inks and the line styles. What is drawn is the same in every theme.
    """
    t = theme if isinstance(theme, themes.Theme) else themes.theme(theme)
    drawing = Drawing(bundle.scale, CONTEXT_WORD, text_scale=t.text_scale)
    placer = Placer()
    present: dict[str, themes.Category] = {}
    on_paper = t.on_paper
    # The photo under everything, unless the theme sits on paper. Over it the
    # zoning is a wash rather than a coat, as on the office's sheets, so the
    # streets stay visible through it. A theme that tones the photo grey has
    # its veil baked into the tiles; one that keeps the colours is washed
    # back with a white percentage fill instead.
    wash = False
    if not on_paper:
        grey = t.aerial_tone == "grey"
        wash = _aerial(drawing, bundle, frame, grey=grey, veil=t.veil if grey else 0.0)
        if wash and not grey and t.veil > 0.0:
            drawing.fill(
                "Aerial",
                [_sheet_field(bundle, frame)],
                "#ffffff",
                contour="#ffffff",
                wash=True,
                element_id="SA AERIAL WASH",
            )

    field = _fetched_field(bundle, frame)

    # A theme can lay its grounds as a field of dots in the family's strong
    # colour (Kingfisher), on paper only: on white, so a ground laid over
    # another does not let the one under it show through (D227).
    dots_mm = t.ground_dots_mm if on_paper else None

    # Every ground laid, for the buildings to take their family's ink from.
    tinted: list[
        tuple[str, themes.Category, list[list[Point]], tuple[float, float, float, float]]
    ] = []

    def tint(
        part: str, rings: Sequence[Sequence[Point]], cat: themes.Category, ident: str
    ) -> list[list[Point]]:
        rings = _clipped(rings, field)
        if not rings:
            return []
        present[cat.id] = cat
        xs = [x for ring in rings for x, _ in ring]
        ys = [y for ring in rings for _, y in ring]
        tinted.append((part, cat, rings, (min(xs), min(ys), max(xs), max(ys))))
        if dots_mm and cat.id != "water":
            ink = _dot_ink(cat)
            drawing.fill(
                part,
                rings,
                "#ffffff",
                contour=cat.stroke or "#ffffff",
                weight_mm=0.5 if cat.stroke else None,
                element_id=ident,
                # a dotted ground is already dots: a dot texture over it would only muddy it
                texture=None if cat.texture == "dots" else cat.texture,
                texture_colour=cat.hatch_colour,
            )
            drawing.dot_field(
                part, rings, ink, themes.ground_density(cat.fill, ink, cat.opacity), dots_mm
            )
            return rings
        colour = cat.on_paper() if on_paper else cat.fill
        drawing.fill(
            part,
            rings,
            colour,
            contour=cat.stroke or colour,
            element_id=ident,
            wash=wash,
            texture=cat.texture,
            texture_colour=(
                themes.blend(cat.hatch_colour, colour, TEXTURE_STRENGTH)
                if on_paper
                else cat.hatch_colour
            ),
        )
        return rings

    def ground_at(x: float, y: float) -> themes.Category | None:
        """The category of the ground a point stands on: an institution's
        parcel before the zone under it, as the generator takes it."""
        for wanted in ("Institutions", "Zoning"):
            for part, cat, rings, (x0, y0, x1, y1) in tinted:
                if part == wanted and x0 <= x <= x1 and y0 <= y <= y1:
                    if point_in_rings(x, y, rings):
                        return cat
        return None

    # Zoning first, so everything else sits over it: the theme's categories,
    # or each zone in its own ePlanning colour, keyed by code.
    lep_seen: dict[str, str] = {}
    for feature in bundle.zoning["features"]:
        props = feature["properties"]
        code = props.get("SYM_CODE")
        rings = [frame.ring(r) for r in rings_of(feature.get("geometry"))]
        if not rings or not code:
            continue
        if t.zoning == "lep":
            rings = _clipped(rings, field)
            if not rings:
                continue
            label = _lep_label(str(code), props.get("LAY_CLASS"))
            lep_seen[str(code)] = label
            colour = themes.zone_fill(str(code))
            drawing.fill(
                "Zoning", rings, colour, contour=colour, element_id=f"SA {label}", wash=wash
            )
            continue
        identifier = curate.zone_to_category(code)
        if not identifier:
            continue
        cat = t.category(identifier)
        tint("Zoning", rings, cat, f"SA {cat.label} ({code})")

    # One parcel once. Fifty named complexes around a hospital resolve to the
    # hospital's own parcel, and the first run drew it seventy times over. On
    # the statutory colours no institution tint is laid over the zoning.
    drawn: set[tuple[tuple[float, float], ...]] = set()
    grounds: list[list[list[Point]]] = []
    for institution in bundle.institutions:
        key = tuple((round(x, 6), round(y, 6)) for x, y in institution.rings[0][:8])
        if key in drawn or t.zoning == "lep":
            continue
        drawn.add(key)
        cat = t.category(institution.category)
        laid = tint(
            "Institutions",
            [frame.ring(r) for r in institution.rings],
            cat,
            f"SA {cat.label}: {institution.name}",
        )
        if laid:
            grounds.append(laid)
    if on_paper and grounds:
        # An institution's ground is laid over its zone's, and a fill cannot
        # cover a line: the zone's dots and textures are cut under it. On
        # every paper sheet, not only a dotted one: a school in a hatched
        # zone had the zone's hatch across its own (D233).
        zoning = [line for line in drawing.lines if line.part == "Zoning"]
        rest = [line for line in drawing.lines if line.part != "Zoning"]
        drawing.lines[:] = [*_cut_under(zoning, grounds), *rest]

    if t.zoning != "lep":
        railway = t.category("railway")
        for feature in bundle.rail_corridors["features"]:
            rings = [frame.ring(r) for r in rings_of(feature.get("geometry"))]
            if rings and dots_mm:
                tint("Railway", rings, railway, "SA RAILWAY TRACKS")
            elif rings:
                present["railway"] = railway
                drawing.fill(
                    "Railway",
                    rings,
                    railway.on_paper() if on_paper else railway.fill,
                    contour=railway.stroke,
                    element_id="SA RAILWAY TRACKS",
                    texture=railway.texture,
                    texture_colour=railway.hatch_colour,
                )

    heritage = t.category("heritage")
    for feature in bundle.heritage["features"]:
        if not str(feature["properties"].get("LAY_CLASS") or "Item").startswith("Item"):
            continue
        rings = [frame.ring(r) for r in rings_of(feature.get("geometry"))]
        if rings:
            present["heritage"] = heritage
            drawing.fill(
                "Heritage",
                rings,
                t.heritage,
                contour=t.heritage,
                hatch=True,
                weight_mm=0.25,
                element_id="SA GENERAL HERITAGE SITE",
            )

    # The streets: white strips over the tints on paper, the road reserve
    # scaled from the register's function hierarchy; the centre lines in the
    # road ink; or nothing, where the photograph shows them -- unless there is
    # no photograph after all, when the centre lines come back.
    streets = t.streets if (t.streets != "none" or wash) else "lines"
    if streets == "white":
        strips: list[list[list[Point]]] = []
        edges: list[Line] = []
        edge_ink = themes.blend(t.rule, "#ffffff", ROAD_EDGE_STRENGTH)
        for road in bundle.roads:
            ring = frame.ring(road.coords)
            half = _reserve_m(road.hierarchy) / 2.0
            for strip in _strips(ring, half):
                drawing.fill(
                    "Streets", [strip], "#ffffff", contour="#ffffff", element_id="SA STREET"
                )
                strips.append([strip])
            # The road's border, asked for (D233): white on a pale ground had
            # no edge to see. The strip's own outline a hand's width out, so
            # that what of it runs inside another road -- every junction, and
            # each end -- is cut away and the roads run into each other open.
            for outline in _strips(ring, half + ROAD_EDGE_OUT_M):
                edges.append(
                    Line(
                        drawing.layer("Streets"),
                        [*outline, outline[0]],
                        edge_ink,
                        False,
                        0.18,
                        False,
                        "Streets",
                    )
                )
        drawing.lines.extend(_cut_under(edges, strips))

    lot_colour = (
        "#ffffff"
        if t.lots == "white"
        else themes.blend(t.cadastre, "#ffffff", LOT_STRENGTH)
        if on_paper
        else t.cadastre
    )
    for feature in bundle.all_lots["features"]:
        for ring in rings_of(feature.get("geometry")):
            drawing.line(
                "Cadastre",
                frame.ring(ring),
                colour=lot_colour,
                closed=True,
                weight_mm=t.lot_width_mm,
            )

    # The neighbours, as the paper sheets of site-analyst.com draw them: white
    # over the cadastre in a hairline of the ink of the ground they stand on
    # (D155; it was the cadastre's grey on every ground, D233), or filled in
    # that ink inside a white edge (Kingfisher); one on no tinted ground is
    # edged in the road ink, or a quiet grey. Cut to the field as the zoning
    # is; courtyards stay open. A fill cannot cover a line in Archicad, so
    # every line drawn so far -- the lots, and the textures of the tints -- is
    # cut where it runs under a roof instead.
    roofs: list[list[list[Point]]] = []
    if t.buildings in ("white", "colour"):
        for building in bundle.buildings:
            if len(building.ring) < 3:
                continue
            rings = _clipped(
                [frame.ring(building.ring), *(frame.ring(hole) for hole in building.holes)],
                field,
            )
            if not rings:
                continue
            outer = rings[0]
            under = ground_at(
                sum(x for x, _ in outer) / len(outer), sum(y for _, y in outer) / len(outer)
            )
            if t.buildings == "colour":
                drawing.fill(
                    "Buildings",
                    rings,
                    (under.figure if under else None) or "#d9d9d6",
                    contour="#ffffff",
                    weight_mm=0.4,
                    element_id="SA BUILDING",
                )
            else:
                drawing.fill(
                    "Buildings",
                    rings,
                    "#ffffff",
                    contour=themes.blend(
                        (under.figure or under.fill) if under else t.road,
                        "#ffffff",
                        ROOF_EDGE_STRENGTH,
                    ),
                    weight_mm=0.13,
                    element_id="SA BUILDING",
                )
            roofs.append(rings)
        drawing.lines[:] = _cut_under(drawing.lines, roofs)

    if streets == "lines":
        for road in bundle.roads:
            drawing.line("Roads", frame.ring(road.coords), colour=t.road, weight_mm=0.18)
    _rail(drawing, "Railway", [frame.ring(line) for line in bundle.rail_lines.train], t, 0.5)
    for line in bundle.rail_lines.tram:
        drawing.line("Railway", frame.ring(line), colour=t.tram, dashed=True, weight_mm=0.5)
    for line in bundle.bus.routes:
        drawing.line(
            "Bus routes",
            frame.ring(line),
            colour=t.bus_route,
            dashed=t.bus_line == "dashed",
            dotted=t.bus_line == "dotted",
            weight_mm=0.3,
        )
    for line in bundle.bus.tram_routes:
        drawing.line("Bus routes", frame.ring(line), colour=t.tram, dashed=True, weight_mm=0.3)

    catchment_rows = _catchments(drawing, bundle, frame, t)

    # The legend's own rows, before the key: the key is cut to what they
    # leave of the column, so they are counted first.
    mark = t.site_mark
    rows: list[Row] = [
        Row("dashed fill", themes.blend(mark.ink, "#ffffff", mark.opacity), mark.ink, "SITE")
        if mark
        else Row("dashed", t.site, None, "SITE")
    ]
    for code, label in sorted(lep_seen.items(), key=lambda pair: _lep_order(pair[0])):
        rows.append(Row("wash" if wash else "fill", themes.zone_fill(code), None, label))
    rows += [
        Row("hatch", t.heritage, t.heritage, cat.label)
        if cat.id == "heritage"
        else _category_row(cat, on_paper=on_paper, wash=wash, dots_mm=dots_mm)
        for cat in t.categories
        if cat.id in present and cat.id != "site"
    ]
    if roofs:
        # Filled as on the map; an edge of the map's white is not seen on paper.
        inked = t.buildings == "colour"
        edge = "#9a9a96" if inked or t.cadastre.lower() == "#ffffff" else t.cadastre
        rows.append(
            Row("fill", "#d9d9d6" if inked else "#ffffff", edge, "BUILDING FOOTPRINTS (OSM)")
        )
    numbered = t.places == "numbers"
    solid = t.roundel == "solid"
    roundel_kind = "disc" if solid else "ring"
    if bundle.stations:
        rows.append(Row(roundel_kind, t.site, None, "TRAIN STATION", mark="T"))
    if bundle.bus.stops:
        rows.append(Row(roundel_kind, t.transit, None, "BUS STOP", mark="B"))
    if bundle.bus.routes:
        rows.append(
            Row("dotted" if t.bus_line == "dotted" else "dashed", t.bus_route, None, "BUS ROUTE")
        )
    rows += catchment_rows

    # Stops and stations: a letter in a circle, the office's own symbol.
    radius = drawing.mm(ROUNDEL_MM)
    for stop in bundle.bus.stops:
        at = frame.project(stop.lon, stop.lat)
        _roundel(drawing, "Bus stops", at, "B", t.transit, "BUS STOP", solid=solid)
        placer.reserve(at[0], at[1], radius * 2, radius * 2)
    for stop in bundle.bus.tram_stops:
        at = frame.project(stop.lon, stop.lat)
        _roundel(drawing, "Stations", at, "L", t.tram, "TRAM STOP", solid=solid)
    field = _fetched_field(bundle, frame)
    centre = frame.project(*bundle.centre_lonlat)
    stations = _stations(bundle, frame, field, centre) if numbered else []
    labels = {id(station): label for station, label, _at in stations}
    station_keys: list[Row] = []
    for station in bundle.stations:
        at = frame.project(station.lon, station.lat)
        tram = "LIGHT RAIL" in station.name.upper() or "TRAM" in station.name.upper()
        colour = t.tram if tram else t.site
        letter = labels.get(id(station), "L" if tram else "T")
        _roundel(
            drawing,
            "Stations",
            at,
            letter,
            colour,
            "LIGHT RAIL STOP" if tram else "TRAIN STATION",
            solid=solid,
        )
        placer.reserve(at[0], at[1], radius * 2, radius * 2)
        if numbered:
            # The name is in the key, not on the map: the only words on the
            # map are the street names.
            if id(station) in labels:
                station_keys.append(
                    Row(
                        roundel_kind,
                        colour,
                        None,
                        _station_name(station.name),
                        mark=letter,
                        key=True,
                    )
                )
            continue
        name = _wrapped(station.name.upper())
        spot = placer.place(
            at[0],
            at[1] + drawing.mm(10),
            _text_width_m(drawing, name, LABEL_MM),
            _text_height_m(drawing, name, LABEL_MM),
            step=drawing.mm(4),
            max_radius=drawing.mm(20),
        )
        if spot:
            drawing.text("Labels", name, spot, height_mm=LABEL_MM, colour=t.street_ink)

    if numbered:
        # Every institution and park a number in a disc, the names in the key:
        # as site-analyst.com's sheets have them (D138).
        places = _places(bundle, frame, field, t)
        places = _within_the_column(places, rows, station_keys, centre)
        _spread(places, drawing.mm(PLACE_MM) * 2 + drawing.mm(0.6))
        for place in places:
            ink = t.disc_park_ink if place.category == "openSpace" else t.disc_ink
            drawing.circle(
                "Labels",
                place.at,
                drawing.mm(PLACE_MM),
                colour=ink,
                fill=ink,
                weight_mm=0.2,
                element_id=f"SA PLACE {place.number}: {place.name}"[:255],
            )
            drawing.text(
                "Labels",
                str(place.number),
                place.at,
                height_mm=LABEL_MM * (0.85 if place.number > 9 else 1.0),
                colour="#ffffff",
            )
            size = drawing.mm(PLACE_MM) * 2
            placer.reserve(place.at[0], place.at[1], size, size)
            rows.append(Row("disc", ink, None, place.name, mark=str(place.number), key=True))
        rows += station_keys
    else:
        # Place names before street names: they belong to a parcel and cannot move.
        seen: set[str] = set()
        named: list[tuple[str, Point]] = [
            (area.name.upper(), frame.project(area.lon, area.lat)) for area in bundle.park_areas
        ]
        named += [
            (p.name.upper(), frame.project(p.lon, p.lat))
            for p in bundle.park_points
            if p.name.upper() not in {a.name.upper() for a in bundle.park_areas}
        ]
        named += [
            (p.name.upper(), frame.project(p.lon, p.lat)) for p in bundle.complexes if p.category
        ]
        for label, at in named:
            if label in seen:
                continue
            seen.add(label)
            text = _wrapped(label)
            spot = placer.place(
                at[0],
                at[1],
                _text_width_m(drawing, text, LABEL_MM),
                _text_height_m(drawing, text, LABEL_MM),
                step=drawing.mm(4),
                max_radius=drawing.mm(16),
            )
            if spot:
                drawing.text("Labels", text, spot, height_mm=LABEL_MM, colour=t.street_ink)

    # A disc is a fill and every line is drawn over one, so the hatches and
    # the lots ran through its number.
    discs = [
        fill.rings
        for fill in drawing.fills
        if fill.part in ("Bus stops", "Stations") or fill.element_id.startswith("SA PLACE ")
    ]
    drawing.lines[:] = _cut_under(drawing.lines, discs)

    _street_labels(
        drawing,
        frame,
        bundle.roads,
        placer,
        part="Road names",
        height_mm=STREET_MM,
        arrows=t.street_labels == "band",
        ink=t.street_ink,
    )

    site = t.category("site")
    present["site"] = site
    if mark:
        _site_mark(drawing, bundle, frame, mark)
    for feature in [] if mark else bundle.site_lots["features"]:
        for ring in rings_of(feature.get("geometry")):
            points = frame.ring(ring)
            # A wash with a heavy dashed edge, and no word on it: the legend
            # says what the colour is.
            drawing.fill(
                "Site",
                [points],
                site.on_paper() if on_paper else site.fill,
                contour=t.site,
                wash=not on_paper,
                element_id="SA SITE",
            )
            drawing.line("Site", points, colour=t.site, dashed=True, weight_mm=0.9, closed=True)

    legend_at = _furniture_of_sheet(drawing, bundle, frame, title="CONTEXT ANALYSIS")
    _legend(drawing, rows, legend_at, title="CONTEXT ANALYSIS")
    return drawing


def _site_mark(
    drawing: Drawing, bundle: ContextBundle, frame: Frame, mark: themes.SiteMark
) -> None:
    """The site marked as Kingfisher's site sheet marks it (D227): the lot on
    white inside a white contour that lifts it off the tints round it, in a
    pale tint of the mark's ink inside a dash-dot line of it; and what stands
    on the lot in the full ink, or white, hatched in it inside a fine line of
    it, each in a white edge of its own. Every line drawn under the lot --
    a zone's dots and textures, the cadastre -- is cut away, as the white
    under the lot would cover it on paper."""
    lots = [
        frame.ring(r) for f in bundle.site_lots["features"] for r in rings_of(f.get("geometry"))
    ]
    lots = [ring for ring in lots if len(ring) >= 3]
    if not lots:
        return
    halo = _grown(lots, drawing.mm(mark.contour_mm))
    drawing.lines[:] = _cut_under(drawing.lines, [[ring] for ring in halo])
    for ring in halo:
        drawing.fill("Site", [ring], "#ffffff", contour="#ffffff", element_id="SA SITE CONTOUR")
    for ring in lots:
        drawing.fill(
            "Site",
            [ring],
            themes.blend(mark.ink, "#ffffff", mark.opacity),
            contour=mark.ink,
            weight_mm=mark.line_mm,
            dashed=True,
            element_id="SA SITE",
        )
    site_lonlat = [r for f in bundle.site_lots["features"] for r in rings_of(f.get("geometry"))]
    for building in bundle.buildings:
        on_site = sum(point_in_ring(building.lon, building.lat, r) for r in site_lonlat) % 2 == 1
        if not on_site or len(building.ring) < 3:
            continue
        rings = [frame.ring(building.ring), *(frame.ring(hole) for hole in building.holes)]
        for ring in _grown(rings[:1], drawing.mm(0.6)):
            drawing.fill("Site", [ring], "#ffffff", contour="#ffffff", element_id="SA SITE CONTOUR")
        if mark.figure == "hatch":
            drawing.fill(
                "Site",
                rings,
                "#ffffff",
                contour=mark.ink,
                weight_mm=0.5,
                element_id="SA SITE BUILDING",
                texture="lines",
                texture_colour=mark.ink,
                texture_step_mm=1.2,
                texture_weight_mm=0.25,
            )
        else:
            drawing.fill("Site", rings, mark.ink, contour=mark.ink, element_id="SA SITE BUILDING")


# -- the site analysis ----------------------------------------------------------


def _zone_pattern(cat: themes.Category) -> themes.Hatch:
    """A zone's hatch where every zone is drawn in one ink: its category's
    own, or its texture's kind at the usual spacing (the generator's
    ``zoneHatch``)."""
    if cat.hatch is not None:
        return cat.hatch
    return themes.Hatch(cat.texture if cat.texture in ("dots", "cross") else "lines")


def _crescent_bitmap(
    drawing: Drawing,
    part: str,
    ring: Sequence[Point],
    centre: Point,
    radius: float,
    start: float,
    span: float,
    cell_mm: float,
    weight: tuple[float, float],
    band: tuple[str, str],
    element_id: str,
) -> int:
    """A crescent filled as the generator's bitmap (D227): the dither's
    density ``weight[0] + weight[1] * sin(pi u)`` at the share ``u`` of the
    way along it, so it is thin at its points and densest at its middle, and
    each dot coloured from ``band[0]`` where the crescent's ends meet to
    ``band[1]`` at its middle, in five steps, so the sheet's pens are not
    spent on a gradient."""

    def along(x: float, y: float) -> float:
        turned = (math.atan2(y - centre[1], x - centre[0]) - start) * (1 if span >= 0 else -1)
        return min(1.0, (turned % (2 * math.pi)) / (abs(span) or 1.0))

    def density(x: float, y: float) -> float:
        return DOT_DENSE * (weight[0] + weight[1] * math.sin(math.pi * along(x, y)))

    ends = [
        (centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a))
        for a in (start, start + span)
    ]
    mid = ((ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2)
    noon = (
        centre[0] + radius * math.cos(start + span / 2),
        centre[1] + radius * math.sin(start + span / 2),
    )
    axis = (noon[0] - mid[0], noon[1] - mid[1])
    reach = axis[0] ** 2 + axis[1] ** 2 or 1.0
    steps = [themes.blend(band[1], band[0], k / 4) for k in range(5)]

    def colour(x: float, y: float) -> str:
        t = ((x - mid[0]) * axis[0] + (y - mid[1]) * axis[1]) / reach
        return steps[round(max(0.0, min(1.0, t)) * 4)]

    return drawing.bitmap(part, ring, cell_mm, density, colour, element_id)


def _zigzag(points: Sequence[Point], amplitude: float, step: float) -> list[Point]:
    """A noise-source band: the line, jogged side to side along its length."""
    out: list[Point] = []
    side = 1.0
    for (ax, ay), (bx, by) in pairwise(points):
        length = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = -(by - ay) / length, (bx - ax) / length
        count = max(1, int(length / step))
        if not out:
            out.append((ax, ay))
        for i in range(count):
            t0, t1 = i / count, (i + 1) / count
            mid = (t0 + t1) / 2
            out.append(
                (
                    ax + (bx - ax) * mid + nx * amplitude * side,
                    ay + (by - ay) * mid + ny * amplitude * side,
                )
            )
            out.append((ax + (bx - ax) * t1, ay + (by - ay) * t1))
            side = -side
    return out


def _arrow(
    drawing: Drawing,
    part: str,
    tail: Point,
    head: Point,
    *,
    colour: str,
    size_m: float,
    dashed: bool = False,
) -> None:
    drawing.line(part, [tail, head], colour=colour, dashed=dashed, weight_mm=0.5)
    angle = math.atan2(head[1] - tail[1], head[0] - tail[0])
    for spread in (-0.42, 0.42):
        drawing.line(
            part,
            [
                (
                    head[0] - math.cos(angle + spread) * size_m,
                    head[1] - math.sin(angle + spread) * size_m,
                ),
                head,
            ],
            colour=colour,
            weight_mm=0.5,
        )


def _tint(colour: str, opacity: float, on_paper: bool) -> tuple[str, bool]:
    """A colour at an opacity as Archicad can draw it: on paper blended over
    white and solid; over the photograph the colour itself, as a wash."""
    if opacity >= 1.0:
        return colour, False
    if on_paper:
        return themes.blend(colour, "#ffffff", opacity), False
    return colour, True


def _noise(
    drawing: Drawing,
    bundle: SiteBundle,
    frame: Frame,
    look: themes.SiteLook,
    site: Sequence[Point],
    centroid: Point,
) -> None:
    """Noise along each busy road (hierarchy 4 and under, one run a name)
    and the longest line of each railway, in the theme's hand.

    As the sheets were first drawn, a zigzag on the road's own line. As the
    generator draws it (``siteSheet.ts``), beside the source on the site's
    side and broken where it would cross the site or leave the sheet: a
    white band in the noise pen, swaying and swelling a little along its
    length but never pinching shut, or the office's sharp zigzag, a tooth
    every 1.2 mm.
    """
    mm = drawing.mm
    sources: list[list[Point]] = []
    named: set[str] = set()
    for road in bundle.roads:
        if road.hierarchy > 4 or road.name in named:
            continue
        named.add(road.name)
        sources.append(frame.ring(road.coords))
    for group in (bundle.rail_lines.train, bundle.rail_lines.tram):
        if group:
            sources.append(max((frame.ring(line) for line in group), key=polyline_length))
    if look.noise == "centre":
        for points in sources:
            drawing.line("Noise", _zigzag(points, mm(1.1), mm(2.4)), colour=look.noise_pen)
        return
    field = _fetched_field(bundle, frame)

    def clear(pt: Point) -> bool:
        inside_site = bool(site) and point_in_ring(pt[0], pt[1], list(site))
        return point_in_ring(pt[0], pt[1], field) and not inside_site

    for k, points in enumerate(sources, start=1):
        seed = k * 1.7
        samples: list[tuple[Point, Point, float]] = []
        run = 0.0
        for (ax, ay), (bx, by) in pairwise(points):
            length = math.hypot(bx - ax, by - ay)
            if not length:
                continue
            n = (-(by - ay) / length, (bx - ax) / length)
            d = 0.0
            while d < length:
                t = d / length
                samples.append(((ax + (bx - ax) * t, ay + (by - ay) * t), n, (run + d) / mm(1)))
                d += mm(0.8)
            run += length
        if len(samples) < 2:
            continue
        mid, normal, _ = samples[len(samples) // 2]
        towards = (centroid[0] - mid[0]) * normal[0] + (centroid[1] - mid[1]) * normal[1]
        side = 1.0 if towards >= 0 else -1.0
        if look.noise == "zigzag":
            teeth: list[Point] = []
            nxt, up = 0.0, 1.0
            for (px, py), (nx, ny), t in samples:
                if t < nxt:
                    continue
                nxt, up = t + 1.2, -up
                offset = mm(side * 10.0 + up * 2.0)
                at = (px + nx * offset, py + ny * offset)
                if not clear(at):
                    drawing.line("Noise", teeth, colour=look.noise_pen, weight_mm=0.5)
                    teeth = []
                    continue
                teeth.append(at)
            drawing.line("Noise", teeth, colour=look.noise_pen, weight_mm=0.5)
            continue
        left: list[Point] = []
        right: list[Point] = []
        for (px, py), (nx, ny), t in samples:
            offset = mm(side * 11.0 + 1.6 * math.sin(t / 11.0 + seed * 1.3))
            centre = (px + nx * offset, py + ny * offset)
            if not clear(centre):
                _noise_band(drawing, left, right, look.noise_pen)
                left, right = [], []
                continue
            half = mm(2.3 + 0.55 * math.sin(t / 9.5 + seed) + 0.3 * math.sin(t / 4.6 + seed * 2.1))
            left.append((centre[0] + nx * half, centre[1] + ny * half))
            right.append((centre[0] - nx * half, centre[1] - ny * half))
        _noise_band(drawing, left, right, look.noise_pen)


def _noise_band(drawing: Drawing, left: Sequence[Point], right: Sequence[Point], pen: str) -> None:
    """One run of the noise band: white, in a fine line of the noise pen."""
    if len(left) > 3:
        drawing.fill(
            "Noise",
            [[*left, *right[::-1]]],
            "#ffffff",
            contour=pen,
            weight_mm=0.35,
            element_id="SA NOISE",
        )


def _significant_corners(ring: Sequence[Point], threshold_deg: float = 12.0) -> list[int]:
    """Vertices where the boundary turns; a survey corner, not a digitising node."""
    keep: list[int] = []
    n = len(ring)
    for i in range(n):
        a, b, c = ring[i - 1], ring[i], ring[(i + 1) % n]
        first = math.atan2(b[1] - a[1], b[0] - a[0])
        second = math.atan2(c[1] - b[1], c[0] - b[0])
        turn = abs(math.degrees(second - first)) % 360
        if turn > 180:
            turn = 360 - turn
        if turn > threshold_deg:
            keep.append(i)
    return keep if len(keep) >= 3 else list(range(n))


def _tree_id(tree: Tree) -> str:
    """What the tree is, as a schedule of the sheet's trees would read it:
    ``SA TREE Brush Box (Lophostemon confertus), canopy 4 m, 10 m high, trunk
    18 cm``. The sheet draws the canopy; the rest is here or nowhere."""
    name = (
        f"{tree.common} ({tree.species})"
        if tree.common and tree.species
        else tree.common or tree.species or ""
    )
    parts = [f"SA TREE {name}".rstrip()]
    if tree.canopy_from == NOMINAL:
        parts.append(f"canopy not recorded, {tree.canopy_m:g} m shown")
    else:
        how = " estimated" if tree.canopy_from == ESTIMATED else ""
        parts.append(f"canopy {round(tree.canopy_m, 1):g} m{how}")
    if tree.height_m:
        parts.append(f"{round(tree.height_m, 1):g} m high")
    if tree.dbh_cm:
        parts.append(f"trunk {round(tree.dbh_cm):g} cm")
    return ", ".join(parts)


@dataclass(frozen=True)
class _Solstices:
    """What the climate marks share: the site's centre, the bearing the sun
    rises at on each solstice, and the two arcs' radii, the summer outer."""

    centroid: Point
    winter: float
    summer: float
    outer: float
    inner: float


def _solstices(bundle: SiteBundle, centroid: Point, map_w: float, map_h: float) -> _Solstices:
    lat_r = math.radians(abs(bundle.centre_lonlat[1]))
    declination = math.radians(23.44)

    def rise_azimuth(dec: float) -> float:
        return math.degrees(math.acos(max(-1.0, min(1.0, math.sin(dec) / math.cos(lat_r)))))

    outer = min(map_w, map_h) * 0.42
    return _Solstices(
        centroid, rise_azimuth(declination), rise_azimuth(-declination), outer, outer * 0.72
    )


def _on_arc(frame: Frame, centroid: Point, bearing: float, radius: float) -> Point:
    dx, dy = frame.direction(bearing)
    return (centroid[0] + dx * radius, centroid[1] + dy * radius)


def _arc(
    frame: Frame, centroid: Point, rise: float, radius: float, step: float = 4.0
) -> list[Point]:
    """The sun's path from its rise bearing over north to its set, as points."""
    points: list[Point] = []
    bearing = rise
    while bearing >= -rise:
        points.append(_on_arc(frame, centroid, bearing, radius))
        bearing -= step
    return points


def _arc_band(
    frame: Frame,
    centroid: Point,
    rise: float,
    radius: float,
    half: float,
    dash: float = 0.0,
    gap: float = 0.0,
) -> list[list[Point]]:
    """The sun's path from its rise bearing over north to its set as a band
    ``half`` either side of ``radius``: one ring, or a ring per dash where
    ``dash`` is given, ``gap`` between them, all along the arc's length."""
    span = 2.0 * rise
    length = math.radians(span) * radius
    if length <= 0:
        return []
    pieces: list[tuple[float, float]] = []
    if dash <= 0:
        pieces.append((0.0, length))
    else:
        start = 0.0
        while start < length:
            pieces.append((start, min(length, start + dash)))
            start += dash + gap
    out: list[list[Point]] = []
    for a, b in pieces:
        steps = max(2, math.ceil((b - a) / radius * 180 / math.pi / 2))
        bearings = [rise - span * (a + (b - a) * i / steps) / length for i in range(steps + 1)]
        outer = [_on_arc(frame, centroid, br, radius + half) for br in bearings]
        inner = [_on_arc(frame, centroid, br, radius - half) for br in bearings[::-1]]
        out.append(outer + inner)
    return out


def _angle_of(frame: Frame, bearing: float) -> float:
    """A compass bearing as the project frame's own angle, from +x anticlockwise."""
    dx, dy = frame.direction(bearing)
    return math.atan2(dy, dx)


def _solstice_hours(lat_deg: float) -> tuple[list[tuple[float, str]], list[tuple[float, str]]]:
    """The sun's bearing at each solar hour it is up on the two solstices,
    winter then summer, with the hour's name."""
    phi = math.radians(lat_deg)
    winter_dec = 23.44 if lat_deg < 0 else -23.44

    def marks_for(dec_deg: float) -> list[tuple[float, str]]:
        dec = math.radians(dec_deg)
        out: list[tuple[float, str]] = []
        for hour in range(5, 20):
            h = math.radians((hour - 12) * 15)
            up = math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(h) > 0.02
            if not up:
                continue
            az = (
                math.degrees(
                    math.atan2(
                        math.sin(h), math.cos(h) * math.sin(phi) - math.tan(dec) * math.cos(phi)
                    )
                )
                + 180
            )
            if az > 180:
                az -= 360
            label = f"{hour}AM" if hour < 12 else "12PM" if hour == 12 else f"{hour - 12}PM"
            out.append((az, label))
        return out

    return marks_for(winter_dec), marks_for(-winter_dec)


def _climate_radius(
    drawing: Drawing, bundle: SiteBundle, frame: Frame, centroid: Point, site: Sequence[Point]
) -> float:
    """The climate circle's radius: clear of the lot with room for the suns'
    names inside it, and short of the sheet's edge with the winds' names and
    north outside it."""
    mm = drawing.mm
    reach = max((math.dist(centroid, pt) for pt in site), default=mm(20))
    cx, cy = _sheet_mm(bundle, frame, centroid)
    room = min(cx, _map_width_mm - cx, cy, _map_height_mm - cy) - (5 + 16)
    wanted = max(reach * 1.3, reach + mm(17 + 17 + 13.8 + 30 + 7))
    return max(mm(40), min(wanted, mm(room)))


def _suns(
    drawing: Drawing,
    frame: Frame,
    placer: Placer,
    look: themes.SiteLook,
    sol: _Solstices,
    lat_deg: float,
) -> None:
    """The sun paths and the four suns, in the theme's hand."""
    mm = drawing.mm
    c = sol.centroid
    suns = (
        (sol.winter, sol.inner, "WINTER\nSUNRISE", "W\nAM"),
        (-sol.winter, sol.inner, "WINTER\nSUNSET", "W\nPM"),
        (sol.summer, sol.outer, "SUMMER\nSUNRISE", "S\nAM"),
        (-sol.summer, sol.outer, "SUMMER\nSUNSET", "S\nPM"),
    )
    summer_arc = _arc(frame, c, sol.summer, sol.outer)
    winter_arc = _arc(frame, c, sol.winter, sol.inner)

    if look.sun == "discs":
        # Winter inner, summer outer, discs with rays at rise and set, N at the top.
        drawing.stroke(
            "Sun path", summer_arc, colour=look.sun_pen, width_mm=0.9, element_id="SA SUN PATH"
        )
        drawing.stroke(
            "Sun path",
            winter_arc,
            colour=look.sun_pen,
            width_mm=0.9,
            dash_mm=(2.5, 1.2),
            element_id="SA SUN PATH",
        )
        for bearing, radius, _name, short in suns:
            at = _on_arc(frame, c, bearing, radius)
            for degrees in range(0, 360, 30):
                theta = math.radians(degrees)
                drawing.line(
                    "Sun path",
                    [
                        (at[0] + mm(6.0) * math.cos(theta), at[1] + mm(6.0) * math.sin(theta)),
                        (at[0] + mm(10.0) * math.cos(theta), at[1] + mm(10.0) * math.sin(theta)),
                    ],
                    colour=look.sun_pen,
                    weight_mm=1.0,
                )
            drawing.circle("Sun path", at, mm(6.0), colour=look.sun_fill, fill=look.sun_fill)
            drawing.text(
                "Sun path",
                short,
                (at[0], at[1] - mm(SUN_MM * 0.9)),
                height_mm=SUN_MM,
                colour=look.sun_ink,
            )
            placer.reserve(at[0], at[1], mm(22), mm(22))
        north = _on_arc(frame, c, 0.0, sol.outer)
        drawing.circle("Sun path", north, mm(6.0), colour=look.sun_fill, fill=look.sun_fill)
        drawing.text(
            "Sun path",
            "N",
            (north[0], north[1] - mm(SUN_MM * 0.45)),
            height_mm=SUN_MM,
            colour=look.sun_ink,
        )
        return

    if look.sun == "circle":
        return  # drawn with the climate circle, below

    if look.sun == "crown":
        # Drawn as the winds and the telescopes are: a white band 2 mm wide in
        # a fine outline of the pen, summer's whole and winter's broken into
        # 6 mm dashes with 5 mm between them (siteSheet.ts).
        for rise, radius, dashes in ((sol.summer, sol.outer, False), (sol.winter, sol.inner, True)):
            for piece in _arc_band(
                frame, c, rise, radius, mm(1.0), mm(6) if dashes else 0.0, mm(5)
            ):
                drawing.fill(
                    "Sun path",
                    [piece],
                    "#ffffff",
                    contour=look.sun_pen,
                    weight_mm=MARK_PEN_MM,
                    element_id="SA SUN PATH",
                )
    elif look.sun == "drawn":
        # The office's drawn suns sit on dashed arcs, summer dashed and winter
        # dotted; where the winds are drawn too, the summer ring goes on round
        # the side the sun never reaches, dashed in the wind's pen. Each as
        # wide as the generator draws it (1.3 mm in dashes of 7 and 3.5,
        # winter's dots 1.6 mm every 3), in fills, so it is that wide on the
        # screen too (D233).
        drawing.stroke(
            "Sun path",
            summer_arc,
            colour=look.sun_pen,
            width_mm=1.3,
            dash_mm=(7.0, 3.5),
            element_id="SA SUN PATH",
        )
        drawing.stroke(
            "Sun path",
            winter_arc,
            colour=look.sun_pen,
            width_mm=1.6,
            dots_mm=3.0,
            element_id="SA SUN PATH",
        )
        if look.wind == "drawn":
            rest = [
                _on_arc(frame, c, b, sol.outer)
                for b in range(int(sol.summer) + 4, int(360 - sol.summer) - 3, 4)
            ]
            drawing.stroke(
                "Winds",
                rest,
                colour=look.wind_pen,
                width_mm=1.3,
                dash_mm=(7.0, 3.5),
                element_id="SA WIND RING",
            )
    elif look.sun == "band":
        # Each solstice's path a crescent, deepest at noon, in the yellow
        # between its ends' colour and its middle's, laid over the paper at
        # half strength.
        colour = themes.blend(themes.blend(look.sun_band[0], look.sun_band[1], 0.5), "#ffffff", 0.5)
        for az, radius in ((sol.summer, sol.outer), (sol.winter, sol.inner)):
            start = _angle_of(frame, az)
            span = 2 * math.radians(az)
            ring = marks.crescent(c, radius, start, start + span, mm(16))
            if look.bitmap_mm:
                # As a bitmap: the dither thin at the crescent's points and
                # densest at noon, each dot in the band's colour from its
                # ends' to its noon's (D227).
                _crescent_bitmap(
                    drawing,
                    "Sun path",
                    ring,
                    c,
                    radius,
                    start,
                    span,
                    look.bitmap_mm,
                    (0.3, 0.4),
                    look.sun_band,
                    "SA SUN PATH",
                )
                continue
            drawing.fill("Sun path", [ring], colour, contour=colour, element_id="SA SUN PATH")

    if look.sun_hours:
        winter_hours, summer_hours = _solstice_hours(lat_deg)
        for hours, radius, label_radius, edge in (
            (winter_hours, sol.inner, sol.inner - mm(10), sol.winter),
            (summer_hours, sol.outer, sol.outer + mm(10), sol.summer),
        ):
            for az, label in hours:
                if abs(abs(az) - edge) < 9:
                    continue
                at = _on_arc(frame, c, az, radius)
                drawing.circle(
                    "Sun path",
                    at,
                    mm(2),
                    colour=look.sun_pen,
                    fill="#ffffff",
                    weight_mm=MARK_PEN_MM,
                )
                lx, ly = _on_arc(frame, c, az, label_radius)
                drawing.text(
                    "Sun path",
                    label,
                    (lx, ly - mm(SUN_MM * 0.5)),
                    height_mm=SUN_MM,
                    colour=look.sun_ink,
                )

    for seed, (bearing, radius, name, _short) in enumerate(suns, start=1):
        at = _on_arc(frame, c, bearing, radius)
        if look.sun == "crown":
            ring, inner_r = marks.crown_sun(at, mm(1.0), seed)
            drawing.fill(
                "Sun path",
                [ring],
                look.sun_fill,
                contour=look.sun_edge,
                weight_mm=MARK_PEN_MM,
                element_id="SA SUN",
            )
            drawing.circle(
                "Sun path",
                at,
                inner_r,
                colour=look.sun_edge,
                fill=look.sun_fill,
                weight_mm=MARK_PEN_MM,
                element_id="SA SUN",
            )
            below = mm(28)
        elif look.sun == "drawn":
            for outer, holes in marks.polygons(marks.SUN, mm(13), at):
                drawing.fill(
                    "Sun path",
                    [outer, *holes],
                    look.sun_ink,
                    contour=look.sun_ink,
                    weight_mm=0.35,
                    element_id="SA SUN",
                )
            below = mm(21)
        else:
            for outer, holes in marks.polygons(marks.RAY_SUN, mm(8), at):
                drawing.fill(
                    "Sun path",
                    [outer, *holes],
                    look.sun_fill,
                    contour=look.sun_fill,
                    element_id="SA SUN",
                )
            below = mm(16)
        drawing.text(
            "Sun path", name, (at[0], at[1] - below), height_mm=SUN_MM, colour=look.sun_ink
        )
        placer.reserve(at[0], at[1] - below / 2, mm(46), below * 2 + mm(16))
    # North sits just beyond the summer noon mark.
    north = _on_arc(frame, c, 0.0, sol.outer + mm(24))
    drawing.circle(
        "Sun path",
        north,
        mm(6.4),
        colour=look.sun_edge,
        fill="#ffffff",
        weight_mm=0.35,
        element_id="SA NORTH",
    )
    drawing.text(
        "Sun path",
        "N",
        (north[0], north[1] - mm(SUN_MM * 0.45)),
        height_mm=SUN_MM,
        colour=look.sun_ink,
    )


def _winds(
    drawing: Drawing,
    bundle: SiteBundle,
    frame: Frame,
    placer: Placer,
    look: themes.SiteLook,
    sol: _Solstices,
) -> None:
    """The prevailing winds, in the theme's hand."""
    mm = drawing.mm
    c = sol.centroid
    if look.wind == "banners":
        # The office's white banners at the reference sheet's corners, pointing in.
        for x_mm, y_mm, label in (
            (_map_width_mm - 95, 55, "NE SUMMER SEA BREEZE"),
            (_map_width_mm - 85, _map_height_mm - 75, "S & SE COOL SUMMER WIND"),
            (90, _map_height_mm - 60, "W & SW WINTER WINDS"),
        ):
            at = _map_point(bundle, frame, x_mm, y_mm)
            width, height = _text_width_m(drawing, label, STREET_MM) + mm(22), mm(14)
            angle = math.atan2(c[1] - at[1], c[0] - at[0])
            if angle > math.pi / 2 or angle < -math.pi / 2:
                angle += math.pi
            dx, dy = math.cos(angle), math.sin(angle)
            px, py = -dy, dx
            facing = 1.0 if math.cos(angle - math.atan2(c[1] - at[1], c[0] - at[0])) > 0 else -1.0
            hw, hh = width / 2, height / 2
            banner = [
                (at[0] - dx * hw * facing - px * hh, at[1] - dy * hw * facing - py * hh),
                (
                    at[0] + dx * (hw - mm(6)) * facing - px * hh,
                    at[1] + dy * (hw - mm(6)) * facing - py * hh,
                ),
                (at[0] + dx * hw * facing, at[1] + dy * hw * facing),
                (
                    at[0] + dx * (hw - mm(6)) * facing + px * hh,
                    at[1] + dy * (hw - mm(6)) * facing + py * hh,
                ),
                (at[0] - dx * hw * facing + px * hh, at[1] - dy * hw * facing + py * hh),
            ]
            drawing.fill("Winds", [banner], "#ffffff", contour=look.wind_pen)
            drawing.text(
                "Winds",
                label,
                (at[0] - px * mm(1.2), at[1] - py * mm(1.2)),
                height_mm=STREET_MM,
                angle_rad=angle,
                colour=look.climate_ink,
            )
            placer.reserve(at[0], at[1], width, height)
        return

    if look.wind == "circle":
        return  # drawn with the climate circle, below

    if look.wind == "strands":
        # Three of the sheet's hand-drawn arrows side by side, bowing
        # alternately, from where a ray along the wind's bearing meets a
        # frame kept clear of the sheet's edge, pointing in at the site.
        cx, cy = _sheet_mm(bundle, frame, c)
        # A wind and a sun can come from the same quarter (the SE summer
        # wind and the summer sunrise do); the strand then stops short of
        # the sun rather than running through it.
        suns = [
            _on_arc(frame, c, b, r)
            for b, r in (
                (sol.winter, sol.inner),
                (-sol.winter, sol.inner),
                (sol.summer, sol.outer),
                (-sol.summer, sol.outer),
            )
        ]

        def clear_of_suns(pt: Point) -> bool:
            return all(math.dist(pt, (sx, sy + mm(8))) > mm(36) for sx, sy in suns)

        for bearing, label in WINDS:
            # Sheet millimetres run down the page, and the page is the
            # project's, so the bearing goes through the frame.
            ux, uy = frame.direction(bearing)
            uy = -uy
            x0, x1, y0, y1 = 90.0, _map_width_mm - 90.0, 55.0, _map_height_mm - 60.0
            tx = (x1 - cx) / ux if ux > 0 else (x0 - cx) / ux if ux < 0 else math.inf
            ty = (y1 - cy) / uy if uy > 0 else (y0 - cy) / uy if uy < 0 else math.inf
            t = max(0.0, min(tx, ty))
            entry = _map_point(bundle, frame, cx + ux * t, cy + uy * t)
            dx, dy = c[0] - entry[0], c[1] - entry[1]
            length = math.hypot(dx, dy) or 1.0
            u = (dx / length, dy / length)
            n = (-u[1], u[0])
            for off, bow, strand in ((-14.0, 3.2, 84.0), (0.0, -3.2, 96.0), (14.0, 3.2, 76.0)):
                start = (entry[0] + n[0] * mm(off), entry[1] + n[1] * mm(off))
                while strand > 40.0 and not all(
                    clear_of_suns(
                        (start[0] + u[0] * mm(strand) * f, start[1] + u[1] * mm(strand) * f)
                    )
                    for f in (0.6, 0.8, 1.0)
                ):
                    strand -= 4.0
                ring = marks.sketch_arrow(
                    start, u, mm(strand), bow=mm(bow), w0=mm(1.6), w1=mm(4.6), head=mm(11)
                )
                drawing.fill(
                    "Winds",
                    [ring],
                    "#ffffff",
                    contour=look.wind_pen,
                    weight_mm=MARK_PEN_MM,
                    element_id="SA WIND",
                )
            at = (entry[0] - u[0] * mm(18), entry[1] - u[1] * mm(18))
            drawing.text("Winds", label, at, height_mm=STREET_MM, colour=look.climate_ink)
            placer.reserve(at[0], at[1], mm(40), mm(14))
        return

    # The office's winds on the summer ring, each pointing in at the site,
    # its name just outside the ring: drawn, the wind solid in the ink of its
    # name; banded, three white arrows on a blue crescent over its quarter.
    wind_outer = sol.outer + mm(7.5)
    for bearing, label in WINDS:
        at = _on_arc(frame, c, bearing, sol.outer)
        inward = math.atan2(c[1] - at[1], c[0] - at[0])
        swirl: list[Point] = []
        if look.wind == "drawn":
            for outer, holes in marks.polygons(marks.WIND, mm(17), at, inward):
                swirl.extend(outer)
                placer.reserve_ring(outer)
                drawing.fill(
                    "Winds",
                    [outer, *holes],
                    look.climate_ink,
                    contour=look.climate_ink,
                    weight_mm=0.35,
                    element_id="SA WIND",
                )
        else:
            from_angle = _angle_of(frame, bearing + 24.0)
            ring = marks.crescent(
                c, wind_outer, from_angle, from_angle + math.radians(48.0), mm(15)
            )
            if look.bitmap_mm:
                _crescent_bitmap(
                    drawing,
                    "Winds",
                    ring,
                    c,
                    wind_outer,
                    from_angle,
                    math.radians(48.0),
                    look.bitmap_mm,
                    (0.25, 0.35),
                    (look.wind_band, look.wind_band),
                    "SA WIND",
                )
            else:
                colour = themes.blend(look.wind_band, "#ffffff", 0.45)
                drawing.fill("Winds", [ring], colour, contour=colour, element_id="SA WIND")
            for off in (-24.0 * 0.42, 0.0, 24.0 * 0.42):
                depth = mm(15) * math.sin(math.pi * (0.5 + off / 48.0))
                spot = _on_arc(frame, c, bearing + off, wind_outer - depth / 2)
                towards = math.atan2(c[1] - spot[1], c[0] - spot[0])
                for outer, holes in marks.polygons(marks.ARROW, mm(5.5), spot, towards):
                    drawing.fill(
                        "Winds",
                        [outer, *holes],
                        "#ffffff",
                        contour="#ffffff",
                        element_id="SA WIND ARROW",
                    )
        # The name outside the ring, and far enough out that no letter of it
        # stands under the wind's own mark.
        width = _letters_width_m(drawing, label, STREET_MM)
        height = _text_height_m(drawing, label, STREET_MM)
        out = wind_outer + mm(16)
        name_at = _on_arc(frame, c, bearing, out)
        while any(
            abs(x - name_at[0]) < width / 2 + mm(2) and abs(y - name_at[1]) < height / 2 + mm(2)
            for x, y in swirl
        ):
            out += mm(1)
            name_at = _on_arc(frame, c, bearing, out)
        drawing.text("Winds", label, name_at, height_mm=STREET_MM, colour=look.climate_ink)
        placer.reserve(name_at[0], name_at[1], max(width, mm(40)), max(height, mm(14)))


def _climate_circle(
    drawing: Drawing,
    bundle: SiteBundle,
    frame: Frame,
    placer: Placer,
    look: themes.SiteLook,
    sol: _Solstices,
    site: Sequence[Point],
) -> None:
    """One dashed ring about the site: the winds named around it outside over
    hatched quarters, the four suns on the solstices' paths inside it with
    their names, and north an arrowhead standing out of it."""
    if look.sun != "circle" and look.wind != "circle":
        return
    mm = drawing.mm
    c = sol.centroid
    radius = _climate_radius(drawing, bundle, frame, c, site)
    # The ring and the two paths in fills, as wide as the generator draws
    # them and a little over (0.6 and 0.7 mm there): on the photograph a line
    # that fine does not carry (D233).
    ring = [
        (
            c[0] + radius * math.cos(2 * math.pi * i / 144),
            c[1] + radius * math.sin(2 * math.pi * i / 144),
        )
        for i in range(144)
    ]
    drawing.stroke(
        "Climate",
        ring,
        colour=look.sun_pen,
        width_mm=0.7,
        dash_mm=(3.2, 1.8),
        closed=True,
        element_id="SA CLIMATE RING",
    )
    if look.sun == "circle":
        r_summer = radius - mm(17)
        r_winter = r_summer - mm(17)
        drawing.stroke(
            "Climate",
            _arc(frame, c, sol.summer, r_summer),
            colour=look.sun_pen,
            width_mm=1.0,
            element_id="SA SUN PATH",
        )
        drawing.stroke(
            "Climate",
            _arc(frame, c, sol.winter, r_winter),
            colour=look.sun_pen,
            width_mm=1.0,
            dash_mm=(2.4, 1.6),
            element_id="SA SUN PATH",
        )
        for az, r, name in (
            (sol.winter, r_winter, "WINTER\nSUNRISE"),
            (-sol.winter, r_winter, "WINTER\nSUNSET"),
            (sol.summer, r_summer, "SUMMER\nSUNRISE"),
            (-sol.summer, r_summer, "SUMMER\nSUNSET"),
        ):
            at = _on_arc(frame, c, az, r)
            # Half as large again as the generator's (2.4 mm), in a line of
            # 1 mm drawn as fills: asked for, the sun was very small and its
            # line a hairline (D233).
            edge, _ = marks.plain_sun(at, mm(CANARY_SUN_MM + CANARY_SUN_LINE_MM / 2))
            _, rays = marks.plain_sun(at, mm(CANARY_SUN_MM))
            inner, _ = marks.plain_sun(at, mm(CANARY_SUN_MM - CANARY_SUN_LINE_MM / 2))
            drawing.fill(
                "Climate", [edge], look.sun_edge, contour=look.sun_edge, element_id="SA SUN EDGE"
            )
            drawing.fill(
                "Climate", [inner], look.sun_fill, contour=look.sun_fill, element_id="SA SUN"
            )
            for a, b in rays:
                drawing.stroke(
                    "Climate",
                    [a, b],
                    colour=look.sun_edge,
                    width_mm=CANARY_SUN_LINE_MM,
                    element_id="SA SUN RAY",
                )
            name_at = _on_arc(frame, c, az, r - mm(29))
            drawing.text(
                "Climate",
                name,
                (name_at[0], name_at[1] + mm(SUN_MM * 0.6)),
                height_mm=SUN_MM,
                colour=look.sun_ink,
            )
            placer.reserve(name_at[0], name_at[1], mm(30), mm(14))
            placer.reserve(at[0], at[1], mm(28), mm(28))
        base = _on_arc(frame, c, 0.0, radius + mm(1))
        tip = _on_arc(frame, c, 0.0, radius + mm(12))
        nx, ny = frame.direction(90.0)
        drawing.fill(
            "Climate",
            [
                [
                    (base[0] - nx * mm(3), base[1] - ny * mm(3)),
                    tip,
                    (base[0] + nx * mm(3), base[1] + ny * mm(3)),
                ]
            ],
            look.sun_pen,
            contour=look.sun_pen,
            element_id="SA NORTH",
        )
        n_at = _on_arc(frame, c, 0.0, radius + mm(17.5))
        drawing.text(
            "Climate",
            "N",
            (n_at[0], n_at[1] - mm(SUN_MM * 0.45)),
            height_mm=SUN_MM,
            colour=look.sun_ink,
        )
    if look.wind == "circle":
        band = mm(5)
        for bearing, label in WINDS:
            outer = [_on_arc(frame, c, bearing - 22 + k * 4, radius + band) for k in range(12)]
            inner = [_on_arc(frame, c, bearing + 22 - k * 4, radius) for k in range(12)]
            drawing.fill(
                "Climate",
                [[*outer, *inner]],
                look.wind_pen,
                contour=look.wind_pen,
                hatch=True,
                weight_mm=0.35,
                element_id="SA WIND",
            )
            for near, far in zip(outer, reversed(inner), strict=True):
                placer.reserve_ring([near, far])
            name_at = _on_arc(frame, c, bearing, radius + band + mm(4.4 + SUN_MM * 0.6))
            tangent = _angle_of(frame, bearing) + math.pi / 2
            while tangent > math.pi / 2:
                tangent -= math.pi
            while tangent <= -math.pi / 2:
                tangent += math.pi
            name = label.replace("\n", " ")
            drawing.text(
                "Climate",
                name,
                name_at,
                height_mm=STREET_MM,
                angle_rad=tangent,
                colour=look.climate_ink,
            )
            width = _letters_width_m(drawing, name, STREET_MM)
            placer.reserve_along(name_at[0], name_at[1], width, mm(STREET_MM * 1.5), tangent)


def site_drawing(
    bundle: SiteBundle,
    frame: Frame,
    *,
    future: Sequence[Envelope] = (),
    theme: str | themes.SiteTheme | None = None,
) -> Drawing:
    """The site sheet: boundary with dimensions and levels, fall, sun path,
    prevailing winds, neighbours, street furniture, noise and access.

    ``future`` is the future context, already worked out in this frame: each
    envelope's footprint is drawn dashed in magenta with what the controls
    allow written in it, on the Context layer with the buildings that stand
    there today.

    ``theme`` is the site theme it is drawn in (``site.theme``): which marks
    stand for the sun and the winds, how the zones, the buildings and the
    site are drawn, and in which inks. What is drawn is the same in every
    theme.
    """
    st = theme if isinstance(theme, themes.SiteTheme) else themes.site_theme(theme)
    look = st.look
    base = st.template
    drawing = Drawing(bundle.scale, SITE_WORD, text_scale=look.text_scale)
    placer = Placer()
    mm = drawing.mm
    on_paper = look.ground == "paper"

    site_rings = [frame.ring(ring) for ring in bundle.site_rings]
    site = max(site_rings, key=lambda r: abs(ring_area(r))) if site_rings else []
    centroid = ring_centroid(site) if site else frame.project(*bundle.centre_lonlat)
    map_w = _map_width_mm * bundle.scale / 1000.0
    map_h = _map_height_mm * bundle.scale / 1000.0

    # Reserve the fixed furniture first so every later label keeps clear.
    placer.reserve(centroid[0], centroid[1], mm(56), mm(24))
    photo = False
    if not on_paper:
        # The site keeps its own colours whatever is done to the rest, unless
        # the theme is in black and white and one colour (Heron, D227): then
        # it keeps only its freedom from the veil.
        photo = _aerial(
            drawing,
            bundle,
            frame,
            grey=look.aerial != "colour",
            veil=look.veil,
            keep=[list(ring) for ring in bundle.site_rings],
            keep_grey=look.aerial == "mono",
        )

    zone_rings = [
        (feature["properties"].get("SYM_CODE"), rings_of(feature.get("geometry")), feature)
        for feature in bundle.zoning["features"]
    ]

    def zone_code_at(lon: float, lat: float) -> str | None:
        for code, rings, _feature in zone_rings:
            if code and any(point_in_ring(lon, lat, ring) for ring in rings):
                return str(code)
        return None

    def category_of(code: str | None) -> themes.Category | None:
        identifier = curate.zone_to_category(code)
        return base.category(identifier) if identifier else None

    rows: list[Row] = []
    zone_rows: list[Row] = []
    present: dict[str, themes.Category] = {}
    field = _fetched_field(bundle, frame)

    # The zoning: its boundaries, hatched over the aerial in the family
    # colours, filled in the ePlanning colours, filled on the lots as the
    # theme's pale grounds, or not drawn.
    if look.zones == "outline":
        for _code, rings, _feature in zone_rings:
            for ring in rings:
                drawing.line("Zoning", frame.ring(ring), colour="#bbbbbb", closed=True)
    elif look.zones in ("hatch", "lep"):
        lep_seen: dict[str, str] = {}
        for code, rings, feature in zone_rings:
            if not code or not rings:
                continue
            projected = _clipped([frame.ring(r) for r in rings], field)
            if not projected:
                continue
            # The site keeps the photograph's own colours: its lot is cut out
            # of every zone it lies in, a hole in the wash and the hatch alike
            # -- of each, where a site spans two zones (D227).
            if site:
                projected = _less(projected, site)
                if not projected:
                    continue
            if look.zones == "lep":
                label = _lep_label(str(code), feature["properties"].get("LAY_CLASS"))
                lep_seen[str(code)] = label
                colour = themes.zone_fill(str(code))
                drawing.fill(
                    "Zoning", projected, colour, contour=colour, wash=True, element_id=f"SA {label}"
                )
                continue
            cat = category_of(str(code))
            if cat is None:
                continue
            present[cat.id] = cat
            ink = cat.stroke or cat.fill
            if look.hatch_ink:
                # Every zone in one ink, told apart by its category's own
                # pattern, its outline in the ink too (Heron, D227).
                drawing.fill(
                    "Zoning",
                    projected,
                    look.hatch_ink,
                    contour=look.hatch_ink,
                    weight_mm=ZONE_EDGE_MM,
                    pattern=_zone_pattern(cat),
                    element_id=f"SA {cat.label} ({code})",
                )
            elif look.zone_tint > 0:
                drawing.fill(
                    "Zoning",
                    projected,
                    cat.fill,
                    contour=ink,
                    wash=True,
                    element_id=f"SA {cat.label} ({code})",
                    texture="lines",
                    texture_colour=ink,
                )
            else:
                drawing.fill(
                    "Zoning",
                    projected,
                    ink,
                    contour=ink,
                    hatch=True,
                    weight_mm=0.2,
                    element_id=f"SA {cat.label} ({code})",
                )
        for code, label in sorted(lep_seen.items(), key=lambda pair: _lep_order(pair[0])):
            zone_rows.append(Row("wash", themes.zone_fill(code), None, label))
        for cat in base.categories:
            if cat.id in present:
                ink = cat.stroke or cat.fill
                if look.hatch_ink:
                    zone_rows.append(
                        Row(
                            "hatch",
                            look.hatch_ink,
                            look.hatch_ink,
                            cat.label,
                            pattern=_zone_pattern(cat),
                        )
                    )
                    continue
                zone_rows.append(
                    Row("wash", cat.fill, ink, cat.label, "lines", ink)
                    if look.zone_tint > 0
                    else Row("hatch", ink, ink, cat.label)
                )
    elif look.zones == "fill":
        # Each lot in its zone's ground, so the roads stay white; water drawn whole.
        for feature in bundle.all_lots["features"]:
            lot_rings = rings_of(feature.get("geometry"))
            if not lot_rings:
                continue
            lon, lat = ring_centroid(lot_rings[0])
            if site and point_in_ring(*frame.project(lon, lat), site):
                continue  # the site takes its own tint, below
            cat = category_of(zone_code_at(lon, lat))
            if cat is None or cat.id == "water":
                continue
            present[cat.id] = cat
            drawing.fill(
                "Zoning",
                [frame.ring(r) for r in lot_rings],
                cat.on_paper(),
                contour=look.lot_ink,
                weight_mm=look.lot_width_mm,
                element_id=f"SA {cat.label}",
                texture=cat.texture,
                texture_colour=cat.hatch_colour,
            )
        for code, rings, _feature in zone_rings:
            cat = category_of(str(code) if code else None)
            if cat is not None and cat.id == "water":
                present[cat.id] = cat
                water = _clipped([frame.ring(r) for r in rings], field)
                if water:
                    drawing.fill(
                        "Zoning",
                        water,
                        cat.on_paper(),
                        contour=cat.on_paper(),
                        element_id=f"SA {cat.label}",
                    )
        for cat in base.categories:
            if cat.id in present:
                zone_rows.append(_category_row(cat, on_paper=True, wash=False))

    if look.heritage:
        kinds: set[str] = set()
        for feature in bundle.heritage["features"]:
            rings = _clipped([frame.ring(r) for r in rings_of(feature.get("geometry"))], field)
            if not rings:
                continue
            conservation = "Conservation" in str(feature["properties"].get("LAY_CLASS") or "")
            ink = look.heritage_ink[1] if conservation else look.heritage_ink[0]
            kinds.add("area" if conservation else "item")
            drawing.fill(
                "Heritage",
                rings,
                ink,
                contour=ink,
                hatch=True,
                weight_mm=0.25,
                element_id="SA HERITAGE CONSERVATION AREA" if conservation else "SA HERITAGE ITEM",
            )
        if "item" in kinds:
            zone_rows.append(
                Row("hatch", look.heritage_ink[0], look.heritage_ink[0], "HERITAGE ITEM")
            )
        if "area" in kinds:
            zone_rows.append(
                Row(
                    "hatch",
                    look.heritage_ink[1],
                    look.heritage_ink[1],
                    "HERITAGE CONSERVATION AREA",
                )
            )

    # On paper the lot takes the look's own tint (Kingfisher's terracotta) or
    # the theme's site tint, as the context sheet's does: laid with the zones,
    # so what stands on the site is drawn over it, as the generator lays it.
    if on_paper:
        tint = (
            themes.blend(look.site_tint[0], "#ffffff", look.site_tint[1])
            if look.site_tint
            else base.category("site").on_paper()
        )
        for ring in site_rings:
            drawing.fill("Site", [ring], tint, contour=tint, element_id="SA SITE")

    for feature in bundle.all_lots["features"]:
        for ring in rings_of(feature.get("geometry")):
            drawing.line(
                "Cadastre",
                frame.ring(ring),
                colour=look.lot_ink,
                closed=True,
                weight_mm=look.lot_width_mm,
            )

    contours: list[tuple[float, list[Point]]] = []
    tagged: list[Point] = []
    for contour in bundle.contours:
        points = frame.ring(contour.coords)
        contours.append((contour.elevation, points))
        if not look.contours:
            continue
        drawing.line(
            "Contours",
            points,
            colour=look.contour_ink,
            weight_mm=CONTOUR_DOT_MM if look.contour_dots else look.contour_weight_mm,
            dotted=look.contour_dots,
        )
        if len(points) < 3:
            continue
        at = _midpoint(points)
        if any(math.dist(at, t) < mm(45) for t in tagged):
            continue
        tagged.append(at)
        drawing.text(
            "Contours",
            f"RL {contour.elevation:.0f}",
            (at[0], at[1] + mm(1.4)),
            height_mm=SMALL_MM,
            angle_rad=_along(points),
            colour=look.contour_label_ink or INK,
        )

    if look.streets == "lines" or (not on_paper and not photo):
        for road in bundle.roads:
            drawing.line("Roads", frame.ring(road.coords), colour=base.road)
    if look.rail:
        _rail(
            drawing,
            "Roads",
            [frame.ring(line) for line in (*bundle.rail_lines.train, *bundle.rail_lines.tram)],
            base,
            0.5,
        )

    _noise(drawing, bundle, frame, look, site, centroid)

    for _name, coords in bundle.furniture.oneway_roads:
        points = frame.ring(coords)
        if len(points) < 2:
            continue
        i = len(points) // 2
        (ax, ay), (bx, by) = points[max(0, i - 1)], points[i]
        angle = math.atan2(by - ay, bx - ax)
        cx, cy = (ax + bx) / 2, (ay + by) / 2
        half = mm(3.5)
        _arrow(
            drawing,
            "Traffic",
            (cx - math.cos(angle) * half, cy - math.sin(angle) * half),
            (cx + math.cos(angle) * half, cy + math.sin(angle) * half),
            colour=look.traffic_ink or base.road,
            size_m=mm(2.2),
        )

    shown: set[str] = set()
    for road in bundle.roads:
        if not road.lanes or road.hierarchy > 5 or road.name in shown:
            continue
        points = frame.ring(road.coords)
        if len(points) < 2:
            continue
        i = len(points) // 2
        (ax, ay), (bx, by) = points[max(0, i - 1)], points[i]
        angle = math.atan2(by - ay, bx - ax)
        spot = placer.place(
            (ax + bx) / 2, (ay + by) / 2, mm(10), mm(12), step=mm(4), max_radius=mm(12)
        )
        if spot is None:
            continue
        shown.add(road.name)
        lanes = min(4, road.lanes)
        across = (-math.sin(angle), math.cos(angle))
        for n in range(lanes):
            offset = (n - (lanes - 1) / 2) * mm(2.6)
            up = 1 if n % 2 == 0 else -1
            at = (spot[0] + across[0] * offset, spot[1] + across[1] * offset)
            tail = (at[0] - math.cos(angle) * mm(4) * up, at[1] - math.sin(angle) * mm(4) * up)
            head = (at[0] + math.cos(angle) * mm(4) * up, at[1] + math.sin(angle) * mm(4) * up)
            _arrow(
                drawing, "Traffic", tail, head, colour=look.traffic_ink or base.road, size_m=mm(1.8)
            )

    for utility in bundle.furniture.utilities:
        drawing.line(
            "Utilities",
            frame.ring(utility.coords),
            colour=UTILITY.get(utility.kind, "#9b59b6"),
            dashed=True,
            weight_mm=0.5,
        )

    for side, coords in bundle.furniture.parking_lanes:
        points = frame.ring(coords)
        for sign in (1, -1) if side == "both" else ((-1,) if side == "left" else (1,)):
            for (ax, ay), (bx, by) in pairwise(points):
                length = math.hypot(bx - ax, by - ay) or 1.0
                nx, ny = -(by - ay) / length * sign, (bx - ax) / length * sign
                off, width = mm(2.2), mm(2.4)
                bay = [
                    (ax + nx * off, ay + ny * off),
                    (bx + nx * off, by + ny * off),
                    (bx + nx * (off + width), by + ny * (off + width)),
                    (ax + nx * (off + width), ay + ny * (off + width)),
                ]
                if look.parking == "hatch":
                    # The generator's zone: the plum faint under lines of its ink.
                    colour, wash = _tint(look.park_fill, look.park_zone_opacity, on_paper)
                    drawing.fill(
                        "Parking",
                        [bay],
                        colour,
                        contour=look.park_ink,
                        wash=wash,
                        weight_mm=0.35,
                        texture="lines",
                        texture_colour=look.park_ink,
                    )
                else:
                    colour, wash = _tint(look.park_fill, look.park_opacity, on_paper)
                    drawing.fill(
                        "Parking", [bay], colour, contour=look.park_ink, wash=wash, weight_mm=0.3
                    )

    for coords in bundle.furniture.driveways:
        points = frame.ring(coords)
        if len(points) < 2:
            continue
        # The end further from the site is the street end.
        if math.dist(points[0], centroid) > math.dist(points[-1], centroid):
            tip, next_point = points[0], points[1]
        else:
            tip, next_point = points[-1], points[-2]
        angle = math.atan2(next_point[1] - tip[1], next_point[0] - tip[0])
        across = (-math.sin(angle), math.cos(angle))
        drawing.fill(
            "Access",
            [
                [
                    (
                        tip[0] + across[0] * mm(3.4) - math.cos(angle) * mm(3),
                        tip[1] + across[1] * mm(3.4) - math.sin(angle) * mm(3),
                    ),
                    (
                        tip[0] - across[0] * mm(3.4) - math.cos(angle) * mm(3),
                        tip[1] - across[1] * mm(3.4) - math.sin(angle) * mm(3),
                    ),
                    (tip[0] + math.cos(angle) * mm(3), tip[1] + math.sin(angle) * mm(3)),
                ]
            ],
            DRIVEWAY_YELLOW,
            contour="#c9bb00",
        )

    # The neighbours: a grey mass over the aerial, edged in the road grey, so
    # the built form reads at a glance; a white outline over the photograph's
    # own roofs; filled in the zone family's strong colour with a white edge;
    # or white in a heavy outline of the family's ink, finely hatched in it,
    # so it stands clear of its tinted ground and of the white roads alike.
    quiet = look.quiet
    for building in bundle.furniture.buildings:
        if len(building.ring) < 3:
            continue
        ring = frame.ring(building.ring)
        if look.buildings == "mass":
            drawing.fill("Buildings", [ring], BUILDING_GREY, contour=base.road, weight_mm=0.18)
        elif look.buildings == "outline":
            drawing.line(
                "Buildings",
                ring,
                colour=look.outline_ink,
                closed=True,
                weight_mm=look.building_edge_mm,
            )
        else:
            cat = category_of(zone_code_at(building.lon, building.lat))
            on_site = bool(site) and point_in_ring(*frame.project(building.lon, building.lat), site)
            white = look.buildings == "white"
            if on_site and look.site_figure_style == "hatch":
                # White, hatched in the site's figure colour inside a line of
                # it, over the lot's tint (Kingfisher, D227).
                ink = look.site_figure or look.site
                figure_pen, figure_step = look.site_figure_hatch
                drawing.fill(
                    "Buildings",
                    [ring],
                    "#ffffff",
                    contour=ink,
                    weight_mm=look.site_figure_contour_mm,
                    element_id="SA SITE BUILDING",
                    texture="lines",
                    texture_colour=ink,
                    texture_step_mm=figure_step,
                    texture_weight_mm=figure_pen,
                )
                continue
            if on_site:
                # What stands on the site in the site's own colour (it was a
                # quiet grey): the lot's building reads as the site's.
                figure = (
                    look.site
                    if white
                    else look.site_figure or themes.blend(look.site, "#ffffff", 0.75)
                )
            elif cat is None or not cat.figure:
                figure = base.road if white else quiet
            else:
                figure = cat.figure
            if look.buildings == "colour":
                drawing.fill(
                    "Buildings",
                    [ring],
                    figure,
                    contour="#ffffff",
                    weight_mm=look.building_edge_mm,
                    element_id="SA BUILDINGS",
                )
            else:
                edge = themes.vivid(figure, 0.5, 0.62) if look.building_edge_vivid else figure
                step: float | None = None
                pen: float | None = None
                hatch = figure
                if look.building_hatch:
                    step, pen, strength = look.building_hatch
                    hatch = themes.blend(edge, "#ffffff", strength)
                drawing.fill(
                    "Buildings",
                    [ring],
                    "#ffffff",
                    contour=edge,
                    weight_mm=look.building_edge_mm,
                    element_id="SA BUILDINGS",
                    texture="lines",
                    texture_colour=hatch,
                    texture_lean="rise",
                    texture_step_mm=step,
                    texture_weight_mm=pen,
                )
    # Trees at the size of their canopy, on the ground. A size somebody
    # recorded -- the council's inventory, or a mapper's measurement -- has a
    # solid edge; the nominal canopy of a tree nobody measured is dashed, so the
    # sheet never claims a size it does not have. A wash, so the kerb and the
    # parking under a canopy still show; never smaller than a dot a reader can
    # find, and never so big that a register's typing error covers the sheet.
    for tree in bundle.furniture.trees:
        at = frame.project(tree.lon, tree.lat)
        canopy, wash = _tint(look.tree_fill, look.tree_opacity, on_paper)
        drawing.circle(
            "Trees",
            at,
            min(mm(45), max(mm(1.6), tree.canopy_m / 2.0)),
            colour=look.tree_edge,
            fill=canopy,
            wash=wash or look.tree_opacity >= 1.0,
            dashed=tree.canopy_from == NOMINAL,
            weight_mm=0.35 if look.tree_opacity < 1.0 else 0.25,
            element_id=_tree_id(tree),
        )
        drawing.circle(
            "Trees",
            at,
            mm(0.55),
            colour=look.tree_trunk,
            fill=look.tree_trunk,
            segments=12,
            element_id="SA TREE TRUNK",
        )
    for lon, lat in bundle.furniture.hydrants:
        drawing.circle(
            "Services", frame.project(lon, lat), mm(1.4), colour=HYDRANT_BLUE, fill=HYDRANT_BLUE
        )
    for lon, lat in bundle.furniture.power_poles:
        at = frame.project(lon, lat)
        drawing.line(
            "Services", [(at[0] - mm(1.8), at[1]), (at[0] + mm(1.8), at[1])], colour=POLE_GREY
        )
        drawing.circle("Services", at, mm(0.9), colour=POLE_GREY)
    for lon, lat in bundle.furniture.street_lamps:
        at = frame.project(lon, lat)
        drawing.circle("Services", at, mm(1), colour="#a8860b", fill=LAMP_YELLOW)
        for degrees in range(0, 360, 60):
            theta = math.radians(degrees)
            drawing.line(
                "Services",
                [
                    (at[0] + mm(1.3) * math.cos(theta), at[1] + mm(1.3) * math.sin(theta)),
                    (at[0] + mm(2.1) * math.cos(theta), at[1] + mm(2.1) * math.sin(theta)),
                ],
                colour="#a8860b",
            )
    # The future context: the lowest tier's footprint, which is the largest,
    # and the upper tiers inside it where the envelope steps.
    for envelope in future:
        for tier in envelope.tiers:
            for outline in tier.rings:
                drawing.line(
                    "Future",
                    list(outline),
                    colour=FUTURE_MAGENTA,
                    dashed=True,
                    weight_mm=0.5,
                    closed=True,
                )
        lines = envelope.caption.split("\n")
        at = ring_centroid(list(envelope.footprint))
        width = _letters_width_m(drawing, "\n".join(lines), NEIGHBOUR_MM)
        height = mm(NEIGHBOUR_MM * 1.4) * len(lines)
        spot = placer.place(at[0], at[1], width, height, step=mm(2), max_radius=mm(12))
        if spot:
            drawing.text(
                "Future", "\n".join(lines), spot, height_mm=NEIGHBOUR_MM, colour=FUTURE_MAGENTA
            )
    # A white disc in a blue ring with a blue B, whatever the theme: the
    # generator's site sheet and the sheets as first drawn agree on this one.
    for stop in bundle.bus_stops:
        at = frame.project(stop.lon, stop.lat)
        drawing.circle("Bus stops", at, mm(4), colour=BUS_BLUE, fill="#ffffff", weight_mm=0.9)
        drawing.text(
            "Bus stops", "B", (at[0], at[1] - mm(1.6)), height_mm=LABEL_MM, colour=BUS_BLUE
        )
        placer.reserve(at[0], at[1], mm(8), mm(8))

    # Neighbours: number, storeys where known, zone -- within 70 m of the boundary.
    levelled = [
        (frame.project(b.lon, b.lat), b.levels) for b in bundle.furniture.buildings if b.levels
    ]

    def storeys_at(at: Point) -> int | None:
        best, best_d = None, 25.0
        for where, levels in levelled:
            d = math.dist(where, at)
            if d < best_d:
                best, best_d = levels, d
        return best

    def distance_to_site(at: Point) -> float:
        if not site:
            return math.inf
        best = math.inf
        for a, b in zip(site, [*site[1:], site[0]], strict=True):
            dx, dy = b[0] - a[0], b[1] - a[1]
            l2 = dx * dx + dy * dy
            t = max(0.0, min(1.0, ((at[0] - a[0]) * dx + (at[1] - a[1]) * dy) / l2)) if l2 else 0.0
            best = min(best, math.dist(at, (a[0] + t * dx, a[1] + t * dy)))
        return best

    _street_labels(
        drawing,
        frame,
        bundle.roads,
        placer,
        part="Road names",
        height_mm=STREET_MM * 1.15,
        arrows=look.street_labels == "band",
        ink=look.street_ink,
    )

    # The site: boundary, corners, dimensions, levels, fall and area; its
    # tint on paper went down with the zones, under the buildings.
    for ring in site_rings:
        drawing.line(
            "Site", ring, colour=look.site, dashed=True, weight_mm=look.site_weight_mm, closed=True
        )
    for feature in bundle.site_lots["features"]:
        for ring in rings_of(feature.get("geometry")):
            drawing.line("Site lots", frame.ring(ring), colour=look.site, closed=True)

    # Levels across the slope, between the contours that bracket each corner.
    described = terrain.described(bundle.contours)
    ground = Ground(contours, interval_m=described[0]) if described else None
    corner_levels: list[tuple[int, float]] = []
    if site:
        corners = _significant_corners(site)
        for i in corners:
            drawing.circle("Site", site[i], mm(1.7), colour=look.site)
        for k, i0 in enumerate(corners):
            i1 = corners[(k + 1) % len(corners)]
            length = 0.0
            i = i0
            while i != i1:
                j = (i + 1) % len(site)
                length += math.dist(site[i], site[j])
                i = j
            if length < 3.0 or math.dist(site[i0], site[i1]) < mm(14):
                continue
            a, b = site[i0], site[i1]
            angle = _along([a, b])
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            ox, oy = mx - centroid[0], my - centroid[1]
            norm = math.hypot(ox, oy) or 1.0
            label = f"SB {length:.2f}"
            spot = placer.place(
                mx + ox / norm * mm(5),
                my + oy / norm * mm(5),
                _text_width_m(drawing, label, STREET_MM),
                mm(6.4),
                step=mm(4),
                max_radius=mm(16),
                angle=angle,
            )
            if spot:
                drawing.text(
                    "Dimensions",
                    label,
                    spot,
                    height_mm=STREET_MM,
                    angle_rad=angle,
                    colour=look.dimension_ink,
                )
        for i in corners:
            level = ground.at(site[i]) if ground is not None else None
            if level is None:
                continue
            corner_levels.append((i, level))
            x, y = site[i]
            ox, oy = x - centroid[0], y - centroid[1]
            norm = math.hypot(ox, oy) or 1.0
            label = f"RL {level:.2f}"
            spot = placer.place(
                x + ox / norm * mm(10),
                y + oy / norm * mm(10) - mm(3.5),
                _letters_width_m(drawing, label, STREET_MM),
                mm(6.4),
                step=mm(4),
                max_radius=mm(18),
            )
            if spot:
                drawing.text("Levels", label, spot, height_mm=STREET_MM, colour=look.level_ink)

    fall: float | None = None
    fall_angle, fall_middle = 0.0, centroid
    if len(corner_levels) >= 2:
        hi = max(corner_levels, key=lambda pair: pair[1])
        lo = min(corner_levels, key=lambda pair: pair[1])
        if hi[0] != lo[0] and hi[1] - lo[1] >= 0.3:
            a, b = site[hi[0]], site[lo[0]]
            angle = math.atan2(b[1] - a[1], b[0] - a[0])
            shrink = mm(8)
            _arrow(
                drawing,
                "Levels",
                (a[0] + math.cos(angle) * shrink, a[1] + math.sin(angle) * shrink),
                (b[0] - math.cos(angle) * shrink, b[1] - math.sin(angle) * shrink),
                colour=look.fall,
                size_m=mm(4),
                dashed=True,
            )
            fall = hi[1] - lo[1]
            fall_angle = _along([a, b])
            fall_middle = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)

    area = abs(ring_area(site)) if site else 0.0
    info = [f"AREA {area:,.0f} m²"]
    middle, beside = centroid, 0.0
    if fall is not None:
        # One each side of the arrow, which ran through the two lines set as
        # one text at the lot's middle.
        info.insert(0, f"FALL {fall:.2f}m")
        middle, beside = fall_middle, mm(STREET_MM * drawing.text_scale * 0.95)
    for words, way in zip(info, (1.0, -1.0), strict=False):
        drawing.text(
            "Dimensions",
            words,
            (
                middle[0] - math.sin(fall_angle) * beside * way,
                middle[1] + math.cos(fall_angle) * beside * way,
            ),
            height_mm=STREET_MM,
            angle_rad=fall_angle,
            colour=look.fall_ink,
        )

    # The climate: the sun paths and the suns, the prevailing winds, in the
    # theme's hand. The winds' crescents go down before the suns, so a sun
    # from the same quarter stands on its wind's band rather than under it.
    sol = _solstices(bundle, centroid, map_w, map_h)
    under, before = len(drawing.lines), len(drawing.fills)
    _winds(drawing, bundle, frame, placer, look, sol)
    _suns(drawing, frame, placer, look, sol, bundle.centre_lonlat[1])
    _climate_circle(drawing, bundle, frame, placer, look, sol, site)

    # The neighbours' numbers last of the lettering: a sun and its name stand
    # where the sky puts them, and a number can move a little on its lot.
    near = sorted(
        ((distance_to_site(frame.project(n.lon, n.lat)), n) for n in bundle.neighbours),
        key=lambda pair: pair[0],
    )
    for distance, neighbour in near:
        if distance > 70.0:
            break
        at = frame.project(neighbour.lon, neighbour.lat)
        if site and point_in_ring(at[0], at[1], site):
            continue
        lines = [neighbour.house_number.upper()]
        storeys = storeys_at(at)
        if storeys:
            lines.append(f"{storeys} STOREY")
        zone = curate.zone_label(zone_code_at(neighbour.lon, neighbour.lat))
        if zone and look.neighbour_zone:
            lines.append(zone)
        width = _letters_width_m(drawing, "\n".join(lines), NEIGHBOUR_MM)
        height = mm(NEIGHBOUR_MM * 1.4) * len(lines)
        spot = placer.place(at[0], at[1], width, height, step=mm(3), max_radius=mm(18))
        if spot:
            drawing.text(
                "Neighbours",
                "\n".join(lines),
                spot,
                height_mm=NEIGHBOUR_MM,
                colour=look.neighbour_ink,
            )

    # The suns, the winds and the paths stand on the map, not in it: a fill
    # cannot cover a line in Archicad, so every line drawn before them -- the
    # zones' hatches, the lots, the roofs' outlines -- is cut where it runs
    # under one of their shapes (D233; Heron's suns were hatched through).
    # Not under Kingfisher's bitmaps, which are thousands of dots the map
    # is meant to show between.
    marks = [
        list(fill.rings) for fill in drawing.fills[before:] if not fill.wash and not fill.hatch
    ]
    if marks and look.sun != "band" and not look.bitmap_mm:
        drawing.lines[:] = [*_cut_under(drawing.lines[:under], marks), *drawing.lines[under:]]

    sheet_field = _sheet_field(bundle, frame)
    legend_at = _furniture_of_sheet(drawing, bundle, frame, title="SITE ANALYSIS")
    rows = [
        Row("dashed", look.site, None, "SITE"),
        Row("dashed", look.fall, None, "FALL OF TERRAIN"),
        Row("text", "SB 30.48", None, "BOUNDARY DIMENSION (m)"),
        Row("text", "RL 24.5", None, "SURFACE LEVEL (AHD)"),
    ]
    if described and look.contours:
        # The interval, and whose: the City of Sydney's 1 m or the state's 2 m.
        interval, who, _ = described
        rows.append(
            Row(
                "dotted" if look.contour_dots else "line",
                look.contour_ink,
                None,
                f"CONTOURS AT {interval:g} m AHD, {who}",
            )
        )
    rows.append(
        Row("text", "12\n2 STOREY\nR3", None, "NEIGHBOUR: NUMBER, STOREYS, ZONE")
        if look.neighbour_zone
        else Row("text", "12\n2 STOREY", None, "NEIGHBOUR: NUMBER, STOREYS")
    )
    rows += zone_rows
    if bundle.furniture.parking_lanes:
        zone_colour, _ = _tint(look.park_fill, look.park_zone_opacity, True)
        bay_colour, _ = _tint(look.park_fill, look.park_opacity, True)
        rows.append(
            Row("fill", zone_colour, look.park_ink, "STREET PARKING ZONE", "lines", look.park_ink)
            if look.parking == "hatch"
            else Row("fill", bay_colour, look.park_ink, "STREET PARKING ZONE")
        )
    if _shows(drawing, "Access", sheet_field):
        rows.append(Row("fill", DRIVEWAY_YELLOW, "#c9bb00", "VEHICULAR ACCESS"))
    if any(r.lanes for r in bundle.roads) or bundle.furniture.oneway_roads:
        rows.append(
            Row(
                "line",
                "#555555" if (look.traffic_ink or "").lower() == "#ffffff" else base.road,
                None,
                "TRAFFIC DIRECTION AND LANES",
            )
        )
    if any(tree.canopy_from != NOMINAL for tree in bundle.furniture.trees):
        rows.append(
            Row(
                "fill",
                _tint(look.tree_fill, 0.45, True)[0],
                look.tree_edge,
                "TREE, CANOPY TO SCALE",
            )
        )
    if any(tree.canopy_from == NOMINAL for tree in bundle.furniture.trees):
        rows.append(
            Row(
                "dashed fill",
                _tint(look.tree_fill, 0.45, True)[0],
                look.tree_edge,
                f"TREE, SIZE NOT RECORDED ({NOMINAL_CANOPY_M:g} m SHOWN)",
            )
        )
    if bundle.furniture.power_poles:
        rows.append(Row("line", POLE_GREY, None, "POWER POLE"))
    if bundle.furniture.street_lamps:
        rows.append(Row("fill", LAMP_YELLOW, "#a8860b", "LIGHT POLE"))
    if bundle.furniture.hydrants:
        rows.append(Row("fill", HYDRANT_BLUE, None, "HYDRANT"))
    if bundle.bus_stops:
        rows.append(Row("ring", BUS_BLUE, None, "BUS STOPS", mark="B"))
    if bundle.furniture.buildings:
        if look.buildings == "mass":
            rows.append(Row("fill", BUILDING_GREY, base.road, "BUILDING FOOTPRINTS (OSM)"))
        elif look.buildings == "outline":
            # The outline on the grey of the photograph it stands on: a
            # white one on a mid grey, a black one on the veil's pale grey.
            light = sum(curate.rgb(look.outline_ink)) > 1.5
            rows.append(
                Row(
                    "outline",
                    look.outline_ink,
                    "#a8a8a8" if light else "#e6e6e6",
                    "BUILDING FOOTPRINTS (OSM)",
                )
            )
        elif look.buildings == "colour":
            rows.append(Row("fill", quiet, "#ffffff", "BUILDING, IN ITS ZONE'S COLOUR (OSM)"))
        else:
            rows.append(
                Row(
                    "fill",
                    "#ffffff",
                    base.road,
                    "BUILDING, IN ITS ZONE'S INK (OSM)",
                    "lines",
                    base.road,
                    lean="rise",
                )
            )
    if future:
        rows.append(Row("dashed", FUTURE_MAGENTA, None, "FUTURE CONTEXT: LEP + ADG 3F ENVELOPE"))
    if _shows(drawing, "Noise", sheet_field):
        rows.append(
            Row(
                {"band": "wave", "zigzag": "zigzag"}.get(look.noise, "line"),
                look.noise_pen,
                None,
                "NOISE SOURCE",
            )
        )
    if look.wind in ("banners", "strands"):
        rows.append(Row("arrow", "#ffffff", look.wind_pen, "PREVAILING BREEZES"))
    elif look.wind == "circle":
        rows.append(Row("hatch", look.wind_pen, look.wind_pen, "PREVAILING BREEZES"))
    elif look.wind == "drawn":
        rows.append(
            Row("symbol", look.climate_ink, look.climate_ink, "PREVAILING BREEZES", mark="WIND")
        )
    elif look.bitmap_mm:
        rows.append(
            Row(
                "bitmap",
                look.wind_band,
                None,
                "PREVAILING BREEZES",
                density=0.5,
                cell_mm=look.bitmap_mm,
            )
        )
    else:
        rows.append(
            Row("fill", themes.blend(look.wind_band, "#ffffff", 0.45), None, "PREVAILING BREEZES")
        )
    if look.sun == "band" and look.bitmap_mm:
        rows.append(
            Row(
                "bitmap",
                themes.blend(look.sun_band[1], look.sun_band[0], 0.5),
                None,
                "SUN PATH, SUMMER AND WINTER",
                density=0.6,
                cell_mm=look.bitmap_mm,
            )
        )
    elif look.sun == "band":
        rows.append(
            Row(
                "fill",
                themes.blend(themes.blend(look.sun_band[0], look.sun_band[1], 0.5), "#ffffff", 0.5),
                look.sun_fill,
                "SUN PATH, SUMMER AND WINTER",
            )
        )
    elif look.sun == "drawn":
        rows.append(
            Row(
                "symbol",
                look.sun_ink,
                look.sun_ink,
                "WINTER / SUMMER SUNRISE AND SUNSET",
                mark="SUN",
            )
        )
    else:
        rows.append(Row("sun", look.sun_fill, look.sun_edge, "WINTER / SUMMER SUN (AM/PM)"))
    for kind in sorted({u.kind for u in bundle.furniture.utilities}):
        rows.append(Row("dashed", UTILITY.get(kind, "#9b59b6"), None, f"{kind.upper()} MAIN"))
    _legend(drawing, rows, legend_at, title="LEGEND")
    return drawing


# -- the development summary ------------------------------------------------------


def _fmt(value: float, places: int = 1) -> str:
    return f"{value:,.{places}f}"


def summary_rows(bundle: SummaryBundle) -> list[tuple[str, str, list[str]]]:
    """``(kind, label, controls)`` per row: ``section``, ``head`` or ``row``.

    Every LEP control is published, so every one is filled. Council DCP
    controls are not open data, so those rows are ruled up and left for a
    person, rather than guessed at.
    """
    c = bundle.controls
    area = bundle.site_area_m2
    rows: list[tuple[str, str, list[str]]] = []
    rows.append(("section", "SITE INFO", []))
    rows.append(("row", "ADDRESS", [bundle.site_address]))
    rows.append(("row", "DP", [bundle.lot_description]))
    rows.append(
        (
            "row",
            "SITE AREA",
            [f"{_fmt(area)} sqm", "(cadastral boundary, confirm against survey)"]
            if area
            else ["-"],
        )
    )
    rows.append(("section", "PROJECT SUMMARY", []))
    for label in ("RESIDENTIAL MIX", "COMMERCIAL AREA (sqm)", "CAR PARKING"):
        rows.append(("row", label, []))

    lep = (
        (c.epi_name or "LOCAL ENVIRONMENTAL PLAN")
        .upper()
        .replace("LOCAL ENVIRONMENTAL PLAN", "LEP")
    )
    rows.append(("section", lep, []))
    rows.append(("head", "", ["CONTROLS"]))
    rows.append(
        ("row", "LAND USE", [" - ".join(p for p in (c.zone_code, c.zone_purpose) if p) or "-"])
    )
    rows.append(
        (
            "row",
            "BUILDING HEIGHT (m)",
            [
                f"{_fmt(c.max_height_m, 0)}m"
                if c.max_height_m
                else "No height of building control mapped"
            ],
        )
    )
    rows.append(
        ("row", "FLOOR SPACE RATIO", [f"{c.fsr:.2f}:1" if c.fsr else "No FSR control mapped"])
    )
    rows.append(
        (
            "row",
            "GROSS FLOOR AREA (sqm)",
            [f"{_fmt(c.fsr * area)} sqm", f"({c.fsr:.2f} x {_fmt(area)} sqm site area)"]
            if c.fsr and area
            else ["-"],
        )
    )
    rows.append(
        (
            "row",
            "MIN. LOT SIZE (sqm)",
            [
                f"{_fmt(c.min_lot_size_m2, 0)} sqm"
                if c.min_lot_size_m2
                else "No minimum lot size mapped"
            ],
        )
    )
    rows.append(
        (
            "row",
            "HERITAGE",
            [f"{name}{f' ({sig})' if sig else ''}" for name, sig in c.heritage]
            or ["No heritage item mapped on the site"],
        )
    )

    lga = (c.lga_name or "").strip()
    rows.append(("section", f"{lga + ' ' if lga else ''}DEVELOPMENT CONTROL PLAN", []))
    rows.append(("head", "", ["CONTROLS"]))
    for label in (
        "DWELLING MIX",
        "SETBACK",
        "MIN. LANDSCAPE AREA",
        "CAR PARKING",
        "BICYCLE PARKING",
        "MOTORCYCLE PARKING",
    ):
        rows.append(("row", label, []))

    rows.append(("section", "APARTMENT DESIGN GUIDE", []))
    rows.append(("head", "", ["CONTROLS"]))
    rows.append(
        (
            "row",
            "3F. VISUAL PRIVACY / BUILDING SEPARATION",
            [
                f"{band.storeys}: {band.between_m:g} m between habitable rooms, "
                f"{band.boundary_m:g} m to a side or rear boundary"
                for band in ADG_SEPARATION
            ],
        )
    )
    rows.append(
        (
            "row",
            "3D. COMMUNAL OPEN SPACE",
            [
                "Communal open space has a minimum area equal to 25% of the site",
                *([f"= {_fmt(area * 0.25)} sqm"] if area else []),
            ],
        )
    )
    rows.append(
        (
            "row",
            "3E. DEEP SOIL ZONE",
            [
                "6m minimum dimension, and equal to 7% of the site area",
                *([f"= {_fmt(area * 0.07)} sqm"] if area else []),
            ],
        )
    )
    rows.append(
        (
            "row",
            "4A. SOLAR AND DAYLIGHT ACCESS",
            [
                "Living rooms and private open spaces of at least 70% of apartments in a",
                "building receive a minimum of 2 hours direct sunlight between 9 am and 3 pm",
                "at mid winter in the Sydney Metropolitan Area",
            ],
        )
    )
    rows.append(
        (
            "row",
            "4B. NATURAL VENTILATION",
            [
                "At least 60% of apartments are naturally cross ventilated in the first nine",
                "storeys of the building. Apartments at ten storeys or greater are deemed to",
                "be cross ventilated only if any enclosure of the balconies at these levels",
                "allows adequate natural ventilation and cannot be fully enclosed",
            ],
        )
    )
    return rows


#: The summary is a table, not a map; it is drawn at 1:100 so a text of
#: 3.9 mm on paper is 0.39 m on the worksheet and the rows step by 0.52 m.
SUMMARY_SCALE = 100.0

#: Where the controls column starts, in paper millimetres, and the most
#: characters of a row's label that fit before it. The column was 60.4 mm
#: and the labels ran into the controls (the Redfern sheet, 7 October 2026:
#: "3F. VISUAL PRIVACY / BUILDING SEPARATION" over "6 to 12 m between
#: habitable rooms"); Archicad's capitals at 3.9 mm run about 0.72 of the
#: height each, so 80 mm less the margins holds 27 of them. A longer label
#: is wrapped at a word onto as many lines as it needs, and the row grows.
SUMMARY_LABEL_MM = 80.0
SUMMARY_LABEL_CHARS = 27


def summary_label_lines(label: str) -> list[str]:
    """A row's label on as many lines as fit the label column."""
    return textwrap.wrap(label, SUMMARY_LABEL_CHARS) or [label]


def summary_drawing(bundle: SummaryBundle, scale: float = SUMMARY_SCALE) -> Drawing:
    """The planning-controls table, as texts and rules.

    At ``scale`` 1 the millimetres are paper millimetres, which is what a
    layout wants; the table then runs down from ``(0, 0)``.
    """
    drawing = Drawing(scale, SUMMARY_WORD)
    mm = drawing.mm
    # A row has air over and under its words (D234: the rules sat on them).
    body, lead, pad = 3.9, mm(5.6), mm(8.0)
    left, right = 0.0, mm(372)
    label_x, controls_x = mm(0.7), mm(SUMMARY_LABEL_MM)
    y = 0.0
    drawing.text(
        "Table", "SUMMARY OF CONTROLS", (label_x, y + mm(2)), height_mm=8.2, justification="Left"
    )
    y -= mm(6.3)
    drawing.line("Table", [(left, y), (right, y)], colour=INK)
    for kind, label, controls in summary_rows(bundle):
        names = summary_label_lines(label) if kind == "row" else [label]
        lines = max(len(controls), len(names), 1)
        height = (
            mm(15.0) if kind == "section" else max(mm(13.0), pad + (lines - 1) * lead + mm(5.0))
        )
        base = y - pad
        if kind == "section":
            drawing.text("Table", label, (label_x, base), height_mm=body, justification="Left")
        elif kind == "head":
            drawing.text(
                "Table", "CONTROLS", (controls_x, base), height_mm=body, justification="Left"
            )
        else:
            for i, name in enumerate(names):
                drawing.text(
                    "Table", name, (label_x, base - i * lead), height_mm=body, justification="Left"
                )
            for i, line in enumerate(controls):
                drawing.text(
                    "Table",
                    line,
                    (controls_x, base - i * lead),
                    height_mm=body,
                    justification="Left",
                )
        y -= height
        drawing.line("Table", [(left, y), (right, y)], colour=INK)
    drawing.text(
        "Table",
        "Controls are read from the NSW ePlanning register at the site. "
        "Council DCP rows are left for manual entry.",
        (label_x, y - mm(8)),
        height_mm=SMALL_MM,
        justification="Left",
    )
    # The same credit the two sheets carry, under the same note that already
    # says where the figures came from. A table of somebody else's numbers is
    # as much a produced work as a map of their lines.
    credit = sources.credit_line(sources.named(bundle.sources_used()))
    for row, part in enumerate(_credit_lines(credit, 372.0)):
        drawing.text(
            "Table",
            part,
            (label_x, y - mm(13) - row * mm(4)),
            height_mm=CREDIT_MM,
            justification="Left",
            colour=CADASTRE_GREY,
        )
    return drawing


# -- into Archicad --------------------------------------------------------------------


@dataclass(frozen=True)
class WorksheetReport:
    name: str
    database_id: str
    reused: bool
    cleared: int
    fills: int
    lines: int
    texts: int
    texts_on_layer: int
    figures: int
    layers: tuple[str, ...]
    view: str
    notes: tuple[str, ...] = ()
    layout: str = ""

    def describe(self) -> str:
        made = f"reused, cleared {self.cleared} elements" if self.reused else "created"
        # The orthophoto is counted out loud. It is the one element a run can
        # fail to place in silence -- a tile whose file has gone is skipped
        # without a word -- and the sheet then looks bare rather than wrong,
        # which is a great deal harder to notice than a number that says 0.
        photo = f", {self.figures} orthophoto tiles" if self.figures else ""
        head = (
            f"  worksheet {self.name!r} ({made}): {self.fills} fills, {self.lines} polylines, "
            f"{self.texts} texts{photo} on {len(self.layers)} layers"
        )
        lines = [head]
        if self.texts_on_layer != self.texts:
            lines.append(
                f"    {self.texts - self.texts_on_layer} of {self.texts} texts stayed on the Text "
                f"tool's default layer; the study's layer or that one is hidden or locked."
            )
        if self.view:
            lines.append(f"    view {self.view!r} in the View Map")
        if self.layout:
            lines.append(
                f"    layout {self.layout!r} in the Layout Book, the sheet centred on the site"
            )
        lines.extend(f"    {note}" for note in self.notes)
        return "\n".join(lines)


@dataclass(frozen=True)
class _Attributes:
    solid_fill: int | None
    dashed: int | None
    pens: tuple[Pen, ...]
    wash_fill: int | None = None
    """A percentage fill, for a wash the photo shows through."""
    empty_fill: int | None = None
    """An empty fill with a contour: what a drawn hatch sits in."""
    dotted: int | None = None
    """A dotted line type; the dashed one stands in where a project has none."""
    solid: int | None = None
    """The continuous line type, which every line and every fill's contour is
    drawn in unless it is dashed or dotted. Named, because an element given no
    line type takes its tool's own, and the Polyline tool on the sample
    project was on Dense Dotted (D146)."""
    custom: dict[str, int] = field(default_factory=dict)
    """The sheet's own pens, by colour: the pen table made for it (D139)."""

    @property
    def dotted_or_dashed(self) -> int | None:
        return self.dotted if self.dotted is not None else self.dashed

    def pen(self, colour: str, weight_mm: float | None = None) -> int | None:
        if weight_mm is not None and (own := self.custom.get(_pen_key(colour, weight_mm))):
            return own
        if colour.lower() in self.custom:
            return self.custom[colour.lower()]
        if not self.pens:
            return None
        r, g, b = curate.rgb(colour)
        wanted = (round(r * 255), round(g * 255), round(b * 255))
        return min(self.pens, key=lambda pen: _looks_like(pen.rgb, wanted)).index


def attribute_index(connection: ArchicadConnection, kind: str, wanted: Sequence[str]) -> int | None:
    """The index of the first attribute whose name matches one of ``wanted``,
    in order of preference; ``None`` when the project has none."""
    try:
        response = connection.run_tapir("GetAttributesByType", {"attributeType": kind})
    except ArchicadError:
        return None
    attributes = response.get("attributes") if isinstance(response, dict) else None
    if not isinstance(attributes, list):
        return None
    by_name: dict[str, int] = {}
    for attribute in attributes:
        if isinstance(attribute, dict) and isinstance(attribute.get("index"), (int, float)):
            by_name.setdefault(str(attribute.get("name", "")).casefold(), int(attribute["index"]))
    for name in wanted:
        if name.casefold() in by_name:
            return by_name[name.casefold()]
    for name in wanted:
        for key, index in by_name.items():
            if name.casefold() in key:
                return index
    return None


def _attributes(connection: ArchicadConnection, *, layout: bool = False) -> _Attributes:
    try:
        pens = pen_table(connection, layout=layout)
    except ArchicadError:
        pens = ()
    return _Attributes(
        solid_fill=attribute_index(connection, "Fill", ("Solid Fill", "Solid", "Foreground")),
        dashed=attribute_index(connection, "Line", ("Dashed", "Dashed Line", "Dash")),
        wash_fill=attribute_index(
            connection, "Fill", ("50%", "50 %", "Percent 50", "Percentage 50")
        ),
        # A template with no empty fill has Background, which drawn with no
        # background pen is one (the shadow sheets' own stand-in).
        empty_fill=attribute_index(connection, "Fill", ("Empty Fill", "Empty", "Background")),
        # Dense first: a dot every 6 mm on paper is a bus route nobody sees.
        dotted=attribute_index(
            connection, "Line", ("Dense Dotted", "Dotted", "Dotted Line", "Dot")
        ),
        solid=attribute_index(connection, "Line", SOLID_LINES),
        pens=pens,
    )


#: The continuous line type, by the names projects give it, first found
#: first used: Archicad's own is "Solid Line" (D146).
SOLID_LINES: tuple[str, ...] = ("Solid Line", "Solid", "Continuous")


#: The pens a sheet's own pen table writes its colours into, from the top
#: down: a sheet's views show only the tool's layers, so these pens mean
#: nothing else there, and the low ones an office leans on are left alone.
CUSTOM_PENS = tuple(range(255, 135, -1))


def _pen_key(colour: str, weight_mm: float | None) -> str:
    """What a pen is made for: a colour, and a weight where one is asked for."""
    return colour.lower() if weight_mm is None else f"{colour.lower()} {weight_mm:g} mm"


#: What a pen is drawn at where nothing asks for a weight.
PEN_MM = 0.13


def _pen_colours(drawing: Drawing) -> dict[str, tuple[str, float]]:
    """Every pen the drawing asks for -- its lines, its texts, its fills'
    contours -- the most used first: its key, its colour and its width.

    A line prints at its pen's width whatever weight it is given, so each
    weight of a colour is a pen of its own (D253).
    """
    count: dict[str, int] = {}
    pens: dict[str, tuple[str, float]] = {}

    def ask(colour: str, weight_mm: float | None, times: int) -> None:
        key = _pen_key(colour, weight_mm)
        count[key] = count.get(key, 0) + times
        pens[key] = (colour.lower(), PEN_MM if weight_mm is None else weight_mm)

    for line in drawing.lines:
        ask(line.colour, line.weight_mm, len(line.points))
    for text in drawing.texts:
        ask(text.colour, None, 1)
    for fill in drawing.fills:
        ask(fill.contour or fill.colour, fill.weight_mm, 1)
    return {key: pens[key] for key in sorted(count, key=lambda key: (-count[key], key))}


def _sheet_pens(
    connection: ArchicadConnection, drawing: Drawing, name: str
) -> tuple[dict[str, int], str | None, str | None]:
    """The sheet's own pen table: the model's active one with every colour
    the drawing draws a pen in written over its top pens, exactly, under the
    sheet's own name. Returns the colours' pens, the table's name and a note.

    Lines, contours and texts take a pen, not a colour, and the nearest pen
    of an office's table was 15 to 54 colour-difference units off the colour
    meant -- Heron's slate fall arrow came out a light blue (D139). A fill's
    own colour is an RGB and needs none of this.
    """
    colours = _pen_colours(drawing)
    chosen = list(colours)[: len(CUSTOM_PENS)]
    pens = [
        (index, tuple(round(v * 255) for v in curate.rgb(colours[key][0])), f"Loriini {key}")
        for index, key in zip(CUSTOM_PENS, chosen, strict=False)
    ]
    widths = {index: colours[key][1] for index, key in zip(CUSTOM_PENS, chosen, strict=False)}
    try:
        write_pen_table(
            connection,
            name,
            [(index, (rgb[0], rgb[1], rgb[2]), text) for index, rgb, text in pens],
            source_id=active_pen_table_id(connection),
            width_mm=widths,
        )
    except ArchicadError as error:
        return (
            {},
            None,
            f"the sheet's own pen table was not made, so its lines take the nearest pens: {error}",
        )
    note = None
    if len(colours) > len(chosen):
        note = (
            f"{len(colours) - len(chosen)} of the sheet's {len(colours)} pen colours did not "
            f"fit its pen table and take the nearest pen."
        )
    return {key: index for index, key in zip(CUSTOM_PENS, chosen, strict=False)}, name, note


class WorksheetNotEnteredError(ArchicadError):
    """The worksheet exists and Archicad will not make it current from outside.

    Measured on 11 September 2026 against the Kogarah solar study: a worksheet
    made in this session, by Tapir's ``CreateWorksheets``, answers
    ``APIERR_BADDATABASE`` (-2130313110) to ``APIDb_ChangeCurrentDatabaseID``
    -- the add-on's own call, not only Tapir's ``ChangeWindow``. A worksheet
    that is *open in front* is current by definition, so the way through is
    a person opening it, which the message says.
    """


def _tidy(name: str) -> str:
    return " ".join(name.split()).casefold()


def _worksheet_by_name(connection: ArchicadConnection, name: str) -> str:
    """The Project Map id of the worksheet called ``name``, or empty."""
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "ProjectMap"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        return ""
    wanted = _tidy(name)
    for item_name, identifier in _worksheets(root.get("rootItem", root)):
        if _tidy(item_name) == wanted:
            return identifier
    return ""


def _standing_in(connection: ArchicadConnection) -> tuple[str, str, str]:
    """``(database id, window type, name)`` of the current database, asked
    of the add-on; empty strings when it will not say."""
    try:
        here = connection.run_loriini("GetCurrentDatabase", {})
    except ArchicadError:
        return "", "", ""
    if not isinstance(here, dict):
        return "", "", ""
    return (
        str((here.get("databaseId") or {}).get("guid", "")),
        str(here.get("windowType", "")),
        str(here.get("name", "")),
    )


def _enter(connection: ArchicadConnection, database_id: str) -> bool:
    """Try to make the worksheet current through the add-on. False if refused.

    Two tries. The plain move first, which enters any worksheet a person has
    ever opened (D96). Then the move with the window opened first -- the
    add-on's ``open``, the call a double-click makes -- which is the one
    route D95 left unread for a worksheet nobody has opened; an older add-on
    refuses the unknown parameter, which reads as refused and costs nothing.
    """
    where = {"databaseId": {"guid": database_id}, "windowType": "Worksheet"}
    for parameters in (where, {**where, "open": True}):
        try:
            moved = connection.run_loriini("SetCurrentDatabase", parameters)
        except ArchicadError:
            continue
        if isinstance(moved, dict) and bool(moved.get("success")):
            return True
    return False


def _wait_until_in_front(
    connection: ArchicadConnection,
    database_id: str,
    name: str,
    *,
    wait_s: float,
    say: Callable[[str], None] | None,
) -> None:
    """Poll until the worksheet is the current database, or give up.

    A worksheet made in this session refuses every move from outside, and a
    person opening it is the only thing that makes it current. So the run
    asks, and waits: two seconds between looks, ``wait_s`` in all.
    """
    deadline = time.monotonic() + wait_s
    shown: str | None = None
    if say and wait_s > 0:
        say(
            f"  waiting for {name!r} to become current -- save the project (Ctrl+S), "
            f"and double-click the worksheet under Worksheets in the Project Map -- "
            f"within {wait_s / 60:.0f} minutes..."
        )
    if wait_s > 0:
        # And in the window, where it is seen (D224): four site runs in the
        # logs sat waiting on this with only the note at the foot to say so.
        shown = asking.notice(
            "Open the new worksheet in Archicad",
            f"Archicad will not let Loriini open the worksheet {name!r} it has just made. "
            "Save the project (Ctrl+S), then double-click the worksheet under Worksheets "
            "in the Project Map: the study goes on by itself once it is open. "
            f"It waits up to {wait_s / 60:.0f} min; after that this sheet is left out "
            "and the others are still drawn.",
        )
    try:
        while True:
            here_id, here_kind, _ = _standing_in(connection)
            if here_id == database_id and here_kind == "Worksheet":
                return
            # A save may be what makes the database enterable (D39 found that
            # for a layout), so the move is retried on every look as well.
            if _enter(connection, database_id):
                # Read back, as ``ensure_worksheet`` does, and for its reason:
                # a move answered as made and not made. Believed here, it
                # undid the check the caller had just failed. An add-on that
                # cannot say where it is standing is taken at its word as
                # before -- nothing is deleted on that word, since
                # ``clear_database`` asks for itself.
                here_id, here_kind, _ = _standing_in(connection)
                if not here_id or (here_id == database_id and here_kind == "Worksheet"):
                    return
            if time.monotonic() >= deadline:
                break
            time.sleep(2.0)
    finally:
        asking.settled(shown)
    raise WorksheetNotEnteredError(
        f"The worksheet {name!r} is in the project but Archicad refused to make it "
        f"current, and it was not opened while the run waited. Open it -- double-click "
        f"it under Worksheets in the Project Map -- and run again; the run draws into the "
        f"worksheet in front."
    )


def ensure_worksheet(
    connection: ArchicadConnection,
    name: str,
    *,
    wait_s: float = 0.0,
    say: Callable[[str], None] | None = None,
) -> tuple[str, str, bool]:
    """A worksheet by this name, current. Returns ``(database id, navigator id, reused)``.

    In order of what works: the worksheet already current, by its database
    id; an existing one entered through the add-on's ``SetCurrentDatabase``,
    which reads back rather than claims; a new one from the add-on's
    ``CreateWorksheet``; and, when that is refused, Tapir's
    ``CreateWorksheets`` followed by the same entering step.

    A worksheet made in this session refuses to be entered by either route
    (measured, 11 September 2026). It is created all the same, and the run
    then waits ``wait_s`` for a person to open it, since a worksheet in front
    is current by definition.
    """
    navigator_id = _worksheet_by_name(connection, name)
    database_id = database_of(connection, navigator_id) if navigator_id else ""
    reused = bool(navigator_id)

    if not database_id:
        try:
            made = connection.run_loriini("CreateWorksheet", {"name": name, "makeCurrent": True})
            if isinstance(made, dict):
                database_id = str((made.get("databaseId") or {}).get("guid", ""))
                if database_id and made.get("isCurrent"):
                    return database_id, _worksheet_by_name(connection, name), False
        except ArchicadError:
            # APIERR_REFUSEDCMD from the undo scope the first build wrapped it
            # in; Tapir's own creation is the same call outside one.
            pass
        if not database_id:
            # Look again before making a second. The add-on creates the
            # worksheet and *then* enters it, so a refusal at the entering
            # step leaves a worksheet behind that this call never saw --
            # and Tapir's fallback below made another, which is how a run
            # left two of every sheet in the Project Map (measured at
            # Bondi, 14 September 2026).
            navigator_id = _worksheet_by_name(connection, name)
            if navigator_id:
                database_id = database_of(connection, navigator_id)
                reused = True
        if not database_id:
            made = connection.run_tapir(
                "CreateWorksheets",
                {"worksheetsData": [{"name": name, "referenceId": name[:31]}]},
            )
            databases = made.get("databases") if isinstance(made, dict) else None
            first = databases[0] if isinstance(databases, list) and databases else None
            database_id = (
                str((first.get("databaseId") or {}).get("guid", ""))
                if isinstance(first, dict)
                else ""
            )
            if not database_id:
                raise ArchicadError(f"CreateWorksheets for {name!r} answered {made!r}")
        navigator_id = _worksheet_by_name(connection, name)

    here_id, here_kind, _ = _standing_in(connection)
    if here_id == database_id and here_kind == "Worksheet":
        return database_id, navigator_id, reused
    if _enter(connection, database_id):
        # Read back rather than believed: a move answered as made and not
        # made is how a run once drew a second copy of a sheet over the
        # first, having found nothing to clear.
        here_id, here_kind, _ = _standing_in(connection)
        if here_id == database_id and here_kind == "Worksheet":
            return database_id, navigator_id, reused
    _wait_until_in_front(connection, database_id, name, wait_s=wait_s, say=say)
    return database_id, navigator_id, reused


def _batched(items: Sequence[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(items), size):
        yield list(items[start : start + size])


def _polyline(points: Sequence[Point]) -> list[Point]:
    """``points`` less any that all but repeats the one before it, or nothing
    when fewer than two are left: Archicad refuses such a polyline, and one
    refusal fails its whole batch and stops the sheet (D225)."""
    kept: list[Point] = []
    for pt in points:
        if not kept or math.hypot(pt[0] - kept[-1][0], pt[1] - kept[-1][1]) >= SHORTEST_LINE_M:
            kept.append(pt)
    return kept if len(kept) >= 2 else []


def _created(response: Any, command: str) -> list[dict[str, Any]]:
    elements = response.get("elements") if isinstance(response, dict) else None
    if not isinstance(elements, list):
        raise ArchicadError(f"{command} returned no element list: {response!r}")
    problems = sorted(
        {
            str((e.get("error") or {}).get("message", "unknown error"))
            for e in elements
            if isinstance(e, dict) and "error" in e
        }
    )
    if problems:
        raise ArchicadError(f"{command} failed for some elements:\n  " + "\n  ".join(problems[:5]))
    return [e for e in elements if isinstance(e, dict) and ("elementId" in e or "guid" in e)]


#: What a justification means for where the text hangs off its point. A
#: label is placed at its centre, a legend row at its left edge.
_ANCHORS = {"Center": "MiddleMiddle", "Left": "LeftMiddle", "Right": "RightMiddle"}


def _texts(
    connection: ArchicadConnection,
    texts: Sequence[Text],
    indices: dict[str, int],
    attributes: _Attributes,
) -> int:
    """Write the texts on their layers. Returns how many ended there.

    Through ``draw.place_texts``, which is every study's route: the add-on's
    command with the layer and the anchor, or Tapir's and a move for an
    add-on too old to have it.
    """
    on_layer = 0
    by_layer: dict[str, list[dict[str, Any]]] = {}
    for text in texts:
        pen = attributes.pen(text.colour)
        one: dict[str, Any] = {
            "coordinate": {"x": text.at[0], "y": text.at[1], "z": 0.0},
            "text": text.text,
            "height": text.height_mm,
            "justification": text.justification,
        }
        if text.justification in _ANCHORS:
            one["anchor"] = _ANCHORS[text.justification]
        if abs(text.angle_rad) > 1e-9:
            one["angle"] = text.angle_rad
        if pen is not None:
            one["pen"] = pen
        by_layer.setdefault(text.layer, []).append(one)
    for layer, rows in by_layer.items():
        on_layer += place_texts(connection, rows, indices[layer])
    return on_layer


def _figures(
    connection: ArchicadConnection,
    figures: Sequence[Figure],
    indices: dict[str, int],
    pictures_as: str = "figure",
) -> int:
    """Place the pictures through the add-on. Returns how many were placed.

    Each file goes over the wire as base64 inside the request, which for a
    4000-pixel JPEG tile is a few megabytes; no command can point Archicad at
    a path. An add-on without the command costs the sheet its photo and says
    so, not the run.

    ``pictures_as`` chooses the element: a Figure, which is what the sheets
    have always used, or a Drawing through ``PlaceDrawings`` -- a frame, a
    ratio and a row in the Drawing Manager. Neither links to the file: the
    API has no way to (D92).
    """
    command = "PlaceDrawings" if pictures_as == "drawing" else "PlaceFigures"
    placed = 0
    for figure in figures:
        try:
            data = base64.b64encode(Path(figure.path).read_bytes()).decode("ascii")
        except OSError:
            continue
        one: dict[str, Any] = {
            "data": data,
            "format": Path(figure.path).suffix.lstrip(".").lower() or "jpeg",
            "box": {
                "xMin": figure.at[0],
                "yMin": figure.at[1],
                "xMax": figure.at[0] + figure.width_m,
                "yMax": figure.at[1] + figure.height_m,
            },
            "angle": figure.angle_rad,
            "layerIndex": indices[figure.layer],
            "name": figure.name or Path(figure.path).name,
        }
        if command == "PlaceFigures":
            # A Figure is anchored by a corner; a Drawing is positioned by
            # its box and needs no anchor.
            one["anchor"] = "LeftBottom"
        request = {"figures" if command == "PlaceFigures" else "drawings": [one]}
        try:
            _created(connection.run_loriini(command, request), command)
        except ArchicadError as error:
            if "not have the registered" in str(error):
                raise ArchicadError(
                    f"The installed Loriini add-on has no {command} command, so the aerial "
                    f"cannot be placed; install the current build."
                ) from error
            raise
        placed += 1
    return placed


#: How far a refused fill's edges are drawn in, on paper, before it is asked
#: for again: too little to see, and enough to part two rings that touch.
MEND_MM = 0.01


def _drawn_mended(
    connection: ArchicadConnection, fill: Fill, data: Mapping[str, Any], gap: float
) -> bool:
    """A refused fill asked for once more, with its rings parted.

    Archicad refuses a polygon whose hole touches its edge or another hole
    (``APIERR_IRREGULARPOLY``). Whether two do is settled in the last digits
    of the coordinates, so one residential zone was drawn on a sheet and left
    a white hole in the next, with the site 3 m along (Campsie, 1 January
    2027). All of the fill's pieces go in one request, so it is whole or not
    there.
    """
    from shapely.errors import GEOSException
    from shapely.geometry import Polygon

    try:
        outline = Polygon(fill.rings[0], fill.rings[1:]).buffer(0)
        parted = outline.buffer(-gap, join_style=2).simplify(gap / 4.0)
    except (ValueError, IndexError, GEOSException):
        return False
    pieces = [
        one
        for one in getattr(parted, "geoms", [parted])
        if one.geom_type == "Polygon" and one.area > gap * gap
    ]
    # Mended to a different shape is not mended.
    if not pieces or abs(parted.area - outline.area) > outline.length * gap * 2.0:
        return False
    fills = [
        {
            **data,
            "contours": [
                {"points": [{"x": float(x), "y": float(y)} for x, y in ring.coords[:-1]]}
                for ring in (piece.exterior, *piece.interiors)
            ],
        }
        for piece in pieces
    ]
    try:
        _created(connection.run_loriini("CreateFills", {"fills": fills}), "CreateFills")
    except ArchicadError:
        return False
    return True


def _refusal(fill: Fill, error: Exception) -> str:
    """A refused fill in a few words, so a run says which and why (D232):
    what it is, its layer, its vertices, its outline's area in the drawing's
    unit (square metres of ground on a worksheet, of sheet on a layout), and
    the first line of what Archicad answered."""
    vertices = sum(len(ring) for ring in fill.rings)
    size = abs(ring_area(fill.rings[0])) if fill.rings and len(fill.rings[0]) >= 3 else 0.0
    what = fill.element_id or f"SA {fill.part.upper()}"
    layer = fill.layer.rsplit(".", 1)[-1] or fill.part
    rings = f" in {len(fill.rings)} rings" if len(fill.rings) > 1 else ""
    said = str(error).strip()
    answer = said.splitlines()[0][:160] if said else type(error).__name__
    return f"{what!r} on {layer}, {vertices} vertices{rings}, {size:.4g} m2: {answer}"


def _refused_note(refused: Sequence[str]) -> str:
    """The run's note for refused fills: how many, and the first two by name
    with Archicad's answer. A count alone left the one refusal on the
    Marrickville runs to be found offline (D232)."""
    named = "; ".join(refused[:2])
    more = f"; and {len(refused) - 2} more" if len(refused) > 2 else ""
    return (
        f"Archicad refused {len(refused)} fill{'s' if len(refused) != 1 else ''}; "
        f"they are left out of the sheet: {named}{more}."
    )


def _flush(
    connection: ArchicadConnection, drawing: Drawing, attributes: _Attributes
) -> tuple[int, int, int, int, int, list[str]]:
    """Create every element of the drawing in the current database.

    Returns ``(figures, fills, lines, texts, texts on their layer, fills
    refused)``, the last as a line for each refused fill (``_refusal``).

    The figure count is returned and not discarded, because the orthophoto is
    the one element here that a run could silently fail to place -- a missing
    tile file is skipped without a word -- and the sheet looks merely bare
    rather than wrong. Counting it is the only way the report can say.
    """
    indices = {name: ensure_layer(connection, name).index for name in drawing.layers}

    figures = _figures(connection, drawing.figures, indices, drawing.pictures_as)

    fills: list[dict[str, Any]] = []
    for fill in drawing.fills:
        data = _fill_data(fill, attributes)
        data["layerIndex"] = indices[fill.layer]
        fills.append(data)
    refused: list[str] = []
    for start in range(0, len(fills), 300):
        batch = fills[start : start + 300]
        try:
            _created(connection.run_loriini("CreateFills", {"fills": batch}), "CreateFills")
        except ArchicadError:
            # The whole batch rolls back on one refusal, so it goes again one
            # fill at a time and the refused ones are described rather than
            # costing the sheet.
            for offset, one in enumerate(batch):
                try:
                    _created(connection.run_loriini("CreateFills", {"fills": [one]}), "CreateFills")
                except ArchicadError as error:
                    fill = drawing.fills[start + offset]
                    if not _drawn_mended(connection, fill, one, drawing.mm(MEND_MM)):
                        refused.append(_refusal(fill, error))

    lines: list[dict[str, Any]] = []
    for line in drawing.lines:
        points = _polyline(line.points)
        if not points:
            continue
        data = {
            "coordinates": [{"x": x, "y": y} for x, y in points],
            "layerIndex": indices[line.layer],
        }
        pen = attributes.pen(line.colour, line.weight_mm)
        if pen is not None:
            data["linePenIndex"] = pen
        if line.dashed and attributes.dashed is not None:
            data["lineTypeIndex"] = attributes.dashed
        elif line.dotted and attributes.dotted_or_dashed is not None:
            data["lineTypeIndex"] = attributes.dotted_or_dashed
        elif attributes.solid is not None:
            data["lineTypeIndex"] = attributes.solid
        if line.weight_mm is not None:
            data["penWeightMm"] = line.weight_mm
        lines.append(data)
    for batch in _batched(lines, 500):
        _created(
            connection.run_tapir("CreatePolylines", {"polylinesData": batch}), "CreatePolylines"
        )

    on_layer = _texts(connection, drawing.texts, indices, attributes)

    return figures, len(fills) - len(refused), len(lines), len(drawing.texts), on_layer, refused


def _view_of(
    connection: ArchicadConnection,
    navigator_id: str,
    name: str,
    drawing: Drawing,
    *,
    pen_set: str | None = None,
) -> StoreyView | None:
    """A view of the worksheet at the sheet's scale, showing the drawing's layers."""
    if not navigator_id:
        return None
    combination = ensure_layer_combination(
        connection, naming.named(drawing.word), show=drawing.layers, hide=[]
    )
    views = views_for_sources(
        connection,
        [(ModelSource(navigator_id, name, "WorksheetDrawingItem"), name)],
        combination=combination,
        folder=naming.named(FOLDER_WORD),
        drawing_scale=drawing.scale,
    )
    if not views:
        return None
    # The sheet's own colours, not the project's: a graphic override
    # combination in force on the window greys every 2D element, which is
    # how the first live site sheet came out in one grey. And the office's
    # pen table for these sheets, when it has one.
    settings: dict[str, Any] = {"graphicOverrideCombination": NO_OVERRIDES}
    # The sheet's own pens, which carry its colours exactly; failing those,
    # the office's table for these sheets, when it has one.
    pen_set = pen_set or _site_pen_set(connection)
    if pen_set:
        settings["penSetName"] = pen_set
    for attempt in (
        settings,
        {k: v for k, v in settings.items() if k != "graphicOverrideCombination"},
    ):
        if not attempt:
            break
        try:
            connection.run_tapir(
                "SetViewSettings",
                {
                    "navigatorItemIdsWithViewSettings": [
                        {
                            "navigatorItemId": {"guid": views[0].navigator_id},
                            "viewSettings": attempt,
                        }
                    ]
                },
            )
            break
        except ArchicadError:
            continue
    return views[0]


#: Archicad's built-in graphic override combination that overrides nothing.
NO_OVERRIDES = "No Overrides"


def _site_pen_set(connection: ArchicadConnection) -> str | None:
    """The pen table the office keeps for site analysis, if it has one."""
    try:
        response = connection.run_tapir("GetAttributesByType", {"attributeType": "PenTable"})
    except ArchicadError:
        return None
    attributes = response.get("attributes") if isinstance(response, dict) else None
    for attribute in attributes if isinstance(attributes, list) else []:
        name = str((attribute or {}).get("name", "")) if isinstance(attribute, dict) else ""
        if "site analysis" in name.casefold():
            return name
    return None


def _remove_layout(connection: ArchicadConnection, name: str) -> None:
    """Delete the layout called ``name``, if the Layout Book has one.

    Never while standing in it. Archicad went away mid-call the one time a
    run deleted the layout that was its current database (11 September
    2026, the summary sheet drawn twice in a row), so the database is moved
    to the floor plan first. A layout, unlike a worksheet, can be entered
    again afterwards, so nothing is lost by leaving it.
    """
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": "LayoutBook"})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        return
    stale = [
        item
        for item in _walk(root)
        if item.kind == "LayoutItem" and _tidy(item.name) == _tidy(name)
    ]
    if stale:
        _, here_kind, here_name = _standing_in(connection)
        if here_kind == "Layout" and _tidy(here_name) == _tidy(name):
            connection.run_tapir("ChangeWindow", {"windowType": "FloorPlan"})
        connection.run_tapir(
            "DeleteNavigatorItems",
            {
                "navigatorItemIds": [
                    {"navigatorItemId": {"guid": item.identifier}} for item in stale
                ]
            },
        )


def _sheet_frame(
    sheet: LayoutSheet, *, width_mm: float, height_mm: float, title_block_mm: float
) -> tuple[float, float, float, float]:
    """The map field on the page, in metres: as big as the sheet allows up
    to the field's own size, centred in what is left beside the title block."""
    left, _top, width, height = sheet.usable
    room = max(width - title_block_mm, 1.0)
    fw, fh = min(width_mm, room), min(height_mm, height)
    x0 = left + (room - fw) / 2.0
    # Layout coordinates run up from the sheet's bottom-left, so the field
    # is centred from the bottom margin; from the top one it sat low by the
    # difference on any master whose margins differ.
    y0 = sheet.bottom_mm + (height - fh) / 2.0
    return (x0 / MM_PER_M, y0 / MM_PER_M, (x0 + fw) / MM_PER_M, (y0 + fh) / MM_PER_M)


def place_on_layout(
    connection: ArchicadConnection,
    view: StoreyView,
    drawing: Drawing,
    *,
    site_centre: Point,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    notes: list[str] | None = None,
    pen_set: str | None = None,
) -> str:
    """The view on a sheet of its own, the map field centred on the site,
    and the drawing's legend in the column beside it, above the title block.

    Tapir places the drawing clipped to a placeholder and anchored by a
    corner (D51); the add-on's ``ArrangeDrawings`` then sets the frame to the
    map field and puts the drawing's own origin where the site's centre lands
    at the field's centre -- the worksheet origin is the project origin, and
    the site sits ``site_centre`` metres from it. Returns the layout's name.
    """
    name = view.name
    # Remade, not reused: a layout keeps the master it was made on and nothing
    # can change that after, so a sheet from an earlier run on another master
    # would stay wrong for good. The sheet is the tool's own, and the drawing
    # on it is regenerated either way.
    _remove_layout(connection, name)
    report = layout_from_views(
        connection,
        [(view.navigator_id, name)],
        layout_name=name,
        scale=drawing.scale,
        master_layout=master_layout,
    )
    if not report.database_id:
        raise ArchicadError(f"the layout {name!r} was not made")
    sheet, _ = layout_sheet(connection, report.database_id)
    placed = _drawings_by_name(connection, report.database_id)
    if name not in placed:
        raise ArchicadError(f"the drawing {name!r} is not on the layout {name!r}")
    x0, y0, x1, y1 = _sheet_frame(
        sheet, width_mm=_map_width_mm, height_mm=_map_height_mm, title_block_mm=title_block_mm
    )
    origin = (
        (x0 + x1) / 2.0 - site_centre[0] / drawing.scale,
        (y0 + y1) / 2.0 - site_centre[1] / drawing.scale,
    )
    # The view pins the sheet's own pen table, and a drawing placed from it
    # prints in the project's active one all the same.
    pens = attribute_index(connection, "PenTable", (pen_set,)) if pen_set else None
    response = connection.run_loriini(
        "ArrangeDrawings",
        {
            "layoutDatabaseId": {"guid": report.database_id},
            "drawings": [
                {
                    **({"penTableIndex": pens} if pens is not None else {}),
                    "guid": str(placed[name]["elementId"]["guid"]),
                    "x": origin[0],
                    "y": origin[1],
                    "frame": {"xMin": x0, "yMin": y0, "xMax": x1, "yMax": y1},
                }
            ],
            "anchor": "origin",
            "frameRelativeToOrigin": False,
            "autoUpdate": True,
        },
    )
    if not isinstance(response, dict) or not response.get("success"):
        raise ArchicadError(f"ArrangeDrawings answered {response!r}")
    if drawing.legend is not None:
        try:
            refused = _legend_on_layout(
                connection, report.database_id, sheet, (x0, y0, x1, y1), drawing
            )
        except ArchicadError as error:
            if notes is not None:
                notes.append(f"the sheet is made; its legend is not: {error}")
        else:
            if refused and notes is not None:
                notes.append(f"In the legend: {_refused_note(refused)}")
    return report.layout_name


def _stretch(points: Sequence[Point], start: float, end: float) -> list[Point]:
    """The stretch of a polyline between two distances along it."""
    out: list[Point] = []
    walked = 0.0
    for (ax, ay), (bx, by) in pairwise(points):
        length = math.hypot(bx - ax, by - ay)
        if length <= 0:
            continue
        if walked + length >= start and walked <= end:
            t0 = max(0.0, (start - walked) / length)
            t1 = min(1.0, (end - walked) / length)
            first = (ax + (bx - ax) * t0, ay + (by - ay) * t0)
            last = (ax + (bx - ax) * t1, ay + (by - ay) * t1)
            if not out or math.hypot(out[-1][0] - first[0], out[-1][1] - first[1]) > 1e-9:
                out.append(first)
            if math.hypot(out[-1][0] - last[0], out[-1][1] - last[1]) > 1e-9:
                out.append(last)
        walked += length
        if walked > end:
            break
    return out


def _ribbon(points: Sequence[Point], half: float) -> list[Point]:
    """A polyline widened ``half`` to each side: one polygon, its corners
    mitred, a mitre never longer than twice the half width."""
    left: list[Point] = []
    right: list[Point] = []
    normals: list[Point] = []
    for (ax, ay), (bx, by) in pairwise(points):
        length = math.hypot(bx - ax, by - ay)
        normals.append((-(by - ay) / length, (bx - ax) / length))
    for index, (x, y) in enumerate(points):
        before = normals[max(0, index - 1)]
        after = normals[min(len(normals) - 1, index)]
        nx, ny = before[0] + after[0], before[1] + after[1]
        size = math.hypot(nx, ny)
        if size < 1e-9:
            nx, ny, reach = after[0], after[1], half
        else:
            nx, ny = nx / size, ny / size
            reach = half / max(0.5, nx * after[0] + ny * after[1])
        left.append((x + nx * reach, y + ny * reach))
        right.append((x - nx * reach, y - ny * reach))
    return [*left, *reversed(right)]


#: The most corners one piece of an unbroken stroke runs through: a ring drawn
#: as one ribbon would close on itself, which Archicad refuses as a fill.
STROKE_PIECE = 12


def _stroke_fills(
    points: Sequence[Point],
    width: float,
    dash: tuple[float, float] | None = None,
    dots: float | None = None,
) -> list[list[Point]]:
    """A line as the polygons that draw it ``width`` wide, in the drawing's
    own units: whole, in dashes (on, off) that run on round its corners, or
    as round dots ``dots`` apart."""
    clean: list[Point] = []
    for point in points:
        if not clean or math.hypot(point[0] - clean[-1][0], point[1] - clean[-1][1]) > 1e-9:
            clean.append(point)
    if len(clean) < 2 or width <= 0:
        return []
    total = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in pairwise(clean))
    half = width / 2.0
    if dots:
        pieces = []
        count = max(1, int(total / dots))
        for k in range(count + 1):
            at = _stretch(clean, k * total / count, k * total / count)
            if at:
                cx, cy = at[0]
                pieces.append(
                    [
                        (
                            cx + half * math.cos(math.pi * i / 6),
                            cy + half * math.sin(math.pi * i / 6),
                        )
                        for i in range(12)
                    ]
                )
        return pieces
    if dash and dash[0] > 0:
        pieces = []
        start = 0.0
        while start < total:
            run = _stretch(clean, start, min(total, start + dash[0]))
            if len(run) >= 2:
                pieces.append(_ribbon(run, half))
            start += dash[0] + dash[1]
        return pieces
    return [
        _ribbon(clean[index : index + STROKE_PIECE + 1], half)
        for index in range(0, len(clean) - 1, STROKE_PIECE)
    ]


def _line_fills(line: Line, mm: Callable[[float], float]) -> list[list[Point]]:
    """A line as the rectangles that draw it, ``weight_mm`` wide: dashes of
    2.5 mm with 1.2 mm between, dots of 0.5 mm every 1.2 mm, or one per
    segment, each run on half its width at both ends so the joins close."""
    half = mm(max(line.weight_mm or 0.18, 0.13)) / 2.0
    pieces: list[list[Point]] = []
    on, off = (
        (mm(2.5), mm(1.2)) if line.dashed else (mm(0.5), mm(0.7)) if line.dotted else (0.0, 0.0)
    )
    for (ax, ay), (bx, by) in pairwise(line.points):
        length = math.hypot(bx - ax, by - ay)
        if length <= 0:
            continue
        ux, uy = (bx - ax) / length, (by - ay) / length
        nx, ny = -uy, ux
        spans = [(0.0, length)] if on <= 0 else []
        start = 0.0
        while on > 0 and start < length:
            spans.append((start, min(length, start + on)))
            start += on + off
        for a, b in spans:
            a0, b0 = a - (half if on <= 0 else 0.0), b + (half if on <= 0 else 0.0)
            p0 = (ax + ux * a0, ay + uy * a0)
            p1 = (ax + ux * b0, ay + uy * b0)
            pieces.append(
                [
                    (p0[0] + nx * half, p0[1] + ny * half),
                    (p1[0] + nx * half, p1[1] + ny * half),
                    (p1[0] - nx * half, p1[1] - ny * half),
                    (p0[0] - nx * half, p0[1] - ny * half),
                ]
            )
    return pieces


#: The contour of a fill that has none: drawn in Archicad's transparent pen.
NO_EDGE = "none"


def _in_fills(paper: Drawing) -> Drawing:
    """A drawing on paper with every colour in a fill's RGB, none in a pen.

    A layout's own elements take the pen table active for layouts, which is
    every title block's, so the tool writes no pens of its own into it:
    each line becomes the thin fills that draw it, a contour that is a colour
    of its own becomes its line, and no fill has a contour. It had one in the
    layout's white (D139), which printed at that pen's width and covered the
    thinner strokes it went round: a building's outline and a sun's were
    missing from the legend."""
    out = replace(paper, fills=[], lines=[], texts=list(paper.texts), figures=[])
    for fill in paper.fills:
        # An emptied fill has only its edge and its hatch to be seen by.
        own = fill.contour and (fill.hatch or fill.contour.lower() != fill.colour.lower())
        out.fills.append(replace(fill, contour=NO_EDGE, weight_mm=None, dashed=False))
        if own:
            for ring in fill.rings:
                edge = Line(
                    fill.layer,
                    [*ring, ring[0]],
                    fill.contour or fill.colour,
                    fill.dashed,
                    fill.weight_mm or 0.18,
                    part=fill.part,
                )
                out.lines.append(edge)
    for line in [*paper.lines, *out.lines]:
        for piece in _line_fills(line, paper.mm):
            out.fills.append(Fill(line.layer, [piece], line.colour, NO_EDGE, "", part=line.part))
    out.lines = []
    return out


def _legend_on_layout(
    connection: ArchicadConnection,
    database_id: str,
    sheet: LayoutSheet,
    field: tuple[float, float, float, float],
    drawing: Drawing,
) -> list[str]:
    """The legend drawn straight onto the layout, in the column right of the
    map field: the place the office's sheets keep it, with the title block
    under it. Paper, at paper size: the column's width breaks the long labels
    and the key is the size it was measured at (D138). Returns the key's
    refused fills, described (D232)."""
    assert drawing.legend is not None
    title, rows = drawing.legend
    _x0, _y0, x1, y1 = field
    left = x1 + LEGEND_GAP_MM / MM_PER_M
    right = (sheet.width_mm - sheet.right_mm) / MM_PER_M
    # No wider than the column beside a map takes: a title block the height of
    # the page stands right of it where ``title_block_mm`` leaves room for both.
    width_mm = min(max((right - left) * MM_PER_M - 2.0, 40.0), LEGEND_MOST_MM)
    if not _enter_layout(connection, database_id):
        raise ArchicadError("the layout could not be entered to draw on")
    paper = Drawing(1.0, drawing.word)
    # Its title is written 6 mm over the rows, by its middle: the top of its
    # letters is level with the top of the map, or
    # a millimetre under it, as the map can reach the page's top margin and the
    # letters' box is taller than they are.
    drop = 7.0 + LEGEND_MM * 1.4 / 2.0
    _legend(paper, rows, (left, y1 - drop / MM_PER_M), title=title, width_mm=width_mm)
    attributes = _attributes(connection, layout=True)
    return _flush_on_paper(connection, _in_fills(paper), attributes)[2]


def _draw(
    connection: ArchicadConnection,
    drawing: Drawing,
    name: str,
    *,
    view: bool,
    wait_s: float = 0.0,
    say: Callable[[str], None] | None = None,
    layout: bool = False,
    site_centre: Point = (0.0, 0.0),
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    pictures_as: str = "figure",
) -> WorksheetReport:
    drawing.pictures_as = pictures_as
    # The legend goes on the layout, beside the map, when there is a layout
    # to put it on; the worksheet keeps it only when there is not, so it is
    # never on neither. The master is settled now, so the person is asked
    # once, and a run that cannot have one keeps its legend in the worksheet.
    if view and layout and drawing.legend is not None:
        try:
            master_layout = choose_master(master_layouts(connection), master_layout).name
        except ArchicadError:
            pass
        else:
            drawing = drawing.without(frozenset({"Legend"}))
    attributes = _attributes(connection)
    custom, pen_set, pen_note = _sheet_pens(connection, drawing, name)
    attributes = replace(attributes, custom=custom)
    notes: list[str] = []
    if attributes.solid_fill is None:
        notes.append(
            "no fill attribute named 'Solid Fill'; fills take the Fill tool's current pattern."
        )
    if attributes.dashed is None:
        notes.append("no line type named 'Dashed'; dashed lines are drawn solid.")
    if not attributes.pens and not custom:
        notes.append("the pen table could not be read; lines take the tool's current pen.")
    if pen_note:
        notes.append(pen_note)

    database_id, navigator_id, reused = ensure_worksheet(connection, name, wait_s=wait_s, say=say)
    cleared = 0
    if reused:
        cleared, left = clear_database(connection, database_id)
        if left:
            notes.append(
                f"{left} elements from the last run could not be deleted and are still there."
            )
        # Emptying a worksheet has been seen to move the current database
        # off it -- a clear of 449 elements recounted as 6,875, the other
        # sheet's, and the redraw landed there -- so the worksheet is entered
        # again before anything is drawn, and the run stops rather than draw
        # into the wrong one.
        here_id, _, _ = _standing_in(connection)
        if here_id and here_id != database_id and not _enter(connection, database_id):
            raise ArchicadError(
                f"The worksheet {name!r} stopped being current after it was cleared and "
                f"could not be entered again. Open it and run again."
            )
    if drawing.figures and attributes.wash_fill is None:
        notes.append("no percentage fill named '50%'; the zoning is drawn solid over the aerial.")
    # Counted before the flush, because the fallback below empties the list and
    # the question afterwards is how many were *asked for*, not how many are
    # left to ask for.
    wanted = len(drawing.figures)
    try:
        figures, fills, lines, texts, on_layer, refused = _flush(connection, drawing, attributes)
    except ArchicadError as error:
        if "PlaceFigures" not in str(error):
            raise
        notes.append(str(error))
        drawing.figures.clear()
        figures, fills, lines, texts, on_layer, refused = _flush(connection, drawing, attributes)
    if refused:
        notes.append(_refused_note(refused))
    # The silent one. A tile whose file has gone is skipped by `_aerial` and by
    # `_figures` without a word, and the sheet then comes out bare rather than
    # wrong -- which nobody notices, because a site plan with no photo under it
    # looks like a site plan. Saying nothing here is what let the orthophoto be
    # missing from Redfern for a day without a single line of output admitting
    # it. So a shortfall is stated, whether it is some of them or all of them.
    if wanted and figures < wanted:
        notes.append(
            f"{wanted - figures} of {wanted} orthophoto tiles were not placed; their files "
            f"are missing from the run folder, or Archicad refused them."
        )
    view_name = ""
    layout_name = ""
    if view:
        try:
            made_view = _view_of(connection, navigator_id, name, drawing, pen_set=pen_set)
            view_name = made_view.name if made_view else ""
        except ArchicadError as error:
            notes.append(f"the worksheet is drawn; its view is not: {error}")
            made_view = None
        if layout and made_view is not None:
            try:
                layout_name = place_on_layout(
                    connection,
                    made_view,
                    drawing,
                    notes=notes,
                    pen_set=pen_set or _site_pen_set(connection),
                    site_centre=site_centre,
                    master_layout=master_layout,
                    title_block_mm=title_block_mm,
                )
            except ArchicadError as error:
                notes.append(f"the view is made; its sheet is not: {error}")
    return WorksheetReport(
        name=name,
        database_id=database_id,
        reused=reused,
        cleared=cleared,
        fills=fills,
        lines=lines,
        texts=texts,
        texts_on_layer=on_layer,
        figures=figures,
        layers=tuple(drawing.layers),
        view=view_name,
        notes=tuple(notes),
        layout=layout_name,
    )


def draw_context(
    connection: ArchicadConnection,
    bundle: ContextBundle,
    frame: Frame,
    *,
    view: bool = True,
    wait_s: float = 0.0,
    say: Callable[[str], None] | None = None,
    layout: bool = False,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    pictures_as: str = "figure",
    theme: str | None = None,
) -> WorksheetReport:
    return _draw(
        connection,
        context_drawing(bundle, frame, theme=theme),
        naming.named(CONTEXT_WORD),
        view=view,
        wait_s=wait_s,
        say=say,
        layout=layout,
        site_centre=frame.project(*bundle.centre_lonlat),
        master_layout=master_layout,
        title_block_mm=title_block_mm,
        pictures_as=pictures_as,
    )


def draw_site(
    connection: ArchicadConnection,
    bundle: SiteBundle,
    frame: Frame,
    *,
    view: bool = True,
    wait_s: float = 0.0,
    say: Callable[[str], None] | None = None,
    layout: bool = False,
    master_layout: str | None = None,
    title_block_mm: float = TITLE_BLOCK_MM,
    future: Sequence[Envelope] = (),
    pictures_as: str = "figure",
    theme: str | None = None,
) -> WorksheetReport:
    return _draw(
        connection,
        site_drawing(bundle, frame, future=future, theme=theme),
        naming.named(SITE_WORD),
        view=view,
        wait_s=wait_s,
        say=say,
        layout=layout,
        site_centre=frame.project(*bundle.centre_lonlat),
        master_layout=master_layout,
        title_block_mm=title_block_mm,
        pictures_as=pictures_as,
    )


@dataclass(frozen=True)
class LayoutReport:
    """A sheet drawn on directly: no worksheet, no view, no drawing."""

    name: str
    database_id: str
    master: str
    lines: int
    texts: int
    notes: tuple[str, ...] = ()

    def describe(self) -> str:
        lines = [
            f"  layout {self.name!r} on {self.master!r}: {self.lines} rules and {self.texts} "
            "texts, drawn on the sheet itself"
        ]
        lines.extend(f"    {note}" for note in self.notes)
        return "\n".join(lines)


#: The least paper millimetres between the table and the edge of the sheet's
#: usable area; the table's width as drawn at 1; and the most it is enlarged.
#: Not at all: enlarged to fill an A1 its text was 5.7 mm, and too much.
SUMMARY_MARGIN_MM = 50.0
SUMMARY_WIDTH_MM = 372.0
SUMMARY_LARGEST = 1.0
#: The share of the room beside the table that is left of it: a little left
#: of the middle, asked for (D234).
SUMMARY_LEFT_SHARE = 0.36


def _summary_fit(
    usable: tuple[float, float, float, float], height_mm: float, margin_mm: float
) -> tuple[float, float, float]:
    """How large the table is drawn and where its top-left corner goes, in
    paper millimetres right of the usable area's left edge and down from its
    top: as large as fits inside the margin, to ``SUMMARY_LARGEST`` and never
    smaller than a sheet too small for the margin allows, in the middle of
    the area up and down and a little left of it across (D234)."""
    _left, _top, width, height = usable
    size = min(
        (width - 2 * margin_mm) / SUMMARY_WIDTH_MM,
        (height - 2 * margin_mm) / height_mm,
        SUMMARY_LARGEST,
    )
    if size < 1.0:
        # A sheet too small for the margin: the margin gives way before the text does.
        size = max(0.5, min(1.0, width / SUMMARY_WIDTH_MM * 0.94, height / height_mm * 0.94))
    return (
        size,
        max(0.0, (width - SUMMARY_WIDTH_MM * size) * SUMMARY_LEFT_SHARE),
        max(0.0, (height - height_mm * size) / 2.0),
    )


def draw_summary(
    connection: ArchicadConnection,
    bundle: SummaryBundle,
    *,
    master_layout: str | None = None,
    margin_mm: float = SUMMARY_MARGIN_MM,
    say: Callable[[str], None] | None = None,
) -> LayoutReport:
    """The summary of controls, drawn straight onto a layout of its own.

    A table is paper, not model: it has no scale to keep and nothing to
    place it over, so it goes on the sheet as texts and rules rather than
    into a worksheet with a view and a drawing on top. A layout made in the
    session *can* be entered through the add-on -- unlike a worksheet (D84);
    measured on the Kogarah solar study, 11 September 2026 -- and texts,
    polylines and fills draw into it. Element IDs are the one thing a layout
    element will not take, and a table does not need them.

    Layout coordinates are metres, upward from the sheet's bottom-left
    (``docs/addon.md``). The table stands in the middle of the usable area
    at its own size, ``margin_mm`` clear of its edges where the sheet allows
    (D234; it hung 15 mm from the top-left corner, close to the border).
    """
    name = naming.named(SUMMARY_WORD)
    notes: list[str] = []
    _remove_layout(connection, name)
    masters = master_layouts(connection)
    master = choose_master(masters, master_layout)
    database_id = _create_layout(connection, name, master)
    sheet, assumed = layout_sheet(connection, database_id)
    if assumed:
        notes.append("the sheet size could not be read; an A1 is assumed.")
    if not _enter_layout(connection, database_id):
        raise ArchicadError(
            f"the layout {name!r} was made but could not be entered to draw on; "
            "open it in the Layout Book and run again."
        )
    left, top, _width, _height = sheet.usable
    plain = summary_drawing(bundle, scale=1.0)
    # The table runs down from its title, 12 mm above zero, to its last text.
    over = 12.0
    under = -min(text.at[1] for text in plain.texts) * MM_PER_M + 4.0
    size, dx, dy = _summary_fit(sheet.usable, over + under, margin_mm)
    x0 = (left + dx) / MM_PER_M
    y0 = (sheet.height_mm - top - dy - over * size) / MM_PER_M
    drawing = summary_drawing(bundle, scale=size)
    for text in drawing.texts:
        text.height_mm *= size
    drawing = drawing.moved(x0, y0)
    attributes = _attributes(connection)
    if not attributes.pens:
        notes.append("the pen table could not be read; lines take the tool's current pen.")
    lines, texts, refused = _flush_on_paper(connection, drawing, attributes)
    if refused:
        notes.append(_refused_note(refused))
    if say:
        say(f"  {lines} rules and {texts} texts on the layout")
    return LayoutReport(
        name=name,
        database_id=database_id,
        master=master.name,
        lines=lines,
        texts=texts,
        notes=tuple(notes),
    )


def _fill_data(fill: Fill, attributes: _Attributes) -> dict[str, Any]:
    """One fill as ``CreateFills`` takes it, without its layer."""
    r, g, b = curate.rgb(fill.colour)
    data: dict[str, Any] = {
        "contours": [{"points": [{"x": x, "y": y} for x, y in ring]} for ring in fill.rings],
        "determination": "drafting",
        "showArea": False,
        "foregroundColour": {"red": r, "green": g, "blue": b},
        "backgroundColour": {"red": r, "green": g, "blue": b},
    }
    if fill.hatch and attributes.empty_fill is not None:
        data["fillIndex"] = attributes.empty_fill
        data["backgroundPen"] = 0
        del data["backgroundColour"]
    elif fill.wash and attributes.wash_fill is not None:
        data["fillIndex"] = attributes.wash_fill
        data["backgroundPen"] = 0
        del data["backgroundColour"]
    elif attributes.solid_fill is not None:
        data["fillIndex"] = attributes.solid_fill
    contour_pen = (
        0
        if fill.contour == NO_EDGE
        else attributes.pen(fill.contour or fill.colour, fill.weight_mm)
    )
    if contour_pen is not None:
        data["contourPen"] = contour_pen
    if fill.dashed and attributes.dashed is not None:
        data["lineTypeIndex"] = attributes.dashed
    elif attributes.solid is not None:
        data["lineTypeIndex"] = attributes.solid
    if fill.weight_mm is not None:
        data["penWeight"] = fill.weight_mm
    if fill.element_id:
        data["elementId"] = fill.element_id[:255]
    return data


def _flush_on_paper(
    connection: ArchicadConnection, drawing: Drawing, attributes: _Attributes
) -> tuple[int, int, list[str]]:
    """The drawing's fills, rules and texts into the current layout, on
    Archicad's own layer: one made for a table on paper is one more layer for
    nothing, and left to the Fill, Line and Text tools' layers the yield sheet
    came out blank where those were hidden (D253). Figures are not drawn on
    paper. Returns ``(lines, texts, fills refused)``; a refused fill is left
    out, as on a worksheet, and
    described (``_refusal``) for the run's notes (D232)."""
    refused: list[str] = []
    for fill in drawing.fills:
        data = _fill_data(fill, attributes)
        # A layout element takes no element ID (draw_summary's note).
        data.pop("elementId", None)
        data["layerIndex"] = ARCHICAD_LAYER_INDEX
        try:
            _created(connection.run_loriini("CreateFills", {"fills": [data]}), "CreateFills")
        except ArchicadError as error:
            # A legend's glyph is a few millimetres across, so a second try
            # takes its closest vertices together as well.
            if not any(
                _drawn_mended(connection, fill, data, gap / MM_PER_M)
                for gap in (MEND_MM, MEND_MM * 5.0)
            ):
                refused.append(_refusal(fill, error))
    lines: list[dict[str, Any]] = []
    for line in drawing.lines:
        points = _polyline(line.points)
        if not points:
            continue
        one_line: dict[str, Any] = {
            "coordinates": [{"x": x, "y": y} for x, y in points],
            "layerIndex": ARCHICAD_LAYER_INDEX,
        }
        pen = attributes.pen(line.colour, line.weight_mm)
        if pen is not None:
            one_line["linePenIndex"] = pen
        if line.dashed and attributes.dashed is not None:
            one_line["lineTypeIndex"] = attributes.dashed
        elif line.dotted and attributes.dotted_or_dashed is not None:
            one_line["lineTypeIndex"] = attributes.dotted_or_dashed
        elif attributes.solid is not None:
            one_line["lineTypeIndex"] = attributes.solid
        if line.weight_mm is not None:
            one_line["penWeightMm"] = line.weight_mm
        lines.append(one_line)
    for batch in _batched(lines, 500):
        _created(
            connection.run_tapir("CreatePolylines", {"polylinesData": batch}), "CreatePolylines"
        )
    rows: list[dict[str, Any]] = []
    for text in drawing.texts:
        one: dict[str, Any] = {
            "coordinate": {"x": text.at[0], "y": text.at[1], "z": 0.0},
            "text": text.text,
            "height": text.height_mm,
            "justification": text.justification,
        }
        if text.justification in _ANCHORS:
            one["anchor"] = _ANCHORS[text.justification]
        pen = attributes.pen(text.colour)
        if pen is not None:
            one["pen"] = pen
        rows.append(one)
    create_texts(connection, rows, layer_index=ARCHICAD_LAYER_INDEX, on_layout=True)
    return len(lines), len(rows), refused


def _enter_layout(connection: ArchicadConnection, database_id: str) -> bool:
    """Make a layout the current database through the add-on. False if refused
    or if Archicad says it stands somewhere else afterwards."""
    try:
        connection.run_loriini(
            "SetCurrentDatabase", {"databaseId": {"guid": database_id}, "windowType": "Layout"}
        )
    except ArchicadError:
        return False
    here_id, _, _ = _standing_in(connection)
    return here_id == database_id
