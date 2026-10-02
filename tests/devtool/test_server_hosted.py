"""The console when it is reachable off the machine: logins on, a database behind it.

Locally none of this is active — ``test_server.py`` covers that and must keep passing untouched.
Here the claims are the ones a hosted console lives or dies by: nothing but the login is reachable
without a session, a label is recorded against the tester who made it and hidden from the others,
a tester cannot run up an unbounded bill, and every label can be got back out.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from devtool.client import ConsoleResponse
from fastapi.testclient import TestClient

from devtool import auth, server

ANA_CODE = "ana-access-code-0001"
BEN_CODE = "ben-access-code-0002"
EVENT_ID = "jazz-night-full"
EVENT = {"title": "Jazz Night at the Old Mill", "description": "An intimate evening of live jazz."}

# A kit whose judged assets differ from the committed baseline, so a run of it has pairs to label.
KIT: dict[str, Any] = {
    "generatedAt": "2026-10-02T10:00:00Z",
    "assets": {
        "social": {
            "status": "ok",
            "variants": [
                {"variant": "announce", "platform": "instagram", "text": "Jazz is back. #jazz"}
            ],
            "message": None,
        },
        "poster": {
            "status": "ok",
            "imageUrl": "data:image/png;base64,AAAA",
            "templateId": "default",
            "message": None,
        },
        "landing": {
            "status": "ok",
            "metaTitle": "Jazz Night",
            "metaDescription": "Live jazz.",
            "bodyHtml": "<p>Live jazz.</p>",
            "jsonLd": {"@type": "Event"},
            "message": None,
        },
        "email": {
            "status": "ok",
            "subject": "Jazz Night — Saturday",
            "bodyHtml": "<h1>Jazz Night</h1><p><a href='#'>Unsubscribe</a></p>",
            "message": None,
        },
    },
}


class FakeClient:
    def __init__(self) -> None:
        self.calls = 0

    async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        self.calls += 1
        return ConsoleResponse(status_code=200, body=KIT, duration_seconds=0.5)

    async def regenerate(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        self.calls += 1
        return ConsoleResponse(status_code=200, body=KIT["assets"]["social"], duration_seconds=0.5)


@pytest.fixture
def fake() -> FakeClient:
    return FakeClient()


@pytest.fixture
def app(fake: FakeClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("PROMOKIT_CONSOLE_TESTERS", f"ana:{ANA_CODE},ben:{BEN_CODE}")
    monkeypatch.setenv("PROMOKIT_CONSOLE_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("PROMOKIT_CONSOLE_DATABASE_URL", f"sqlite:///{tmp_path / 'console.db'}")
    monkeypatch.setenv("PROMOKIT_CONSOLE_DAILY_RUN_LIMIT", "2")
    monkeypatch.setenv("PROMOKIT_CONSOLE_BASE_URL", "http://api.internal")
    monkeypatch.setattr(server, "FAILED_LOGIN_DELAY_SECONDS", 0.0)
    console = server.create_console_app()
    console.dependency_overrides[server.get_client] = lambda: fake
    return console


def _browser(app: Any) -> TestClient:
    # https, because the session cookie is `Secure` and a client will not send it back over http.
    return TestClient(app, base_url="https://console.test", follow_redirects=False)


def _logged_in(app: Any, name: str, code: str) -> TestClient:
    browser = _browser(app)
    assert browser.post("/login", json={"name": name, "code": code}).status_code == 204
    return browser


@pytest.fixture
def ana(app: Any) -> TestClient:
    return _logged_in(app, "ana", ANA_CODE)


@pytest.fixture
def ben(app: Any) -> TestClient:
    return _logged_in(app, "ben", BEN_CODE)


def _run(browser: TestClient) -> Any:
    return browser.post("/api/run", json={"event": EVENT, "event_id": EVENT_ID})


# --- nothing is reachable without a session ---------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/compare"])
def test_a_page_without_a_session_goes_to_the_login(app: Any, path: str) -> None:
    response = _browser(app).get(path)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.parametrize(
    "path",
    [
        "/api/config",
        "/api/golden",
        "/api/runs",
        "/api/runs/r-0001",
        "/api/rubric",
        "/api/compare/pairs?run_id=r-0001",
        "/api/labels",
        "/api/labels/export",
    ],
)
def test_no_api_read_answers_without_a_session(app: Any, path: str) -> None:
    assert _browser(app).get(path).status_code == 401


def test_no_run_is_started_without_a_session(app: Any, fake: FakeClient) -> None:
    browser = _browser(app)
    assert _run(browser).status_code == 401
    regenerate = browser.post("/api/regenerate", json={"asset": "social", "event": EVENT})
    assert regenerate.status_code == 401
    label = browser.post(
        "/api/labels", json={"comparison_id": "x", "winner_position": "first", "run_id": "r-0001"}
    )
    assert label.status_code == 401
    # The point of the login: the provider-backed service was never called.
    assert fake.calls == 0


def test_every_route_but_the_login_and_static_files_needs_a_session(app: Any) -> None:
    # Walks the route table, so a route added later is covered without anyone remembering to.
    browser = _browser(app)
    for route in app.routes:
        path = getattr(route, "path", "")
        if path in {"/login"} or path.startswith("/static"):
            continue
        for method in getattr(route, "methods", None) or {"GET"}:
            response = browser.request(method, path.replace("{run_id}", "r-0001"), json={})
            assert response.status_code in {303, 401}, f"{method} {path} answered without a session"


def test_the_login_page_and_its_stylesheet_are_open(app: Any) -> None:
    browser = _browser(app)
    assert browser.get("/login").status_code == 200
    assert browser.get("/static/styles.css").status_code == 200


# --- logging in and out -----------------------------------------------------------------------


def test_a_wrong_code_and_an_unknown_name_get_the_same_answer(app: Any) -> None:
    browser = _browser(app)
    wrong = browser.post("/login", json={"name": "ana", "code": BEN_CODE})
    unknown = browser.post("/login", json={"name": "cat", "code": ANA_CODE})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert auth.SESSION_COOKIE not in browser.cookies


def test_the_session_cookie_is_not_readable_by_script_or_sent_cross_site(app: Any) -> None:
    response = _browser(app).post("/login", json={"name": "ana", "code": ANA_CODE})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=strict" in cookie
    # The access code is exchanged for a signed name; it is never what the cookie carries.
    assert ANA_CODE not in response.headers["set-cookie"]


def test_a_logged_in_tester_gets_the_console(ana: TestClient) -> None:
    assert ana.get("/").status_code == 200
    config = ana.get("/api/config").json()
    assert config["labeller"] == "ana"
    assert config["login"] is True


def test_logging_out_ends_the_session(ana: TestClient) -> None:
    response = ana.get("/logout")
    assert response.status_code == 303
    assert ana.get("/api/config").status_code == 401


def test_a_forged_cookie_is_refused(app: Any) -> None:
    browser = _browser(app)
    browser.cookies.set(auth.SESSION_COOKIE, "ana.9999999999.deadbeef")
    assert browser.get("/api/config").status_code == 401


# --- the daily limit --------------------------------------------------------------------------


def test_a_tester_is_stopped_at_the_daily_limit(ana: TestClient, fake: FakeClient) -> None:
    assert _run(ana).status_code == 200
    regenerate = ana.post(
        "/api/regenerate", json={"asset": "social", "event": EVENT, "event_id": EVENT_ID}
    )
    assert regenerate.status_code == 200

    refused = _run(ana)
    assert refused.status_code == 429
    assert "daily limit of 2" in refused.json()["detail"]
    # Refused before the service was called — the limit is a spend control, not a display.
    assert fake.calls == 2


def test_runs_still_in_flight_count_against_the_limit(app: Any) -> None:
    # A run is not stored until the service answers, ~20s later. Counting stored runs let any
    # number started inside that window through; the limit has to count runs *started*.
    class SlowClient(FakeClient):
        async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
            await asyncio.sleep(0.05)
            return await super().promokit(payload, correlation_id)

    slow = SlowClient()
    app.dependency_overrides[server.get_client] = lambda: slow
    session = auth.from_env().issue("ana", time.time())  # type: ignore[union-attr]

    async def burst() -> list[int]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://console.test",
            cookies={auth.SESSION_COOKIE: session},
        ) as browser:
            responses = await asyncio.gather(
                *(browser.post("/api/run", json={"event": EVENT}) for _ in range(6))
            )
        return sorted(response.status_code for response in responses)

    assert asyncio.run(burst()) == [200, 200, 429, 429, 429, 429]
    assert slow.calls == 2


def test_a_run_the_service_never_answered_still_counts(app: Any) -> None:
    class DeadClient(FakeClient):
        async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
            self.calls += 1
            raise httpx.ReadTimeout("the provider may well have been billed by now")

    dead = DeadClient()
    app.dependency_overrides[server.get_client] = lambda: dead
    browser = TestClient(app, base_url="https://console.test", raise_server_exceptions=False)
    assert browser.post("/login", json={"name": "ana", "code": ANA_CODE}).status_code == 204
    assert [_run(browser).status_code for _ in range(3)] == [500, 500, 429]
    assert dead.calls == 2


def test_one_testers_limit_is_not_anothers(ana: TestClient, ben: TestClient) -> None:
    assert _run(ana).status_code == 200
    assert _run(ana).status_code == 200
    assert _run(ana).status_code == 429
    assert _run(ben).status_code == 200


# --- labels belong to the tester who made them ------------------------------------------------


def _label_first_pair(browser: TestClient, run_id: str, position: str = "first") -> dict[str, Any]:
    [pair, *_] = browser.get("/api/compare/pairs", params={"run_id": run_id}).json()
    response = browser.post(
        "/api/labels",
        json={
            "comparison_id": pair["comparison_id"],
            "winner_position": position,
            "run_id": run_id,
            "reason": "reads better",
        },
    )
    assert response.status_code == 200, response.text
    label: dict[str, Any] = response.json()
    return label


def test_a_label_is_recorded_against_the_logged_in_tester(ana: TestClient) -> None:
    run_id = _run(ana).json()["run_id"]
    assert _label_first_pair(ana, run_id)["labeller"] == "ana"


def test_testers_share_runs_but_judge_blind(ana: TestClient, ben: TestClient) -> None:
    run_id = _run(ana).json()["run_id"]
    label = _label_first_pair(ana, run_id)

    # Ben can open the run Ana made …
    pairs = ben.get("/api/compare/pairs", params={"run_id": run_id}).json()
    labelled = {pair["comparison_id"]: pair["already_labelled"] for pair in pairs}
    # … but her judgement neither marks the pair done for him nor is shown to him.
    assert labelled[label["comparison_id"]] is False
    assert ben.get("/api/labels").json() == {"count": 0, "labels": []}

    assert ana.get("/api/labels").json()["count"] == 1
    anas = ana.get("/api/compare/pairs", params={"run_id": run_id}).json()
    assert {p["comparison_id"]: p["already_labelled"] for p in anas}[label["comparison_id"]] is True


def test_the_export_is_every_label_as_labels_jsonl_lines(ana: TestClient, ben: TestClient) -> None:
    from devtool.models import PreferenceLabel

    run_id = _run(ana).json()["run_id"]
    first = _label_first_pair(ana, run_id, "first")
    second = _label_first_pair(ben, run_id, "second")
    third = _label_first_pair(ana, run_id, "tie")  # a change of mind: appended, not overwritten

    response = ben.get("/api/labels/export")
    assert response.status_code == 200
    assert "labels.jsonl" in response.headers["content-disposition"]
    lines = response.text.splitlines()
    expected = [PreferenceLabel.from_dict(label).to_json() for label in (first, second, third)]
    assert lines == expected
    assert response.text.endswith("\n")


# --- the bind address -------------------------------------------------------------------------


def test_main_refuses_to_listen_off_loopback_without_logins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(server.uvicorn, "run", lambda app, host, port: ran.append(host))
    monkeypatch.delenv("PROMOKIT_CONSOLE_TESTERS", raising=False)
    monkeypatch.setenv("PROMOKIT_CONSOLE_HOST", "0.0.0.0")
    with pytest.raises(SystemExit):
        server.main()
    assert ran == []


def test_main_listens_off_loopback_once_logins_are_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[tuple[str, int]] = []
    monkeypatch.setattr(server.uvicorn, "run", lambda app, host, port: ran.append((host, port)))
    monkeypatch.setenv("PROMOKIT_CONSOLE_TESTERS", f"ana:{ANA_CODE}")
    monkeypatch.setenv("PROMOKIT_CONSOLE_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("PROMOKIT_CONSOLE_DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    monkeypatch.setenv("PROMOKIT_CONSOLE_HOST", "0.0.0.0")
    monkeypatch.setenv("PROMOKIT_CONSOLE_PORT", "8000")
    server.main()
    assert ran == [("0.0.0.0", 8000)]
