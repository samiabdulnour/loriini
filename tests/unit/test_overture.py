"""Overture's building footprints, as the context model takes them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sun_study.site import osm, overture, pipeline
from sun_study.site.geo import Extent
from sun_study.site.http import FetchError
from sun_study.site.osm import Building

EXTENT = Extent(16820000.0, -4017000.0, 16821000.0, -4016000.0)

SQUARE = [[151.10, -33.91], [151.11, -33.91], [151.11, -33.90], [151.10, -33.90], [151.10, -33.91]]
HOLE = [[151.104, -33.906], [151.106, -33.906], [151.106, -33.904], [151.104, -33.906]]


def _cached(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, rows: list[list[object]]) -> None:
    cache = tmp_path / "overture.json"
    cache.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(overture, "_cache_file", lambda *box: cache)


def test_a_cached_answer_becomes_footprints_with_their_heights(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A measured height, a storey count, a courtyard, and a multipolygon's
    parts as buildings of their own -- read back without DuckDB at all."""
    _cached(
        monkeypatch,
        tmp_path,
        [
            [12.5, None, {"type": "Polygon", "coordinates": [SQUARE, HOLE]}],
            [None, 4, {"type": "MultiPolygon", "coordinates": [[SQUARE], [SQUARE]]}],
            [-1.0, 0, {"type": "Polygon", "coordinates": [SQUARE]}],
        ],
    )

    found = overture.buildings(EXTENT)

    assert found is not None and len(found) == 4
    first = found[0]
    assert first.height_m == 12.5 and first.levels is None
    assert len(first.ring) == 4, "the closing point is not kept twice"
    assert len(first.holes) == 1
    assert (found[1].levels, found[1].height_m) == (4, None)
    assert (found[3].levels, found[3].height_m) == (None, None), "unknowns stay unknown"


def test_openstreetmap_stands_in_when_overture_cannot_be_had(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Overture first; a failure, or no DuckDB, falls back to OSM's and says so."""
    from_osm = (Building(lon=151.1, lat=-33.9, ring=((0.0, 0.0), (1.0, 0.0), (1.0, 1.0))),)
    monkeypatch.setattr(osm, "buildings", lambda extent, log=None: from_osm)
    said: list[str] = []

    def broken(extent: Extent, log: object = None) -> None:
        raise RuntimeError("HTTP 404\nmore detail")

    monkeypatch.setattr(overture, "buildings", broken)
    assert pipeline.building_footprints(EXTENT, said.append) == from_osm
    assert any("Overture buildings failed: HTTP 404;" in line for line in said)

    monkeypatch.setattr(overture, "buildings", lambda extent, log=None: None)
    assert pipeline.building_footprints(EXTENT, said.append) == from_osm


# -- which release is read (D231) -------------------------------------------

_LIST = (
    b"<ListBucketResult><CommonPrefixes><Prefix>release/2026-10-21.0/</Prefix></CommonPrefixes>"
    b"<CommonPrefixes><Prefix>release/2026-11-18.0/</Prefix></CommonPrefixes></ListBucketResult>"
)


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    where = tmp_path / "release.json"
    monkeypatch.setattr(overture, "_release_file", lambda: where)
    monkeypatch.setattr(overture, "_PINNED", "")
    return where


def test_the_newest_release_the_bucket_lists_is_read_and_kept(
    kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def listing(url: str, **_kwargs: object) -> bytes:
        asked.append(url)
        return _LIST

    monkeypatch.setattr(overture, "fetch", listing)
    assert overture.release() == "2026-11-18.0"
    assert overture.release() == "2026-11-18.0"
    assert len(asked) == 1, "asked once a day, not once a run"
    assert json.loads(kept.read_text(encoding="utf-8"))["release"] == "2026-11-18.0"
    assert overture.release(fresh=True) == "2026-11-18.0"
    assert len(asked) == 2


def test_a_release_named_outright_is_read_without_asking(
    kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(overture, "_PINNED", "2026-10-21.0")
    monkeypatch.setattr(overture, "fetch", _never)
    assert overture.release() == "2026-10-21.0"


def test_a_list_that_cannot_be_read_falls_back_to_the_last_known_then_the_pin(
    kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(_url: str, **_kwargs: object) -> bytes:
        raise FetchError("no answer")

    monkeypatch.setattr(overture, "fetch", down)
    said: list[str] = []
    assert overture.release(log=said.append) == overture.RELEASE
    assert said and "could not be read" in said[0]
    kept.write_text(json.dumps({"release": "2026-10-21.0", "asked": 0}), encoding="utf-8")
    assert overture.release() == "2026-10-21.0", "an old answer beats the pin"


def test_a_withdrawn_release_is_asked_again_and_the_newest_read(
    kept: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept.write_text(json.dumps({"release": "2026-09-23.1", "asked": 9e12}), encoding="utf-8")
    monkeypatch.setattr(overture, "fetch", lambda _url, **_kw: _LIST)
    monkeypatch.setattr(overture, "_from_ours", lambda *args: None)
    monkeypatch.setattr(overture, "overpass_cache_dir", lambda: tmp_path / "osm")
    scanned: list[str] = []
    square = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}

    def scan(_duckdb: object, where: str, _box: object, release: str) -> list[tuple[object, ...]]:
        scanned.append(f"{where} {release}")
        if release == "2026-09-23.1":
            raise RuntimeError('IO Error: No files found that match the pattern "s3://..."')
        return [(12.0, 4, json.dumps(square))]

    monkeypatch.setattr(overture, "_scan", scan)
    pytest.importorskip("duckdb")
    said: list[str] = []
    made = overture.buildings(Extent(0, 0, 100, 100), log=said.append)
    assert made is not None and len(made) == 1
    assert scanned == ["s3 2026-09-23.1", "s3 2026-11-18.0"]
    assert any("2026-09-23.1 is gone" in line for line in said)
    assert any("from Overture 2026-11-18.0" in line for line in said)


def _never(*_args: object, **_kwargs: object) -> bytes:
    raise AssertionError("not to be asked")


def test_only_a_dated_release_is_taken_for_the_newest(
    kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A beta of a later day, or a name of another shape, is not a release to
    # read (D237); and ``.10`` comes after ``.9``.
    listing = (
        b"<ListBucketResult>"
        b"<CommonPrefixes><Prefix>release/2026-11-18.9/</Prefix></CommonPrefixes>"
        b"<CommonPrefixes><Prefix>release/2026-11-18.10/</Prefix></CommonPrefixes>"
        b"<CommonPrefixes><Prefix>release/2026-12-17-beta.0/</Prefix></CommonPrefixes>"
        b"<CommonPrefixes><Prefix>release/latest/</Prefix></CommonPrefixes>"
        b"</ListBucketResult>"
    )
    monkeypatch.setattr(overture, "fetch", lambda _url, **_kwargs: listing)
    assert overture.release() == "2026-11-18.10"
