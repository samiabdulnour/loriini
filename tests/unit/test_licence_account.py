"""A customer's account on the licence service: signing in by an emailed link,
and seeing and changing their own licences and nobody else's."""

from __future__ import annotations

import datetime as dt
import io
import json
import re
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest

from sun_study import licence_issue
from sun_study.licence_service import account, app
from sun_study.licence_service.store import Licence

SEED = bytes(range(32))
SITE = "https://loriini.app"
TODAY = dt.date(2027, 2, 1)
HERE = bytes(range(32, 48))


class Customer:
    """One browser on the site's account page, against a service in memory."""

    def __init__(self, folder: Path) -> None:
        self.sent: list[EmailMessage] = []
        self.now = [dt.datetime.combine(TODAY, dt.time(9), dt.UTC)]
        settings = app.Settings(
            seed=SEED,
            database=folder / "licences.sqlite3",
            admin_token="admin",
            smtp_host="smtp.example.com",
            sender="hi@loriini.app",
            site=SITE,
        )
        self.service = app.Service(
            settings,
            clock=lambda: self.now[0],
            send=lambda message, **_how: self.sent.append(message),
        )
        self.cookie = ""
        self.headers: dict[str, str] = {}

    def __call__(
        self, method: str, path: str, body: Any = None, *, origin: str | None = SITE
    ) -> tuple[int, Any]:
        data = b"" if body is None else json.dumps(body).encode()
        environ: dict[str, Any] = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "CONTENT_LENGTH": str(len(data)),
            "wsgi.input": io.BytesIO(data),
        }
        if origin is not None:
            environ["HTTP_ORIGIN"] = origin
        if self.cookie:
            environ["HTTP_COOKIE"] = f"other=1; {account.COOKIE}={self.cookie}"
        said: list[tuple[str, list[tuple[str, str]]]] = []
        answer = b"".join(
            self.service(environ, lambda status, headers: said.append((status, headers)))
        )
        status, headers = said[0]
        self.headers = dict(headers)
        for name, value in headers:
            if name == "Set-Cookie":
                self.cookie = value.split(";")[0].partition("=")[2]
        return int(status.split()[0]), json.loads(answer) if answer else None

    def issue(self, **order: Any) -> Licence:
        order.setdefault("email", "office@practice.example")
        order.setdefault("holder", "Example Architects")
        order.setdefault("online", True)
        return self.service.issue(licence_issue.Order(**order))

    def link(self) -> str:
        found = re.search(r"#signin=([A-Za-z0-9_-]+)", self.sent[-1].get_content())
        assert found is not None
        return found[1]

    def sign_in(self, email: str = "office@practice.example") -> None:
        assert self("POST", "/v1/account/link", {"email": email})[0] == 200
        assert self("POST", "/v1/account/session", {"token": self.link()}) == (
            200,
            {"signed_in": True},
        )


@pytest.fixture
def customer(tmp_path: Path) -> Customer:
    return Customer(tmp_path)


def test_a_link_is_mailed_to_the_licences_address_and_signs_in_once(customer: Customer) -> None:
    customer.issue(seats=3)
    status, answer = customer("POST", "/v1/account/link", {"email": " Office@Practice.Example "})
    assert status == 200 and answer["sent"]
    [mail] = customer.sent
    assert mail["To"] == "office@practice.example"
    assert f"{SITE}/account#signin=" in mail.get_content()
    token = customer.link()
    assert customer("POST", "/v1/account/session", {"token": token})[0] == 200
    cookie = customer.headers["Set-Cookie"]
    for part in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert part in cookie
    assert cookie.startswith("__Host-")
    # Used once, it is used up.
    customer.cookie = ""
    assert customer("POST", "/v1/account/session", {"token": token})[0] == 401


def test_an_address_with_no_licence_gets_the_same_answer_and_no_mail(customer: Customer) -> None:
    customer.issue()
    known = customer("POST", "/v1/account/link", {"email": "office@practice.example"})
    unknown = customer("POST", "/v1/account/link", {"email": "someone@else.example"})
    assert known == unknown
    assert len(customer.sent) == 1


def test_a_link_runs_out(customer: Customer) -> None:
    customer.issue()
    customer("POST", "/v1/account/link", {"email": "office@practice.example"})
    customer.now[0] += dt.timedelta(minutes=account.LINK_MINUTES + 1)
    assert customer("POST", "/v1/account/session", {"token": customer.link()})[0] == 401


def test_an_address_is_sent_only_a_few_links_at_a_time(customer: Customer) -> None:
    customer.issue()
    for _ in range(account.LINKS_PER_EMAIL + 2):
        customer("POST", "/v1/account/link", {"email": "office@practice.example"})
    assert len(customer.sent) == account.LINKS_PER_EMAIL
    customer.now[0] += account.LINK_WINDOW + dt.timedelta(seconds=1)
    customer("POST", "/v1/account/link", {"email": "office@practice.example"})
    assert len(customer.sent) == account.LINKS_PER_EMAIL + 1


def test_only_the_sites_own_page_may_post(customer: Customer) -> None:
    customer.issue()
    for origin in (None, "https://evil.example", "https://licence.loriini.app"):
        status, _said = customer(
            "POST", "/v1/account/link", {"email": "office@practice.example"}, origin=origin
        )
        assert status == 403
    assert customer.sent == []
    # And only the site is told it may read the answers.
    customer("GET", "/v1/account", origin="https://evil.example")
    assert "Access-Control-Allow-Origin" not in customer.headers
    customer("GET", "/v1/account")
    assert customer.headers["Access-Control-Allow-Origin"] == SITE
    assert customer.headers["Access-Control-Allow-Credentials"] == "true"


def test_signed_in_a_customer_sees_their_licences_and_no_one_elses(customer: Customer) -> None:
    mine = customer.issue(seats=3, paid_to=dt.date(2027, 6, 30))
    customer.issue(email="other@firm.example", holder="Other Firm")
    customer.service.store.seen(mine.serial, HERE.hex(), "amy on PC-1", "1.4.0", TODAY)
    assert customer("GET", "/v1/account") == (401, {"error": "Not signed in."})
    customer.sign_in()
    status, answer = customer("GET", "/v1/account")
    assert status == 200
    assert answer["email"] == "office@practice.example"
    [licence] = answer["licences"]
    assert licence["number"] == mine.number
    assert (licence["seats"], licence["in_use"]) == (3, 1)
    assert licence["computers"][0]["name"] == "amy on PC-1"
    assert licence["state"] == "active"
    assert "30 June 2027" in licence["said"]
    assert licence["key"] == mine.key


def test_a_customer_frees_a_seat_and_has_the_key_sent_again(customer: Customer) -> None:
    mine = customer.issue(seats=2)
    other = customer.issue(email="other@firm.example")
    customer.service.store.seen(mine.serial, HERE.hex(), "PC-1", "1.4.0", TODAY)
    customer.service.store.seen(other.serial, HERE.hex(), "PC-9", "1.4.0", TODAY)
    customer.sign_in()
    assert customer("POST", "/v1/account/free", {"number": mine.number, "machine": HERE.hex()}) == (
        200,
        {"freed": True},
    )
    assert customer("GET", "/v1/account")[1]["licences"][0]["in_use"] == 0
    # Not a licence of theirs, nor a computer named rather than hashed.
    assert (
        customer("POST", "/v1/account/free", {"number": other.number, "machine": HERE.hex()})[0]
        == 404
    )
    assert (
        customer("POST", "/v1/account/free", {"number": mine.number, "machine": "PC-1"})[0] == 400
    )
    assert [c.freed for c in customer.service.store.computers(other.serial)] == [None]
    before = len(customer.sent)
    assert customer("POST", "/v1/account/send", {"number": mine.number}) == (200, {"sent": True})
    assert customer.sent[before]["To"] == "office@practice.example"
    assert customer("POST", "/v1/account/send", {"number": other.number})[0] == 404


def test_signing_out_ends_the_session_and_everywhere_ends_them_all(customer: Customer) -> None:
    customer.issue()
    customer.sign_in()
    first = customer.cookie
    customer.sign_in()
    second = customer.cookie
    assert customer("POST", "/v1/account/signout", {})[0] == 200
    assert customer("GET", "/v1/account")[0] == 401
    customer.cookie = first
    assert customer("GET", "/v1/account")[0] == 200
    assert customer("POST", "/v1/account/signout", {"everywhere": True})[0] == 200
    for cookie in (first, second):
        customer.cookie = cookie
        assert customer("GET", "/v1/account")[0] == 401


def test_a_session_lasts_its_days(customer: Customer) -> None:
    customer.issue()
    customer.sign_in()
    customer.now[0] += dt.timedelta(days=account.SESSION_DAYS - 1)
    assert customer("GET", "/v1/account")[0] == 200
    customer.now[0] += dt.timedelta(days=2)
    assert customer("GET", "/v1/account")[0] == 401


def test_only_hashes_are_kept(customer: Customer) -> None:
    customer.issue()
    customer.sign_in()
    path = customer.service.settings.database
    customer.service.store.close()
    data = path.read_bytes()
    assert customer.link().encode() not in data
    assert customer.cookie.encode() not in data


@pytest.mark.parametrize(
    ("change", "state", "said"),
    [
        ({}, "active", "renews"),
        ({"grace_days": 0}, "ending", "Cancelled"),
        ({"payment_failed": TODAY}, "payment_failed", "trying the card again"),
        ({"paid_to": TODAY - dt.timedelta(days=3)}, "payment_failed", "Payment is due"),
        ({"paid_to": TODAY - dt.timedelta(days=30)}, "lapsed", "Lapsed"),
        ({"withdrawn": "Refunded."}, "withdrawn", "Refunded."),
        ({"paid_to": None}, "active", "Does not lapse"),
    ],
)
def test_where_a_licence_stands_is_said_plainly(
    customer: Customer, change: dict[str, Any], state: str, said: str
) -> None:
    licence = customer.issue(paid_to=dt.date(2027, 6, 30))
    licence = Licence(**(licence.__dict__ | {"subscription": "sub_1"} | change))
    assert account.Accounts._state(licence, TODAY)[0] == state
    assert said in account.Accounts._state(licence, TODAY)[1]


def test_the_preflight_is_answered(customer: Customer) -> None:
    status, _ = customer("OPTIONS", "/v1/account/link")
    assert status == 204
    assert customer.headers["Access-Control-Allow-Methods"] == "GET, POST"


def test_settings_name_the_site() -> None:
    env = {"LORIINI_SIGNING_KEY": SEED.hex()}
    assert app.Settings.from_environment(env).site == SITE
    env["LORIINI_SITE"] = "https://staging.loriini.app"
    assert app.Settings.from_environment(env).site == "https://staging.loriini.app"
