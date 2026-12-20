"""The site sends a subscriber to Stripe's customer portal (D235), and
*Sign in* to the account page (D249).

Cancelling a subscription, or changing its card or seats, happens in Stripe's
hosted portal and nowhere else. These hold the site to pointing there: the
line under the prices, the clause in the terms, the account page, and nginx's
``/manage``, all at one and the same address, which is Stripe's own. *Sign
in* on every page is the account page, which links the portal whether or not
the licence service answers.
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


def test_sign_in_on_the_front_is_the_account_page() -> None:
    [where] = [href for href, words in links("index.html") if words == "Sign in"]
    assert where == "account.html"


def test_every_page_sends_sign_in_to_the_account_page() -> None:
    for page in pages():
        for href, words in links(page):
            if words.casefold() == "sign in":
                # The account page's own forms turn to one another with "#signin".
                ours = ("account.html", "#signin") if page == "account.html" else ("account.html",)
                assert href in ours, f"{page}: Sign in goes to {href}"


def test_the_account_page_links_the_portal_without_the_service() -> None:
    """Signed out, or with the licence service down, the page still says
    where to cancel: in its HTML, not only in what its script fills in."""
    named = [href for href, words in links("account.html") if words == "customer portal"]
    assert len(named) >= 2
    assert all(href.startswith(PORTAL) for href in named)


def test_the_prices_and_the_terms_link_the_portal_where_they_name_it() -> None:
    for page in ("price.html", "terms.html"):
        named = [href for href, words in links(page) if words == "customer portal"]
        assert named, f"{page} names the customer portal without linking it"
        assert all(href.startswith(PORTAL) for href in named)
    # The line a subscriber looks for under the prices says what the portal is for.
    text = " ".join((SITE / "price.html").read_text(encoding="utf-8").split())
    assert "Already subscribed?" in text
    assert "or cancel, in the <a" in text


def test_manage_on_our_own_domain_goes_on_to_the_portal() -> None:
    config = NGINX.read_text(encoding="utf-8")
    found = re.search(
        r"location\s+~\s+(?P<pattern>\S+)\s*\{\s*return\s+(?P<status>\d+)\s+(?P<to>\S+);\s*\}",
        config,
    )
    assert found is not None, "nginx has no redirect to the portal"
    for address in ("/manage", "/cancel", "/manage/"):
        assert re.search(found["pattern"], address), f"{address} is not redirected"
    for address in ("/account", "/managers"):
        assert not re.search(found["pattern"], address), f"{address} is redirected"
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
    assert {"account.html", "price.html", "terms.html", "default.conf"} <= where
