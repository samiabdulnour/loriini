"""A customer's own account: signing in by email, and what they then see.

There are no passwords. A customer types the email address their licence was
issued to, on ``loriini.app/account``, and the service mails that address a
link. The link works once, for ``LINK_MINUTES``, and opening it gives the
browser a session cookie that lasts ``SESSION_DAYS``. Whoever can read the
licence's mail can sign in, which is no more than they could already do: the
key itself arrives there.

Signed in, a customer sees each licence issued to that address: its number,
its seats and which computers hold them, how far it is paid, its key, and the
way to Stripe's customer portal for the card, the seats, the invoices and
cancelling. They can free a computer's seat, and have the key emailed again.

The requests, all under ``/v1/account``, from the site's own page:

- ``POST /v1/account/link`` -- ``{email}``: mail a sign-in link. The answer is
  the same whether or not the address has a licence, so the page tells
  nobody whose address is whose.
- ``POST /v1/account/session`` -- ``{token}``: the link's token, for a session.
- ``GET /v1/account`` -- the licences of whoever is signed in, without keys.
- ``POST /v1/account/key`` -- ``{number}``: that licence's key, when asked to
  show or copy it, so a key is in the page only while somebody looks at it.
- ``POST /v1/account/free`` -- ``{number, machine}``: free that computer's seat.
- ``POST /v1/account/send`` -- ``{number}``: email that licence's key again.
- ``POST /v1/account/signout`` -- ``{everywhere}``: end this session, or all.

The page is on ``loriini.app`` and the service on ``licence.loriini.app``: the
same site, different origins. So the answers carry CORS headers for the site's
origin alone, the cookie is ``SameSite=Strict``, ``HttpOnly`` and ``Secure``,
and every ``POST`` must come with the site's ``Origin``, which a browser sets
and a page cannot.

Only hashes of links and sessions are kept (``Store.add_link``,
``Store.add_session``). The link is mailed after the request is answered, so
an answer takes as long for an address with a licence as for one without.
Links are limited by address in the database, and by the asking connection
and key emails by licence in memory (``_Limit``): those two start again with
the service, which is no loss.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import secrets
import smtplib
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from typing import TYPE_CHECKING, Any

from sun_study.licence_lease import MACHINE_BYTES

if TYPE_CHECKING:
    from sun_study.licence_service.app import Service
    from sun_study.licence_service.store import Licence, Store

__all__ = [
    "COOKIE",
    "KEY_EMAILS_PER_HOUR",
    "LINKS_PER_CONNECTION",
    "LINKS_PER_EMAIL",
    "LINKS_PER_HOUR",
    "LINK_MINUTES",
    "SESSION_DAYS",
    "AccountRefusedError",
    "Accounts",
]

#: The session cookie. ``__Host-`` makes a browser refuse it unless it is
#: ``Secure``, has ``Path=/`` and names no domain.
COOKIE = "__Host-loriini-account"

LINK_MINUTES = 20
SESSION_DAYS = 30

#: Sign-in links one address is sent in ``LINK_WINDOW``, and all addresses in
#: an hour: enough for anyone who lost a mail, too few to flood anyone.
LINKS_PER_EMAIL = 3
LINK_WINDOW = dt.timedelta(minutes=15)
LINKS_PER_HOUR = 60
#: Links one connection (an office's address on the internet) may ask for in
#: an hour, whoever they are for, and key emails one licence may ask for.
LINKS_PER_CONNECTION = 10
KEY_EMAILS_PER_HOUR = 3

#: What the page is told after asking for a link, whatever happened.
LINK_SENT = (
    "If that address has a Loriini licence, a sign-in link is on its way to it. "
    f"It works once, for {LINK_MINUTES} minutes."
)


class AccountRefusedError(Exception):
    """A request answered with an error: its status, and the sentence."""

    def __init__(self, status: int, sentence: str) -> None:
        super().__init__(sentence)
        self.status = status
        self.sentence = sentence


@dataclass(frozen=True)
class Answer:
    status: int
    body: dict[str, Any]
    headers: tuple[tuple[str, str], ...] = ()


class _Limit:
    """So many of something an hour, counted in memory."""

    def __init__(self, most: int) -> None:
        self.most = most
        self._seen: dict[str, list[dt.datetime]] = {}
        self._lock = threading.Lock()

    def allows(self, who: str, now: dt.datetime) -> bool:
        """Whether ``who`` may do one more; counted if so."""
        since = now - dt.timedelta(hours=1)
        with self._lock:
            for name in [name for name, times in self._seen.items() if times[-1] < since]:
                del self._seen[name]
            times = [when for when in self._seen.get(who, []) if when >= since]
            if len(times) >= self.most:
                return False
            self._seen[who] = [*times, now]
            return True


def _connection(environ: Mapping[str, Any]) -> str:
    """Who is asking, as the host's proxy saw them: ``Fly-Client-IP`` is set
    by Fly's edge and cannot be sent by a client."""
    return str(environ.get("HTTP_FLY_CLIENT_IP") or environ.get("REMOTE_ADDR") or "")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _cookie(environ: Mapping[str, Any]) -> str:
    for part in str(environ.get("HTTP_COOKIE", "")).split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            return value
    return ""


def _number(body: Mapping[str, Any]) -> int:
    text = str(body.get("number", "")).strip()
    if not text.isdigit():
        raise AccountRefusedError(400, "Which licence? Its number is needed.")
    return int(text)


def _day(when: dt.date | None) -> str | None:
    return None if when is None else f"{when.day} {when:%B %Y}"


class Accounts:
    """The customer's side of the licence service."""

    def __init__(self, service: Service) -> None:
        self.service = service
        self._links = _Limit(LINKS_PER_CONNECTION)
        self._key_emails = _Limit(KEY_EMAILS_PER_HOUR)

    @property
    def store(self) -> Store:
        return self.service.store

    @property
    def site(self) -> str:
        return self.service.settings.site.rstrip("/")

    def _now(self) -> dt.datetime:
        return self.service._clock().astimezone(dt.UTC)

    # -- the door ------------------------------------------------------------------------

    def cors(self, environ: Mapping[str, Any]) -> list[tuple[str, str]]:
        """The headers that let the site's own page read an answer."""
        if str(environ.get("HTTP_ORIGIN", "")) != self.site:
            return []
        return [
            ("Access-Control-Allow-Origin", self.site),
            ("Access-Control-Allow-Credentials", "true"),
            ("Access-Control-Allow-Methods", "GET, POST"),
            ("Access-Control-Allow-Headers", "Content-Type"),
            ("Access-Control-Max-Age", "600"),
            ("Vary", "Origin"),
        ]

    def answer(
        self, method: str, path: str, environ: Mapping[str, Any], body: Mapping[str, Any]
    ) -> Answer:
        if method == "POST" and str(environ.get("HTTP_ORIGIN", "")) != self.site:
            raise AccountRefusedError(403, f"Sign in on {self.site}/account.")
        rest = path.removeprefix("/v1/account").strip("/")
        if rest == "link" and method == "POST":
            if not self._links.allows(_connection(environ), self._now()):
                raise AccountRefusedError(
                    429, "Too many sign-in links have been asked for from here. Try in an hour."
                )
            return Answer(200, self.send_link(str(body.get("email", ""))))
        if rest == "session" and method == "POST":
            return self.start_session(str(body.get("token", "")))
        email = self.signed_in(environ)
        if rest == "" and method == "GET":
            return Answer(200, self.overview(email))
        if rest == "key" and method == "POST":
            return Answer(200, {"key": self._own(email, body).key})
        if rest == "free" and method == "POST":
            return Answer(200, self.free(email, body))
        if rest == "send" and method == "POST":
            return Answer(200, self.send_key(email, body))
        if rest == "signout" and method == "POST":
            return self.sign_out(email, environ, everywhere=bool(body.get("everywhere")))
        raise AccountRefusedError(404, "There is nothing here.")

    # -- signing in ----------------------------------------------------------------------

    def send_link(self, email: str) -> dict[str, Any]:
        """Mail ``email`` a sign-in link, if it has a licence and has not just
        been sent several. The answer is the same either way."""
        email = email.strip()
        if "@" not in email or len(email) > 254:
            raise AccountRefusedError(400, "That is not an email address.")
        now = self._now()
        licences = self.store.licences_of(email)
        if not licences:
            print("account: link asked for an address with no licence", flush=True)
            return {"sent": True, "said": LINK_SENT}
        address = licences[0].email
        if (
            self.store.links_since(address, now - LINK_WINDOW) >= LINKS_PER_EMAIL
            or self.store.all_links_since(now - dt.timedelta(hours=1)) >= LINKS_PER_HOUR
        ):
            self.store.log("sign-in link not sent: too many asked for", licences[0].serial)
            return {"sent": True, "said": LINK_SENT}
        token = secrets.token_urlsafe(32)
        self.store.add_link(_digest(token), address, now, now + dt.timedelta(minutes=LINK_MINUTES))
        message = self._link_message(address, f"{self.site}/account#signin={token}")

        def mail() -> None:
            self._mail(address, message)

        self.service._defer(mail)
        return {"sent": True, "said": LINK_SENT}

    def _link_message(self, email: str, link: str) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self.service.settings.sender
        message["To"] = email
        message["Subject"] = "Sign in to Loriini"
        message["Message-ID"] = make_msgid(domain="loriini.app")
        message.set_content(
            "Hello,\n\n"
            "Use this link to sign in to your Loriini account:\n\n"
            f"    {link}\n\n"
            f"It works once, for the next {LINK_MINUTES} minutes.\n\n"
            "If you did not ask for it, you can ignore this email. Nobody can sign in\n"
            "without the link, and it stops working by itself.\n\n"
            "Loriini\n"
            f"{self.site}\n"
        )
        # The same, for a mail program that shows HTML: one button, no images,
        # nothing fetched from anywhere.
        safe = html.escape(link, quote=True)
        message.add_alternative(
            '<!doctype html><html lang="en"><body style="margin:0;padding:32px 16px;'
            "background:#ffffff;color:#1f1f1d;font-family:Inter,-apple-system,'Segoe UI',"
            'Helvetica,Arial,sans-serif;font-size:16px;line-height:1.5">'
            '<div style="max-width:30em;margin:0 auto">'
            '<p style="font-size:22px;font-weight:600;letter-spacing:-.02em;margin:0 0 24px">'
            "Loriini</p>"
            '<p style="margin:0 0 20px">Use this button to sign in to your Loriini account.</p>'
            f'<p style="margin:0 0 20px"><a href="{safe}" style="display:inline-block;'
            "padding:12px 20px;background:#1f1f1d;color:#ffffff;text-decoration:none;"
            'font-size:14px;font-weight:600">Sign in to Loriini</a></p>'
            f'<p style="margin:0 0 20px;font-size:14px;color:#6a6d67">It works once, for the '
            f"next {LINK_MINUTES} minutes. If you did not ask for it, you can ignore this "
            "email. Nobody can sign in without the link, and it stops working by itself.</p>"
            '<p style="margin:0;font-size:14px;color:#6a6d67;border-top:1px solid #bfc4bb;'
            f'padding-top:16px">Loriini · <a href="{html.escape(self.site, quote=True)}" '
            'style="color:#6a6d67">loriini.app</a></p>'
            "</div></body></html>",
            subtype="html",
        )
        return message

    def _mail(self, email: str, message: EmailMessage) -> bool:
        settings = self.service.settings
        if not (settings.smtp_host and settings.sender):
            print("account: no mail server set, sign-in link not sent", flush=True)
            return False
        try:
            self.service._send(
                message,
                host=settings.smtp_host,
                port=settings.smtp_port,
                user=settings.smtp_user or None,
                password=settings.smtp_password or None,
            )
        except (OSError, smtplib.SMTPException) as error:
            print(f"account: sign-in link to {email} not sent: {error}", flush=True)
            return False
        return True

    def start_session(self, token: str) -> Answer:
        now = self._now()
        email = self.store.take_link(_digest(token.strip()), now) if token.strip() else None
        if email is None:
            raise AccountRefusedError(
                401, "That sign-in link has been used or has run out. Ask for another."
            )
        session = secrets.token_urlsafe(32)
        self.store.add_session(_digest(session), email, now, now + dt.timedelta(days=SESSION_DAYS))
        for licence in self.store.licences_of(email):
            self.store.log("signed in to the account", licence.serial)
        cookie = (
            f"{COOKIE}={session}; Path=/; Max-Age={SESSION_DAYS * 86400}; "
            "Secure; HttpOnly; SameSite=Strict"
        )
        return Answer(200, {"signed_in": True}, (("Set-Cookie", cookie),))

    def signed_in(self, environ: Mapping[str, Any]) -> str:
        """The email of whoever is signed in, or a 401."""
        session = _cookie(environ)
        email = self.store.session(_digest(session), self._now()) if session else None
        if email is None:
            raise AccountRefusedError(401, "Not signed in.")
        return email

    def sign_out(self, email: str, environ: Mapping[str, Any], *, everywhere: bool) -> Answer:
        if everywhere:
            self.store.end_sessions(email)
        else:
            self.store.end_session(_digest(_cookie(environ)))
        cookie = f"{COOKIE}=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict"
        return Answer(200, {"signed_out": True}, (("Set-Cookie", cookie),))

    # -- what a signed-in customer sees and does ---------------------------------------

    def overview(self, email: str) -> dict[str, Any]:
        licences = self.store.licences_of(email)
        portal = self.service.terms().portal
        return {
            "email": licences[0].email if licences else email,
            "licences": [self._licence(licence) for licence in licences],
            "portal": portal if any(lic.subscription for lic in licences) else "",
            "download": f"{self.site}/download",
        }

    def _licence(self, licence: Licence) -> dict[str, Any]:
        today = self.service.today()
        lease_days = self.service.settings.lease_days
        computers = [c for c in self.store.computers(licence.serial) if c.in_use(today, lease_days)]
        state, said = self._state(licence, today)
        return {
            "number": licence.number,
            "holder": licence.holder,
            "seats": licence.seats,
            "in_use": len(computers),
            "computers": [
                {
                    "machine": c.machine,
                    "name": c.name or "A computer with no name",
                    "build": c.build,
                    "last_seen": c.last_seen.isoformat(),
                }
                for c in computers
            ],
            "state": state,
            "said": said,
            "paid_to": licence.paid_to.isoformat() if licence.paid_to else None,
            "subscription": bool(licence.subscription),
            "trial": licence.trial,
            "online": licence.online,
            "issued": licence.issued.isoformat() if licence.issued else None,
        }

    @staticmethod
    def _state(licence: Licence, today: dt.date) -> tuple[str, str]:
        """Where a licence stands, as a word for the page and a sentence."""
        if licence.withdrawn:
            return "withdrawn", f"Withdrawn: {licence.withdrawn}"
        if licence.paid_to is None:
            return "active", "Does not lapse."
        good_to = licence.good_to or licence.paid_to
        if licence.trial:
            if licence.paid_to >= today:
                return "trial", f"Trial, until {_day(licence.paid_to)}."
            return "lapsed", f"The trial ended on {_day(licence.paid_to)}."
        if licence.payment_failed is not None and good_to >= today:
            return (
                "payment_failed",
                "The last payment failed and Stripe is trying the card again. "
                f"Loriini keeps working until {_day(good_to)}.",
            )
        if licence.paid_to >= today:
            if licence.subscription and licence.grace_days == 0:
                return "ending", f"Runs until {_day(licence.paid_to)}, then ends."
            if licence.subscription:
                return "active", f"Paid to {_day(licence.paid_to)}. Renews automatically."
            return "active", f"Paid to {_day(licence.paid_to)}."
        if good_to >= today:
            return "payment_failed", f"Payment is due. Loriini keeps working until {_day(good_to)}."
        return "lapsed", f"Lapsed on {_day(good_to)}."

    def _own(self, email: str, body: Mapping[str, Any]) -> Licence:
        number = _number(body)
        for licence in self.store.licences_of(email):
            if licence.serial == number:
                return licence
        raise AccountRefusedError(404, f"There is no licence {number:04d} on this account.")

    def free(self, email: str, body: Mapping[str, Any]) -> dict[str, Any]:
        licence = self._own(email, body)
        machine = str(body.get("machine", "")).strip().lower()
        try:
            whole = len(bytes.fromhex(machine)) == MACHINE_BYTES
        except ValueError:
            whole = False
        if not whole:
            raise AccountRefusedError(400, "Which computer? It is not one this licence knows.")
        freed = self.store.free(licence.serial, machine, self.service.today())
        if freed:
            self.store.log(f"seat freed from the account: {machine}", licence.serial)
        return {"freed": bool(freed)}

    def send_key(self, email: str, body: Mapping[str, Any]) -> dict[str, Any]:
        licence = self._own(email, body)
        if not self._key_emails.allows(licence.number, self._now()):
            raise AccountRefusedError(
                429, "The key has been emailed several times this hour. Check the inbox."
            )
        return {"sent": self.service.send_key(licence)}
