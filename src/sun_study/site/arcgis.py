"""A minimal ArcGIS REST query client.

Asks for ``f=json`` (Esri JSON) rather than ``f=geojson``, because some NSW
servers answer 503 to the latter, and converts to GeoJSON-shaped features
here. Every query asks for ``outSR=4326`` so what comes back is longitude and
latitude, whatever the layer is stored in.

A feature is a plain dictionary -- ``{"type": "Feature", "geometry": {...},
"properties": {...}}`` -- so a bundle can be written to disk as JSON and read
back without a class per layer.

Every question is put to site-analyst.com's copy of the layer first
(``ours``, D230), and to the layer's own service when the server has no copy
that answers it. What comes back from the copy is put into the same shapes
the service's answer is read into here, so nothing downstream can tell.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sun_study.site import ours
from sun_study.site.geo import Extent, Point
from sun_study.site.http import get_json

__all__ = [
    "Feature",
    "FeatureCollection",
    "empty",
    "paths_of",
    "query_by_extent",
    "query_by_geometry",
    "query_by_point",
    "query_where",
    "rings_of",
]

Feature = dict[str, Any]
FeatureCollection = dict[str, Any]

_BASE = {"f": "json", "outSR": "4326"}


def empty() -> FeatureCollection:
    return {"type": "FeatureCollection", "features": []}


def _to_geojson(data: Any) -> FeatureCollection:
    features: list[Feature] = []
    for entry in (data or {}).get("features") or []:
        geometry: dict[str, Any] | None = None
        shape = entry.get("geometry")
        if isinstance(shape, dict):
            if "rings" in shape:
                geometry = {"type": "Polygon", "coordinates": shape["rings"]}
            elif "paths" in shape:
                geometry = {"type": "MultiLineString", "coordinates": shape["paths"]}
            elif "x" in shape:
                geometry = {"type": "Point", "coordinates": [shape["x"], shape["y"]]}
        features.append(
            {"type": "Feature", "geometry": geometry, "properties": entry.get("attributes") or {}}
        )
    return {"type": "FeatureCollection", "features": features}


def _shape(geometry: Any) -> dict[str, Any] | None:
    """A GeoJSON geometry from the server's copy, in the shape ``_to_geojson``
    gives the service's Esri geometry: every ring of a polygon in one
    ``Polygon``, every path of a line in one ``MultiLineString``, a point as
    its x and y. A multipoint has no geometry here, as from the service."""
    if not isinstance(geometry, dict):
        return None
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list):
        return None
    if kind == "Polygon":
        return {"type": "Polygon", "coordinates": coordinates}
    if kind == "MultiPolygon":
        return {"type": "Polygon", "coordinates": [ring for part in coordinates for ring in part]}
    if kind == "MultiLineString":
        return {"type": "MultiLineString", "coordinates": coordinates}
    if kind == "LineString":
        return {"type": "MultiLineString", "coordinates": [coordinates]}
    if kind == "Point":
        return {"type": "Point", "coordinates": [coordinates[0], coordinates[1]]}
    return None


def _from_ours(layer_url: str, query: dict[str, Any]) -> FeatureCollection | None:
    """The question answered from site-analyst.com's copy, or ``None`` for
    the service. A copy's answer that cannot be read is the service's to give."""
    held = ours.layer(layer_url, query)
    if held is None:
        return None
    try:
        features: list[Feature] = [
            {
                "type": "Feature",
                "geometry": _shape(entry.get("geometry")),
                "properties": dict(entry.get("properties") or {}),
            }
            for entry in held["features"]
        ]
    except (AttributeError, TypeError, ValueError, IndexError):
        return None
    return {"type": "FeatureCollection", "features": features}


def query_by_extent(
    layer_url: str,
    extent: Extent,
    out_fields: str = "*",
    where: str = "1=1",
    extra: Mapping[str, str] | None = None,
) -> FeatureCollection:
    """Everything intersecting the extent, paged until the server says done.

    ``extra`` is further query parameters, passed as they are: the one in use
    is ``maxAllowableOffset``, which has the server generalise the geometry
    before it is sent -- in the output's units, so degrees here.
    """
    held = _from_ours(
        layer_url,
        {
            "kind": "extent",
            "extent": {
                "xmin": extent.xmin,
                "ymin": extent.ymin,
                "xmax": extent.xmax,
                "ymax": extent.ymax,
            },
            "where": where,
            "outFields": out_fields,
            **({"extra": dict(extra)} if extra else {}),
        },
    )
    if held is not None:
        return held
    features: list[Feature] = []
    offset = 0
    while True:
        data = get_json(
            f"{layer_url}/query",
            {
                **_BASE,
                "where": where,
                "geometry": json.dumps(extent.esri()),
                "geometryType": "esriGeometryEnvelope",
                "inSR": "3857",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": out_fields,
                "resultOffset": str(offset),
                **(extra or {}),
            },
            label=layer_url,
        )
        page = _to_geojson(data)["features"]
        features.extend(page)
        if not data.get("exceededTransferLimit") or not page:
            break
        offset += len(page)
        if offset > 20_000:
            break
    return {"type": "FeatureCollection", "features": features}


def query_by_point(layer_url: str, point: Point, out_fields: str = "*") -> FeatureCollection:
    """Everything containing one Web Mercator point."""
    held = _from_ours(
        layer_url,
        {"kind": "point", "point": {"x": point[0], "y": point[1]}, "outFields": out_fields},
    )
    if held is not None:
        return held
    data = get_json(
        f"{layer_url}/query",
        {
            **_BASE,
            "where": "1=1",
            "geometry": json.dumps(
                {"x": point[0], "y": point[1], "spatialReference": {"wkid": 3857}}
            ),
            "geometryType": "esriGeometryPoint",
            "inSR": "3857",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": out_fields,
        },
        label=layer_url,
    )
    return _to_geojson(data)


def query_by_geometry(
    layer_url: str, geometry: dict[str, Any], geometry_type: str, out_fields: str = "*"
) -> FeatureCollection:
    """Everything intersecting a geometry given in longitude and latitude.

    The server's copy answers the one shape asked of it, points in degrees."""
    points = geometry.get("points")
    if (
        geometry_type == "esriGeometryMultipoint"
        and (geometry.get("spatialReference") or {}).get("wkid") == 4326
        and isinstance(points, list)
    ):
        held = _from_ours(
            layer_url,
            {"kind": "multipoint", "points": points, "outFields": out_fields},
        )
        if held is not None:
            return held
    data = get_json(
        f"{layer_url}/query",
        {
            **_BASE,
            "where": "1=1",
            "geometry": json.dumps(geometry),
            "geometryType": geometry_type,
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": out_fields,
        },
        label=layer_url,
    )
    return _to_geojson(data)


def query_where(
    layer_url: str, where: str, out_fields: str = "*", count: int | None = None
) -> FeatureCollection:
    query: dict[str, Any] = {"kind": "where", "where": where, "outFields": out_fields}
    if count:
        query["limit"] = count
    held = _from_ours(layer_url, query)
    if held is not None:
        return held
    params = {**_BASE, "where": where, "outFields": out_fields}
    if count:
        params["resultRecordCount"] = str(count)
    return _to_geojson(get_json(f"{layer_url}/query", params, label=layer_url))


def rings_of(geometry: dict[str, Any] | None) -> list[list[Point]]:
    """Every ring of a polygon or multipolygon, as ``(lon, lat)`` pairs."""
    if not geometry:
        return []
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates") or []
    if kind == "Polygon":
        rings: Sequence[Sequence[Sequence[float]]] = coordinates
    elif kind == "MultiPolygon":
        rings = [ring for polygon in coordinates for ring in polygon]
    else:
        return []
    return [[(float(p[0]), float(p[1])) for p in ring] for ring in rings]


def paths_of(geometry: dict[str, Any] | None) -> list[list[Point]]:
    """Every path of a line or multiline, as ``(lon, lat)`` pairs."""
    if not geometry:
        return []
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates") or []
    if kind == "LineString":
        paths: Sequence[Sequence[Sequence[float]]] = [coordinates]
    elif kind == "MultiLineString":
        paths = coordinates
    else:
        return []
    return [[(float(p[0]), float(p[1])) for p in path] for path in paths]
