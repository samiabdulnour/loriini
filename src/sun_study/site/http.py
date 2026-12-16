"""Resilient HTTP for the free public services the site analysis reads.

Every upstream here -- NSW Spatial Services, ePlanning, SIX Maps, Valhalla and
the public Overpass mirrors -- sheds load without warning (503, 504) or
rate-limits (429). So everything goes through one door: retry on transient
status codes and network errors, exponential backoff with jitter, and a
ceiling so a run cannot stall forever.

Standard library, plus ``certifi``'s certificates where it is installed. A
workstation without administrator rights cannot add a package, and the
packaged executable carries whatever it was built with; ``urllib`` is in both
already, and ``certifi`` is a dependency the build carries.

Why ``certifi``: the system's own roots are not enough everywhere. On a Mac,
Python checks against ``/etc/ssl/cert.pem``, which on 17 October 2026 had no
DigiCert G5 root -- the one SIX Maps' imagery is signed under -- so every
aerial failed as "self-signed certificate in certificate chain" while a
browser opened the same address. The system's roots are kept beside them, so
a machine behind an office proxy that re-signs traffic still trusts it.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

__all__ = [
    "OVERPASS_MIRRORS",
    "FetchError",
    "fetch",
    "get_json",
    "overpass",
    "overpass_cache_dir",
]

#: Status codes worth a second try. Anything else is an answer.
TRANSIENT = frozenset({408, 425, 429, 500, 502, 503, 504, 522, 524})

USER_AGENT = "Loriini site analysis (+https://github.com/samiabdulnour)"

Log = Callable[[str], None]


class FetchError(Exception):
    """A request that failed for good: every attempt, or a definite refusal.

    ``status`` is the last HTTP status when there was one (``None`` for a
    network failure), ``body`` the start of what came with it, and
    ``retry_after`` the seconds a 429 or 503 asked for. Most callers read only
    the message; site-analyst.com's answers mean different things by their
    status (``ours``), so it keeps them.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        body: bytes = b"",
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.body = body
        self.retry_after = retry_after


def _refusal(error: urllib.error.HTTPError) -> tuple[bytes, float | None]:
    """What an error response said, and how long it asked to be left alone."""
    try:
        body = error.read(4096) or b""
    except (OSError, ValueError):
        body = b""
    try:
        wait: float | None = float(error.headers.get("Retry-After") or "")
    except (TypeError, ValueError, AttributeError):
        wait = None
    return body, wait


def _trust() -> ssl.SSLContext:
    """The system's certificate roots, and ``certifi``'s beside them."""
    context = ssl.create_default_context()
    try:
        import certifi
    except ImportError:  # pragma: no cover - a dependency, but not a fatal one
        return context
    context.load_verify_locations(certifi.where())
    return context


#: Made once: loading a few hundred roots on every request is wasted work.
TRUST = _trust()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect left as the answer it is: an ``HTTPError`` with its 3xx."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


#: An opener that follows no redirect (D236). ``urllib`` sends every header of
#: a request on to wherever a redirect points -- another host, or plain HTTP --
#: and a request carrying a credential must not go anywhere it was not sent.
_STAY = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TRUST), _NoRedirect())


def fetch(
    url: str,
    *,
    data: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    attempts: int = 5,
    timeout: float = 60.0,
    base_delay: float = 1.5,
    label: str | None = None,
    follow_redirects: bool = True,
) -> bytes:
    """GET (or POST, with ``data``) and return the body, retrying the transient.

    ``label`` names the service in the error rather than the whole URL, which
    for an ArcGIS query is several hundred characters of envelope.
    ``follow_redirects=False`` makes a redirect a refusal with its 3xx status:
    for a request whose headers carry a credential (D236).
    """
    last: Exception | None = None
    for attempt in range(attempts):
        if attempt:
            delay = min(base_delay * 2 ** (attempt - 1), 30.0) * (0.7 + random.random() * 0.6)
            time.sleep(delay)
        request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            if follow_redirects:
                opened = urllib.request.urlopen(request, timeout=timeout, context=TRUST)
            else:
                opened = _STAY.open(request, timeout=timeout)
            with opened as response:
                return bytes(response.read())
        except urllib.error.HTTPError as error:
            if error.code not in TRANSIENT:
                body, wait = _refusal(error)
                raise FetchError(
                    f"{label or url} -> HTTP {error.code}",
                    status=error.code,
                    body=body,
                    retry_after=wait,
                ) from error
            last = error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last = error
    if isinstance(last, urllib.error.HTTPError):
        body, wait = _refusal(last)
        raise FetchError(
            f"{label or url} -> {last}", status=last.code, body=body, retry_after=wait
        ) from last
    raise FetchError(f"{label or url} -> {last}") from last


def get_json(
    url: str,
    params: Mapping[str, str] | None = None,
    *,
    attempts: int = 5,
    timeout: float = 60.0,
    headers: Mapping[str, str] | None = None,
    label: str | None = None,
) -> Any:
    """GET a JSON document. An ArcGIS ``error`` object in the body is raised
    too: the service answers 200 to a bad query and puts the refusal inside."""
    full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    body = fetch(full, attempts=attempts, timeout=timeout, headers=headers, label=label or url)
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FetchError(f"{label or url} -> not JSON ({body[:60]!r})") from error
    if isinstance(data, dict) and data.get("error"):
        raise FetchError(f"{label or url} -> {json.dumps(data['error'])[:300]}")
    return data


# -- Overpass ----------------------------------------------------------------

OVERPASS_MIRRORS: tuple[str, ...] = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
    # Last: its certificate had expired when checked on 23 September 2026,
    # so every request to it failed at the handshake. Cheap to keep -- a
    # refused handshake is fast -- and it will be back when it is renewed.
    "https://overpass.osm.jp/api/interpreter",
)


#: What an Overpass server writes into ``remark`` when it stopped early. It
#: answers 200 and well-formed JSON either way, with however many elements it
#: had reached -- which is indistinguishable from a complete answer unless the
#: remark is read.
_CUT_SHORT = re.compile(r"runtime error|timed out|out of memory|timeout", re.IGNORECASE)


def cut_short(answer: dict[str, Any]) -> str | None:
    """The server's own remark when an answer stopped early, else ``None``."""
    remark = answer.get("remark")
    if isinstance(remark, str) and _CUT_SHORT.search(remark):
        return remark.strip()
    return None


def overpass_cache_dir() -> Path:
    """Where Overpass answers are kept between runs.

    Under the local application data folder rather than beside the project:
    the public Overpass network is unavailable often enough that a month-old
    answer for the same query is far better than none, and it is not part of
    any one project's output.
    """
    local = os.environ.get("LOCALAPPDATA")
    root = Path(local) if local else Path.home() / ".loriini"
    return root / "Loriini" / "cache" / "osm"


def _endpoints() -> list[str]:
    """A local Overpass first, when ``OVERPASS_LOCAL`` names one."""
    local = (os.environ.get("OVERPASS_LOCAL") or "").strip()
    return [local, *OVERPASS_MIRRORS] if local else list(OVERPASS_MIRRORS)


def overpass(
    query: str,
    *,
    rounds: int = 2,
    timeout: float = 40.0,
    cache_dir: Path | None = None,
    max_age_s: float = 30 * 24 * 3600.0,
    log: Log | None = None,
) -> dict[str, Any]:
    """Run an Overpass QL query: site-analyst.com's own Overpass first (D230),
    then every mirror per round.

    A cached answer younger than ``max_age_s`` is returned without a request.
    When every mirror fails, a stale cached answer is returned with a note;
    only with nothing cached at all does this raise.

    An answer the server cut short is not an answer. A busy Overpass stops at
    its timeout or its memory limit and still replies 200 with valid JSON --
    the elements it had got to, and a ``remark`` saying it stopped. Taken at
    face value that is a context model with half its buildings, and it used
    to be cached for a month as well, so every later run of the same address
    was short by the same buildings. It is now tried elsewhere and never
    cached; only when nothing complete can be had at all -- fresh or stale --
    is the fullest partial answer used, and said to be partial.
    """
    cache_dir = cache_dir if cache_dir is not None else overpass_cache_dir()
    digest = hashlib.sha1(query.encode("utf-8")).hexdigest()[:16]
    cache_file = cache_dir / f"{digest}.json"
    try:
        if time.time() - cache_file.stat().st_mtime < max_age_s:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            # A partial answer cached by an earlier version is not served:
            # it is the month-long gap this check exists to close.
            if isinstance(cached, dict) and cut_short(cached) is None:
                return dict(cached)
    except (OSError, json.JSONDecodeError):
        pass

    last: Exception | None = None
    partial: dict[str, Any] | None = None

    def complete(text: str, source: str) -> dict[str, Any] | None:
        """A whole answer, kept in the cache; or ``None``, with why kept in
        ``last`` and a cut-short answer kept as the fullest partial one."""
        nonlocal last, partial
        if not text.lstrip().startswith("{"):
            last = FetchError(f"{source} -> non-JSON response")
            return None
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as error:
            last = error
            return None
        if not isinstance(parsed, dict):
            last = FetchError(f"{source} -> not an Overpass answer")
            return None
        stopped = cut_short(parsed)
        if stopped is not None:
            last = FetchError(f"{source} -> cut short: {stopped}")
            count = len(parsed.get("elements") or [])
            if partial is None or count > len(partial.get("elements") or []):
                partial = parsed
            if log:
                log(f"  OSM answered only in part ({count} elements): {stopped[:120]}")
            return None
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(text, encoding="utf-8")
        except OSError:
            pass
        return dict(parsed)

    # site-analyst.com's own Overpass first (D230): all of New South Wales,
    # refreshed weekly, and nobody else's queue. Imported here, as ``ours``
    # fetches through this module.
    from sun_study.site import ours

    held = ours.overpass(query, timeout=timeout)
    if held is not None:
        answer = complete(held, "site-analyst.com")
        if answer is not None:
            return answer

    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for round_number in range(rounds):
        if round_number:
            wait = min(8.0 * round_number, 16.0)
            if log:
                log(f"  OSM busy, waiting {wait:.0f}s before retry {round_number + 1}/{rounds}")
            time.sleep(wait)
        for mirror in _endpoints():
            try:
                text = fetch(mirror, data=body, attempts=1, timeout=timeout, label=mirror).decode(
                    "utf-8", errors="replace"
                )
            except FetchError as error:
                last = error
                continue
            answer = complete(text, mirror)
            if answer is not None:
                return answer

    try:
        stale = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        stale = None
    # A cache written before answers were checked may itself be a partial
    # one; it is only better than a fresh partial answer if it is complete.
    if isinstance(stale, dict) and cut_short(stale) is None:
        if log:
            log("  OSM unavailable -- using cached data from an earlier run")
        return dict(stale)
    if partial is not None:
        if log:
            log(
                "  WARN: no complete OSM answer from any mirror; drawing from a partial "
                "one, so some of what OSM holds here is missing. Run again later."
            )
        return dict(partial)
    raise FetchError(f"Overpass unavailable on every mirror: {last}") from last
