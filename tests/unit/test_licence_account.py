"""A customer's account on the licence service (D250): signing up and
confirming the address, signing in with a password, setting a forgotten one
again, and seeing and changing their own licences and nobody else's."""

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
ME = "office@practice.example"
PASSWORD = "correct horse battery"
#: What every cookie the service sets must say.
SAFE = ("Secure", "HttpOnly", "SameSite=Strict", "Path=/", "__Host-")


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
            defer=lambda work: work(),
        )
        self.address = "203.0.113.7"
        self.cookies: dict[str, str] = {}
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
        environ["HTTP_FLY_CLIENT_IP"] = self.address
        if origin is not None:
            environ["HTTP_ORIGIN"] = origin
        if self.cookies:
            environ["HTTP_COOKIE"] = "; ".join(f"{n}={v}" for n, v in self.cookies.items())
        said: list[tuple[str, list[tuple[str, str]]]] = []
        answer = b"".join(
            self.service(environ, lambda status, headers: said.append((status, headers)))
        )
        status, headers = said[0]
        self.headers = dict(headers)
        for name, value in headers:
            if name == "Set-Cookie":
                cookie, _, kept = value.split(";")[0].partition("=")
                assert all(part in value for part in SAFE), value
                if kept:
                    self.cookies[cookie] = kept
                else:
                    self.cookies.pop(cookie, None)
        return int(status.split()[0]), json.loads(answer) if answer else None

    def issue(self, **order: Any) -> Licence:
        order.setdefault("email", "office@practice.example")
        order.setdefault("holder", "Example Architects")
        order.setdefault("online", True)
        return self.service.issue(licence_issue.Order(**order))

    def mail(self, kind: str = "plain") -> str:
        body = self.sent[-1].get_body((kind,))
        assert body is not None
        return str(body.get_content())

    def link(self, purpose: str) -> str:
        found = re.search(rf"#{purpose}=([A-Za-z0-9_-]+)", self.mail())
        assert found is not None, self.mail()
        return found[1]

    def sign_up(self, email: str = ME, password: str = PASSWORD, **more: str) -> tuple[int, Any]:
        typed = {"name": "Amy Example", "company": "Example Architects", **more}
        return self("POST", "/v1/account/signup", typed | {"email": email, "password": password})

    def join(self, email: str = ME, password: str = PASSWORD, **more: str) -> None:
        """Sign up and confirm, in this browser: signed in at the end."""
        assert self.sign_up(email, password, **more)[0] == 200
        assert self("POST", "/v1/account/confirm", {"token": self.link("confirm")}) == (
            200,
            {"confirmed": True},
        )

    def sign_in(self, email: str = ME, password: str = PASSWORD) -> tuple[int, Any]:
        return self("POST", "/v1/account/signin", {"email": email, "password": password})

    def forget_cookies(self) -> None:
        self.cookies.clear()


@pytest.fixture
def customer(tmp_path: Path) -> Customer:
    return Customer(tmp_path)


# -- signing up -------------------------------------------------------------------------


def test_signing_up_mails_a_link_and_there_is_no_account_until_it_is_opened(
    customer: Customer,
) -> None:
    status, answer = customer.sign_up(" Office@Practice.Example ")
    assert status == 200 and answer["sent"]
    [mail] = customer.sent
    assert mail["To"] == "Office@Practice.Example"
    assert f"{SITE}/account#confirm=" in customer.mail("plain")
    assert f"{SITE}/account#confirm=" in customer.mail("html")
    assert customer.service.store.account(ME) is None
    assert customer.sign_in()[0] == 401
    token = customer.link("confirm")
    assert customer("POST", "/v1/account/confirm", {"token": token}) == (200, {"confirmed": True})
    made = customer.service.store.account(ME)
    assert made is not None
    assert (made.name, made.company) == ("Amy Example", "Example Architects")
    assert customer("GET", "/v1/account")[0] == 200
    # Used once, it is used up.
    assert customer("POST", "/v1/account/confirm", {"token": token})[0] == 410


def test_a_password_is_kept_only_as_a_salted_hash(customer: Customer) -> None:
    customer.join()
    made = customer.service.store.account(ME)
    assert made is not None and made.password.startswith("scrypt$32768$8$3$")
    assert account.password_matches(PASSWORD, made.password)
    assert not account.password_matches(PASSWORD + "x", made.password)
    assert account.hash_password(PASSWORD) != account.hash_password(PASSWORD)
    session = customer.cookies[account.COOKIE]
    path = customer.service.settings.database
    customer.service.store.close()
    data = path.read_bytes()
    assert PASSWORD.encode() not in data
    assert session.encode() not in data


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ({"password": "short"}, "at least 10"),
        ({"password": "aaaaaaaaaaaa"}, "too easy"),
        ({"password": ME}, "too easy"),
        ({"email": "not-an-address"}, "not an email"),
        ({"name": "  "}, "your name"),
        ({"company": ""}, "company"),
        ({"phone": "call me"}, "phone"),
    ],
)
def test_what_is_typed_on_signing_up_is_checked(
    customer: Customer, typed: dict[str, str], said: str
) -> None:
    whole = {"name": "Amy", "company": "Example", "email": ME, "password": PASSWORD} | typed
    status, answer = customer("POST", "/v1/account/signup", whole)
    assert status == 400 and said in answer["error"]
    assert customer.sent == []


def test_a_link_opened_in_another_browser_asks_for_the_password(customer: Customer) -> None:
    """Somebody who signs up with a stranger's address knows the password but
    never gets the link; the stranger gets the link but not the password."""
    customer.sign_up()
    token = customer.link("confirm")
    customer.forget_cookies()
    assert customer("POST", "/v1/account/confirm", {"token": token}) == (
        200,
        {"confirmed": False, "password_needed": True},
    )
    assert customer.service.store.account(ME) is None
    assert (
        customer("POST", "/v1/account/confirm", {"token": token, "password": "a guess!!!!"})[0]
        == 401
    )
    assert customer.service.store.account(ME) is None
    assert customer("POST", "/v1/account/confirm", {"token": token, "password": PASSWORD}) == (
        200,
        {"confirmed": True},
    )


def test_each_link_carries_what_its_own_sign_up_typed(customer: Customer) -> None:
    """A later sign-up with the same address does not change what an earlier
    link makes."""
    customer.sign_up(password=PASSWORD)
    mine = customer.link("confirm")
    cookies = dict(customer.cookies)
    customer.forget_cookies()
    customer.sign_up(password="somebody else's pass")
    customer.cookies = cookies
    assert customer("POST", "/v1/account/confirm", {"token": mine})[0] == 200
    customer.forget_cookies()
    assert customer.sign_in(password="somebody else's pass")[0] == 401
    assert customer.sign_in(password=PASSWORD)[0] == 200
    # And the other link is no use once the account is there.
    assert (
        customer(
            "POST",
            "/v1/account/confirm",
            {"token": customer.link("confirm"), "password": "somebody else's pass"},
        )[0]
        == 410
    )


def test_signing_up_again_says_the_same_and_changes_nothing(customer: Customer) -> None:
    first = customer.sign_up()
    customer("POST", "/v1/account/confirm", {"token": customer.link("confirm")})
    customer.forget_cookies()
    again = customer.sign_up(password="another password")
    assert again == first
    assert "already has one" in customer.mail()
    assert "#confirm=" not in customer.mail()
    assert customer.sign_in(password="another password")[0] == 401
    assert customer.sign_in()[0] == 200


def test_a_link_runs_out(customer: Customer) -> None:
    customer.sign_up()
    customer.now[0] += dt.timedelta(minutes=account.LINK_MINUTES + 1)
    assert customer("POST", "/v1/account/confirm", {"token": customer.link("confirm")})[0] == 410


# -- signing in -------------------------------------------------------------------------


def test_signing_in_takes_the_address_and_the_password(customer: Customer) -> None:
    customer.join()
    customer.forget_cookies()
    assert customer("GET", "/v1/account") == (401, {"error": "Not signed in."})
    wrong = customer.sign_in(password="not the password")
    nobody = customer.sign_in(email="nobody@else.example")
    assert wrong == nobody == (401, {"error": account.WRONG})
    assert customer.sign_in(email="OFFICE@practice.example") == (200, {"signed_in": True})
    assert customer("GET", "/v1/account")[0] == 200


def test_wrong_passwords_for_an_address_are_counted(customer: Customer) -> None:
    customer.join()
    customer.forget_cookies()
    for _ in range(account.WRONG_PASSWORDS):
        assert customer.sign_in(password="not the password")[0] == 401
    assert customer.sign_in()[0] == 429
    customer.now[0] += dt.timedelta(hours=1, seconds=1)
    assert customer.sign_in()[0] == 200


def test_one_connection_may_try_only_so_often(customer: Customer) -> None:
    for n in range(account.SIGN_INS_PER_CONNECTION):
        assert customer.sign_in(email=f"a{n}@else.example")[0] == 401
    assert customer.sign_in()[0] == 429
    customer.address = "198.51.100.9"
    assert customer.sign_in()[0] == 401


def test_mail_is_limited_by_address_and_by_connection(customer: Customer) -> None:
    for _ in range(account.LINKS_PER_EMAIL + 2):
        assert customer.sign_up()[0] == 200
    assert len(customer.sent) == account.LINKS_PER_EMAIL
    for n in range(account.LINKS_PER_CONNECTION - account.LINKS_PER_EMAIL - 2):
        assert customer.sign_up(email=f"a{n}@else.example")[0] == 200
    status, answer = customer.sign_up(email="one@more.example")
    assert status == 429 and "Too many" in answer["error"]
    customer.address = "198.51.100.9"
    assert customer.sign_up(email="one@more.example")[0] == 200


def test_mail_goes_out_after_the_answer(tmp_path: Path) -> None:
    """So that how long the answer takes does not say whether the address
    is known."""
    customer = Customer(tmp_path)
    waiting: list[Any] = []
    customer.service._defer = waiting.append
    assert customer.sign_up()[0] == 200
    assert customer.sent == [] and len(waiting) == 1
    waiting[0]()
    assert len(customer.sent) == 1


def test_only_the_sites_own_page_may_post(customer: Customer) -> None:
    for origin in (None, "https://evil.example", "https://licence.loriini.app"):
        status, _said = customer(
            "POST", "/v1/account/signin", {"email": ME, "password": PASSWORD}, origin=origin
        )
        assert status == 403
    # And only the site is told it may read the answers.
    customer("GET", "/v1/account", origin="https://evil.example")
    assert "Access-Control-Allow-Origin" not in customer.headers
    customer("GET", "/v1/account")
    assert customer.headers["Access-Control-Allow-Origin"] == SITE
    assert customer.headers["Access-Control-Allow-Credentials"] == "true"
    assert customer.headers["X-Content-Type-Options"] == "nosniff"


# -- a forgotten password ---------------------------------------------------------------


def test_a_forgotten_password_is_set_again_through_a_link(customer: Customer) -> None:
    customer.join()
    old = dict(customer.cookies)
    customer.forget_cookies()
    known = customer("POST", "/v1/account/forgot", {"email": ME})
    sent = len(customer.sent)
    unknown = customer("POST", "/v1/account/forgot", {"email": "nobody@else.example"})
    assert known == unknown and len(customer.sent) == sent
    token = customer.link("reset")
    assert customer("POST", "/v1/account/reset", {"token": token, "password": "short"})[0] == 400
    assert customer(
        "POST", "/v1/account/reset", {"token": token, "password": "a brand new password"}
    ) == (200, {"signed_in": True})
    assert (
        customer("POST", "/v1/account/reset", {"token": token, "password": "yet another one"})[0]
        == 410
    )
    # Signed in here; every older session is ended; the old password is gone.
    assert customer("GET", "/v1/account")[0] == 200
    customer.cookies = old
    assert customer("GET", "/v1/account")[0] == 401
    customer.forget_cookies()
    assert customer.sign_in()[0] == 401
    assert customer.sign_in(password="a brand new password")[0] == 200


def test_a_link_for_one_thing_does_not_do_another(customer: Customer) -> None:
    customer.sign_up()
    confirm = customer.link("confirm")
    assert (
        customer(
            "POST", "/v1/account/reset", {"token": confirm, "password": "a brand new password"}
        )[0]
        == 410
    )
    customer("POST", "/v1/account/confirm", {"token": confirm})
    customer("POST", "/v1/account/forgot", {"email": ME})
    assert customer("POST", "/v1/account/confirm", {"token": customer.link("reset")})[0] == 410


def test_a_licence_holder_with_no_account_is_told_how_to_make_one(customer: Customer) -> None:
    customer.issue()
    customer("POST", "/v1/account/forgot", {"email": ME})
    assert "no account yet" in customer.mail()
    assert f"{SITE}/account#signup" in customer.mail()


# -- signed in --------------------------------------------------------------------------


def test_signed_in_a_customer_sees_their_licences_and_no_one_elses(customer: Customer) -> None:
    mine = customer.issue(seats=3, paid_to=dt.date(2027, 6, 30))
    customer.issue(email="other@firm.example", holder="Other Firm")
    customer.service.store.seen(mine.serial, HERE.hex(), "amy on PC-1", "1.4.0", TODAY)
    customer.join(phone="+61 400 123 456")
    status, answer = customer("GET", "/v1/account")
    assert status == 200
    assert (answer["email"], answer["name"], answer["company"], answer["phone"]) == (
        ME,
        "Amy Example",
        "Example Architects",
        "+61400123456",
    )
    [licence] = answer["licences"]
    assert licence["number"] == mine.number
    assert (licence["seats"], licence["in_use"]) == (3, 1)
    assert licence["computers"][0]["name"] == "amy on PC-1"
    assert licence["state"] == "active"
    assert "30 June 2027" in licence["said"]
    # The key is not in what the page loads: it is asked for when shown.
    assert "key" not in licence
    assert mine.key not in json.dumps(answer)
    assert customer("POST", "/v1/account/key", {"number": mine.number}) == (200, {"key": mine.key})


def test_a_customer_frees_a_seat_and_has_the_key_sent_again(customer: Customer) -> None:
    mine = customer.issue(seats=2)
    other = customer.issue(email="other@firm.example")
    customer.service.store.seen(mine.serial, HERE.hex(), "PC-1", "1.4.0", TODAY)
    customer.service.store.seen(other.serial, HERE.hex(), "PC-9", "1.4.0", TODAY)
    customer.join()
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
    assert customer.sent[before]["To"] == ME
    assert customer("POST", "/v1/account/send", {"number": other.number})[0] == 404
    assert customer("POST", "/v1/account/key", {"number": other.number})[0] == 404
    for _ in range(account.KEY_EMAILS_PER_HOUR - 1):
        assert customer("POST", "/v1/account/send", {"number": mine.number})[0] == 200
    assert customer("POST", "/v1/account/send", {"number": mine.number})[0] == 429


def test_the_profile_and_the_password_can_be_changed(customer: Customer) -> None:
    customer.join()
    other = dict(customer.cookies)
    assert customer(
        "POST",
        "/v1/account/profile",
        {"name": " Amy  B ", "company": "New Co", "phone": "0400 123 456"},
    ) == (200, {"name": "Amy B", "company": "New Co", "phone": "0400123456"})
    assert customer("POST", "/v1/account/profile", {"name": "", "company": "New Co"})[0] == 400
    assert (
        customer(
            "POST",
            "/v1/account/password",
            {"current": "wrong one here", "password": "a new password!"},
        )[0]
        == 401
    )
    assert customer(
        "POST", "/v1/account/password", {"current": PASSWORD, "password": "a new password!"}
    ) == (200, {"changed": True})
    assert customer("GET", "/v1/account")[1]["company"] == "New Co"
    customer.cookies = other
    assert customer("GET", "/v1/account")[0] == 401
    customer.forget_cookies()
    assert customer.sign_in(password="a new password!")[0] == 200


def test_signing_out_ends_the_session_and_everywhere_ends_them_all(customer: Customer) -> None:
    customer.join()
    first = dict(customer.cookies)
    customer.forget_cookies()
    customer.sign_in()
    second = dict(customer.cookies)
    assert customer("POST", "/v1/account/signout", {})[0] == 200
    assert customer("GET", "/v1/account")[0] == 401
    customer.cookies = dict(first)
    assert customer("GET", "/v1/account")[0] == 200
    assert customer("POST", "/v1/account/signout", {"everywhere": True})[0] == 200
    for cookies in (first, second):
        customer.cookies = dict(cookies)
        assert customer("GET", "/v1/account")[0] == 401


def test_a_session_lasts_its_days(customer: Customer) -> None:
    customer.join()
    customer.now[0] += dt.timedelta(days=account.SESSION_DAYS - 1)
    assert customer("GET", "/v1/account")[0] == 200
    customer.now[0] += dt.timedelta(days=2)
    assert customer("GET", "/v1/account")[0] == 401


# -- trying and buying ------------------------------------------------------------------


def test_an_account_with_a_phone_number_starts_its_one_trial(customer: Customer) -> None:
    customer.join()
    assert customer("GET", "/v1/account")[1]["trial"] == "phone"
    assert customer("POST", "/v1/account/trial", {})[0] == 400
    customer(
        "POST",
        "/v1/account/profile",
        {"name": "Amy", "company": "Example Architects", "phone": "+61 400 123 456"},
    )
    assert customer("GET", "/v1/account")[1]["trial"] == "yes"
    status, answer = customer("POST", "/v1/account/trial", {"seats": 99})
    assert status == 200 and answer["started"]
    [licence] = customer.service.store.licences_of(ME)
    assert licence.trial and licence.holder == "Example Architects"
    assert licence.seats == account.TRIAL_SEATS_MOST
    assert licence.paid_to == TODAY + dt.timedelta(days=13)
    assert customer.sent[-1]["To"] == ME and "trial" in customer.sent[-1].get_content()
    shown = customer("GET", "/v1/account")[1]
    assert shown["trial"] == "no" and shown["licences"][0]["state"] == "trial"
    assert customer("POST", "/v1/account/trial", {})[0] == 409


def test_a_phone_number_gets_one_trial_however_it_is_written(customer: Customer) -> None:
    customer.join(phone="+61 400 123 456")
    assert customer("POST", "/v1/account/trial", {})[0] == 200
    customer.forget_cookies()
    customer.join(email="second@practice.example", phone="0400 123 456")
    assert customer("GET", "/v1/account")[1]["trial"] == "no"
    assert customer("POST", "/v1/account/trial", {})[0] == 409
    customer.forget_cookies()
    customer.join(email="third@practice.example", phone="0400 999 888")
    assert customer("POST", "/v1/account/trial", {})[0] == 200


def test_somebody_with_a_licence_is_not_offered_a_trial(customer: Customer) -> None:
    customer.issue()
    customer.join(phone="0400 123 456")
    assert customer("GET", "/v1/account")[1]["trial"] == "no"


def test_a_licence_bought_from_the_account_carries_its_companys_name(customer: Customer) -> None:
    customer.join()
    licence = customer.service.subscribe(
        email=ME,
        holder="A Name Typed At Checkout",
        seats=2,
        paid_to=dt.date(2027, 3, 1),
        subscription="sub_1",
        customer="cus_1",
    )
    assert licence.holder == "Example Architects"
    assert customer("GET", "/v1/account")[1]["licences"][0]["number"] == licence.number


# -- the rest ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "state", "said"),
    [
        ({}, "active", "Renews"),
        ({"grace_days": 0}, "ending", "then ends"),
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
    status, _ = customer("OPTIONS", "/v1/account/signin")
    assert status == 204
    assert customer.headers["Access-Control-Allow-Methods"] == "GET, POST"


def test_settings_name_the_site() -> None:
    env = {"LORIINI_SIGNING_KEY": SEED.hex()}
    assert app.Settings.from_environment(env).site == SITE
    env["LORIINI_SITE"] = "https://staging.loriini.app"
    assert app.Settings.from_environment(env).site == "https://staging.loriini.app"
