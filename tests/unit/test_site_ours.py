"""site-analyst.com's copies, asked first (D230).

The server is faked at ``ours.fetch``: every request it would get is written
down, and it answers from a table. The public services are faked where their
callers fetch them, so a test can tell which of the two answered.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.parse
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sun_study import licence_online, licence_public_key, signing
from sun_study.licence_lease import MACHINE_BYTES, Lease, Reason, make
from sun_study.site import arcgis, http, ours, overture, transport
from sun_study.site.geo import Extent
from sun_study.site.http import FetchError

SEED = bytes(range(32))
OTHER_SEED = bytes(range(1, 33))
TODAY = dt.date.today()
SERVER = "https://data.example.test/api/data"

LOTS = "https://portal.spatial.nsw.gov.au/server/rest/services/NSW_Land_Parcel_Property_Theme/FeatureServer/8"
ZONES = "https://mapprod3.environment.nsw.gov.au/arcgis/rest/services/Planning/EPI_Primary_Planning_Layers/MapServer/2"
NOT_COPIED = (
    "https://services1.arcgis.com/cNVyNtjGVZybOQWZ/arcgis/rest/services/Trees/FeatureServer/0"
)

HOLDINGS: dict[str, Any] = {
    "version": 1,
    # The server spells the path its own way; Loriini matches without case.
    "layers": [
        {"url": LOTS.replace("FeatureServer", "featureserver"), "asOf": "2026-12-08"},
        {"url": ZONES, "asOf": "2026-12-10"},
    ],
    "overpass": True,
    "isochrones": True,
    "buildings": {"release": "2026-11-18.0"},
    "limits": {
        "features": 20000,
        "buildingsSide": 0.05,
        "overpassSide": 0.25,
        "perTenMinutes": 1200,
        "atOnce": 6,
    },
}

SQUARE = [[151.10, -33.91], [151.11, -33.91], [151.11, -33.90], [151.10, -33.90], [151.10, -33.91]]
EXTENT = Extent(16820000.0, -4017000.0, 16821000.0, -4016000.0)


def _lease(*, granted: bool = True, seed: bytes = SEED, until: dt.date | None = None) -> str:
    return make(
        Lease(
            serial=42,
            machine=bytes(range(MACHINE_BYTES)),
            given=TODAY,
            until=until or TODAY + dt.timedelta(days=14),
            granted=granted,
            reason=Reason.NONE if granted else Reason.LAPSED,
            seats=5,
            in_use=1,
            build="1.0.0",
        ),
        seed,
    )


Answer = Callable[[str, bytes | None], Any]


class Server:
    """A fake site-analyst.com: the requests it got, and what it answers."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, bytes | None, dict[str, str]]] = []
        self.answers: dict[str, Answer] = {"": lambda _url, _data: HOLDINGS}

    def paths(self) -> list[str]:
        return [url[len(SERVER) :].split("?")[0] for url, _data, _headers in self.asked]

    def __call__(
        self,
        url: str,
        *,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        attempts: int = 5,
        timeout: float = 60.0,
        label: str | None = None,
        **_more: Any,
    ) -> bytes:
        assert attempts == 1, "a dead server must cost one try, not five"
        assert timeout <= 60.0
        self.asked.append((url, data, dict(headers or {})))
        path = url[len(SERVER) :].split("?")[0]
        answer = self.answers[path](url, data)
        if isinstance(answer, FetchError):
            raise answer
        if isinstance(answer, bytes):
            return answer
        return json.dumps(answer).encode("utf-8")


def _refused(
    status: int | None, body: dict[str, Any] | None = None, wait: float | None = None
) -> FetchError:
    return FetchError(
        f"site-analyst.com -> HTTP {status}",
        status=status,
        body=json.dumps(body or {}).encode("utf-8"),
        retry_after=wait,
    )


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    """The server on, a lease in force, and nothing asked yet."""
    fake = Server()
    monkeypatch.setenv(ours.ENV, SERVER)
    monkeypatch.setattr(licence_public_key, "PUBLIC_KEY", signing.public_key(SEED).hex())
    lease = _lease()
    monkeypatch.setattr(
        licence_online, "kept_lease", lambda: licence_online.Kept(text=lease, fetched=TODAY)
    )
    monkeypatch.setattr(ours, "fetch", fake)
    ours.forget()
    yield fake
    ours.forget()


def _no_service(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("the public service was asked")


def _service(asked: list[str]) -> Callable[..., Any]:
    """A layer service that answers nothing and writes down what it was asked."""

    def fake(url: str, *_args: Any, **_kwargs: Any) -> Any:
        asked.append(url)
        return {"features": []}

    return fake


# -- who may ask ---------------------------------------------------------------


def test_without_a_lease_nothing_is_asked_and_the_log_says_why(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(licence_online, "kept_lease", lambda: None)
    assert ours.holdings() is None
    assert ours.layer(ZONES, {"kind": "count", "where": "1=1"}) is None
    assert "no licence lease" in ours.status_line()
    assert server.asked == []


@pytest.mark.parametrize(
    ("lease", "why"),
    [
        (_lease(granted=False), "not in force"),
        (_lease(seed=OTHER_SEED), "not one Loriini believes"),
        (_lease(until=TODAY - dt.timedelta(days=3)), "not in force"),
    ],
    ids=["refused", "forged", "run out"],
)
def test_a_lease_that_is_not_a_grant_in_force_is_not_shown(
    server: Server, monkeypatch: pytest.MonkeyPatch, lease: str, why: str
) -> None:
    monkeypatch.setattr(
        licence_online, "kept_lease", lambda: licence_online.Kept(text=lease, fetched=TODAY)
    )
    assert ours.holdings() is None
    assert why in ours.status_line()
    assert server.asked == []


def test_turned_off_it_is_never_asked(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ours.ENV, "off")
    assert ours.holdings() is None
    assert "LORIINI_DATA_SERVER is off" in ours.status_line()
    assert server.asked == []


def test_every_request_shows_the_lease(server: Server) -> None:
    held = ours.holdings()
    assert held is not None
    _found, lease = held
    assert server.asked[0][2]["Authorization"] == f"Loriini-Lease {lease}"
    assert server.asked[0][0] == SERVER


def test_what_it_holds_is_asked_once(server: Server) -> None:
    for _ in range(3):
        assert ours.holdings() is not None
    assert server.paths() == [""]


def test_the_status_line_names_the_copies_and_their_days(server: Server) -> None:
    line = ours.status_line()
    assert "site-analyst.com's copies first (2 layers, as of 8 Dec 2026 to 10 Dec 2026" in line
    assert "OSM, walking catchments, Overture buildings" in line


def test_a_run_says_it_once_not_three_times(server: Server) -> None:
    said: list[str] = []
    for _ in range(3):
        ours.begin(said.append)
    assert len(said) == 1


# -- layers --------------------------------------------------------------------


def _features(*geometries: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": g, "properties": {"n": i}}
            for i, g in enumerate(geometries)
        ],
        "asOf": "2026-12-10",
    }


def test_a_layer_it_copies_is_answered_from_the_copy_in_the_services_shapes(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arcgis, "get_json", _no_service)
    server.answers["/layer"] = lambda _url, _data: _features(
        {"type": "Polygon", "coordinates": [SQUARE]},
        {"type": "MultiPolygon", "coordinates": [[SQUARE], [SQUARE]]},
        {"type": "LineString", "coordinates": SQUARE},
        {"type": "MultiLineString", "coordinates": [SQUARE]},
        {"type": "Point", "coordinates": [151.1, -33.9, 12.0]},
        {"type": "MultiPoint", "coordinates": SQUARE},
        None,
    )
    found = arcgis.query_by_extent(ZONES, EXTENT, "SYM_CODE")
    shapes = [f["geometry"] for f in found["features"]]
    assert shapes == [
        {"type": "Polygon", "coordinates": [SQUARE]},
        {"type": "Polygon", "coordinates": [SQUARE, SQUARE]},
        {"type": "MultiLineString", "coordinates": [SQUARE]},
        {"type": "MultiLineString", "coordinates": [SQUARE]},
        {"type": "Point", "coordinates": [151.1, -33.9]},
        None,
        None,
    ]
    assert [f["properties"]["n"] for f in found["features"]] == list(range(7))
    assert arcgis.rings_of(shapes[1]) == arcgis.rings_of(
        {"type": "MultiPolygon", "coordinates": [[SQUARE], [SQUARE]]}
    )

    _url, body, headers = server.asked[-1]
    assert headers["Content-Type"] == "application/json"
    sent = json.loads(body or b"")
    assert sent["layer"] == ZONES
    assert sent["query"] == {
        "kind": "extent",
        "extent": {
            "xmin": EXTENT.xmin,
            "ymin": EXTENT.ymin,
            "xmax": EXTENT.xmax,
            "ymax": EXTENT.ymax,
        },
        "where": "1=1",
        "outFields": "SYM_CODE",
    }


def test_the_layer_is_named_as_the_server_spells_it(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arcgis, "get_json", _no_service)
    server.answers["/layer"] = lambda _url, _data: _features()
    arcgis.query_by_point(LOTS, (16820500.0, -4016500.0), "lotidstring")
    sent = json.loads(server.asked[-1][1] or b"")
    assert sent["layer"] == LOTS.replace("FeatureServer", "featureserver")
    assert sent["query"] == {
        "kind": "point",
        "point": {"x": 16820500.0, "y": -4016500.0},
        "outFields": "lotidstring",
    }


def test_extra_parameters_travel_with_the_extent(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arcgis, "get_json", _no_service)
    server.answers["/layer"] = lambda _url, _data: _features()
    arcgis.query_by_extent(ZONES, EXTENT, extra={"maxAllowableOffset": "0.00001"})
    sent = json.loads(server.asked[-1][1] or b"")
    assert sent["query"]["extra"] == {"maxAllowableOffset": "0.00001"}


def test_a_clause_with_a_count_is_asked_with_its_limit(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arcgis, "get_json", _no_service)
    server.answers["/layer"] = lambda _url, _data: _features()
    arcgis.query_where(LOTS, "lotidstring IN ('1//DP1')", "lotidstring", 5)
    sent = json.loads(server.asked[-1][1] or b"")
    assert sent["query"] == {
        "kind": "where",
        "where": "lotidstring IN ('1//DP1')",
        "outFields": "lotidstring",
        "limit": 5,
    }


def test_points_in_degrees_are_the_one_geometry_the_copy_is_asked(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.answers["/layer"] = lambda _url, _data: _features()
    service: list[str] = []
    monkeypatch.setattr(arcgis, "get_json", _service(service))
    arcgis.query_by_geometry(
        LOTS,
        {"points": [[151.1, -33.9]], "spatialReference": {"wkid": 4326}},
        "esriGeometryMultipoint",
    )
    assert json.loads(server.asked[-1][1] or b"")["query"] == {
        "kind": "multipoint",
        "points": [[151.1, -33.9]],
        "outFields": "*",
    }
    assert service == []
    arcgis.query_by_geometry(
        LOTS, {"rings": [SQUARE], "spatialReference": {"wkid": 4326}}, "esriGeometryPolygon"
    )
    assert server.paths().count("/layer") == 1
    assert service == [f"{LOTS}/query"]


def test_a_layer_it_does_not_copy_is_asked_once_so_it_is_copied_then_not_again(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: list[str] = []
    monkeypatch.setattr(arcgis, "get_json", _service(service))
    server.answers["/layer"] = lambda _url, _data: _refused(
        404, {"declined": "no copy of this layer; noted, to be copied"}
    )
    arcgis.query_by_extent(NOT_COPIED, EXTENT)
    arcgis.query_by_extent(NOT_COPIED, EXTENT)
    arcgis.query_by_extent(NOT_COPIED + "/", EXTENT)
    assert server.paths().count("/layer") == 1
    _url, data, _headers = next(a for a in server.asked if a[0].endswith("/layer"))
    assert json.loads(data or b"{}")["layer"] == NOT_COPIED
    assert len(service) == 3
    assert ours.holdings() is not None, "a decline does not rest the server"


def test_a_layer_it_does_not_list_but_answers_is_taken(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copied since the list was read: the answer is the copy's."""
    monkeypatch.setattr(arcgis, "get_json", _no_service)
    server.answers["/layer"] = lambda _url, _data: {
        "type": "FeatureCollection",
        "features": [],
        "asOf": "2026-12-10",
    }
    assert arcgis.query_by_extent(NOT_COPIED, EXTENT) == arcgis.empty()


def test_a_declined_question_goes_to_the_service_and_the_next_is_asked_again(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: list[str] = []
    monkeypatch.setattr(arcgis, "get_json", _service(service))
    server.answers["/layer"] = lambda _url, _data: _refused(404, {"declined": "no copy"})
    arcgis.query_by_extent(ZONES, EXTENT)
    arcgis.query_by_extent(ZONES, EXTENT)
    assert server.paths().count("/layer") == 2
    assert len(service) == 2


def test_an_answer_that_cannot_be_read_is_the_services_to_give(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: list[str] = []
    monkeypatch.setattr(arcgis, "get_json", _service(service))
    server.answers["/layer"] = lambda _url, _data: {"features": ["not a feature"]}
    assert arcgis.query_by_extent(ZONES, EXTENT) == arcgis.empty()
    assert service == [f"{ZONES}/query"]


# -- the breaker ---------------------------------------------------------------


def test_no_answer_at_all_rests_the_server_for_a_while(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(ours, "_clock", lambda: clock[0])
    server.answers[""] = lambda _url, _data: _refused(None)
    said: list[str] = []
    ours.begin(said.append)
    assert "no answer" in said[-1]
    assert ours.holdings() is None
    assert ours.overpass(QUERY, timeout=10.0) is None
    assert server.paths() == [""]

    clock[0] += ours.COOL_OFF_S + 1
    server.answers[""] = lambda _url, _data: HOLDINGS
    assert ours.holdings() is not None
    assert server.paths() == ["", ""]


@pytest.mark.parametrize("status", [401, 500, 502])
def test_a_refused_lease_or_a_broken_server_rests_everything(
    server: Server, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    service: list[str] = []
    monkeypatch.setattr(arcgis, "get_json", _service(service))
    said: list[str] = []
    ours.begin(said.append)
    server.answers["/layer"] = lambda _url, _data: _refused(status, {"error": "lease expired"})
    arcgis.query_by_extent(ZONES, EXTENT)
    arcgis.query_by_extent(ZONES, EXTENT)
    assert ours.overpass(QUERY, timeout=10.0) is None
    assert server.paths() == ["", "/layer"]
    assert len(service) == 2
    assert "the public services for the next 10 min" in said[-1]
    if status == 401:
        assert "licence lease was not accepted (lease expired)" in said[-1]


def test_asked_too_often_it_is_left_alone_as_long_as_it_asks(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(ours, "_clock", lambda: clock[0])
    monkeypatch.setattr(arcgis, "get_json", lambda *_a, **_k: {"features": []})
    server.answers["/layer"] = lambda _url, _data: _refused(429, wait=30.0)
    arcgis.query_by_extent(ZONES, EXTENT)
    clock[0] += 20
    arcgis.query_by_extent(ZONES, EXTENT)
    assert server.paths().count("/layer") == 1
    clock[0] += 20
    server.answers["/layer"] = lambda _url, _data: _features()
    arcgis.query_by_extent(ZONES, EXTENT)
    assert server.paths().count("/layer") == 2


def test_one_kind_down_leaves_the_others_asked(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arcgis, "get_json", lambda *_a, **_k: {"features": []})
    server.answers["/overpass"] = lambda _url, _data: _refused(503, {"error": "rebuilding"})
    server.answers["/layer"] = lambda _url, _data: _features()
    assert ours.overpass(QUERY, timeout=10.0) is None
    assert ours.overpass(QUERY, timeout=10.0) is None
    arcgis.query_by_extent(ZONES, EXTENT)
    assert server.paths() == ["", "/overpass", "/layer"]


# -- OpenStreetMap ---------------------------------------------------------------

QUERY = "[out:json][timeout:25];way[building](-33.91,151.10,-33.90,151.11);out geom;"


def _mirrors(monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any]) -> list[str]:
    asked: list[str] = []

    def fake(url: str, **_kwargs: Any) -> bytes:
        asked.append(url)
        return json.dumps(answer).encode("utf-8")

    monkeypatch.setattr(http, "fetch", fake)
    return asked


def test_osm_comes_from_the_servers_overpass_and_is_cached(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mirrors = _mirrors(monkeypatch, {"elements": []})
    server.answers["/overpass"] = lambda _url, _data: {"elements": [{"id": 1}]}
    assert http.overpass(QUERY, cache_dir=tmp_path)["elements"] == [{"id": 1}]
    assert mirrors == []
    _url, body, headers = server.asked[-1]
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert body is not None and body.startswith(b"data=")
    assert list(tmp_path.glob("*.json"))


def test_osm_the_server_cut_short_goes_to_the_mirrors(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mirrors = _mirrors(monkeypatch, {"elements": [{"id": 1}, {"id": 2}]})
    server.answers["/overpass"] = lambda _url, _data: {
        "elements": [{"id": 1}],
        "remark": "runtime error: Query timed out",
    }
    assert len(http.overpass(QUERY, cache_dir=tmp_path)["elements"]) == 2
    assert mirrors


def test_osm_without_the_server_is_the_mirrors_as_before(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mirrors = _mirrors(monkeypatch, {"elements": [{"id": 3}]})
    server.answers["/overpass"] = lambda _url, _data: _refused(503)
    assert http.overpass(QUERY, cache_dir=tmp_path)["elements"] == [{"id": 3}]
    assert mirrors == [http.OVERPASS_MIRRORS[0]]


# -- walking catchments ------------------------------------------------------------

CATCHMENT = {
    "features": [
        {"geometry": {"type": "Polygon", "coordinates": [SQUARE]}, "properties": {"contour": 10}},
        {"geometry": {"type": "Polygon", "coordinates": [SQUARE]}, "properties": {"contour": 5}},
    ]
}


def test_catchments_come_from_the_servers_valhalla(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transport, "fetch", _no_service)
    server.answers["/isochrone"] = lambda _url, _data: CATCHMENT
    found = transport.isochrones(151.1, -33.9)
    assert [iso.minutes for iso in found] == [5, 10]
    url = server.asked[-1][0]
    request = json.loads(urllib.parse.unquote(url.split("json=", 1)[1]))
    assert request["costing"] == "pedestrian"


@pytest.mark.parametrize(
    "answer",
    [_refused(404, {"declined": "outside the box"}), {"features": []}],
    ids=["declined", "empty"],
)
def test_catchments_the_server_cannot_draw_come_from_valhallas_own(
    server: Server, monkeypatch: pytest.MonkeyPatch, answer: Any
) -> None:
    public: list[str] = []

    def fake(url: str, **_kwargs: Any) -> bytes:
        public.append(url)
        return json.dumps(CATCHMENT).encode("utf-8")

    monkeypatch.setattr(transport, "fetch", fake)
    server.answers["/isochrone"] = lambda _url, _data: answer
    assert len(transport.isochrones(151.1, -33.9)) == 2
    assert public and public[0].startswith(transport.VALHALLA)


# -- buildings ---------------------------------------------------------------------


@pytest.fixture
def no_duckdb(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """No DuckDB to import, and the caches in a folder of the test's own."""
    monkeypatch.setitem(sys.modules, "duckdb", None)
    monkeypatch.setattr(http, "overpass_cache_dir", lambda: tmp_path / "osm")
    monkeypatch.setattr(overture, "overpass_cache_dir", lambda: tmp_path / "osm")
    return tmp_path


def test_overtures_buildings_come_from_the_server_with_no_duckdb_here(
    server: Server, no_duckdb: Path
) -> None:
    server.answers["/buildings"] = lambda _url, _data: {
        "release": "2026-11-18.0",
        "rows": [
            {
                "height": 12.5,
                "num_floors": None,
                "geojson": json.dumps({"type": "Polygon", "coordinates": [SQUARE]}),
            },
            {
                "height": None,
                "num_floors": 4,
                "geojson": json.dumps(
                    {"type": "MultiPolygon", "coordinates": [[SQUARE], [SQUARE]]}
                ),
            },
        ],
    }
    found = overture.buildings(EXTENT)
    assert found is not None
    assert [b.height_m for b in found] == [12.5, None, None]
    assert [b.levels for b in found] == [None, 4, 4]
    assert list((no_duckdb / "overture").glob("*.json"))

    # Cached under the server's release: the second run asks nobody.
    again = overture.buildings(EXTENT)
    assert again == found
    assert server.paths().count("/buildings") == 1


def test_without_the_server_or_duckdb_there_are_no_overture_buildings(
    server: Server, no_duckdb: Path
) -> None:
    server.answers["/buildings"] = lambda _url, _data: _refused(404, {"declined": "outside"})
    said: list[str] = []
    assert overture.buildings(EXTENT, log=said.append) is None
    assert "DuckDB is not installed" in said[-1]


def test_a_box_larger_than_the_server_answers_is_not_asked(server: Server) -> None:
    assert ours.buildings(151.0, -34.0, 151.2, -33.9) is None
    assert "/buildings" not in server.paths()


def test_the_buildings_box_is_sent_in_degrees(server: Server) -> None:
    server.answers["/buildings"] = lambda _url, _data: {"release": "r", "rows": []}
    assert ours.buildings(151.1, -33.91, 151.11, -33.9) == ("r", [])
    url = server.asked[-1][0]
    assert "west=151.1000000" in url and "south=-33.9100000" in url


# -- the server's own words (au-site-analysis #185) --------------------------------


@pytest.mark.parametrize("status", [404, 405])
def test_an_address_the_server_does_not_have_rests_everything(
    server: Server, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """A 404 that declines nothing is not a missing copy but a missing
    address: a server older or newer than this Loriini."""
    service: list[str] = []
    monkeypatch.setattr(arcgis, "get_json", _service(service))
    server.answers["/layer"] = lambda _url, _data: _refused(status, {"error": "not found"})
    arcgis.query_by_extent(ZONES, EXTENT)
    arcgis.query_by_extent(ZONES, EXTENT)
    assert server.paths() == ["", "/layer"]
    assert len(service) == 2


def test_a_server_without_the_data_addresses_costs_one_request(server: Server) -> None:
    """Before au-site-analysis has them deployed, every run asks once and goes
    to the public services."""
    server.answers[""] = lambda _url, _data: _refused(404, {"error": "not found"})
    said: list[str] = []
    ours.begin(said.append)
    assert "does not answer this address (HTTP 404)" in said[-1]
    assert ours.layer(ZONES, {"kind": "count", "where": "1=1"}) is None
    assert server.paths() == [""]


def test_a_bad_question_goes_to_the_service_alone(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arcgis, "get_json", _service([]))
    server.answers["/layer"] = lambda _url, _data: _refused(400, {"error": "where clause"})
    arcgis.query_by_extent(ZONES, EXTENT)
    arcgis.query_by_extent(ZONES, EXTENT)
    assert server.paths().count("/layer") == 2


def test_a_layer_is_found_whatever_query_or_slash_follows_it(server: Server) -> None:
    server.answers["/layer"] = lambda _url, _data: _features()
    assert ours.layer(f"{ZONES}/?f=json", {"kind": "count", "where": "1=1"}) is not None
    assert json.loads(server.asked[-1][1] or b"")["layer"] == ZONES


def test_an_overpass_query_naming_no_box_is_not_sent(server: Server) -> None:
    assert ours.overpass('[out:json];area["name"="Sydney"];out;', timeout=10.0) is None
    assert "/overpass" not in server.paths()


def test_an_overpass_box_wider_than_the_server_answers_is_not_sent(server: Server) -> None:
    wide = "[out:json];way[building](-34.0,151.0,-33.7,151.1);out;"
    assert ours.overpass(wide, timeout=10.0) is None
    assert "/overpass" not in server.paths()
    server.answers["/overpass"] = lambda _url, _data: {"elements": []}
    assert ours.overpass(QUERY, timeout=10.0) is not None


def test_the_buildings_box_is_the_one_the_server_says(server: Server) -> None:
    narrow = {**HOLDINGS, "limits": {"buildingsSide": 0.005}}
    server.answers[""] = lambda _url, _data: narrow
    assert ours.buildings(151.1, -33.91, 151.11, -33.9) is None
    assert "/buildings" not in server.paths()


def test_an_out_of_area_overpass_answer_goes_to_the_mirrors_without_resting(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mirrors = _mirrors(monkeypatch, {"elements": [{"id": 3}]})
    server.answers["/overpass"] = lambda _url, _data: _refused(404, {"declined": "outside NSW"})
    assert http.overpass(QUERY, cache_dir=tmp_path)["elements"] == [{"id": 3}]
    assert http.overpass(QUERY.replace("25", "26"), cache_dir=tmp_path)["elements"] == [{"id": 3}]
    assert server.paths().count("/overpass") == 2
    assert len(mirrors) == 2


def test_a_redirect_is_not_followed_with_the_lease(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The lease is for this server alone (D236): ``ours`` asks ``fetch`` not
    # to follow a redirect, and a redirect is a failure like any other.
    told: list[Any] = []

    def fetching(url: str, **kwargs: Any) -> bytes:
        told.append(kwargs.get("follow_redirects", True))
        return server(url, **kwargs)

    monkeypatch.setattr(ours, "fetch", fetching)
    ours.holdings()
    assert told == [False]


def test_fetch_can_leave_a_redirect_unfollowed(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    reached: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            reached.append(self.path)
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"followed")

        def log_message(self, *_args: Any) -> None:
            pass

    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setenv("NO_PROXY", "*")
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        root = f"http://127.0.0.1:{httpd.server_port}"
        with pytest.raises(FetchError) as refused:
            http.fetch(f"{root}/start", attempts=1, timeout=5.0, follow_redirects=False)
        assert refused.value.status == 302
        assert reached == ["/start"]
        assert http.fetch(f"{root}/start", attempts=1, timeout=5.0) == b"followed"
    finally:
        httpd.shutdown()
        httpd.server_close()
