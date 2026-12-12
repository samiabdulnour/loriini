"""Building footprints with heights from Overture Maps, for the context model.

OpenStreetMap is only as complete as the people who traced it. Around
Campsie station it had 304 buildings in the half kilometre each way and a
whole quarter of the square empty; Overture, which merges OSM with
Microsoft's and others' machine-traced footprints, had 1,058 there, 895 of
them with a measured height (17 October 2026). The recipe is the one
au-site-analysis uses (``src/py/overture_buildings.py``): DuckDB reads the
buildings theme straight from Overture's public bucket, keeping only the
row groups whose boxes touch the window, and falls back to the same release
on Overture's Azure mirror when the S3 scan keeps failing.

The answer is cached for a month, as Overpass answers are: Overture
publishes monthly, and a minute's scan is worth not repeating for every run
of the same address. ``None`` means DuckDB is not installed, and the caller
falls back to OpenStreetMap.

site-analyst.com keeps the newest release's buildings for the whole state in
one sorted file, and answers a box from it in a second (``ours``, D230). It is
asked first, and needs no DuckDB here: a packaged Loriini that has none still
gets Overture's footprints when the server answers.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sun_study.site import ours
from sun_study.site.geo import Extent
from sun_study.site.http import FetchError, fetch, overpass_cache_dir
from sun_study.site.osm import Building

__all__ = ["RELEASE", "buildings", "release"]

Log = Callable[[str], None]

#: The release read when the bucket cannot be asked which is newest. Overture
#: keeps only its last two or so: 2026-09-23.1, pinned here until 10 December
#: 2026, was gone by then, and every scan of it found no files (D231). So the
#: release is asked of the bucket, as au-site-analysis's copier asks it, and
#: this is only the last resort.
RELEASE = "2026-11-18.0"

#: ``OVERTURE_RELEASE`` names a release outright, as au-site-analysis allows.
_PINNED = os.environ.get("OVERTURE_RELEASE", "").strip()

#: The bucket's own listing of its releases.
LISTING = "https://overturemaps-us-west-2.s3.amazonaws.com/?list-type=2&prefix=release/&delimiter=/"

#: How long the newest release, once asked, is believed.
RELEASE_MAX_AGE_S = 24 * 3600.0

#: How long a cached answer is served without asking again.
MAX_AGE_S = 30 * 24 * 3600.0

_SELECT = """
    SELECT height, num_floors, ST_AsGeoJSON(geometry) AS geojson
    FROM read_parquet('{path}', hive_partitioning=1)
    WHERE bbox.xmin <= {east} AND bbox.xmax >= {west}
      AND bbox.ymin <= {north} AND bbox.ymax >= {south}
"""


def _release_file() -> Path:
    return overpass_cache_dir().parent / "overture" / "release.json"


def _listed() -> str:
    """The newest release the bucket lists. Raises ``FetchError`` when it
    cannot be asked or lists none."""
    body = fetch(LISTING, attempts=2, timeout=20.0, label="Overture's release list")
    # Only a dated release, ``2026-11-18.0``, is read (D237): the bucket can
    # list other names beside them -- a beta, as ``2024-04-16-beta.0`` was --
    # which sort after an older full release and would be taken for newest.
    names = re.findall(
        r"<Prefix>release/(\d{4}-\d{2}-\d{2}\.\d+)/</Prefix>", body.decode("utf-8", "replace")
    )
    if not names:
        raise FetchError("Overture's bucket lists no release")
    return str(max(names, key=_release_order))


def _release_order(name: str) -> tuple[str, int]:
    """A release's place: its day, then its number, as a number (``.10`` after ``.9``)."""
    day, _, number = name.partition(".")
    return day, int(number)


def release(*, fresh: bool = False, log: Log | None = None) -> str:
    """The release to read: ``OVERTURE_RELEASE`` when set; else the newest the
    bucket lists, asked once a day (``fresh`` asks now); else the last one
    asked, however old; else ``RELEASE``."""
    if _PINNED:
        return _PINNED
    kept = _release_file()
    known = ""
    try:
        held = json.loads(kept.read_text(encoding="utf-8"))
        known = str(held.get("release") or "")
        if known and not fresh and time.time() - float(held.get("asked", 0)) < RELEASE_MAX_AGE_S:
            return known
    except (OSError, ValueError, AttributeError):
        pass
    try:
        newest = _listed()
    except FetchError as error:
        if log:
            log(
                f"  Overture's release list could not be read ({error}); reading {known or RELEASE}"
            )
        return known or RELEASE
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"release": newest, "asked": time.time()}), encoding="utf-8")
    except OSError:
        pass
    return newest


def _cache_file(
    west: float, south: float, east: float, north: float, release: str = RELEASE
) -> Path:
    key = f"{release}:{west:.5f},{south:.5f},{east:.5f},{north:.5f}"
    digest = hashlib.sha256(key.encode()).hexdigest()[:24]
    return overpass_cache_dir().parent / "overture" / f"{digest}.json"


def _scan(duckdb: Any, where: str, box: dict[str, float], release: str) -> list[tuple[Any, ...]]:
    """One scan of the release, from S3 or from the Azure mirror."""
    suffix = f"release/{release}/theme=buildings/type=building/*"
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    proxy_url = urlparse(proxy) if proxy else None
    con = duckdb.connect()
    # Its progress bar is drawn on the terminal and lands in the run's log as
    # a few hundred lines of bars.
    con.execute("SET enable_progress_bar=false;")
    if where == "s3":
        con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
        con.execute(
            "SET s3_region='us-west-2'; SET s3_access_key_id=''; SET s3_secret_access_key='';"
        )
        if proxy_url:
            con.execute(f"SET http_proxy='{proxy_url.hostname}:{proxy_url.port}';")
        path = f"s3://overturemaps-us-west-2/{suffix}"
    else:
        con.execute("INSTALL azure; LOAD azure; INSTALL spatial; LOAD spatial;")
        con.execute("SET azure_transport_option_type='curl';")
        if proxy_url:
            con.execute(f"SET azure_http_proxy='http://{proxy_url.hostname}:{proxy_url.port}';")
        con.execute(
            "SET azure_storage_connection_string='DefaultEndpointsProtocol=https;"
            "AccountName=overturemapswestus2;EndpointSuffix=core.windows.net';"
        )
        path = f"az://{suffix}"
    rows: list[tuple[Any, ...]] = con.execute(_SELECT.format(path=path, **box)).fetchall()
    return rows


def _rings(geometry: dict[str, Any]) -> list[list[list[list[float]]]]:
    """A GeoJSON polygon or multipolygon as its polygons, each outer ring
    first and its holes after."""
    kind = geometry.get("type")
    if kind == "Polygon":
        return [geometry["coordinates"]]
    if kind == "MultiPolygon":
        return list(geometry["coordinates"])
    return []


def _building(polygon: Sequence[Sequence[Sequence[float]]], height: Any, floors: Any) -> Building:
    outer = tuple((float(x), float(y)) for x, y, *_ in polygon[0])
    if len(outer) > 1 and outer[0] == outer[-1]:
        outer = outer[:-1]
    holes = tuple(
        tuple((float(x), float(y)) for x, y, *_ in ring[:-1] if ring) for ring in polygon[1:]
    )
    return Building(
        lon=sum(p[0] for p in outer) / len(outer),
        lat=sum(p[1] for p in outer) / len(outer),
        ring=outer,
        levels=int(floors) if floors and int(floors) > 0 else None,
        height_m=float(height) if height and float(height) > 0 else None,
        holes=tuple(hole for hole in holes if len(hole) >= 3),
    )


def buildings(extent: Extent, *, log: Log | None = None) -> tuple[Building, ...] | None:
    """Every Overture building touching the extent, or ``None`` without DuckDB.

    Raises when every scan failed, so the caller can say so and fall back.
    """
    say = log or (lambda _message: None)
    south, west, north, east = extent.lonlat_bbox()
    rows = _from_ours(west, south, east, north, say)
    if rows is not None:
        return _made(rows)
    reading = release(log=say)
    cache = _cache_file(west, south, east, north, reading)
    if cache.is_file() and time.time() - cache.stat().st_mtime < MAX_AGE_S:
        rows = json.loads(cache.read_text(encoding="utf-8"))
    else:
        try:
            import duckdb
        except ImportError:
            say("  buildings: DuckDB is not installed, so OpenStreetMap's are used")
            return None
        box = {"west": west, "south": south, "east": east, "north": north}
        started = time.time()
        # The scan reads the footer of every part file of the theme, a few
        # hundred small requests, and one stray 404 kills the whole query; so
        # S3 is tried twice and then the Azure mirror, down a different path.
        found: list[tuple[Any, ...]] | None = None
        attempts = ("s3", "s3", "azure")
        for number, where in enumerate(attempts):
            try:
                found = _scan(duckdb, where, box, reading)
                break
            except Exception as error:
                if number == len(attempts) - 1:
                    raise
                first = str(error).splitlines()[0][:120]
                if "No files found" in str(error):
                    # The release was withdrawn since it was asked: ask again
                    # now, and read the newest if it is another.
                    newer = release(fresh=True, log=say)
                    if newer != reading:
                        say(f"  Overture {reading} is gone from the bucket; reading {newer}")
                        reading = newer
                        cache = _cache_file(west, south, east, north, reading)
                        continue
                say(f"  Overture {where} scan failed ({first}); trying {attempts[number + 1]}")
        assert found is not None
        rows = [[height, floors, json.loads(geojson)] for height, floors, geojson in found]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(rows), encoding="utf-8")
        say(f"  buildings: {len(rows)} from Overture {reading} in {time.time() - started:.0f} s")
    return _made(rows)


def _from_ours(
    west: float, south: float, east: float, north: float, say: Log
) -> list[list[Any]] | None:
    """The box's buildings from site-analyst.com's copy, cached under its
    release as the bucket's are under ours; ``None`` when it does not answer."""
    release = ours.buildings_release()
    if not release:
        return None
    cache = _cache_file(west, south, east, north, release)
    if cache.is_file() and time.time() - cache.stat().st_mtime < MAX_AGE_S:
        try:
            cached: list[list[Any]] = json.loads(cache.read_text(encoding="utf-8"))
            return cached
        except (OSError, json.JSONDecodeError):
            pass
    answer = ours.buildings(west, south, east, north)
    if answer is None:
        return None
    held, rows = answer
    try:
        cache = _cache_file(west, south, east, north, held)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(rows), encoding="utf-8")
    except OSError:
        pass
    say(f"  buildings: {len(rows)} from site-analyst.com's copy of Overture {held}")
    return rows


def _made(rows: Sequence[Sequence[Any]]) -> tuple[Building, ...]:
    made: list[Building] = []
    for height, floors, geometry in rows:
        for polygon in _rings(geometry):
            if polygon and len(polygon[0]) >= 4:
                made.append(_building(polygon, height, floors))
    return tuple(made)
