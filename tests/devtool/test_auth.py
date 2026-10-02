"""Tester logins (``devtool/auth.py``) — what stands between a hosted console and the provider key.

The properties that matter are the ones a mistake would turn into an open door: a forged or expired
cookie is nobody, a removed tester is locked out at once, and half a configuration fails closed
rather than quietly running with no login.
"""

from __future__ import annotations

import pytest

from devtool import auth

CODE = "correct-horse-battery"
SECRET = "s" * 40
NOW = 1_800_000_000.0


def _auth(**testers: str) -> auth.ConsoleAuth:
    return auth.ConsoleAuth(testers=testers or {"ana": CODE}, secret=SECRET)


def test_the_right_code_is_accepted_and_nothing_else_is() -> None:
    console = _auth()
    assert console.check("ana", CODE)
    assert not console.check("ana", CODE + "x")
    assert not console.check("ana", "")
    assert not console.check("ben", CODE)


def test_a_session_names_the_tester_it_was_issued_to() -> None:
    console = _auth()
    assert console.verify(console.issue("ana", NOW), NOW + 60) == "ana"


def test_a_session_expires() -> None:
    console = _auth()
    token = console.issue("ana", NOW)
    assert console.verify(token, NOW + auth.SESSION_SECONDS - 1) == "ana"
    assert console.verify(token, NOW + auth.SESSION_SECONDS) is None


def test_a_tampered_session_is_nobody() -> None:
    console = _auth(ana=CODE, ben=CODE + "-ben")
    name, expires, signature = console.issue("ana", NOW).split(".")
    # Another tester's name, a later expiry, and a signature from a different key.
    assert console.verify(f"ben.{expires}.{signature}", NOW) is None
    assert console.verify(f"{name}.{int(expires) + 999}.{signature}", NOW) is None
    other_key = auth.ConsoleAuth(testers={"ana": CODE}, secret="k" * 40)
    assert console.verify(other_key.issue("ana", NOW), NOW) is None


@pytest.mark.parametrize(
    "token",
    [
        None,
        "",
        "ana",
        "ana.123",
        "a.b.c.d",
        "ana.soon.sig",
        "ana.9999999999.sïg",  # a signature that cannot be compared in constant time
        "ana.²²²²²²²²²².sig",  # "digits" that are not a number
        # More digits than Python will parse.
        pytest.param("ana." + "9" * 5000 + ".sig", id="too-many-digits"),
    ],
)
def test_a_malformed_session_is_nobody(token: str | None) -> None:
    # Nobody — not an exception: an unhandled one is a 500 from the login gate itself.
    assert _auth().verify(token, NOW) is None


def test_removing_a_tester_ends_their_session() -> None:
    token = _auth(ana=CODE, ben=CODE + "-ben").issue("ben", NOW)
    assert _auth(ana=CODE).verify(token, NOW + 60) is None


def test_replacing_a_testers_code_ends_their_sessions() -> None:
    # The remedy for a leaked code is a new one. A session opened with the old code must not
    # outlive it for the rest of its seven days.
    token = _auth(ana=CODE).issue("ana", NOW)
    assert _auth(ana=CODE + "-rotated").verify(token, NOW + 60) is None


def test_the_login_configuration_does_not_print_its_secrets() -> None:
    printed = repr(_auth())
    assert CODE not in printed
    assert SECRET not in printed


def test_no_testers_means_no_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROMOKIT_CONSOLE_TESTERS", raising=False)
    assert auth.from_env() is None


def test_testers_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROMOKIT_CONSOLE_TESTERS", f"ana:{CODE}, ben:{CODE}-ben")
    monkeypatch.setenv("PROMOKIT_CONSOLE_SESSION_SECRET", SECRET)
    console = auth.from_env()
    assert console is not None
    assert sorted(console.testers) == ["ana", "ben"]


def test_testers_without_a_session_secret_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROMOKIT_CONSOLE_TESTERS", f"ana:{CODE}")
    monkeypatch.delenv("PROMOKIT_CONSOLE_SESSION_SECRET", raising=False)
    with pytest.raises(auth.AuthConfigError):
        auth.from_env()

    monkeypatch.setenv("PROMOKIT_CONSOLE_SESSION_SECRET", "too-short")
    with pytest.raises(auth.AuthConfigError):
        auth.from_env()


@pytest.mark.parametrize(
    "raw",
    [
        "ana",  # no code at all
        "ana:short",  # a guessable code
        "Ana Smith:" + CODE,  # a name that would need escaping in the cookie
        f"ana:{CODE},ana:{CODE}-again",  # one name, two codes
    ],
)
def test_an_unusable_tester_list_is_refused(raw: str) -> None:
    with pytest.raises(auth.AuthConfigError):
        auth.parse_testers(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "Ana Smith:super-secret-access-code",
        # Written backwards: the code sits where the name should be, and is a valid-looking name.
        "super-secret-access-code:ana",
        f"ana:{CODE},super-secret-access-code:{CODE},super-secret-access-code:{CODE}",
    ],
)
def test_a_refused_entry_does_not_echo_its_code(raw: str) -> None:
    with pytest.raises(auth.AuthConfigError) as refused:
        auth.parse_testers(raw)
    assert "super-secret-access-code" not in str(refused.value)
