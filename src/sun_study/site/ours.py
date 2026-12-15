"""site-analyst.com's copies: the site analysis asks our own server first (D230).

The server behind site-analyst.com keeps its own copy of every register the
sheets read -- the NSW layers, the planning controls, the City of Sydney's
contours and trees, all of New South Wales' OpenStreetMap in a local
Overpass, a Valhalla for the walking catchments, and Overture's buildings --
and refreshes them on a schedule. Every public service the site analysis
asks has bad hours; the copies do not share them, and they answer in a
fraction of the time. So a run asks the server first, and the publishers'
own services only for what it does not hold.

Who may ask
-----------
The copies are for Loriini's licensees: every request carries the computer's
licence lease (``licence_lease``) in an ``Authorization: Loriini-Lease``
header, and the server checks its signature against the same public key
Loriini does. A lease names a licence and a hashed computer and nothing about
any project. Without a granted lease in force -- no licence, a refusal, a
lapsed one -- nothing is asked and the run reads the public services as it
always did.

What a refusal means
--------------------
The server never asks a public service on Loriini's behalf. It answers, or it
says why not, and the reason decides what happens next:

- *404 with ``declined``*, or *400*: it holds no copy that can answer this
  one question (a clause its copy cannot read, a box outside its extract or
  wider than it answers, too many features, a catchment too small to trust).
  This question goes to the publisher; the next is asked of the server again.
- *503*: that kind of copy is down or not set up there (its Overpass
  rebuilding, say). That kind goes to the public services for a while.
- *401, 429, a 404 or 405 that declines nothing* (an address this server does
  not have: one older or newer than this Loriini), *anything else, or no
  answer*: the server is left alone for a while and everything goes to the
  public services.

A while is ``COOL_OFF_S``, or what a 429 asked for. A dead server therefore
costs one short timeout, not one per layer.

``LORIINI_DATA_SERVER`` names another server (a test one, or a copy run in the
office), or turns this off with ``off``.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sun_study import licence_lease, licence_online, licence_public_key
from sun_study.site.http import FetchError, fetch

__all__ = [
    "DEFAULT",
    "Holdings",
    "begin",
    "buildings",
    "buildings_release",
    "forget",
    "holdings",
    "isochrone",
    "layer",
    "overpass",
    "status_line",
]

Log = Callable[[str], None]

#: Where the copies are asked for, unless ``LORIINI_DATA_SERVER`` says otherwise.
DEFAULT = "https://site-analyst.com/api/data"

#: The variable that names another server, or ``off``.
ENV = "LORIINI_DATA_SERVER"

#: How long the server, or one kind of its copies, is left alone after it failed.
COOL_OFF_S = 600.0

#: How long what the server holds is believed before it is asked again.
HOLDINGS_TTL_S = 3600.0

#: Requests in flight at once. The server allows six per licence; a run's
#: fetches go out eight at a time, so without this the ninth would be a 429.
IN_FLIGHT = 4

#: The longest side of a box the server's buildings answer for, in degrees,
#: when it does not say (its ``limits.buildingsSide``).
BUILDINGS_MAX_DEG = 0.05

#: An Overpass box, ``(south,west,north,east)``, as the queries here write it.
_BOX = re.compile(r"\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)")

#: Seconds to wait for each kind of answer. Short: a slow server is worse
#: than none, since the public service is still to be asked afterwards.
TIMEOUT_HOLDINGS = 10.0
TIMEOUT_LAYER = 45.0
TIMEOUT_ISOCHRONE = 30.0
TIMEOUT_BUILDINGS = 60.0

_ALL = "all"

#: The clock the cool-offs are timed by; a test sets its own.
_clock: Callable[[], float] = time.monotonic
_OFF_WORDS = frozenset({"off", "0", "no", "false", "none"})
_NAME = "site-analyst.com"


@dataclass(frozen=True)
class Holdings:
    """What the server says it holds copies of."""

    layers: dict[str, tuple[str, str]]
    """A layer's address (``_key``) -> its address as the server spells it, and
    the day its copy was made."""
    overpass: bool
    isochrones: bool
    buildings: str | None
    """The Overture release it holds, or ``None``."""
    buildings_side: float = BUILDINGS_MAX_DEG
    """The widest box, in degrees, its buildings answer for."""
    overpass_side: float | None = None
    """The widest box, in degrees, its Overpass answers for; ``None`` unsaid."""

    def layer(self, url: str) -> tuple[str, str] | None:
        return self.layers.get(_key(url))

    def as_of(self) -> tuple[str, str] | None:
        """The oldest and the newest copy's day."""
        days = sorted(day for _url, day in self.layers.values() if day)
        return (days[0], days[-1]) if days else None


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.asking = threading.Lock()
        self.slots = threading.BoundedSemaphore(IN_FLIGHT)
        self.holdings: Holdings | None = None
        self.asked_at = 0.0
        self.why_not = ""
        self.lease = ""
        self.off_until: dict[str, float] = {}
        self.say: Log | None = None
        self.said = ""
        self.said_at = 0.0
        self.told: set[str] = set()
        """Layers it lists no copy of, each asked about once so it copies them."""


_state = _State()


def forget() -> None:
    """Back to knowing nothing: what it holds, and every cool-off. For tests,
    and for a window whose settings changed."""
    global _state
    _state = _State()


def base() -> str | None:
    """The server's data address, or ``None`` when turned off."""
    value = (os.environ.get(ENV) or "").strip()
    if value.lower() in _OFF_WORDS:
        return None
    return (value or DEFAULT).rstrip("/")


def _key(url: str) -> str:
    """A layer's address as compared: no query, no trailing slash, and in one
    case, since services spell paths in either (the server lowers the host)."""
    return url.strip().split("?", 1)[0].rstrip("/").lower()


def _lease() -> tuple[str, str]:
    """The lease to show, or ``""`` and why there is none."""
    public = licence_public_key.PUBLIC_KEY
    if not public:
        return "", "this build has no licence key to check a lease against"
    kept = licence_online.kept_lease()
    if kept is None:
        return "", "there is no licence lease on this computer"
    try:
        lease = licence_lease.read(kept.text, bytes.fromhex(public))
    except (licence_lease.LeaseRefusedError, ValueError):
        return "", "the licence lease on this computer is not one Loriini believes"
    if not lease.in_force(dt.date.today()):
        return "", "the licence lease on this computer is not in force"
    return kept.text.strip(), ""


def _off(kind: str) -> bool:
    now = _clock()
    return _state.off_until.get(_ALL, 0.0) > now or _state.off_until.get(kind, 0.0) > now


def _rest(kind: str, why: str, seconds: float | None = None) -> None:
    """Leave the server (``_ALL``) or one kind of copy alone for a while, and say so once."""
    wait = seconds if seconds and seconds > 0 else COOL_OFF_S
    with _state.lock:
        already = _off(kind)
        _state.off_until[kind] = _clock() + wait
        if kind == _ALL:
            _state.why_not = why
    say = _state.say
    if say and not already:
        what = "the public services" if kind == _ALL else f"the public service for {kind}"
        say(f"  {_NAME}: {why}; {what} for the next {wait / 60:.0f} min")


def _why(error: FetchError) -> str:
    status = error.status
    detail = ""
    if error.body:
        try:
            said = json.loads(error.body.decode("utf-8"))
            detail = str(said.get("error") or said.get("declined") or "")[:160]
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            detail = ""
    if status is None:
        return f"no answer ({str(error).split(' -> ', 1)[-1][:120]})"
    if status in (404, 405):
        return f"it does not answer this address (HTTP {status}): a server of another version"
    if status == 401:
        return "the licence lease was not accepted" + (f" ({detail})" if detail else "")
    if status == 429:
        return "asked too often"
    return f"HTTP {status}" + (f" ({detail})" if detail else "")


def _declined(error: FetchError) -> bool:
    """Whether a refusal says the server holds nothing for this one question."""
    try:
        said = json.loads(error.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(said, dict) and "declined" in said


def _ask(
    kind: str,
    path: str,
    *,
    lease: str,
    timeout: float,
    data: bytes | None = None,
    content_type: str | None = None,
) -> bytes | None:
    """One request to the server: its body, or ``None`` to go to the public service."""
    root = base()
    if root is None or _off(kind):
        return None
    headers = {"Authorization": f"Loriini-Lease {lease}", "Accept": "application/json"}
    if content_type:
        headers["Content-Type"] = content_type
    with _state.slots:
        try:
            return fetch(
                f"{root}{path}",
                data=data,
                headers=headers,
                attempts=1,
                timeout=timeout,
                label=_NAME,
                # The lease is for this server only: a redirect is not followed
                # with it (D236), and is an answer of the wrong kind.
                follow_redirects=False,
            )
        except FetchError as error:
            status = error.status
            if status == 400 or (status == 404 and _declined(error)):
                return None  # declined, or a question it cannot read: this one only
            if status == 503:
                _rest(kind, _why(error), error.retry_after)
            else:
                _rest(_ALL, _why(error), error.retry_after if status == 429 else None)
            return None


def _json(kind: str, body: bytes | None) -> Any:
    if body is None:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _rest(_ALL, "an answer that is not JSON")
        return None


def _read_holdings(data: Any) -> Holdings | None:
    if not isinstance(data, dict) or data.get("version") != 1:
        return None
    layers: dict[str, tuple[str, str]] = {}
    for entry in data.get("layers") or []:
        if isinstance(entry, dict) and isinstance(entry.get("url"), str):
            layers[_key(entry["url"])] = (entry["url"], str(entry.get("asOf") or ""))
    held = data.get("buildings")
    release = held.get("release") if isinstance(held, dict) else None
    said = data.get("limits")
    limits: dict[str, Any] = said if isinstance(said, dict) else {}
    return Holdings(
        layers=layers,
        overpass=bool(data.get("overpass")),
        isochrones=bool(data.get("isochrones")),
        buildings=str(release) if release else None,
        buildings_side=_degrees(limits.get("buildingsSide")) or BUILDINGS_MAX_DEG,
        overpass_side=_degrees(limits.get("overpassSide")),
    )


def _degrees(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and value > 0 else None


def holdings() -> tuple[Holdings, str] | None:
    """What the server holds and the lease to ask with, or ``None`` when it is
    not to be asked: turned off, no lease, resting, or unreachable.

    Asked once and believed for ``HOLDINGS_TTL_S``; a failure to find out --
    no lease, no answer -- is believed for ``COOL_OFF_S``, so neither the
    lease's signature nor the server is checked once per layer."""
    if base() is None or _off(_ALL):
        return None
    with _state.asking:
        held = _state.holdings
        believed = HOLDINGS_TTL_S if held is not None else COOL_OFF_S
        if _state.asked_at and _clock() - _state.asked_at < believed:
            return (held, _state.lease) if held is not None else None
        _state.asked_at = _clock()
        _state.holdings = None
        lease, why = _lease()
        _state.lease = lease
        _state.why_not = why
        if not lease:
            return None
        data = _json(_ALL, _ask(_ALL, "", lease=lease, timeout=TIMEOUT_HOLDINGS))
        found = _read_holdings(data) if data is not None else None
        if found is None:
            if not _state.why_not:
                _state.why_not = "it did not say what it holds"
            return None
        _state.holdings = found
        return found, lease


def begin(log: Log | None) -> None:
    """A run starts: say where its data will come from, and say later through
    the same log if the server stops answering mid-run.

    A site analysis is three runs in a row (context, site, summary); the line
    is said again only when it has changed, or after a cool-off."""
    _state.say = log
    if not log:
        return
    line = status_line()
    now = _clock()
    if line != _state.said or now - _state.said_at > COOL_OFF_S:
        log(line)
        _state.said, _state.said_at = line, now


def status_line() -> str:
    """One line for the run's log: where the data comes from, and why."""
    if base() is None:
        return f"data: the public services ({ENV} is off)"
    held = holdings()
    if held is None:
        why = _state.why_not or "it is resting after a failure"
        return f"data: the public services ({_NAME} not asked: {why})"
    found = held[0]
    kinds = [
        name
        for name, has in (
            ("OSM", found.overpass),
            ("walking catchments", found.isochrones),
            ("Overture buildings", found.buildings),
        )
        if has
    ]
    span = found.as_of()
    when = ""
    if span:
        first, last = (_day(day) for day in span)
        when = f", as of {first}" if first == last else f", as of {first} to {last}"
    extra = f" and {', '.join(kinds)}" if kinds else ""
    return (
        f"data: {_NAME}'s copies first ({len(found.layers)} layers{when}{extra}); "
        "the public services for anything it lacks"
    )


def _day(text: str) -> str:
    try:
        return dt.date.fromisoformat(text[:10]).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return text


# -- the four kinds of question ------------------------------------------------


def layer(layer_url: str, query: dict[str, Any]) -> dict[str, Any] | None:
    """A layer question (the server's ``LocalQuery``) answered from its copy:
    a GeoJSON feature collection, as the server writes it, or ``None``."""
    held = holdings()
    if held is None:
        return None
    found, lease = held
    named = found.layer(layer_url)
    if named is None:
        # A layer it holds no copy of is asked about once all the same: the
        # server declines in a moment and notes the layer, and its copier
        # copies it overnight. After that once, the service answers at once.
        key = _key(layer_url)
        with _state.lock:
            if key in _state.told:
                return None
            _state.told.add(key)
        named = (layer_url, "")
    body = json.dumps({"layer": named[0], "query": query}).encode("utf-8")
    data = _json(
        "layers",
        _ask(
            "layers",
            "/layer",
            lease=lease,
            timeout=TIMEOUT_LAYER,
            data=body,
            content_type="application/json",
        ),
    )
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        return None
    return data


def overpass(query: str, *, timeout: float) -> str | None:
    """An Overpass QL answer from the server's own Overpass, as text, or ``None``.

    A query the server would decline is not sent: one naming no box, or a box
    wider than it answers for."""
    held = holdings()
    if held is None or not held[0].overpass:
        return None
    try:
        boxes = [tuple(float(v) for v in box) for box in _BOX.findall(query)]
    except ValueError:
        return None
    if not boxes:
        return None
    widest = held[0].overpass_side
    if widest is not None and any(n - s > widest or e - w > widest for s, w, n, e in boxes):
        return None
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    answer = _ask(
        "OSM",
        "/overpass",
        lease=held[1],
        timeout=timeout,
        data=body,
        content_type="application/x-www-form-urlencoded",
    )
    return None if answer is None else answer.decode("utf-8", errors="replace")


def isochrone(request: dict[str, Any]) -> dict[str, Any] | None:
    """Valhalla's isochrone answer from the server's own Valhalla, or ``None``."""
    held = holdings()
    if held is None or not held[0].isochrones:
        return None
    path = f"/isochrone?json={urllib.parse.quote(json.dumps(request))}"
    data = _json(
        "walking catchments",
        _ask("walking catchments", path, lease=held[1], timeout=TIMEOUT_ISOCHRONE),
    )
    return data if isinstance(data, dict) else None


def buildings_release() -> str | None:
    """The Overture release the server would answer from, or ``None``."""
    held = holdings()
    return held[0].buildings if held is not None else None


def buildings(
    west: float, south: float, east: float, north: float
) -> tuple[str, list[list[Any]]] | None:
    """Overture's buildings in a box from the server's copy: its release, and
    ``[height, floors, geometry]`` rows as ``overture`` caches them."""
    held = holdings()
    if held is None or not held[0].buildings:
        return None
    side = held[0].buildings_side
    if east - west > side or north - south > side:
        return None
    box = {"west": west, "south": south, "east": east, "north": north}
    query = urllib.parse.urlencode({side: f"{value:.7f}" for side, value in box.items()})
    data = _json(
        "Overture buildings",
        _ask(
            "Overture buildings",
            f"/buildings?{query}",
            lease=held[1],
            timeout=TIMEOUT_BUILDINGS,
        ),
    )
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return None
    rows: list[list[Any]] = []
    try:
        for row in data["rows"]:
            geometry = json.loads(row["geojson"]) if isinstance(row["geojson"], str) else None
            if isinstance(geometry, dict):
                rows.append([row.get("height"), row.get("num_floors"), geometry])
    except (TypeError, KeyError, json.JSONDecodeError):
        return None
    return str(data.get("release") or held[0].buildings), rows
