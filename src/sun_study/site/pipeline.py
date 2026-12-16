"""The three bundles, and the runs that fetch them.

A bundle is everything one sheet needs, in longitude and latitude, saved as
JSON beside the run. Saved, because the fetch is the slow and fragile half:
a bundle on disk can be redrawn into a project in seconds, into another
project with a different origin, or after the public Overpass network has
gone away for the afternoon.

Every source is fetched in parallel and every one but the site itself fails
*soft*: a missing bus layer costs the sheet its bus stops and adds a line to
``warnings``, which the run prints. The site lots and the zoning are hard
failures for the context sheet, because a context analysis without a site or
without land use is not one.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TypeVar

from sun_study.site import nsw, osm, ours, overture, sources, terrain, transport, trees
from sun_study.site.arcgis import FeatureCollection, empty, rings_of
from sun_study.site.curate import keyword_category
from sun_study.site.geo import (
    Extent,
    Point,
    Ring,
    dissolve,
    extent_for,
    lonlat_to_mercator,
    lonlat_to_mga,
    mercator_to_lonlat,
    mga_zone,
    point_in_ring,
    ring_area,
    ring_centroid,
    scale_factor,
    turned_window,
)
from sun_study.site.geocode import Geocode, geocode, site_address_of
from sun_study.site.imagery import Aerial, aerial

__all__ = [
    "MAP_HEIGHT_MM",
    "MAP_WIDTH_MM",
    "SITE_SCALES",
    "ContextBundle",
    "Institution",
    "SiteBundle",
    "SummaryBundle",
    "describe_lots",
    "load_context",
    "load_site",
    "load_summary",
    "lots_area_m2",
    "run_context",
    "run_model",
    "run_site",
    "run_summary",
    "save",
    "slug",
]

Log = Callable[[str], None]
T = TypeVar("T")

#: The map field of the office's A1 sheet: 841 mm less the title column.
MAP_WIDTH_MM = 690.0
MAP_HEIGHT_MM = 594.0

#: The site sheet's scale is the first of these the site fits at, with a
#: margin of street around it.
SITE_SCALES: tuple[int, ...] = (200, 250, 300, 400, 500, 600, 750)
SITE_MARGIN_M = 55.0


def slug(address: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", address.lower()).strip("-")


def _now() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()


def _anything(record: Any) -> bool:
    """Whether a dataclass of tuples holds anything at all.

    Written once rather than as a nine-term ``or`` at each call site: street
    furniture is nine kinds of thing today and the tenth would otherwise be a
    silent omission from whatever asked.
    """
    return any(bool(value) for value in vars(record).values())


def _any_control(controls: nsw.SiteControls) -> bool:
    """Whether the planning register answered with anything for this site."""
    return _anything(controls)


@dataclass(frozen=True)
class Institution:
    """A named complex's own parcel, coloured by what the complex is."""

    category: str
    name: str
    rings: tuple[tuple[Point, ...], ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "name": self.name,
            "rings": [[list(p) for p in ring] for ring in self.rings],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Institution:
        return cls(
            str(data["category"]),
            str(data["name"]),
            tuple(tuple((float(x), float(y)) for x, y in ring) for ring in data["rings"]),
        )


@dataclass
class ContextBundle:
    address: str
    matched: tuple[str, ...]
    centre: Point
    """Web Mercator."""
    extent: Extent
    scale: float
    site_lots: FeatureCollection
    all_lots: FeatureCollection = field(default_factory=empty)
    rail_corridors: FeatureCollection = field(default_factory=empty)
    zoning: FeatureCollection = field(default_factory=empty)
    height_of_building: FeatureCollection = field(default_factory=empty)
    heritage: FeatureCollection = field(default_factory=empty)
    roads: tuple[nsw.Road, ...] = ()
    rail_lines: nsw.RailLines = field(default_factory=nsw.RailLines)
    stations: tuple[nsw.NamedPoint, ...] = ()
    park_points: tuple[nsw.NamedPoint, ...] = ()
    park_areas: tuple[nsw.NamedArea, ...] = ()
    complexes: tuple[nsw.NamedPoint, ...] = ()
    institutions: tuple[Institution, ...] = ()
    bus: osm.BusData = field(default_factory=osm.BusData)
    isochrones: tuple[transport.Isochrone, ...] = ()
    buildings: tuple[osm.Building, ...] = ()
    """OpenStreetMap's footprints over the sheet, drawn white over the
    cadastre by the themes on paper (D155). The site sheet's source, so the
    two sheets show the same buildings and credit the same people."""
    aerial: Aerial | None = None
    stops_from_tfnsw: bool = False
    """Whether ``bus.stops`` came from the Transport for NSW register or from
    OpenStreetMap. The stops themselves do not say, and the sheet credits
    whoever they came from, so the run writes it down as it makes the swap."""
    fetched: Extent | None = None
    """The window the data and the photograph were fetched for, when that is
    wider than ``extent``: the square that holds the sheet's field turned any
    way, for a project whose page is not north-up. ``None`` in a bundle
    fetched for the north-up field alone."""
    warnings: tuple[str, ...] = ()
    generated_at: str = field(default_factory=_now)

    @property
    def window(self) -> Extent:
        """What was fetched: ``fetched``, or the sheet's own extent."""
        return self.fetched if self.fetched is not None else self.extent

    @property
    def centre_lonlat(self) -> tuple[float, float]:
        return mercator_to_lonlat(*self.centre)

    @property
    def mga_zone(self) -> int:
        return mga_zone(self.centre_lonlat[0])

    def sources_used(self) -> tuple[str, ...]:
        """Which publishers' data actually reached this sheet.

        Read off the contents rather than off the list of what was asked
        for: every fetch but the site's own fails soft, so a run whose
        Overpass mirrors were all down draws a context sheet with no bus
        routes on it -- and a credit to OpenStreetMap on that sheet would be
        a claim about a line that is not there.

        Spatial Services is unconditional because the address itself is
        theirs: nothing downstream exists if the geocode did not answer.
        """
        used = [sources.SPATIAL]
        if self.zoning or self.height_of_building or self.heritage:
            used.append(sources.EPLANNING)
        if self.aerial is not None and self.aerial.tiles:
            used.append(sources.IMAGERY)
        osm_stops = bool(self.bus.stops) and not self.stops_from_tfnsw
        transit = osm_stops or self.bus.routes or self.bus.tram_stops or self.bus.tram_routes
        if transit or self.buildings:
            used.append(sources.OSM)
        if self.isochrones:
            # Valhalla routes over OpenStreetMap, so a catchment credits both
            # -- the engine for the walk and the contributors for the streets
            # it walked down.
            used.append(sources.VALHALLA)
            used.append(sources.OSM)
        if self.stops_from_tfnsw and self.bus.stops:
            used.append(sources.TFNSW)
        return tuple(dict.fromkeys(used))

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "context",
            "address": self.address,
            "matched": list(self.matched),
            "centre": list(self.centre),
            "extent": self.extent.as_dict(),
            "fetched": self.fetched.as_dict() if self.fetched else None,
            "scale": self.scale,
            "site_lots": self.site_lots,
            "all_lots": self.all_lots,
            "rail_corridors": self.rail_corridors,
            "zoning": self.zoning,
            "height_of_building": self.height_of_building,
            "heritage": self.heritage,
            "roads": [r.as_dict() for r in self.roads],
            "rail_lines": self.rail_lines.as_dict(),
            "stations": [p.as_dict() for p in self.stations],
            "park_points": [p.as_dict() for p in self.park_points],
            "park_areas": [a.as_dict() for a in self.park_areas],
            "complexes": [p.as_dict() for p in self.complexes],
            "institutions": [i.as_dict() for i in self.institutions],
            "bus": self.bus.as_dict(),
            "isochrones": [i.as_dict() for i in self.isochrones],
            "buildings": [b.as_dict() for b in self.buildings],
            "aerial": self.aerial.as_dict() if self.aerial else None,
            "stops_from_tfnsw": self.stops_from_tfnsw,
            "warnings": list(self.warnings),
            "generated_at": self.generated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ContextBundle:
        return cls(
            address=str(data["address"]),
            matched=tuple(str(m) for m in data.get("matched") or []),
            centre=(float(data["centre"][0]), float(data["centre"][1])),
            extent=Extent.from_dict(data["extent"]),
            fetched=Extent.from_dict(data["fetched"]) if data.get("fetched") else None,
            scale=float(data["scale"]),
            site_lots=data.get("site_lots") or empty(),
            all_lots=data.get("all_lots") or empty(),
            rail_corridors=data.get("rail_corridors") or empty(),
            zoning=data.get("zoning") or empty(),
            height_of_building=data.get("height_of_building") or empty(),
            heritage=data.get("heritage") or empty(),
            roads=tuple(nsw.Road.from_dict(r) for r in data.get("roads") or []),
            rail_lines=nsw.RailLines.from_dict(data.get("rail_lines") or {}),
            stations=tuple(nsw.NamedPoint.from_dict(p) for p in data.get("stations") or []),
            park_points=tuple(nsw.NamedPoint.from_dict(p) for p in data.get("park_points") or []),
            park_areas=tuple(nsw.NamedArea.from_dict(a) for a in data.get("park_areas") or []),
            complexes=tuple(nsw.NamedPoint.from_dict(p) for p in data.get("complexes") or []),
            institutions=tuple(Institution.from_dict(i) for i in data.get("institutions") or []),
            bus=osm.BusData.from_dict(data.get("bus") or {}),
            isochrones=tuple(
                transport.Isochrone.from_dict(i) for i in data.get("isochrones") or []
            ),
            # A bundle saved before D155 has none, and draws as it did.
            buildings=tuple(osm.Building.from_dict(b) for b in data.get("buildings") or []),
            aerial=Aerial.from_dict(data["aerial"]) if data.get("aerial") else None,
            # A bundle saved before the flag existed reads as OpenStreetMap's
            # stops, which is what a run without a key fetched -- and a run
            # with one is the rarer case.
            stops_from_tfnsw=bool(data.get("stops_from_tfnsw")),
            warnings=tuple(str(w) for w in data.get("warnings") or []),
            generated_at=str(data.get("generated_at") or _now()),
        )


@dataclass
class SiteBundle:
    address: str
    matched: tuple[str, ...]
    centre: Point
    extent: Extent
    scale: float
    site_lots: FeatureCollection
    site_rings: tuple[tuple[Point, ...], ...]
    """The site's outer boundary (or boundaries), lots dissolved, lon/lat."""
    all_lots: FeatureCollection = field(default_factory=empty)
    roads: tuple[nsw.Road, ...] = ()
    rail_lines: nsw.RailLines = field(default_factory=nsw.RailLines)
    zoning: FeatureCollection = field(default_factory=empty)
    height_of_building: FeatureCollection = field(default_factory=empty)
    floor_space_ratio: FeatureCollection = field(default_factory=empty)
    """The LEP's FSR polygons, for the future context; empty in a bundle saved
    before it was fetched, which the envelopes then read as no ratio."""
    heritage: FeatureCollection = field(default_factory=empty)
    """The LEP's heritage items and conservation areas, for the model to
    stand the items' buildings in a surface of their own; empty in a bundle
    saved before it was fetched, which the model reads as no heritage."""
    contours: tuple[nsw.Contour, ...] = ()
    neighbours: tuple[nsw.Neighbour, ...] = ()
    furniture: osm.Furniture = field(default_factory=osm.Furniture)
    bus_stops: tuple[osm.Stop, ...] = ()
    aerial: Aerial | None = None
    fetched: Extent | None = None
    """The window the data and the photograph were fetched for, when that is
    wider than ``extent``: the square that holds the sheet's field turned any
    way, for a project whose page is not north-up. ``None`` in a bundle
    fetched for the north-up field alone."""
    warnings: tuple[str, ...] = ()
    generated_at: str = field(default_factory=_now)

    @property
    def window(self) -> Extent:
        """What was fetched: ``fetched``, or the sheet's own extent."""
        return self.fetched if self.fetched is not None else self.extent

    @property
    def centre_lonlat(self) -> tuple[float, float]:
        return mercator_to_lonlat(*self.centre)

    @property
    def mga_zone(self) -> int:
        return mga_zone(self.centre_lonlat[0])

    def sources_used(self) -> tuple[str, ...]:
        """The same question for the site sheet, off the same principle.

        The bus stops here are Transport for NSW's or they are absent: this
        sheet asks the register only, and only when a key is in the
        environment, so there is nothing to tell apart.

        The contours and the trees say whose they are, line by line and tree
        by tree, because a council's register answers inside its own area
        only: the same sheet is the City of Sydney's contours in Surry Hills
        and the state's in Campsie, and its trees the council's and
        OpenStreetMap's at once where the inventory stops at the boundary.
        """
        used = [sources.SPATIAL]
        if self.zoning or self.height_of_building or self.floor_space_ratio or self.heritage:
            used.append(sources.EPLANNING)
        if self.aerial is not None and self.aerial.tiles:
            used.append(sources.IMAGERY)
        used.extend(contour.source for contour in self.contours)
        used.extend(tree.source for tree in self.furniture.trees)
        # Everything else in the furniture is OpenStreetMap's; the trees have
        # said for themselves.
        if _anything(replace(self.furniture, trees=())):
            used.append(sources.OSM)
        if self.bus_stops:
            used.append(sources.TFNSW)
        return tuple(dict.fromkeys(used))

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "site",
            "address": self.address,
            "matched": list(self.matched),
            "centre": list(self.centre),
            "extent": self.extent.as_dict(),
            "fetched": self.fetched.as_dict() if self.fetched else None,
            "scale": self.scale,
            "site_lots": self.site_lots,
            "site_rings": [[list(p) for p in ring] for ring in self.site_rings],
            "all_lots": self.all_lots,
            "roads": [r.as_dict() for r in self.roads],
            "rail_lines": self.rail_lines.as_dict(),
            "zoning": self.zoning,
            "height_of_building": self.height_of_building,
            "floor_space_ratio": self.floor_space_ratio,
            "heritage": self.heritage,
            "contours": [c.as_dict() for c in self.contours],
            "neighbours": [n.as_dict() for n in self.neighbours],
            "furniture": self.furniture.as_dict(),
            "bus_stops": [s.as_dict() for s in self.bus_stops],
            "aerial": self.aerial.as_dict() if self.aerial else None,
            "warnings": list(self.warnings),
            "generated_at": self.generated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SiteBundle:
        return cls(
            address=str(data["address"]),
            matched=tuple(str(m) for m in data.get("matched") or []),
            centre=(float(data["centre"][0]), float(data["centre"][1])),
            extent=Extent.from_dict(data["extent"]),
            fetched=Extent.from_dict(data["fetched"]) if data.get("fetched") else None,
            scale=float(data["scale"]),
            site_lots=data.get("site_lots") or empty(),
            site_rings=tuple(
                tuple((float(x), float(y)) for x, y in ring)
                for ring in data.get("site_rings") or []
            ),
            all_lots=data.get("all_lots") or empty(),
            roads=tuple(nsw.Road.from_dict(r) for r in data.get("roads") or []),
            rail_lines=nsw.RailLines.from_dict(data.get("rail_lines") or {}),
            zoning=data.get("zoning") or empty(),
            height_of_building=data.get("height_of_building") or empty(),
            floor_space_ratio=data.get("floor_space_ratio") or empty(),
            heritage=data.get("heritage") or empty(),
            contours=tuple(nsw.Contour.from_dict(c) for c in data.get("contours") or []),
            neighbours=tuple(nsw.Neighbour.from_dict(n) for n in data.get("neighbours") or []),
            furniture=osm.Furniture.from_dict(data.get("furniture") or {}),
            bus_stops=tuple(osm.Stop.from_dict(s) for s in data.get("bus_stops") or []),
            aerial=Aerial.from_dict(data["aerial"]) if data.get("aerial") else None,
            warnings=tuple(str(w) for w in data.get("warnings") or []),
            generated_at=str(data.get("generated_at") or _now()),
        )


@dataclass
class SummaryBundle:
    address: str
    site_address: str
    lot_description: str
    site_area_m2: float | None
    controls: nsw.SiteControls
    generated_at: str = field(default_factory=_now)

    def sources_used(self) -> tuple[str, ...]:
        """The table's two: the cadastre for the lots and their area, and
        ePlanning for every control in the right-hand column. The DCP rows
        are ruled up empty and are nobody's data."""
        used = [sources.SPATIAL]
        if _any_control(self.controls):
            used.append(sources.EPLANNING)
        return tuple(used)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "summary",
            "address": self.address,
            "site_address": self.site_address,
            "lot_description": self.lot_description,
            "site_area_m2": self.site_area_m2,
            "controls": self.controls.as_dict(),
            "generated_at": self.generated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SummaryBundle:
        return cls(
            address=str(data["address"]),
            site_address=str(data.get("site_address") or data["address"]),
            lot_description=str(data.get("lot_description") or "-"),
            site_area_m2=float(data["site_area_m2"]) if data.get("site_area_m2") else None,
            controls=nsw.SiteControls.from_dict(data.get("controls") or {}),
            generated_at=str(data.get("generated_at") or _now()),
        )


# -- saving and loading -------------------------------------------------------


def save(bundle: ContextBundle | SiteBundle | SummaryBundle, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bundle.as_dict()), encoding="utf-8")
    return path


def _read(path: Path, kind: str) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("kind") != kind:
        raise ValueError(f"{path} is not a saved {kind} bundle")
    return data


def load_context(path: Path) -> ContextBundle:
    return ContextBundle.from_dict(_read(path, "context"))


def load_site(path: Path) -> SiteBundle:
    return SiteBundle.from_dict(_read(path, "site"))


def load_summary(path: Path) -> SummaryBundle:
    return SummaryBundle.from_dict(_read(path, "summary"))


# -- the runs ------------------------------------------------------------------


class _Soft:
    """Run fetches in parallel; a failure becomes a warning and a fallback."""

    def __init__(self, log: Log, workers: int = 8) -> None:
        self.log = log
        self.warnings: list[str] = []
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self._fallbacks: dict[Future[Any], tuple[str, Any]] = {}

    def submit(self, name: str, work: Callable[[], T], fallback: Any) -> Future[T]:
        """``fallback`` is what ``take`` answers if ``work`` raises. Typed loosely so an
        empty list reads as the empty list of whatever ``work`` returns."""
        future = self.pool.submit(work)
        self._fallbacks[future] = (name, fallback)
        return future

    def take(self, future: Future[T]) -> T:
        name, fallback = self._fallbacks[future]
        try:
            return future.result()
        except Exception as error:
            line = f"{name} failed: {error}"
            self.warnings.append(line)
            self.log(f"  WARN {line}")
            return fallback  # type: ignore[no-any-return]

    def close(self) -> None:
        self.pool.shutdown(wait=True)


def _geocode(address: str, log: Log) -> Geocode:
    log(f'geocoding "{address}"...')
    found = geocode(address)
    log(f"  matched: {'; '.join(found.matched)}")
    return found


def inside_point(ring: Sequence[Point]) -> Point:
    """A point inside a lot, near its middle, in the ring's own units.

    Worked from the first corner, because the area centroid taken straight
    in degrees loses a 20 m lot to rounding -- it landed 60 m out. And
    inside, because the controls are read at it: a lot shaped like a C or a
    U has its centroid on the lot next door.
    """
    x0, y0 = ring[0]
    local = [(x - x0, y - y0) for x, y in ring]
    cx, cy = ring_centroid(local)
    if not point_in_ring(cx, cy, local):
        xs, ys = [x for x, _ in local], [y for _, y in local]
        steps = [(i + 0.5) / 16 for i in range(16)]
        grid = [
            (min(xs) + (max(xs) - min(xs)) * a, min(ys) + (max(ys) - min(ys)) * b)
            for a in steps
            for b in steps
        ]
        inside = [p for p in grid if point_in_ring(p[0], p[1], local)]
        if inside:
            cx, cy = min(inside, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    return x0 + cx, y0 + cy


def _lot_ids(lots: FeatureCollection) -> frozenset[str]:
    return frozenset(str(f["properties"].get("lotidstring") or "") for f in lots["features"])


def locate(
    address: str, lots: Sequence[str] = (), log: Log | None = None
) -> tuple[Geocode, FeatureCollection]:
    """The site: the lots named, or else the lots under the address's points.

    The register can hold one address on more than one lot, both current --
    22A O'Connell Street, Parramatta was on lot 34//DP1206876 from 2019 and
    on 2//DP874120 with 22 to 22D from 2026 -- and the run used to draw
    whichever point the server sent last. Such an address is now refused
    with the lots it could be, and ``lots`` says which. Named lots are taken
    as they are and the address is not looked up: it only titles the sheets.
    """
    say = log or (lambda _line: None)
    ours.begin(say)
    if lots:
        wanted = [nsw.lot_id(lot) for lot in lots]
        site = nsw.lots_by_id(wanted)
        missing = [lot for lot in wanted if lot not in _lot_ids(site)]
        if missing:
            raise ValueError(f"Not in the NSW cadastre: lot {', '.join(missing)}.")
        say(f"the site is lot {', '.join(wanted)}, as asked; the address only titles the sheets")
        points = tuple(
            lonlat_to_mercator(*inside_point(rings_of(f["geometry"])[0])) for f in site["features"]
        )
        centre = (
            sum(p[0] for p in points) / len(points),
            sum(p[1] for p in points) / len(points),
        )
        return Geocode(points=points, centre=centre, matched=(address,), query=address), site
    found = _geocode(address, say)
    for spelled, places in found.repeated().items():
        under = [_lot_ids(nsw.site_lots([place.point])) for place in places]
        if len(set(under)) < 2:
            continue
        choices = [
            f"  lot {', '.join(sorted(ids)) or '(none)'}"
            + (f", registered {place.registered}" if place.registered else "")
            for place, ids in zip(places, under, strict=True)
        ]
        example = next((sorted(ids)[0] for ids in under if ids), "34//DP1206876")
        raise ValueError(
            f"The NSW address register puts {spelled} on more than one lot:\n"
            + "\n".join(choices)
            + f"\nSay which with --lot, e.g. --lot {example} (in the window: Site lot)."
        )
    return found, nsw.site_lots(found.points)


def run_context(
    address: str,
    *,
    scale: float = 3000.0,
    map_width_mm: float = MAP_WIDTH_MM,
    map_height_mm: float = MAP_HEIGHT_MM,
    out_dir: Path | None = None,
    with_aerial: bool = False,
    aerial_px_width: int = 3200,
    any_turn: bool = False,
    lots: Sequence[str] = (),
    log: Log | None = None,
) -> ContextBundle:
    """Everything the context analysis draws, for the sheet extent around the site."""
    say = log or (lambda _line: None)
    found, site = locate(address, lots, say)
    if not site["features"]:
        raise ValueError("No cadastral lots found for the site.")

    extent = extent_for(found.centre, map_width_mm, map_height_mm, scale)
    window = turned_window(extent) if any_turn else extent
    lon, lat = mercator_to_lonlat(*found.centre)
    say("fetching planning layers, cadastre, transport, points of interest, isochrones...")

    soft = _Soft(say)
    try:
        f_rail_corridors = soft.submit(
            "rail corridors", lambda: nsw.rail_corridors(window), empty()
        )
        f_all_lots = soft.submit("cadastral lots", lambda: nsw.all_lots(window), empty())
        f_zoning = soft.pool.submit(nsw.zoning, window)
        f_hob = soft.submit("height of building", lambda: nsw.height_of_building(window), empty())
        f_heritage = soft.submit("heritage", lambda: nsw.heritage(window), empty())
        f_roads = soft.submit("roads", lambda: nsw.roads(window), [])
        f_rail = soft.submit("rail lines", lambda: nsw.rail_lines(window), nsw.RailLines())
        f_stations = soft.submit("train stations", lambda: nsw.train_stations(window), [])
        f_parks = soft.submit("park points", lambda: nsw.park_points(window), [])
        f_areas = soft.submit("named areas", lambda: nsw.named_areas(window), [])
        f_complexes = soft.submit("complex points", lambda: nsw.complex_points(window), [])
        f_bus = soft.submit(
            "bus/tram data (OSM)", lambda: osm.bus_data(window, log=say), osm.BusData()
        )
        f_iso = soft.submit("isochrones", lambda: transport.isochrones(lon, lat), [])
        f_buildings = soft.submit("buildings (OSM)", lambda: osm.buildings(window, log=say), ())
        f_aerial: Future[Aerial | None] | None = None
        if with_aerial and out_dir is not None:
            f_aerial = soft.submit(
                "aerial imagery",
                lambda: aerial(
                    window,
                    round(aerial_px_width * window.width / extent.width),
                    out_dir / "data" / "aerial-context",
                ),
                None,
            )

        zoning = f_zoning.result()
        bus = soft.take(f_bus)
        stops_from_tfnsw = False
        key = transport.tfnsw_key()
        if key:
            stops = soft.take(
                soft.submit(
                    "bus stops (TfNSW)", lambda: transport.bus_stops_tfnsw(window, key), None
                )
            )
            if stops is not None:
                bus = osm.BusData(tuple(stops), bus.routes, bus.tram_stops, bus.tram_routes)
                stops_from_tfnsw = True
                say(f"  bus stops from TfNSW: {len(stops)}")

        complexes = tuple(
            nsw.NamedPoint(p.name, p.lon, p.lat, keyword_category(p.name))
            for p in soft.take(f_complexes)
        )
        fillable = [p for p in complexes if p.category and p.category != "community"]
        institutions: list[Institution] = []
        if fillable:
            properties = soft.take(
                soft.submit(
                    "institution properties",
                    lambda: nsw.properties_at([(p.lon, p.lat) for p in fillable]),
                    empty(),
                )
            )
            # A multipoint query loses which point matched which polygon;
            # recover it by point-in-polygon so each parcel takes its
            # institution's category.
            for feature in properties["features"]:
                rings = rings_of(feature.get("geometry"))
                hit = next(
                    (p for p in fillable if any(point_in_ring(p.lon, p.lat, r) for r in rings)),
                    None,
                )
                if hit and hit.category:
                    institutions.append(
                        Institution(hit.category, hit.name, tuple(tuple(r) for r in rings))
                    )

        roads = soft.take(f_roads)
        stations = soft.take(f_stations)
        parks = soft.take(f_parks)
        areas = soft.take(f_areas)
        catchments = soft.take(f_iso)
        bundle = ContextBundle(
            address=address,
            matched=found.matched,
            centre=found.centre,
            extent=extent,
            fetched=window if any_turn else None,
            scale=scale,
            site_lots=site,
            all_lots=soft.take(f_all_lots),
            rail_corridors=soft.take(f_rail_corridors),
            zoning=zoning,
            height_of_building=soft.take(f_hob),
            heritage=soft.take(f_heritage),
            roads=tuple(roads),
            rail_lines=soft.take(f_rail),
            stations=tuple(stations),
            park_points=tuple(parks),
            park_areas=tuple(areas),
            complexes=complexes,
            institutions=tuple(institutions),
            bus=bus,
            isochrones=tuple(catchments),
            buildings=soft.take(f_buildings),
            aerial=soft.take(f_aerial) if f_aerial is not None else None,
            stops_from_tfnsw=stops_from_tfnsw,
        )
    finally:
        soft.close()
    bundle.warnings = tuple(soft.warnings)

    say(
        f"  lots:{len(site['features'])} zoning:{len(zoning['features'])} "
        f"roads:{len(bundle.roads)} "
        f"stations:{len(bundle.stations)} parks:{len(bundle.park_points)} "
        f"complexes:{len(complexes)} institutions:{len(institutions)} "
        f"bus stops:{len(bundle.bus.stops)} isochrones:{len(bundle.isochrones)} "
        f"buildings:{len(bundle.buildings)}"
    )
    if out_dir is not None:
        say(f"  saved {save(bundle, out_dir / 'data' / 'context.json')}")
    return bundle


def _site_rings(site: FeatureCollection, zone: int) -> list[Ring]:
    """The site's outer boundary in lon/lat: the lots dissolved, when they can be."""
    lots = [ring for feature in site["features"] for ring in rings_of(feature.get("geometry"))]
    if len(lots) == 1:
        return [lots[0]]
    projected = [[lonlat_to_mga(lon, lat, zone) for lon, lat in ring] for ring in lots]
    merged = dissolve(projected, tolerance=0.02)
    if not merged:
        return lots
    # Back to lon/lat by nearest original vertex, since the projection is not
    # inverted here. Every vertex of a dissolved ring is a vertex of a lot.
    lookup: dict[tuple[int, int], Point] = {}
    for ring, source in zip(projected, lots, strict=True):
        for (e, n), lonlat in zip(ring, source, strict=True):
            lookup[(round(e / 0.02), round(n / 0.02))] = lonlat
    out: list[Ring] = []
    for ring in merged:
        out.append([lookup[(round(e / 0.02), round(n / 0.02))] for e, n in ring])
    return out


def run_site(
    address: str,
    *,
    scale: float | None = None,
    map_width_mm: float = MAP_WIDTH_MM,
    map_height_mm: float = MAP_HEIGHT_MM,
    out_dir: Path | None = None,
    with_aerial: bool = False,
    any_turn: bool = False,
    lots: Sequence[str] = (),
    log: Log | None = None,
) -> SiteBundle:
    """The site-scale bundle: boundary, contours, neighbours, street furniture."""
    say = log or (lambda _line: None)
    found, site = locate(address, lots, say)
    if not site["features"]:
        raise ValueError("No cadastral lots found for the site.")

    lon0, _ = mercator_to_lonlat(*found.centre)
    zone = mga_zone(lon0)
    rings = _site_rings(site, zone)

    # Centre on the boundary's bounding box; pick the first scale it fits at.
    merc = [lonlat_to_mercator(lon, lat) for ring in rings for lon, lat in ring]
    xs, ys = [p[0] for p in merc], [p[1] for p in merc]
    centre = ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0)
    _, lat = mercator_to_lonlat(*centre)
    k = scale_factor(lat)
    margin = SITE_MARGIN_M * k
    chosen = scale or 0.0
    if not chosen:
        for candidate in SITE_SCALES:
            half_w = map_width_mm / 1000.0 * candidate * k / 2.0
            half_h = map_height_mm / 1000.0 * candidate * k / 2.0
            if (max(xs) - min(xs)) / 2.0 + margin <= half_w and (
                max(ys) - min(ys)
            ) / 2.0 + margin <= half_h:
                chosen = float(candidate)
                break
        if not chosen:
            chosen = float(SITE_SCALES[-1])
    say(f"  site sheet scale 1:{chosen:g}")
    extent = extent_for(centre, map_width_mm, map_height_mm, chosen)
    window = turned_window(extent) if any_turn else extent

    say("fetching contours, lots, roads, neighbours, street furniture, trees...")
    soft = _Soft(say)
    try:
        f_contours = soft.submit("contours", lambda: terrain.sheet_contours(window, log=say), [])
        f_trees = soft.submit("council trees", lambda: trees.council_trees(window, log=say), [])
        f_all_lots = soft.submit("lots", lambda: nsw.all_lots(window), empty())
        f_roads = soft.submit("roads", lambda: nsw.roads(window), [])
        f_rail = soft.submit("rail lines", lambda: nsw.rail_lines(window), nsw.RailLines())
        f_zoning = soft.submit("zoning", lambda: nsw.zoning(window), empty())
        f_hob = soft.submit("height of building", lambda: nsw.height_of_building(window), empty())
        f_fsr = soft.submit("floor space ratio", lambda: nsw.floor_space_ratio(window), empty())
        f_neighbours = soft.submit(
            "neighbour addresses", lambda: nsw.neighbour_addresses(window), []
        )
        f_furniture = soft.submit(
            "street furniture (OSM)", lambda: osm.furniture(window, log=say), osm.Furniture()
        )
        f_aerial: Future[Aerial | None] | None = None
        if with_aerial and out_dir is not None:
            f_aerial = soft.submit(
                "aerial imagery",
                lambda: aerial(
                    window,
                    round(3600 * window.width / extent.width),
                    out_dir / "data" / "aerial-site",
                ),
                None,
            )
        key = transport.tfnsw_key()
        f_stops = (
            soft.submit("bus stops (TfNSW)", lambda: transport.bus_stops_tfnsw(window, key), [])
            if key
            else None
        )

        roads = soft.take(f_roads)
        contours = soft.take(f_contours)
        neighbours = soft.take(f_neighbours)
        stops = soft.take(f_stops) if f_stops is not None else []
        # The council's trees where it keeps an inventory, OpenStreetMap's
        # around them: an OSM tree standing where the council has one is the
        # same tree mapped twice.
        furniture = soft.take(f_furniture)
        mapped = len(furniture.trees)
        council = soft.take(f_trees)
        furniture = replace(furniture, trees=tuple(trees.merge_trees(council, furniture.trees)))
        bundle = SiteBundle(
            address=address,
            matched=found.matched,
            centre=centre,
            extent=extent,
            fetched=window if any_turn else None,
            scale=chosen,
            site_lots=site,
            site_rings=tuple(tuple(ring) for ring in rings),
            all_lots=soft.take(f_all_lots),
            roads=tuple(roads),
            rail_lines=soft.take(f_rail),
            zoning=soft.take(f_zoning),
            height_of_building=soft.take(f_hob),
            floor_space_ratio=soft.take(f_fsr),
            contours=tuple(contours),
            neighbours=tuple(neighbours),
            furniture=furniture,
            bus_stops=tuple(stops),
            aerial=soft.take(f_aerial) if f_aerial is not None else None,
        )
    finally:
        soft.close()
    bundle.warnings = tuple(soft.warnings)

    say(
        f"  contours:{len(bundle.contours)} lots:{len(bundle.all_lots['features'])} "
        f"roads:{len(bundle.roads)} neighbours:{len(bundle.neighbours)} "
        f"trees:{len(bundle.furniture.trees)} (council {len(council)}, OSM {mapped}) "
        f"buildings:{len(bundle.furniture.buildings)} bus stops:{len(bundle.bus_stops)}"
    )
    if out_dir is not None:
        say(f"  saved {save(bundle, out_dir / 'data' / 'site.json')}")
    return bundle


def describe_lots(site: FeatureCollection) -> str:
    """``1//DP212120`` and ``2//DP212120`` -> ``LOT 1&2 - DP 212120``."""
    by_plan: dict[str, list[str]] = {}
    for feature in site["features"]:
        identifier = str(feature["properties"].get("lotidstring") or "")
        match = re.match(r"^([^/]+)/([^/]*)/(.+)$", identifier)
        if not match:
            continue
        plan = re.sub(r"^([A-Z]+)", r"\1 ", match.group(3))
        lot = match.group(1) + (f"/{match.group(2)}" if match.group(2) else "")
        by_plan.setdefault(plan, []).append(lot)
    if not by_plan:
        return "-"
    return "; ".join(f"LOT {'&'.join(lots)} - {plan}" for plan, lots in by_plan.items())


def lots_area_m2(site: FeatureCollection, zone: int) -> float | None:
    """Ground area of the lots on the MGA grid: outer rings less holes.

    This is the cadastral boundary, a GIS approximation; the survey figure
    is authoritative and usually a little different.
    """
    total = 0.0
    for feature in site["features"]:
        geometry = feature.get("geometry") or {}
        polygons: Sequence[Any]
        if geometry.get("type") == "Polygon":
            polygons = [geometry["coordinates"]]
        elif geometry.get("type") == "MultiPolygon":
            polygons = geometry["coordinates"]
        else:
            continue
        for polygon in polygons:
            for index, ring in enumerate(polygon):
                projected = [lonlat_to_mga(float(p[0]), float(p[1]), zone) for p in ring]
                total += (1 if index == 0 else -1) * abs(ring_area(projected))
    return total if total > 0 else None


def building_footprints(extent: Extent, say: Callable[[str], None]) -> tuple[osm.Building, ...]:
    """The building footprints the context model stands up: Overture's, which
    carry measured heights and fill in what nobody traced in OpenStreetMap,
    and OpenStreetMap's when Overture cannot be had (au-site-analysis' order).
    """
    try:
        found = overture.buildings(extent, log=say)
    except Exception as error:
        first = str(error).splitlines()[0][:160]
        say(f"  WARN Overture buildings failed: {first}; using OpenStreetMap")
        found = None
    if found:
        return found
    return osm.buildings(extent, log=say)


def run_model(
    address: str,
    *,
    radius_m: float = 500.0,
    out_dir: Path | None = None,
    lots: Sequence[str] = (),
    log: Log | None = None,
) -> SiteBundle:
    """What a context model needs, for a square of ``radius_m`` each way
    around the site: the contours, every building footprint, the height
    control, the zoning and the floor-space ratio for the future context,
    the heritage items, and the site itself. Saved as ``data/model.json``.

    The contours are a council's inside its own area and the state's outside
    it, cut at the boundary (``terrain.model_contours``): a kilometre square
    crosses a council boundary more often than a sheet does, and the model
    wants the finer lines wherever there are any.

    A ``SiteBundle`` rather than a fourth kind, with the sheet fields left
    empty: the model reads the same five things off it as off a site
    bundle, and one loader serves both.
    """
    say = log or (lambda _line: None)
    found, site = locate(address, lots, say)
    if not site["features"]:
        raise ValueError("No cadastral lots found for the site.")
    lon0, _ = mercator_to_lonlat(*found.centre)
    rings = _site_rings(site, mga_zone(lon0))
    merc = [lonlat_to_mercator(lon, lat) for ring in rings for lon, lat in ring]
    centre = (
        (min(p[0] for p in merc) + max(p[0] for p in merc)) / 2.0,
        (min(p[1] for p in merc) + max(p[1] for p in merc)) / 2.0,
    )
    _, lat = mercator_to_lonlat(*centre)
    half = radius_m * scale_factor(lat)
    extent = Extent(centre[0] - half, centre[1] - half, centre[0] + half, centre[1] + half)
    say(f"fetching contours, footprints and controls {radius_m:.0f} m around the site...")

    soft = _Soft(say)
    try:
        f_contours = soft.submit("contours", lambda: terrain.model_contours(extent, log=say), [])
        f_hob = soft.submit("height of building", lambda: nsw.height_of_building(extent), empty())
        # The zoning and the ratio are what the future context reads; the
        # sheet fields stay empty.
        f_zoning = soft.submit("zoning", lambda: nsw.zoning(extent), empty())
        f_fsr = soft.submit("floor space ratio", lambda: nsw.floor_space_ratio(extent), empty())
        # The heritage items, so the model can stand their buildings apart.
        f_heritage = soft.submit("heritage", lambda: nsw.heritage(extent), empty())
        f_lots = soft.submit("cadastre", lambda: nsw.all_lots(extent), empty())
        f_buildings = soft.submit(
            "building footprints", lambda: building_footprints(extent, say), ()
        )
        contours = soft.take(f_contours)
        footprints = soft.take(f_buildings)
        bundle = SiteBundle(
            address=address,
            matched=found.matched,
            centre=centre,
            extent=extent,
            scale=1000.0,
            site_lots=site,
            site_rings=tuple(tuple(ring) for ring in rings),
            all_lots=soft.take(f_lots),
            zoning=soft.take(f_zoning),
            height_of_building=soft.take(f_hob),
            floor_space_ratio=soft.take(f_fsr),
            heritage=soft.take(f_heritage),
            contours=tuple(contours),
            furniture=osm.Furniture(buildings=tuple(footprints)),
        )
    finally:
        soft.close()
    bundle.warnings = tuple(soft.warnings)
    say(
        f"  contours:{len(bundle.contours)} footprints:{len(bundle.furniture.buildings)} "
        f"lots:{len(bundle.all_lots.get('features', []))}"
    )
    if out_dir is not None:
        say(f"  saved {save(bundle, out_dir / 'data' / 'model.json')}")
    return bundle


def run_summary(
    address: str,
    *,
    out_dir: Path | None = None,
    lots: Sequence[str] = (),
    log: Log | None = None,
) -> SummaryBundle:
    """The development summary: no map, just the lots and the controls at the site."""
    say = log or (lambda _line: None)
    found, site = locate(address, lots, say)
    if not site["features"]:
        raise ValueError("No cadastral lots found for the site.")
    say("reading planning controls at the site...")
    controls = nsw.site_controls(found.centre)
    say(f"  {' - '.join(p for p in (controls.epi_name, controls.zone_code) if p) or 'no LEP'}")
    lon, _ = mercator_to_lonlat(*found.centre)
    bundle = SummaryBundle(
        address=address,
        site_address=site_address_of(found.matched) or address,
        lot_description=describe_lots(site),
        site_area_m2=lots_area_m2(site, mga_zone(lon)),
        controls=controls,
    )
    if out_dir is not None:
        say(f"  saved {save(bundle, out_dir / 'data' / 'summary.json')}")
    return bundle
