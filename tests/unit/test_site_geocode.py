"""The address parser and the register's quirks, without a network."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sun_study.site import geocode as module
from sun_study.site.geocode import (
    Geocode,
    ParsedAddress,
    covers,
    expand_numbers,
    geocode,
    parse_address,
    suggest,
)


def _register(
    monkeypatch: pytest.MonkeyPatch, answer: Callable[[str], list[tuple[str, str]]]
) -> list[str]:
    """Stand a register in for the network: ``answer`` gives the addresses,
    each with its number field, for a query. Returns the queries as asked."""
    asked: list[str] = []

    def fake_query(
        _url: str, where: str, _fields: str, _count: int | None = None
    ) -> dict[str, Any]:
        asked.append(where)
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [151.2, -33.9]},
                    "properties": {"address": address, "housenumber": number},
                }
                for address, number in answer(where)
            ],
        }

    monkeypatch.setattr(module, "query_where", fake_query)
    return asked


def test_a_unit_address_resolves_to_its_parent_number() -> None:
    parsed = parse_address("5/212 Bondi Rd, Bondi NSW 2026")
    assert parsed.numbers == ("212",)
    assert parsed.street == "BONDI ROAD"
    assert parsed.locality == "BONDI"


def test_a_range_is_expanded_by_the_street_side() -> None:
    parsed = parse_address("26-30 Campsie St, Campsie NSW 2194")
    assert parsed.numbers == ("26", "28", "30", "26-30")
    assert expand_numbers(["211-215"]) == ["211", "213", "215", "211-215"]


def test_a_street_that_begins_with_a_number_keeps_its_name() -> None:
    parsed = parse_address("7 Hills Road")
    assert parsed.numbers == ("7",)
    assert parsed.street == "HILLS ROAD"


def test_nonsense_is_refused_with_an_example() -> None:
    with pytest.raises(ValueError, match="Cannot parse"):
        parse_address("Bondi Road")


def test_coverage_follows_the_registers_conventions() -> None:
    assert covers("212", "212")
    assert covers("212A", "212")
    assert covers("212-218", "214")
    assert not covers("211-215", "212"), "ranges are parity-sided"
    assert covers("134, 136, 136A, 138", "136")
    assert not covers("212/115", "212"), "a unit at another number"


def test_geocode_takes_the_exact_match_and_centres_on_it(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def fake_query(
        _url: str, where: str, _fields: str, _count: int | None = None
    ) -> dict[str, Any]:
        asked.append(where)
        if where == "address = '26 CAMPSIE STREET CAMPSIE'":
            return {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [151.1, -33.9]},
                        "properties": {"address": "26 CAMPSIE STREET CAMPSIE", "housenumber": "26"},
                    }
                ],
            }
        return {"type": "FeatureCollection", "features": []}

    monkeypatch.setattr(module, "query_where", fake_query)
    found = geocode("26 Campsie St, Campsie NSW 2194")
    assert isinstance(found, Geocode)
    assert found.matched == ("26 CAMPSIE STREET CAMPSIE",)
    assert found.lonlat_points[0] == pytest.approx((151.1, -33.9))
    # The exact query is anchored on the number, never a bare wildcard first.
    assert asked[0].startswith("address = '26 ")


def test_a_wrong_suburb_is_refused_rather_than_substituted(monkeypatch: pytest.MonkeyPatch) -> None:
    """1 George St, Sydney has matches in Glendale and Goulburn; drawing one
    of those as the site would be a wrong sheet rather than a visible failure."""

    def fake_query(
        _url: str, where: str, _fields: str, _count: int | None = None
    ) -> dict[str, Any]:
        if "GEORGE STREET%" in where and "'1 %'" in where:
            return {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [151.6, -32.9]},
                        "properties": {"address": "1 GEORGE STREET GLENDALE", "housenumber": "1"},
                    }
                ],
            }
        return {"type": "FeatureCollection", "features": []}

    monkeypatch.setattr(module, "query_where", fake_query)
    with pytest.raises(ValueError, match=r"not found in SYDNEY.*GLENDALE"):
        geocode("1 George St, Sydney NSW")


def test_suggestions_put_the_typed_street_first(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_query(
        _url: str, _where: str, _fields: str, _count: int | None = None
    ) -> dict[str, Any]:
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": None,
                    "properties": {
                        "address": "212 BIRRELL STREET BONDI JUNCTION",
                        "housenumber": "212",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": None,
                    "properties": {"address": "212-218 BONDI ROAD BONDI", "housenumber": "212-218"},
                },
            ],
        }

    monkeypatch.setattr(module, "query_where", fake_query)
    assert suggest("212 bondi rd")[0] == "212-218 BONDI ROAD BONDI"
    assert suggest("21") == []


def test_one_address_at_two_points_keeps_both(monkeypatch: pytest.MonkeyPatch) -> None:
    """The register holds 22A O'Connell Street, Parramatta twice, both
    current: on its own lot since 2019, and with 22 to 22D since 2026. Keyed
    by the address alone, the second point replaced the first, and the run
    drew whichever the server sent last."""

    def fake_query(
        _url: str, where: str, _fields: str, _count: int | None = None
    ) -> dict[str, Any]:
        if where != "address = '22A O''CONNELL STREET PARRAMATTA'":
            return {"type": "FeatureCollection", "features": []}
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {
                        "address": "22A O'CONNELL STREET PARRAMATTA",
                        "housenumber": "22A",
                        "createdate": created,
                    },
                }
                for lon, lat, created in (
                    (151.001057, -33.811945, 1562170279000),
                    (151.000695, -33.813297, 1778002569000),
                )
            ],
        }

    monkeypatch.setattr(module, "query_where", fake_query)
    found = geocode("22A O'Connell Street, Parramatta")
    assert found.matched == ("22A O'CONNELL STREET PARRAMATTA",)
    assert len(found.points) == 2
    (places,) = found.repeated().values()
    assert [p.registered for p in places] == ["July 2019", "May 2026"]


@pytest.mark.parametrize(
    "typed",
    [
        "12 Australia St, Newtown NSW 2042",
        "12 Australia St Newtown NSW 2042",
        "12 Australia St Newtown",
        "12 Australia Street, Newtown, NSW, 2042, Australia",
    ],
)
def test_a_street_named_for_australia_keeps_its_name(typed: str) -> None:
    """ "AUSTRALIA" was taken out wherever it stood, the street's name with
    it, and what was left was number 12 of any street in Newtown."""
    assert parse_address(typed) == ParsedAddress(("12",), "AUSTRALIA STREET", "NEWTOWN")


def test_the_state_and_the_postcode_come_off_the_end_only() -> None:
    parsed = parse_address("5 Australia Ave, Sydney Olympic Park NSW 2127")
    assert (parsed.street, parsed.locality) == ("AUSTRALIA AVENUE", "SYDNEY OLYMPIC PARK")
    parsed = parse_address("1 Macquarie St, Sydney NSW 2000 Australia")
    assert (parsed.street, parsed.locality) == ("MACQUARIE STREET", "SYDNEY")
    # Half typed, the street is all there is, and it is not the country.
    assert parse_address("12 Australia").street == "AUSTRALIA"


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        (
            "1408 Pacific Highway, Turramurra NSW 2074",
            ParsedAddress(("1408",), "PACIFIC HIGHWAY", "TURRAMURRA"),
        ),
        (
            "1000 Old Windsor Road, Glenwood",
            ParsedAddress(("1000",), "OLD WINDSOR ROAD", "GLENWOOD"),
        ),
        (
            "1000 Old Windsor Road Glenwood 2768",
            ParsedAddress(("1000",), "OLD WINDSOR ROAD", "GLENWOOD"),
        ),
        ("2000 Smith St", ParsedAddress(("2000",), "SMITH STREET", "")),
    ],
)
def test_a_four_digit_house_number_is_not_a_postcode(typed: str, expected: ParsedAddress) -> None:
    assert parse_address(typed) == expected


@pytest.mark.parametrize(
    ("typed", "street", "locality"),
    [
        ("10 Pacific Hwy, St Leonards NSW 2065", "PACIFIC HIGHWAY", "ST LEONARDS"),
        ("10 Pacific Hwy St Leonards NSW 2065", "PACIFIC HIGHWAY", "ST LEONARDS"),
        ("10 PACIFIC HIGHWAY ST LEONARDS", "PACIFIC HIGHWAY", "ST LEONARDS"),
        ("5 St Johns Rd, Glebe", "ST JOHNS ROAD", "GLEBE"),
        ("5 St Johns Rd Glebe", "ST JOHNS ROAD", "GLEBE"),
        ("5 ST JOHNS ROAD GLEBE", "ST JOHNS ROAD", "GLEBE"),
        ("1 Anne St St Marys", "ANNE STREET", "ST MARYS"),
        ("1 Anne St, St Marys", "ANNE STREET", "ST MARYS"),
        ("1 Anzac St North St Marys", "ANZAC STREET", "NORTH ST MARYS"),
        ("2 St Georges Rd St Georges Basin", "ST GEORGES ROAD", "ST GEORGES BASIN"),
        ("1 Auber Glen, St Clair", "AUBER GLEN", "ST CLAIR"),
        ("12 Avenue Rd, Mosman", "AVENUE ROAD", "MOSMAN"),
    ],
)
def test_st_is_a_street_after_a_name_and_a_saint_before_one(
    typed: str, street: str, locality: str
) -> None:
    """Every "St" was spelled out, so St Leonards was STREET LEONARDS and St
    Johns Road STREET JOHNS ROAD, and neither could be found. An abbreviation
    is a street type only where a street type stands."""
    parsed = parse_address(typed)
    assert (parsed.street, parsed.locality) == (street, locality)


def test_a_comma_after_the_street_ends_it() -> None:
    """Lane Cove has a street type in its name, and Broadway has none."""
    parsed = parse_address("10 Longueville Rd, Lane Cove NSW 2066")
    assert (parsed.street, parsed.locality) == ("LONGUEVILLE ROAD", "LANE COVE")
    parsed = parse_address("5 Broadway, Ultimo")
    assert (parsed.street, parsed.locality) == ("BROADWAY", "ULTIMO")


def test_a_numbered_street_is_not_a_second_house_number() -> None:
    parsed = parse_address("12 5th Avenue")
    assert (parsed.numbers, parsed.street) == (("12",), "5TH AVENUE")


@pytest.mark.parametrize(
    "line",
    [
        "10 PACIFIC HIGHWAY ST LEONARDS",
        "2 ST GEORGES ROAD ST GEORGES BASIN",
        "1 ANZAC STREET NORTH ST MARYS",
        "1 AUBER GLEN ST CLAIR",
        "12 AUSTRALIA STREET NEWTOWN",
        "1408 PACIFIC HIGHWAY TURRAMURRA",
    ],
)
def test_the_registers_own_line_finds_itself(monkeypatch: pytest.MonkeyPatch, line: str) -> None:
    def answer(where: str) -> list[tuple[str, str]]:
        return [(line, line.split(" ")[0])] if where == f"address = '{line}'" else []

    asked = _register(monkeypatch, answer)
    assert geocode(line).matched == (line,)
    assert not any(where.startswith("address LIKE '%") for where in asked), "no scan"


@pytest.mark.parametrize(
    ("typed", "line"),
    [
        ("10 Pacific Hwy, St Leonards NSW 2065", "10 PACIFIC HIGHWAY ST LEONARDS"),
        ("5 St Johns Rd, Glebe", "5 ST JOHNS ROAD GLEBE"),
        ("12 Australia St, Newtown NSW 2042", "12 AUSTRALIA STREET NEWTOWN"),
        ("1408 Pacific Highway, Turramurra NSW 2074", "1408 PACIFIC HIGHWAY TURRAMURRA"),
    ],
)
def test_the_first_thing_asked_is_the_address_as_the_register_spells_it(
    monkeypatch: pytest.MonkeyPatch, typed: str, line: str
) -> None:
    def answer(where: str) -> list[tuple[str, str]]:
        return [(line, line.split(" ")[0])] if where == f"address = '{line}'" else []

    asked = _register(monkeypatch, answer)
    assert geocode(typed).matched == (line,)
    assert asked == [f"address = '{line}'"]


def test_an_address_that_reads_two_ways_is_looked_up_both_ways(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a comma, 1 Auber Glen St Clair reads as Auber Glen Street in
    a suburb called Clair. The street is the likelier reading and is asked
    first; the saint is asked when the street finds nothing."""

    def answer(where: str) -> list[tuple[str, str]]:
        if where == "address = '1 AUBER GLEN ST CLAIR'":
            return [("1 AUBER GLEN ST CLAIR", "1")]
        return []

    asked = _register(monkeypatch, answer)
    assert geocode("1 Auber Glen St Clair NSW").matched == ("1 AUBER GLEN ST CLAIR",)
    assert asked[0] == "address = '1 AUBER GLEN STREET CLAIR'"
    assert not any(where.startswith("address LIKE '%") for where in asked), "no scan"


def test_a_matching_house_number_alone_is_not_a_match(monkeypatch: pytest.MonkeyPatch) -> None:
    """The register is asked for addresses that start with the number and
    end with the street and suburb, and "ends with KING STREET NEWTOWN" is
    as true of Viking Street. Number 12 there is not the site, and is not
    offered as nearby either."""
    others = [("12 VIKING STREET NEWTOWN", "12"), ("12 OLD KING STREET NEWTOWN", "12")]

    def answer(where: str) -> list[tuple[str, str]]:
        return others if where.startswith("address LIKE") else []

    _register(monkeypatch, answer)
    with pytest.raises(ValueError, match="Address not found") as refusal:
        geocode("12 King St, Newtown NSW 2042")
    assert "VIKING" not in str(refusal.value)
    assert "OLD KING" not in str(refusal.value)


def test_a_ranged_parent_is_taken_from_among_other_streets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def answer(where: str) -> list[tuple[str, str]]:
        if where.startswith("address LIKE '12-%' AND address LIKE '%KING STREET NEWTOWN'"):
            return [
                ("12-14 VIKING STREET NEWTOWN", "12-14"),
                ("12-14 KING STREET NEWTOWN", "12-14"),
            ]
        return []

    _register(monkeypatch, answer)
    assert geocode("12 King St, Newtown").matched == ("12-14 KING STREET NEWTOWN",)


def test_the_scan_for_a_number_inside_a_range_keeps_to_the_street(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def answer(where: str) -> list[tuple[str, str]]:
        if where.startswith("address LIKE '%KING STREET NEWTOWN'"):
            return [
                ("212-218 VIKING STREET NEWTOWN", "212-218"),
                ("212-218 KING STREET NEWTOWN", "212-218"),
                ("134, 214, 216 OLD KING STREET NEWTOWN", "134, 214, 216"),
            ]
        return []

    _register(monkeypatch, answer)
    assert geocode("214 King St, Newtown").matched == ("212-218 KING STREET NEWTOWN",)


def test_a_suburb_typed_short_is_found_on_the_street_asked_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the suburb dropped the register is asked for addresses that
    contain the street, which Viking Street does; naming the suburb is not
    enough to make it King Street."""

    def answer(where: str) -> list[tuple[str, str]]:
        if where.startswith("address LIKE '12 %' AND address LIKE '%KING STREET%'"):
            return [("12 VIKING STREET BONDI", "12"), ("12 KING STREET BONDI BEACH", "12")]
        return []

    _register(monkeypatch, answer)
    assert geocode("12 King St, Bondi").matched == ("12 KING STREET BONDI BEACH",)


def test_a_street_named_for_the_suburb_does_not_stand_in_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Liverpool Street, Sydney has "LIVERPOOL" in it, which is not the same
    as being in Liverpool: the suburb is what comes after the street."""

    def answer(where: str) -> list[tuple[str, str]]:
        if where.startswith("address LIKE '10 %' AND address LIKE '%LIVERPOOL STREET%'"):
            return [("10 LIVERPOOL STREET SYDNEY", "10")]
        return []

    _register(monkeypatch, answer)
    with pytest.raises(ValueError, match=r"not found in LIVERPOOL.*10 LIVERPOOL STREET SYDNEY"):
        geocode("10 Liverpool St, Liverpool NSW 2170")


def test_nearby_addresses_are_on_the_street_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(where: str) -> list[tuple[str, str]]:
        if where.startswith("address LIKE '%KING STREET%'"):
            return [("9 VIKING STREET NEWTOWN", "9"), ("11 KING STREET NEWTOWN", "11")]
        return []

    _register(monkeypatch, answer)
    with pytest.raises(
        ValueError, match="Nearby on this street: 11 KING STREET NEWTOWN"
    ) as refusal:
        geocode("12 King St, Newtown")
    assert "VIKING" not in str(refusal.value)


def test_a_long_range_is_not_asked_for_number_by_number(monkeypatch: pytest.MonkeyPatch) -> None:
    """ "2-200 Bondi Rd" was a hundred and one exact lookups, one after
    another. The range itself is still asked for, since the register may
    hold exactly that."""
    asked = _register(monkeypatch, lambda _where: [])
    with pytest.raises(ValueError, match="Address not found"):
        geocode("2-200 Bondi Rd, Bondi")
    exact = [where for where in asked if where.startswith("address = ")]
    assert len(exact) == module.EXACT_LOOKUPS + 1
    assert exact[0] == "address = '2 BONDI ROAD BONDI'"
    assert exact[-1] == "address = '2-200 BONDI ROAD BONDI'"


@pytest.mark.parametrize(
    ("typed", "pattern", "line"),
    [
        ("10 pacific hwy st", "%PACIFIC HIGHWAY%", "10 PACIFIC HIGHWAY ST LEONARDS"),
        ("10 pacific hwy st leo", "%PACIFIC HIGHWAY%", "10 PACIFIC HIGHWAY ST LEONARDS"),
        (
            "10 Pacific Hwy, St Leonards NSW 2065",
            "%PACIFIC HIGHWAY%",
            "10 PACIFIC HIGHWAY ST LEONARDS",
        ),
        ("10 PACIFIC HIGHWAY ST LEONARDS", "%PACIFIC HIGHWAY%", "10 PACIFIC HIGHWAY ST LEONARDS"),
        ("5 st johns", "%ST JOHNS%", "5 ST JOHNS ROAD GLEBE"),
        ("5 st johns rd, glebe", "%ST JOHNS ROAD%", "5 ST JOHNS ROAD GLEBE"),
        ("12 australia", "%AUSTRALIA%", "12 AUSTRALIA STREET NEWTOWN"),
        ("12 australia st, newtown nsw", "%AUSTRALIA STREET%", "12 AUSTRALIA STREET NEWTOWN"),
        ("1408 pacific hwy", "'1408%'", "1408 PACIFIC HIGHWAY TURRAMURRA"),
        ("1 auber glen st cla", "%AUBER GLEN ST CLA%", "1 AUBER GLEN ST CLAIR"),
    ],
)
def test_suggestions_read_the_address_as_the_lookup_does(
    monkeypatch: pytest.MonkeyPatch, typed: str, pattern: str, line: str
) -> None:
    def answer(where: str) -> list[tuple[str, str]]:
        return [(line, line.split(" ")[0])] if pattern in where else []

    _register(monkeypatch, answer)
    assert suggest(typed) == [line]
