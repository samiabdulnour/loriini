"""An address string to its point(s), through the NSW address register.

NSW addressing has quirks a naive lookup gets wrong, and each is handled
here because getting it wrong draws a plausible sheet of the wrong site:

* a ranged parent -- "212 Bondi Rd" is stored only as "212-218 BONDI ROAD";
* unit noise -- "212/115 BONDI ROAD" is unit 212 at number 115, not 212;
* suffixes and units -- "212A", and "5/212 Bondi Rd" means parent 212;
* locality mismatch -- the official suburb is not always the one typed;
* a word that is two things -- "St" is a street after a name and a saint
  before one ("10 Pacific Hwy, St Leonards"), a street can be called
  Australia, and a house number can have four digits like a postcode. Where
  "St" cannot be told -- "1 Auber Glen St Clair" has no comma to say -- the
  address is looked up as the street first and as the saint if that fails.

A lookup that guesses needs checking against what was asked for. The register
is asked by pattern, and a pattern says less than it seems to: "ends in KING
STREET NEWTOWN" is also true of Viking Street. So every candidate a pattern
brings back is read again here, and kept only where its street and suburb are
the ones typed, whole words and all.

The query shapes are measured, not guessed. Anchoring on the street number
puts the query on the layer's address index (about 0.7 s); an OR of two
prefixes makes the optimizer abandon it (49 s), and an unanchored street
wildcard is a full scan (31 s).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sun_study.site.arcgis import query_where
from sun_study.site.geo import Point, lonlat_to_mercator

__all__ = [
    "ADDRESS_POINT",
    "Geocode",
    "ParsedAddress",
    "Place",
    "covers",
    "expand_numbers",
    "geocode",
    "parse_address",
    "site_address_of",
    "suggest",
]

ADDRESS_POINT = (
    "https://portal.spatial.nsw.gov.au/server/rest/services/"
    "NSW_Geocoded_Addressing_Theme/FeatureServer/1"
)

STREET_TYPES: dict[str, str] = {
    "st": "STREET",
    "rd": "ROAD",
    "ave": "AVENUE",
    "av": "AVENUE",
    "hwy": "HIGHWAY",
    "pde": "PARADE",
    "dr": "DRIVE",
    "ln": "LANE",
    "pl": "PLACE",
    "cres": "CRESCENT",
    "cr": "CRESCENT",
    "ct": "COURT",
    "bvd": "BOULEVARD",
    "blvd": "BOULEVARD",
    "tce": "TERRACE",
    "esp": "ESPLANADE",
    "cct": "CIRCUIT",
    "gr": "GROVE",
    "cl": "CLOSE",
    "wy": "WAY",
}
TYPE_WORDS = frozenset(
    {
        *STREET_TYPES.values(),
        "STREET",
        "ROAD",
        "AVENUE",
        "HIGHWAY",
        "PARADE",
        "DRIVE",
        "LANE",
        "PLACE",
        "CRESCENT",
        "COURT",
        "BOULEVARD",
        "TERRACE",
        "ESPLANADE",
        "CIRCUIT",
        "GROVE",
        "CLOSE",
        "WAY",
        "MALL",
        "ROW",
        "WALK",
        "PLAZA",
        "CIRCLE",
        "RISE",
        "SQUARE",
    }
)

#: One house-number token: ``212``, ``212A``, ``212-218``. Matched whole.
_NUMBER = re.compile(r"\d+[A-Z]?(?:-\d+[A-Z]?)?")
_RANGE = re.compile(r"^(\d+)[A-Z]?-(\d+)[A-Z]?$")

#: What people write after the suburb, and the register does not.
_TRAILERS = frozenset({"NSW", "AUSTRALIA"})
_POSTCODE = re.compile(r"\d{4}")
_UNIT_WORDS = frozenset({"UNIT", "SHOP", "SUITE", "LEVEL", "APT", "APARTMENT"})

#: How many exact lookups one address may ask for. A typed range is expanded
#: number by number, and "2-200 Bondi Rd" -- a slip of the keyboard, or not a
#: site -- was a hundred and one requests to the register, one after another.
#: Forty numbers is one side of a street for eighty house numbers.
EXACT_LOOKUPS = 40

#: The numbers a register address opens with: "12", "12-14", "134, 136, 136A,
#: 138". What follows them is its street and suburb.
_LEADING_NUMBERS = re.compile(r"(?:\d+[A-Z]?(?:-\d+[A-Z]?)?,?\s+)+")


@dataclass(frozen=True)
class ParsedAddress:
    numbers: tuple[str, ...]
    street: str
    """``BONDI ROAD``"""
    locality: str
    """``BONDI``, or empty."""


@dataclass(frozen=True)
class Place:
    """One point of the register's for one address."""

    address: str
    point: Point
    """Web Mercator."""
    registered: str
    """When the register made it, ``July 2019``, or empty when it does not say."""


@dataclass(frozen=True)
class Geocode:
    points: tuple[Point, ...]
    """Web Mercator, one per matched address point."""
    centre: Point
    matched: tuple[str, ...]
    """The register's own spelling of each address found."""
    query: str
    places: tuple[Place, ...] = ()
    """Every point found, with its address. One address can have more than
    one: the register holds 22A O'Connell Street, Parramatta twice, on two
    lots 150 m apart, both current (October 2026)."""

    def repeated(self) -> dict[str, tuple[Place, ...]]:
        """The addresses the register places at more than one point."""
        by_address: dict[str, list[Place]] = {}
        for place in self.places:
            by_address.setdefault(place.address, []).append(place)
        return {a: tuple(ps) for a, ps in by_address.items() if len(ps) > 1}

    @property
    def lonlat_points(self) -> tuple[tuple[float, float], ...]:
        from sun_study.site.geo import mercator_to_lonlat

        return tuple(mercator_to_lonlat(x, y) for x, y in self.points)


@dataclass(frozen=True)
class _Word:
    text: str
    comma: bool = False
    """Whether a comma followed it as typed. Where the street ends, when
    somebody wrote one there."""


@dataclass(frozen=True)
class _Read:
    """An address as typed, taken apart: ``parse_address`` without the
    numbers expanded, for the two callers that want them as typed."""

    numbers: tuple[str, ...]
    street: str
    locality: str
    other: tuple[str, str] | None
    """The street and suburb read the other way, every "St" with a name after
    it a saint, where that is a different reading. ``None`` when there is no
    doubt."""


def _words(text: str) -> list[_Word]:
    """The address in capitals, word by word, each knowing its comma."""
    words: list[_Word] = []
    for token in text.upper().replace(",", " , ").split():
        if token != ",":
            words.append(_Word(token))
        elif words:
            words[-1] = _Word(words[-1].text, comma=True)
    return words


def _without_unit(words: list[_Word]) -> list[_Word]:
    """The unit comes off: "Unit 5, 212 Bondi Rd" and "5/212 Bondi Rd" are number 212."""
    if len(words) > 2 and words[0].text in _UNIT_WORDS and re.fullmatch(r"\w+/?", words[1].text):
        words = words[2:]
    if words and (slash := re.match(r"\w+/", words[0].text)):
        parent = words[0].text[slash.end() :]
        words = [_Word(parent, words[0].comma), *words[1:]] if parent else words[1:]
    return words


def _split_numbers(words: Sequence[_Word]) -> tuple[list[str], list[_Word]]:
    """Consume the leading house-number tokens.

    A multi-lot parent is registered as a list -- "134, 136, 136A, 138
    SHOWGROUND ROAD" -- so there may be several, mixed with ranges. Never
    swallow the whole string: a street name can begin with a number ("7 Hills
    Road"), so at least one token is left for the street.
    """
    numbers: list[str] = []
    index = 0
    while index < len(words) and _NUMBER.fullmatch(words[index].text):
        numbers.append(words[index].text)
        index += 1
    if index >= len(words):
        return numbers[:1], list(words[1:])
    return numbers, list(words[index:])


def _without_trailers(rest: list[_Word]) -> list[_Word]:
    """The state, the country and the postcode, off the end and nowhere else.

    Taken out wherever they stood, "NSW", "AUSTRALIA" and any four digits
    cost 12 Australia Street its name -- it was then looked up as number 12
    of every street in Newtown, and found on more than thirty of them -- and
    1408 Pacific Highway its number. They are only ever written after the
    suburb, so that is the only place they are looked for, and the word left
    for the street is never one of them.
    """
    while len(rest) > 1 and (rest[-1].text in _TRAILERS or _POSTCODE.fullmatch(rest[-1].text)):
        rest = rest[:-1]
    return rest


def expand_numbers(numbers: list[str]) -> list[str]:
    """``212-218`` becomes 212, 214, 216, 218 and the range itself."""
    out: list[str] = []
    for token in numbers:
        match = _RANGE.match(token)
        if match:
            a, b = int(match.group(1)), int(match.group(2))
            step = 2 if (b - a) % 2 == 0 else 1
            out.extend(str(n) for n in range(min(a, b), max(a, b) + 1, step))
        out.append(token)
    return list(dict.fromkeys(out))


def _is_type(word: str) -> bool:
    return word in TYPE_WORDS or word.lower() in STREET_TYPES


def _type_positions(words: Sequence[str], *, saints: bool) -> list[int]:
    """Where in the words a street type stands, abbreviated or in full.

    Never first: a street has a name before its type, so the St of St Georges
    Road and the Avenue of Avenue Road are names. And a street has one type,
    so an "ST" after it is a saint in the suburb -- PACIFIC HIGHWAY ST
    LEONARDS, ANZAC STREET NORTH ST MARYS, ST GEORGES ROAD ST GEORGES BASIN.

    ``saints`` is the other reading: no "ST" with a word after it is a type.
    AUBER GLEN ST CLAIR has no type this parser knows before its "ST", and
    reads as Auber Glen Street in a suburb called Clair unless somebody tries
    it the other way.
    """
    found: list[int] = []
    for i, word in enumerate(words):
        if i == 0 or not _is_type(word):
            continue
        if word == "ST" and (found or (saints and i + 1 < len(words))):
            continue
        found.append(i)
    return found


def _street_and_locality(rest: Sequence[_Word], *, saints: bool = False) -> tuple[str, str]:
    """The street as the register spells it, and the suburb as it was typed.

    An abbreviation is spelled out only where a street type stands
    (``_type_positions``). Spelled out wherever it was found, "St" made ST
    LEONARDS into STREET LEONARDS, which the register has never heard of, and
    no address in St Leonards, St Ives, St Peters or St Marys could be found
    at all -- not even by pasting the register's own line back in.

    A comma after the street is taken at its word: what is before it is the
    street, what is after it the suburb. Without one the street ends at the
    last type, as it always has.
    """
    comma = next((i for i, word in enumerate(rest[:-1]) if word.comma), None)
    if comma is not None:
        street = [word.text for word in rest[: comma + 1]]
        locality = [word.text for word in rest[comma + 1 :]]
        types = _type_positions(street, saints=saints)
    else:
        street = [word.text for word in rest]
        types = _type_positions(street, saints=saints)
        end = types[-1] + 1 if types else len(street)
        street, locality = street[:end], street[end:]
    for i in types:
        street[i] = STREET_TYPES.get(street[i].lower(), street[i])
    return " ".join(street), " ".join(locality)


def _read(text: str) -> _Read:
    numbers, rest = _split_numbers(_without_unit(_words(text)))
    rest = _without_trailers(rest)
    if not numbers or not rest:
        raise ValueError(f'Cannot parse address: "{text}" -- use e.g. "212 Bondi Rd, Bondi NSW"')
    reading = _street_and_locality(rest)
    other = _street_and_locality(rest, saints=True)
    return _Read(tuple(numbers), *reading, other if other != reading else None)


def parse_address(text: str) -> ParsedAddress:
    """``5/212 Bondi Rd, Bondi NSW 2026`` -> numbers ``212``, street ``BONDI
    ROAD``, locality ``BONDI``."""
    read = _read(text)
    return ParsedAddress(tuple(expand_numbers(list(read.numbers))), read.street, read.locality)


def _covers_part(part: str, want: str) -> bool:
    if part == want:
        return True
    if re.sub(r"[A-Z]$", "", part) == want:
        return True
    match = _RANGE.match(part)
    if not match:
        return False
    n, a, b = int(want), int(match.group(1)), int(match.group(2))
    if n < min(a, b) or n > max(a, b):
        return False
    # Ranges are parity-sided: 211-215 must not cover 212.
    return not (a % 2 == b % 2 and n % 2 != a % 2)


def covers(house_number: str, want: str) -> bool:
    """Whether this register entry's number covers the number asked for.

    The field itself may be a list -- "134, 136, 136A, 138" -- so any one
    part covering the wanted number is a match. A unit ("3/134") never is.
    """
    if "/" in house_number:
        return False
    if not want.isdigit():
        return house_number == want
    return any(_covers_part(part, want) for part in re.split(r"[,\s]+", house_number) if part)


def _sql(s: str) -> str:
    return s.replace("'", "''")


@dataclass(frozen=True)
class _Candidate:
    address: str
    house_number: str
    lon: float
    lat: float
    created_ms: float | None = None

    @property
    def key(self) -> tuple[str, float, float]:
        """The address and where it is, to a tenth of a metre. Keyed by the
        address alone, a second point for the same address replaced the
        first, and which one survived was the server's order."""
        return (self.address, round(self.lon, 6), round(self.lat, 6))


def registered(created_ms: float | None) -> str:
    """``July 2019`` from the register's creation time, in milliseconds."""
    if created_ms is None:
        return ""
    return f"{dt.datetime.fromtimestamp(created_ms / 1000.0, dt.UTC):%B %Y}"


def _candidates(where: str, cap: int = 200) -> list[_Candidate]:
    collection = query_where(ADDRESS_POINT, where, "address,housenumber,createdate", cap)
    found: list[_Candidate] = []
    for feature in collection["features"]:
        geometry = feature.get("geometry")
        if not geometry:
            continue
        created = feature["properties"].get("createdate")
        found.append(
            _Candidate(
                address=str(feature["properties"].get("address") or ""),
                house_number=str(feature["properties"].get("housenumber") or ""),
                lon=float(geometry["coordinates"][0]),
                lat=float(geometry["coordinates"][1]),
                created_ms=float(created) if isinstance(created, (int, float)) else None,
            )
        )
    return found


def _anchors(number: str) -> list[str]:
    """A bare ``1%`` matches a third of the register; anchor short numbers."""
    return [f"{number}%"] if len(number) >= 3 else [f"{number} %", f"{number}-%"]


def _named(address: str, house_number: str = "") -> str:
    """A register address without its numbers: ``KING STREET NEWTOWN``.

    The register's own number field comes off first, whatever it looks like,
    and then anything else that reads as a number, the way the typed address
    was read.
    """
    address = " ".join(address.split())
    number = " ".join(house_number.split())
    if number and address.startswith(f"{number} "):
        address = address[len(number) + 1 :]
    lead = _LEADING_NUMBERS.match(address)
    return address[lead.end() :] if lead else address


def _after_street(address: str, street: str, house_number: str = "") -> str | None:
    """What a register address says after this street -- its suburb -- or
    ``None`` when it is on another street. The street has to begin where the
    numbers end and stop at the end of a word: KING STREET is not VIKING
    STREET or OLD KING STREET, and a street typed as KING is not KINGSTON
    ROAD."""
    named = _named(address, house_number)
    if named == street:
        return ""
    return named[len(street) + 1 :] if named.startswith(f"{street} ") else None


def _names(after: str, locality: str) -> bool:
    """Whether what follows the street names this suburb, in whole words:
    BONDI BEACH names Bondi, and SYDNEY does not name Liverpool for being
    on Liverpool Street."""
    return f" {locality} " in f" {after} "


def _exact_lookups(numbers: Sequence[str]) -> list[str]:
    """The numbers to ask for one by one: the first ``EXACT_LOOKUPS``, and a
    range as it was typed whatever its length, since the register may hold
    exactly that."""
    if len(numbers) <= EXACT_LOOKUPS:
        return list(numbers)
    first = set(numbers[:EXACT_LOOKUPS])
    return [n for n in numbers if n in first or "-" in n]


def _tail(street: str, locality: str) -> str:
    return f"{street} {locality}" if locality else street


def geocode(text: str) -> Geocode:
    read = _read(text)
    parsed = ParsedAddress(tuple(expand_numbers(list(read.numbers))), read.street, read.locality)
    tail = _tail(parsed.street, parsed.locality)
    found: dict[tuple[str, float, float], _Candidate] = {}
    wanted = [n for n in parsed.numbers if "-" not in n]

    def outstanding() -> list[str]:
        return [n for n in wanted if not any(covers(c.house_number, n) for c in found.values())]

    def look(tail: str) -> None:
        def on(candidate: _Candidate) -> bool:
            return _named(candidate.address, candidate.house_number) == tail

        # Stage A: exact matches, the fast path.
        for number in _exact_lookups(parsed.numbers):
            for candidate in _candidates(f"address = '{_sql(f'{number} {tail}')}'", 5):
                found[candidate.key] = candidate

        # Stage B: ranged parents and suffixed numbers whose address starts
        # with the wanted number. One query per number, never an OR. A number
        # a range found earlier already covers is not asked again: "91-107
        # Riley St" is filed as 91-93, 95-97 and 99-107, so three numbers find
        # all nine, and the eight a lookup may ask reach further along a long
        # range.
        #
        # The pattern only says how an address starts and how it ends, so
        # what comes back is read again: 12 Australia Street, Newtown once
        # came back as number 12 of thirty other streets, and "ends in KING
        # STREET NEWTOWN" is true of Viking Street. The street and suburb
        # must be the ones asked for.
        asked = 0
        for number in wanted:
            if asked >= 8:
                break
            if number not in outstanding():
                continue
            asked += 1
            for anchor in _anchors(number):
                pool = _candidates(
                    f"address LIKE '{_sql(anchor)}' AND address LIKE '%{_sql(tail)}'"
                    " AND housenumber NOT LIKE '%/%'",
                    60,
                )
                for candidate in pool:
                    if on(candidate) and covers(candidate.house_number, number):
                        found[candidate.key] = candidate

    look(tail)

    # The other reading of "St", before the slow scan and only when the
    # first found nothing. It is also what makes the register's own line find
    # itself when read back in: 1 AUBER GLEN ST CLAIR.
    if not found and read.other is not None:
        look(_tail(*read.other))

    # Stage B2, unindexed: a number inside a range starts with a different
    # number -- 214 lives in "212-218" -- and only a scan finds it.
    if not found:
        pool = _candidates(f"address LIKE '%{_sql(tail)}' AND housenumber NOT LIKE '%/%'", 800)
        pool = [c for c in pool if _named(c.address, c.house_number) == tail]
        for number in wanted:
            for candidate in pool:
                if covers(candidate.house_number, number):
                    found[candidate.key] = candidate

    # Stage C: drop the locality, but only accept candidates that still name
    # it, in whole words and after the street: BONDI BEACH for Bondi, not
    # the Bondi of BONDI ROAD. A candidate on another street -- the pattern
    # is "contains", so KINGSTON ROAD for King -- is not a candidate at all,
    # and is not offered as the same number elsewhere either.
    if not found and parsed.locality:
        matching: list[tuple[_Candidate, str]] = []
        for number in wanted[:8]:
            for anchor in _anchors(number):
                pool = _candidates(
                    f"address LIKE '{_sql(anchor)}' AND address LIKE '%{_sql(parsed.street)}%'"
                    " AND housenumber NOT LIKE '%/%'",
                    60,
                )
                for candidate in pool:
                    after = _after_street(candidate.address, parsed.street, candidate.house_number)
                    if after is not None and covers(candidate.house_number, number):
                        matching.append((candidate, after))
        for candidate, after in matching:
            if _names(after, parsed.locality):
                found[candidate.key] = candidate
        if not found and matching:
            near = list(dict.fromkeys(c.address for c, _ in matching))[:5]
            raise ValueError(
                f'Address not found in {parsed.locality}: "{text}". '
                f"Same street number elsewhere in NSW: {'; '.join(near)}."
            )

    if not found:
        hint = ""
        try:
            collection = query_where(
                ADDRESS_POINT,
                f"address LIKE '%{_sql(parsed.street)}%' AND housenumber NOT LIKE '%/%'",
                "address",
                400,
            )
            want = int(re.match(r"\d+", parsed.numbers[0]).group(0))  # type: ignore[union-attr]

            def on_this_street(address: str) -> bool:
                # The same reading as the lookup's: "nearby on this street"
                # is not the place to offer Viking Street for King Street.
                after = _after_street(address, parsed.street)
                return after is not None and (not parsed.locality or _names(after, parsed.locality))

            near = sorted(
                {
                    address
                    for f in collection["features"]
                    if (address := str(f["properties"].get("address") or ""))
                    and on_this_street(address)
                },
                key=lambda a: (
                    abs(int(re.match(r"\d+", a).group(0)) - want)  # type: ignore[union-attr]
                    if re.match(r"\d+", a)
                    else 10**9
                ),
            )[:4]
            if near:
                hint = f" Nearby on this street: {'; '.join(near)}."
        except Exception:
            pass
        raise ValueError(f'Address not found: "{text}".{hint}')

    points = tuple(lonlat_to_mercator(c.lon, c.lat) for c in found.values())
    centre = (
        sum(p[0] for p in points) / len(points),
        sum(p[1] for p in points) / len(points),
    )
    places = tuple(
        Place(c.address, point, registered(c.created_ms))
        for c, point in zip(found.values(), points, strict=True)
    )
    return Geocode(
        points=points,
        centre=centre,
        matched=tuple(dict.fromkeys(c.address for c in found.values())),
        query=text,
        places=places,
    )


def site_address_of(matched: Sequence[str]) -> str | None:
    """The site's address as a sheet names it.

    One address is itself. Several on one street, an amalgamation, are their
    numbers in street order before the street they share -- "91-93, 95-97,
    99-107, 109 RILEY STREET DARLINGHURST" -- not whichever the register
    returned first; on different streets, each in full. ``None`` when nothing
    matched.
    """
    every = list(dict.fromkeys(a for a in matched if a))
    if len(every) <= 1:
        return every[0] if every else None

    def split(address: str) -> tuple[list[str], str]:
        # The register writes a list with commas ("134, 136, 136A, 138 ..."),
        # so a number is the last of its list where no comma follows: "7 7
        # HILLS ROAD" is number 7 of 7 Hills Road, not numbers 7 and 7.
        tokens = address.split(" ")
        i = 0
        while i < len(tokens) - 1 and tokens[i].endswith(",") and _NUMBER.fullmatch(tokens[i][:-1]):
            i += 1
        if i < len(tokens) - 1 and _NUMBER.fullmatch(tokens[i]):
            i += 1
        return [t.rstrip(",") for t in tokens[:i]], " ".join(tokens[i:])

    def first(address: str) -> int:
        lead = re.match(r"\d+", address)
        return int(lead.group(0)) if lead else 0

    parts = sorted(
        (split(a) for a in every), key=lambda p: (first(p[0][0]) if p[0] else 0, ",".join(p[0]))
    )
    if all(numbers and rest == parts[0][1] for numbers, rest in parts):
        numbers = list(dict.fromkeys(n for ns, _ in parts for n in ns))
        return f"{', '.join(numbers)} {parts[0][1]}"
    return "; ".join(sorted(every, key=first))


def suggest(text: str, limit: int = 8) -> list[str]:
    """Type-ahead: official address strings for a partial input."""
    raw = re.sub(r"\s+", " ", text.upper().replace(",", " ")).strip()
    if len(raw) < 4:
        return []
    try:
        read = _read(text)
    except ValueError:
        return []
    number, street, locality = read.numbers[0], read.street, read.locality
    first = re.match(r"^(\d+)", number)
    leading = first.group(1) if first else number

    anchors = list(
        dict.fromkeys(_anchors(number) if number == leading else [f"{number}%", *_anchors(leading)])
    )

    def on(street: str) -> list[str]:
        def ask(anchor: str) -> list[str]:
            try:
                collection = query_where(
                    ADDRESS_POINT,
                    f"address LIKE '{_sql(anchor)}' AND address LIKE '%{_sql(street)}%'"
                    " AND housenumber NOT LIKE '%/%'",
                    "address,housenumber",
                    60,
                )
            except Exception:
                return []
            return [
                str(f["properties"]["address"])
                for f in collection["features"]
                if f["properties"].get("address")
                and covers(str(f["properties"].get("housenumber") or ""), leading)
            ]

        with ThreadPoolExecutor(max_workers=max(1, len(anchors))) as pool:
            answers = list(pool.map(ask, anchors))
        return list(dict.fromkeys(a for answer in answers for a in answer))

    found = on(street)
    if not found and read.other is not None:
        # The other reading of "St", as ``geocode`` tries it.
        street, locality = read.other
        found = on(street)

    def street_of(address: str) -> str:
        return re.sub(r"^\S+\s+", "", address)

    def score(address: str) -> tuple[int, int, str]:
        return (
            (0 if street_of(address).startswith(street) else 2)
            + (0 if locality and address.endswith(locality) else 1),
            len(address),
            address,
        )

    return sorted(found, key=score)[:limit]
