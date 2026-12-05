"""The site sends a subscriber to Stripe's customer portal (D200).

Cancelling a subscription, or changing its card or seats, happens in Stripe's
hosted portal and nowhere else. These hold the site to pointing there: *Sign
in* on the front, the line under the prices, the clause in the terms, and
nginx's ``/account``, all at one and the same address, which is Stripe's own.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
NGINX = ROOT / "deploy" / "site" / "default.conf"

#: Where every login link to Stripe's customer portal starts.
PORTAL = "https://billing.stripe.com/p/login/"


class _Links(HTMLParser):
    """Every link on a page: where it goes, and the words it is under."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._words: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href") or ""
            self._words = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._words.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._words).split())))
            self._href = None


def links(page: str) -> list[tuple[str, str]]:
    parser = _Links()
    parser.feed((SITE / page).read_text(encoding="utf-8"))
    return parser.links


def pages() -> list[str]:
    return sorted(path.name for path in SITE.glob("*.html"))


def test_sign_in_on_the_front_is_stripes_customer_portal() -> None:
    [where] = [href for href, words in links("index.html") if words == "Sign in"]
    assert where.startswith(PORTAL)
    assert len(where) > len(PORTAL)


def test_no_page_sends_sign_in_to_the_prices() -> None:
    for page in pages():
        for href, words in links(page):
            if words.casefold() == "sign in":
                assert href.startswith(PORTAL), f"{page}: Sign in goes to {href}"


def test_the_prices_and_the_terms_link_the_portal_where_they_name_it() -> None:
    for page in ("price.html", "terms.html"):
        named = [href for href, words in links(page) if words == "customer portal"]
        assert named, f"{page} names the customer portal without linking it"
        assert all(href.startswith(PORTAL) for href in named)
    # The line a subscriber looks for under the prices says what the portal is for.
    text = " ".join((SITE / "price.html").read_text(encoding="utf-8").split())
    assert "Already subscribed?" in text
    assert "or cancel, in the <a" in text


def test_account_on_our_own_domain_goes_on_to_the_portal() -> None:
    config = NGINX.read_text(encoding="utf-8")
    found = re.search(
        r"location\s+~\s+(?P<pattern>\S+)\s*\{\s*return\s+(?P<status>\d+)\s+(?P<to>\S+);\s*\}",
        config,
    )
    assert found is not None, "nginx has no redirect to the portal"
    for address in ("/account", "/manage", "/cancel", "/account/"):
        assert re.search(found["pattern"], address), f"{address} is not redirected"
    assert not re.search(found["pattern"], "/accounts")
    # Found, and not Moved Permanently: a browser keeps a 301 for good.
    assert found["status"] == "302"
    assert found["to"].startswith(PORTAL)


def test_every_surface_names_one_and_the_same_address() -> None:
    """A link pasted into three files and mistyped in the fourth would send
    one of them nowhere."""
    said: dict[str, set[str]] = {}
    for path in (*sorted(SITE.glob("*.html")), NGINX):
        text = path.read_text(encoding="utf-8")
        for address in re.findall(re.escape(PORTAL) + r"[A-Za-z0-9_\-]+", text):
            said.setdefault(address, set()).add(path.name)
    assert len(said) == 1, f"more than one portal address: {said}"
    [where] = said.values()
    assert {"index.html", "price.html", "terms.html", "default.conf"} <= where
