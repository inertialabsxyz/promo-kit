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
from dataclasses import dataclass, field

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
    # Kept out of the repr: an instance that reached a log line or a traceback would otherwise
    # carry every access code and the signing key with it.
    testers: dict[str, str] = field(repr=False)
    secret: str = field(repr=False)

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
        return f"{name}.{expires}.{self._sign(name, expires, self.testers[name])}"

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
        # A tester removed from the list loses access at once, not when their cookie runs out. An
        # unknown name is still signed and compared, so it does not answer faster than a bad one.
        code = self.testers.get(name)
        genuine = hmac.compare_digest(signature, self._sign(name, expires, code or ""))
        if code is None or not genuine or expires <= now:
            return None
        return name

    def _sign(self, name: str, expires: int, code: str) -> str:
        # The access code is part of what is signed, so replacing a tester's code — the remedy for
        # a leaked one — ends every session that was opened with the old code.
        message = f"{name}.{expires}.{code}".encode()
        return hmac.new(self.secret.encode(), message, hashlib.sha256).hexdigest()


def parse_testers(raw: str) -> dict[str, str]:
    testers: dict[str, str] = {}
    entries = [part.strip() for part in raw.split(",") if part.strip()]
    for position, entry in enumerate(entries, start=1):
        name, separator, code = entry.partition(":")
        # No part of an entry is echoed, not even the name: an entry written backwards has the
        # access code where the name should be. The position is enough to find it.
        if not separator or not _NAME_RE.match(name):
            raise AuthConfigError(
                f"PROMOKIT_CONSOLE_TESTERS entry {position} must be name:code, with a name of "
                "1-32 characters from a-z, 0-9, _ and -"
            )
        if len(code) < MIN_CODE_CHARS:
            raise AuthConfigError(
                f"PROMOKIT_CONSOLE_TESTERS entry {position} has an access code shorter than "
                f"{MIN_CODE_CHARS} characters"
            )
        if name in testers:
            raise AuthConfigError(f"PROMOKIT_CONSOLE_TESTERS entry {position} repeats a name")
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
