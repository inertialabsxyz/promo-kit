"""Tester login — what lets the console be reachable off the machine.

Run locally, the console has no login and binds to loopback; that is unchanged. Hosted, it is
reachable by anyone with the URL, so it needs to know who is asking: every tester has a name and
an access code, and a signed cookie carries the name once the code has been checked.

Both halves are configured from the environment and neither has a default:

- ``PROMOKIT_CONSOLE_TESTERS`` — ``name:code`` pairs, comma-separated.
- ``PROMOKIT_CONSOLE_SESSION_SECRET`` — the key the session cookie is signed with.

Testers without a session secret is a configuration error rather than "no auth": it fails closed.
Nothing here reads a clock; the caller supplies ``now``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass

SESSION_COOKIE = "console_session"
SESSION_SECONDS = 7 * 24 * 60 * 60

# A name is stored on every label and rides inside the cookie between two dots, so it is kept to
# characters that need no escaping in either place.
_NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")

# An access code is the only thing between the URL and the provider bill, and nothing rate-limits
# guesses across instances — so a short one is refused rather than tolerated.
MIN_CODE_CHARS = 16
MIN_SECRET_CHARS = 32

# Seconds since the epoch fit in eleven digits until the year 5138.
_MAX_EXPIRES_DIGITS = 12


class AuthConfigError(ValueError):
    """The login configuration is present but unusable."""


@dataclass(frozen=True)
class ConsoleAuth:
    testers: dict[str, str]
    secret: str

    def check(self, name: str, code: str) -> bool:
        """Whether ``code`` is ``name``'s access code, in constant time for a known name."""
        expected = self.testers.get(name)
        if expected is None:
            # Still spend a comparison, so an unknown name does not answer faster than a wrong code.
            hmac.compare_digest(code.encode(), code.encode())
            return False
        return hmac.compare_digest(code.encode(), expected.encode())

    def issue(self, name: str, now: float) -> str:
        expires = int(now) + SESSION_SECONDS
        return f"{name}.{expires}.{self._sign(name, expires)}"

    def verify(self, token: str | None, now: float) -> str | None:
        """The tester a cookie was issued to, or ``None`` if it is forged, expired or stale."""
        # A cookie is whatever the caller sent. Non-ASCII text cannot be compared in constant time
        # and an over-long or non-ASCII "digit" string cannot be parsed, so both are refused here
        # rather than left to raise further down.
        if not token or not token.isascii():
            return None
        parts = token.split(".")
        if len(parts) != 3:
            return None
        name, raw_expires, signature = parts
        if not raw_expires.isdigit() or len(raw_expires) > _MAX_EXPIRES_DIGITS:
            return None
        expires = int(raw_expires)
        if not hmac.compare_digest(signature, self._sign(name, expires)):
            return None
        # A tester removed from the list loses access at once, not when their cookie runs out.
        if expires <= now or name not in self.testers:
            return None
        return name

    def _sign(self, name: str, expires: int) -> str:
        message = f"{name}.{expires}".encode()
        return hmac.new(self.secret.encode(), message, hashlib.sha256).hexdigest()


def parse_testers(raw: str) -> dict[str, str]:
    testers: dict[str, str] = {}
    for entry in (part.strip() for part in raw.split(",")):
        if not entry:
            continue
        name, separator, code = entry.partition(":")
        if not separator or not _NAME_RE.match(name):
            # The entry is not echoed: it holds an access code.
            raise AuthConfigError(
                "PROMOKIT_CONSOLE_TESTERS entries must be name:code, with a name of 1-32 "
                "characters from a-z, 0-9, _ and -"
            )
        if len(code) < MIN_CODE_CHARS:
            raise AuthConfigError(
                f"the access code for {name!r} is shorter than {MIN_CODE_CHARS} characters"
            )
        if name in testers:
            raise AuthConfigError(f"tester {name!r} is listed twice")
        testers[name] = code
    return testers


def from_env() -> ConsoleAuth | None:
    """The configured login, or ``None`` when the console is running without one (local use)."""
    testers = parse_testers(os.environ.get("PROMOKIT_CONSOLE_TESTERS", ""))
    if not testers:
        return None
    secret = os.environ.get("PROMOKIT_CONSOLE_SESSION_SECRET", "")
    if len(secret) < MIN_SECRET_CHARS:
        raise AuthConfigError(
            "PROMOKIT_CONSOLE_TESTERS is set, so PROMOKIT_CONSOLE_SESSION_SECRET must be too "
            f"(at least {MIN_SECRET_CHARS} characters)"
        )
    return ConsoleAuth(testers=testers, secret=secret)
