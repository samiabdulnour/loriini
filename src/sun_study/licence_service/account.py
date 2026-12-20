"""A customer's own account: signing up, signing in, and what they then see.

The classic way (D250): a customer signs up on ``loriini.app/account`` with
their name, their company's, an email address and a password (and a phone
number, which a trial asks for), and is mailed a link that confirms the
address. Until it is opened there is no account. Then they sign in with the
address and the password, and a forgotten password is set again through
another emailed link.

An account's licences are the ones issued to its email address, so somebody
who subscribed before there were accounts signs up with the address their key
was sent to and finds the licence there, and somebody who signs up first and
buys from the account page (Stripe's checkout, with the address filled in and
locked) finds it there once Stripe says it is paid.

Signed in, a customer sees each licence: its number, its seats and which
computers hold them, how far it is paid, its key, and the way to Stripe's
customer portal for the card, the seats, the invoices and cancelling. They
can free a computer's seat, have the key emailed again, start the one free
trial an account and a phone number get, and change their name, their
company's, their phone number and their password.

The requests, all under ``/v1/account``, from the site's own page:

- ``POST .../signup`` -- ``{name, company, phone?, email, password}``: mail a
  link that confirms the address. The answer is the same whether or not the
  address already has an account.
- ``POST .../confirm`` -- ``{token, password?}``: the link's token, for the
  account and a session.
- ``POST .../signin`` -- ``{email, password}``: a session.
- ``POST .../forgot`` -- ``{email}``: mail a link that sets a new password.
- ``POST .../reset`` -- ``{token, password}``: set it, and a session.
- ``GET /v1/account`` -- the account and its licences, without keys.
- ``POST .../key`` -- ``{number}``: that licence's key, when asked to show
  or copy it, so a key is in the page only while somebody looks at it.
- ``POST .../free`` -- ``{number, machine}``: free that computer's seat.
- ``POST .../send`` -- ``{number}``: email that licence's key again.
- ``POST .../trial`` -- ``{seats}``: start the account's trial.
- ``POST .../profile`` -- ``{name, company, phone}``.
- ``POST .../password`` -- ``{current, password}``: change it; every other
  session ends.
- ``POST .../signout`` -- ``{everywhere}``: end this session, or all.

What keeps it safe:

- A password is kept as a salted scrypt hash (``hash_password``), and only a
  SHA-256 hash of each link and each session.
- What somebody signing up typed -- the password's hash among it -- waits on
  the link, not on the account: the account is made, or its password set, only
  by whoever opens the link. And a confirming link works by itself only in the
  browser that asked for it (a cookie set on signing up); anywhere else it
  asks for the password again. So nobody can sign up with a stranger's
  address and have the stranger's click hand them the account.
- The page is on ``loriini.app`` and the service on ``licence.loriini.app``:
  the same site, different origins. The answers carry CORS headers for the
  site's origin alone, the cookies are ``SameSite=Strict``, ``HttpOnly`` and
  ``Secure``, and every ``POST`` must come with the site's ``Origin``, which a
  browser sets and a page cannot.
- Mail goes out after the request is answered, so an answer takes as long
  for a known address as for an unknown one; a wrong password takes as long
  for an address with no account as for one with.
- Everything that mails or checks a password is limited: by address in the
  database, and by the asking connection in memory (``_Limit``).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import html
import json
import os
import secrets
import smtplib
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from email.message import EmailMessage
from email.utils import make_msgid
from typing import TYPE_CHECKING, Any

from sun_study import licence_issue
from sun_study.licence_lease import MACHINE_BYTES
from sun_study.licence_service.store import Account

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
    "PASSWORD_LEAST",
    "SESSION_DAYS",
    "SIGNUP_COOKIE",
    "SIGN_INS_PER_CONNECTION",
    "TRIAL_SEATS_MOST",
    "WRONG_PASSWORDS",
    "AccountRefusedError",
    "Accounts",
    "hash_password",
    "password_matches",
]

#: The session cookie. ``__Host-`` makes a browser refuse it unless it is
#: ``Secure``, has ``Path=/`` and names no domain.
COOKIE = "__Host-loriini-account"
#: The browser that signed up, until its address is confirmed.
SIGNUP_COOKIE = "__Host-loriini-signup"

LINK_MINUTES = 60
SESSION_DAYS = 30

PASSWORD_LEAST = 10
PASSWORD_MOST = 200

#: Links one address is sent in ``LINK_WINDOW``, and all addresses in an hour:
#: enough for anyone who lost a mail, too few to flood anyone.
LINKS_PER_EMAIL = 3
LINK_WINDOW = dt.timedelta(minutes=15)
LINKS_PER_HOUR = 60
#: What one connection (an office's address on the internet) may do in an
#: hour: ask for mail, and try to sign in. And key emails for one licence.
LINKS_PER_CONNECTION = 10
SIGN_INS_PER_CONNECTION = 40
KEY_EMAILS_PER_HOUR = 3
#: Wrong passwords for one address in an hour before it must wait.
WRONG_PASSWORDS = 8
#: The most computers a trial started from the account covers.
TRIAL_SEATS_MOST = 5

#: scrypt's cost: 32 MB and about a fifth of a second a password, one at a
#: time (``_HASHING``), on a machine with 256 MB.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 3
_HASHING = threading.Lock()

SIGN_UP_SENT = (
    "We have sent a link to that address. Open it to confirm the address and "
    "finish creating your account."
)
FORGOT_SENT = "If that address has an account, a link to set a new password is on its way."
WRONG = "That email address and password do not match an account."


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


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """A password as it is kept: ``scrypt$n$r$p$salt$hash``, the last two in
    base64. The cost is written with it, so it can be raised later without
    locking anyone out."""
    salt = os.urandom(16) if salt is None else salt
    with _HASHING:
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            maxmem=2**27,
            dklen=32,
        )
    encoded = (base64.b64encode(part).decode("ascii") for part in (salt, digest))
    return "$".join(["scrypt", str(_SCRYPT_N), str(_SCRYPT_R), str(_SCRYPT_P), *encoded])


def password_matches(password: str, kept: str) -> bool:
    try:
        kind, n, r, p, salt, digest = kept.split("$")
        if kind != "scrypt":
            return False
        with _HASHING:
            found = hashlib.scrypt(
                password.encode("utf-8"),
                salt=base64.b64decode(salt),
                n=int(n),
                r=int(r),
                p=int(p),
                maxmem=2**27,
                dklen=32,
            )
        return hmac.compare_digest(found, base64.b64decode(digest))
    except ValueError:
        return False


#: What a wrong address's password is checked against, so that it takes as
#: long to refuse as a right address's.
_NOBODY = hash_password(secrets.token_urlsafe(16))


class _Limit:
    """So many of something an hour, counted in memory."""

    def __init__(self, most: int) -> None:
        self.most = most
        self._seen: dict[str, list[dt.datetime]] = {}
        self._lock = threading.Lock()

    def _recent(self, who: str, now: dt.datetime) -> list[dt.datetime]:
        since = now - dt.timedelta(hours=1)
        for name in [name for name, times in self._seen.items() if times[-1] < since]:
            del self._seen[name]
        return [when for when in self._seen.get(who, []) if when >= since]

    def allows(self, who: str, now: dt.datetime) -> bool:
        """Whether ``who`` may do one more; counted if so."""
        with self._lock:
            times = self._recent(who, now)
            if len(times) >= self.most:
                return False
            self._seen[who] = [*times, now]
            return True

    def full(self, who: str, now: dt.datetime) -> bool:
        with self._lock:
            return len(self._recent(who, now)) >= self.most

    def count(self, who: str, now: dt.datetime) -> None:
        with self._lock:
            self._seen[who] = [*self._recent(who, now), now]

    def forget(self, who: str) -> None:
        with self._lock:
            self._seen.pop(who, None)


def _connection(environ: Mapping[str, Any]) -> str:
    """Who is asking, as the host's proxy saw them: ``Fly-Client-IP`` is set
    by Fly's edge and cannot be sent by a client."""
    return str(environ.get("HTTP_FLY_CLIENT_IP") or environ.get("REMOTE_ADDR") or "")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _cookie(environ: Mapping[str, Any], wanted: str = COOKIE) -> str:
    for part in str(environ.get("HTTP_COOKIE", "")).split(";"):
        name, _, value = part.strip().partition("=")
        if name == wanted:
            return value
    return ""


def _set_cookie(name: str, value: str, seconds: int) -> tuple[str, str]:
    return (
        "Set-Cookie",
        f"{name}={value}; Path=/; Max-Age={seconds}; Secure; HttpOnly; SameSite=Strict",
    )


def _number(body: Mapping[str, Any]) -> int:
    text = str(body.get("number", "")).strip()
    if not text.isdigit():
        raise AccountRefusedError(400, "Which licence? Its number is needed.")
    return int(text)


def _day(when: dt.date | None) -> str | None:
    return None if when is None else f"{when.day} {when:%B %Y}"


def _email(body: Mapping[str, Any]) -> str:
    email = str(body.get("email", "")).strip()
    name, at, domain = email.partition("@")
    if not (name and at and "." in domain) or len(email) > 254 or any(c.isspace() for c in email):
        raise AccountRefusedError(400, "That is not an email address.")
    return email


def _words(body: Mapping[str, Any], field: str, called: str) -> str:
    """A name as typed: one line, trimmed, not empty and not long."""
    text = " ".join(str(body.get(field, "")).split())
    if not text:
        raise AccountRefusedError(400, f"Please give {called}.")
    if len(text) > 120:
        raise AccountRefusedError(400, f"That is too long for {called}.")
    return text


def _phone(body: Mapping[str, Any]) -> str:
    """A phone number as kept: its digits, after a ``+`` if it was typed with
    one. Empty when none was given."""
    typed = str(body.get("phone", "")).strip()
    if not typed:
        return ""
    digits = "".join(c for c in typed if c.isdigit())
    if not 8 <= len(digits) <= 15 or any(c not in "+-(). " and not c.isdigit() for c in typed):
        raise AccountRefusedError(400, "That is not a phone number.")
    return ("+" if typed.startswith("+") else "") + digits


def _password(body: Mapping[str, Any], email: str, field: str = "password") -> str:
    password = body.get(field)
    if not isinstance(password, str) or len(password) < PASSWORD_LEAST:
        raise AccountRefusedError(
            400, f"Choose a password of at least {PASSWORD_LEAST} characters."
        )
    if len(password) > PASSWORD_MOST:
        raise AccountRefusedError(400, f"A password can be up to {PASSWORD_MOST} characters.")
    if password.casefold() == email.casefold() or len(set(password)) < 4:
        raise AccountRefusedError(400, "That password is too easy to guess. Choose another.")
    return password


class Accounts:
    """The customer's side of the licence service."""

    def __init__(self, service: Service) -> None:
        self.service = service
        self._mails = _Limit(LINKS_PER_CONNECTION)
        self._sign_ins = _Limit(SIGN_INS_PER_CONNECTION)
        self._wrong = _Limit(WRONG_PASSWORDS)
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
        if method == "POST" and rest in ("signup", "forgot"):
            if not self._mails.allows(_connection(environ), self._now()):
                raise AccountRefusedError(
                    429, "Too many emails have been asked for from here. Try again in an hour."
                )
            return self.sign_up(body) if rest == "signup" else self.forgot(body)
        if method == "POST" and rest in ("signin", "confirm", "reset"):
            if not self._sign_ins.allows(_connection(environ), self._now()):
                raise AccountRefusedError(
                    429, "Too many tries from here. Wait an hour and try again."
                )
            if rest == "signin":
                return self.sign_in(body)
            if rest == "confirm":
                return self.confirm(body, environ)
            return self.reset(body)
        account = self.signed_in(environ)
        if rest == "" and method == "GET":
            return Answer(200, self.overview(account))
        if method == "POST":
            if rest == "key":
                return Answer(200, {"key": self._own(account, body).key})
            if rest == "free":
                return Answer(200, self.free(account, body))
            if rest == "send":
                return Answer(200, self.send_key(account, body))
            if rest == "trial":
                return Answer(200, self.start_trial(account, body))
            if rest == "profile":
                return Answer(200, self.set_profile(account, body))
            if rest == "password":
                return self.change_password(account, body)
            if rest == "signout":
                return self.sign_out(account, environ, everywhere=bool(body.get("everywhere")))
        raise AccountRefusedError(404, "There is nothing here.")

    # -- mail ----------------------------------------------------------------------------

    def _may_mail(self, email: str) -> bool:
        now = self._now()
        return (
            self.store.links_since(email, now - LINK_WINDOW) < LINKS_PER_EMAIL
            and self.store.all_links_since(now - dt.timedelta(hours=1)) < LINKS_PER_HOUR
        )

    def _message(
        self, email: str, subject: str, says: str, button: str, link: str, after: str
    ) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self.service.settings.sender
        message["To"] = email
        message["Subject"] = subject
        message["Message-ID"] = make_msgid(domain="loriini.app")
        message.set_content(f"Hello,\n\n{says}\n\n    {link}\n\n{after}\n\nLoriini\n{self.site}\n")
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
            f'<p style="margin:0 0 20px">{html.escape(says)}</p>'
            f'<p style="margin:0 0 20px"><a href="{safe}" style="display:inline-block;'
            "padding:12px 20px;background:#1f1f1d;color:#ffffff;text-decoration:none;"
            f'font-size:14px;font-weight:600">{html.escape(button)}</a></p>'
            f'<p style="margin:0 0 20px;font-size:14px;color:#6a6d67">{html.escape(after)}</p>'
            '<p style="margin:0;font-size:14px;color:#6a6d67;border-top:1px solid #bfc4bb;'
            f'padding-top:16px">Loriini · <a href="{html.escape(self.site, quote=True)}" '
            'style="color:#6a6d67">loriini.app</a></p>'
            "</div></body></html>",
            subtype="html",
        )
        return message

    def _mail_later(self, email: str, message: EmailMessage) -> None:
        def mail() -> None:
            settings = self.service.settings
            if not (settings.smtp_host and settings.sender):
                print("account: no mail server set, nothing sent", flush=True)
                return
            try:
                self.service._send(
                    message,
                    host=settings.smtp_host,
                    port=settings.smtp_port,
                    user=settings.smtp_user or None,
                    password=settings.smtp_password or None,
                )
            except (OSError, smtplib.SMTPException) as error:
                print(f"account: mail to {email} not sent: {error}", flush=True)

        self.service._defer(mail)

    def _link(self, email: str, purpose: str, *, browser: str = "", payload: str = "") -> str:
        """A new link for ``email``, kept by its hash and counted against the
        address; the address it is opened at."""
        token = secrets.token_urlsafe(32)
        now = self._now()
        self.store.add_link(
            _digest(token),
            email,
            purpose,
            now,
            now + dt.timedelta(minutes=LINK_MINUTES),
            browser=browser,
            payload=payload,
        )
        return f"{self.site}/account#{purpose}={token}"

    # -- signing up ----------------------------------------------------------------------

    def sign_up(self, body: Mapping[str, Any]) -> Answer:
        """Mail a link that confirms the address. What was typed waits on the
        link; the answer is the same whether or not the address has an account."""
        email = _email(body)
        name = _words(body, "name", "your name")
        company = _words(body, "company", "your company's name")
        phone = _phone(body)
        password = _password(body, email)
        kept = hash_password(password)
        nonce = secrets.token_urlsafe(24)
        answer = Answer(
            200,
            {"sent": True, "said": SIGN_UP_SENT},
            (_set_cookie(SIGNUP_COOKIE, nonce, LINK_MINUTES * 60),),
        )
        known = self.store.account(email)
        address = known.email if known is not None else email
        if not self._may_mail(address):
            return answer
        if known is not None:
            # Counted against the address like any other mail; its holder is
            # only told, and nothing about the account changes.
            self._link(address, "note")
            self._mail_later(
                address,
                self._message(
                    address,
                    "You already have a Loriini account",
                    "Somebody, perhaps you, tried to create a Loriini account with this "
                    "address. It already has one. Sign in here:",
                    "Sign in to Loriini",
                    f"{self.site}/account",
                    "If you have forgotten the password, choose Forgot password on that "
                    "page. If this was not you, there is nothing to do.",
                ),
            )
            return answer
        typed = {"name": name, "company": company, "phone": phone, "password": kept}
        link = self._link(address, "confirm", browser=_digest(nonce), payload=json.dumps(typed))
        self._mail_later(
            address,
            self._message(
                address,
                "Confirm your email address for Loriini",
                "Confirm this email address to finish creating your Loriini account:",
                "Confirm my email address",
                link,
                f"The link works once, for the next {LINK_MINUTES} minutes. If you did not "
                "ask for an account, ignore this email and none is made.",
            ),
        )
        return answer

    def confirm(self, body: Mapping[str, Any], environ: Mapping[str, Any]) -> Answer:
        """Make the account its link stands for. By itself in the browser that
        signed up; anywhere else, with the password typed again."""
        digest = _digest(str(body.get("token", "")).strip())
        now = self._now()
        link = self.store.link(digest, "confirm", now)
        if link is None:
            raise AccountRefusedError(
                410, "That link has been used or has run out. Sign in, or sign up again."
            )
        try:
            typed = json.loads(link.payload)
            account = Account(
                email=link.email,
                name=str(typed["name"]),
                company=str(typed["company"]),
                phone=str(typed.get("phone", "")),
                password=str(typed["password"]),
            )
        except (ValueError, KeyError, AttributeError) as error:
            raise AccountRefusedError(410, "That link cannot be used. Sign up again.") from error
        nonce = _cookie(environ, SIGNUP_COOKIE)
        here = bool(nonce) and hmac.compare_digest(_digest(nonce), link.browser)
        if not here:
            password = body.get("password")
            if not isinstance(password, str) or not password:
                return Answer(200, {"confirmed": False, "password_needed": True})
            who = link.email.casefold()
            if self._wrong.full(who, now):
                raise AccountRefusedError(429, "Too many wrong passwords. Try again in an hour.")
            if not password_matches(password[:PASSWORD_MOST], account.password):
                self._wrong.count(who, now)
                raise AccountRefusedError(
                    401, "That is not the password this account was created with."
                )
        if self.store.account(link.email) is not None or not self.store.use_link(digest, now):
            raise AccountRefusedError(410, "That link has been used. Sign in instead.")
        self.store.save_account(account, now)
        self.store.log(f"account made for {account.email}")
        answer = self._session(account.email, {"confirmed": True})
        return replace(answer, headers=(*answer.headers, _set_cookie(SIGNUP_COOKIE, "", 0)))

    # -- signing in ----------------------------------------------------------------------

    def _session(self, email: str, body: dict[str, Any]) -> Answer:
        now = self._now()
        session = secrets.token_urlsafe(32)
        self.store.add_session(_digest(session), email, now, now + dt.timedelta(days=SESSION_DAYS))
        return Answer(200, body, (_set_cookie(COOKIE, session, SESSION_DAYS * 86400),))

    def sign_in(self, body: Mapping[str, Any]) -> Answer:
        email = str(body.get("email", "")).strip()
        password = body.get("password")
        if not email or not isinstance(password, str) or not password:
            raise AccountRefusedError(400, "Give your email address and your password.")
        now = self._now()
        who = email.casefold()
        if self._wrong.full(who, now):
            raise AccountRefusedError(
                429,
                "Too many wrong passwords for that address. Try again in an hour, or "
                "choose Forgot password.",
            )
        account = self.store.account(email)
        right = password_matches(
            password[:PASSWORD_MOST], account.password if account is not None else _NOBODY
        )
        if account is None or not right:
            self._wrong.count(who, now)
            raise AccountRefusedError(401, WRONG)
        self._wrong.forget(who)
        return self._session(account.email, {"signed_in": True})

    def signed_in(self, environ: Mapping[str, Any]) -> Account:
        """The account of whoever is signed in, or a 401."""
        session = _cookie(environ)
        email = self.store.session(_digest(session), self._now()) if session else None
        account = self.store.account(email) if email is not None else None
        if account is None:
            raise AccountRefusedError(401, "Not signed in.")
        return account

    def sign_out(self, account: Account, environ: Mapping[str, Any], *, everywhere: bool) -> Answer:
        if everywhere:
            self.store.end_sessions(account.email)
        else:
            self.store.end_session(_digest(_cookie(environ)))
        return Answer(200, {"signed_out": True}, (_set_cookie(COOKIE, "", 0),))

    # -- a forgotten password ------------------------------------------------------------

    def forgot(self, body: Mapping[str, Any]) -> Answer:
        email = _email(body)
        answer = Answer(200, {"sent": True, "said": FORGOT_SENT})
        account = self.store.account(email)
        if account is not None:
            if self._may_mail(account.email):
                self._mail_later(
                    account.email,
                    self._message(
                        account.email,
                        "Set a new password for Loriini",
                        "Use this link to set a new password for your Loriini account:",
                        "Set a new password",
                        self._link(account.email, "reset"),
                        f"The link works once, for the next {LINK_MINUTES} minutes. If you "
                        "did not ask for it, ignore this email: your password stays as it is.",
                    ),
                )
            return answer
        # A licence's address with no account yet: its holder subscribed before
        # there were accounts, and is told how to make one.
        licences = self.store.licences_of(email)
        if licences and self._may_mail(licences[0].email):
            address = licences[0].email
            self._link(address, "note")
            self._mail_later(
                address,
                self._message(
                    address,
                    "Create your Loriini account",
                    "Somebody, perhaps you, asked to set a new password for this address. "
                    "It has a Loriini licence but no account yet. Create one with this "
                    "same address and the licence will be in it:",
                    "Create my account",
                    f"{self.site}/account#signup",
                    "If this was not you, there is nothing to do.",
                ),
            )
        return answer

    def reset(self, body: Mapping[str, Any]) -> Answer:
        digest = _digest(str(body.get("token", "")).strip())
        now = self._now()
        link = self.store.link(digest, "reset", now)
        account = self.store.account(link.email) if link is not None else None
        if link is None or account is None:
            raise AccountRefusedError(
                410, "That link has been used or has run out. Ask for another."
            )
        kept = hash_password(_password(body, account.email))
        if not self.store.use_link(digest, now):
            raise AccountRefusedError(410, "That link has been used. Ask for another.")
        self.store.save_account(replace(account, password=kept), now)
        self.store.end_sessions(account.email)
        self._wrong.forget(account.email.casefold())
        self.store.log(f"password set again for {account.email}")
        return self._session(account.email, {"signed_in": True})

    # -- what a signed-in customer sees and does ---------------------------------------

    def overview(self, account: Account) -> dict[str, Any]:
        licences = self.store.licences_of(account.email)
        portal = self.service.terms().portal
        return {
            "email": account.email,
            "name": account.name,
            "company": account.company,
            "phone": account.phone,
            "licences": [self._licence(licence) for licence in licences],
            "portal": portal if any(lic.subscription for lic in licences) else "",
            "trial": self._trial_open(account, licences),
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
                return "trial", f"Free until {_day(licence.paid_to)}. Subscribe to keep going."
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

    def _own(self, account: Account, body: Mapping[str, Any]) -> Licence:
        number = _number(body)
        for licence in self.store.licences_of(account.email):
            if licence.serial == number:
                return licence
        raise AccountRefusedError(404, f"There is no licence {number:04d} on this account.")

    def free(self, account: Account, body: Mapping[str, Any]) -> dict[str, Any]:
        licence = self._own(account, body)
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

    def send_key(self, account: Account, body: Mapping[str, Any]) -> dict[str, Any]:
        licence = self._own(account, body)
        if not self._key_emails.allows(licence.number, self._now()):
            raise AccountRefusedError(
                429, "The key has been emailed several times this hour. Check the inbox."
            )
        return {"sent": self.service.send_key(licence)}

    # -- the free trial ------------------------------------------------------------------

    def _trial_open(self, account: Account, licences: list[Licence]) -> str:
        """Whether this account may start a trial: ``"yes"``, ``"phone"`` when
        it must give a phone number first, or ``"no"``. One trial an account,
        and one a phone number, and none for somebody who already has a licence."""
        if licences:
            return "no"
        if not account.phone:
            return "phone"
        for other in self.store.accounts_with_phone(account.phone):
            if any(lic.trial for lic in self.store.licences_of(other.email)):
                return "no"
        return "yes"

    def start_trial(self, account: Account, body: Mapping[str, Any]) -> dict[str, Any]:
        with self.store.lock:
            is_open = self._trial_open(account, self.store.licences_of(account.email))
            if is_open == "phone":
                raise AccountRefusedError(
                    400, "Add your phone number to your profile to start the trial."
                )
            if is_open != "yes":
                raise AccountRefusedError(
                    409,
                    "The free trial has already been used. Subscribe to go on, or write "
                    "to hi@loriini.app.",
                )
            try:
                seats = int(body.get("seats", 1))
            except (TypeError, ValueError):
                seats = 1
            order = licence_issue.Order(
                email=account.email,
                holder=account.company,
                seats=max(1, min(TRIAL_SEATS_MOST, seats)),
                online=True,
                trial=True,
            )
            licence = self.service.issue(
                order, note=f"trial from the account; phone {account.phone}"
            )
        self.service.send_key(licence)
        return {"started": True, "number": licence.number}

    # -- the profile ---------------------------------------------------------------------

    def set_profile(self, account: Account, body: Mapping[str, Any]) -> dict[str, Any]:
        changed = replace(
            account,
            name=_words(body, "name", "your name"),
            company=_words(body, "company", "your company's name"),
            phone=_phone(body),
        )
        self.store.save_account(changed, self._now())
        return {"name": changed.name, "company": changed.company, "phone": changed.phone}

    def change_password(self, account: Account, body: Mapping[str, Any]) -> Answer:
        now = self._now()
        who = account.email.casefold()
        current = body.get("current")
        if self._wrong.full(who, now):
            raise AccountRefusedError(429, "Too many wrong passwords. Try again in an hour.")
        if not isinstance(current, str) or not password_matches(
            current[:PASSWORD_MOST], account.password
        ):
            self._wrong.count(who, now)
            raise AccountRefusedError(401, "That is not your current password.")
        kept = hash_password(_password(body, account.email))
        self.store.save_account(replace(account, password=kept), now)
        self.store.end_sessions(account.email)
        self.store.log(f"password changed for {account.email}")
        return self._session(account.email, {"changed": True})
