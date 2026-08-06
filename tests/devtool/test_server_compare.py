"""The compare API (``prompts/devtool/README.md`` §1 job 2, §6).

Two things here are worth more than the rest of the file. The payload's key set is asserted exactly,
because a field that revealed which candidate is ``a`` would let the page tell the human which side
is the new output — and the label would then measure loyalty rather than preference. And the
position-to-candidate mapping is asserted from both sides of the swap, because getting it wrong
would invert half the labels while every number downstream still looked authoritative.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from devtool.models import RunRecord, presentation_swapped
from fastapi.testclient import TestClient

from devtool import labels, pairs, runs, server
from quality import baseline
from quality.rubrics import COPY_QUALITY

EVENT_ID = "jazz-night-full"
EVENT = {"title": "Jazz Night at the Old Mill", "description": "An intimate evening of live jazz."}

EMAIL_BODY_HTML = "<h1>Jazz Night</h1><p>Doors at 7pm.</p><p><a href='#'>Unsubscribe</a></p>"

# The payload the page is given. Every key here is either neutral or already in presentation order;
# nothing in it names candidate `a`.
PAIR_KEYS = {
    "already_labelled",
    "asset",
    "comparison_id",
    "context",
    "event_id",
    "first",
    "second",
    "source_a",
    "source_b",
}


def _kit(social_text: str, email_subject: str = "Jazz Night — Saturday") -> dict[str, Any]:
    return {
        "generatedAt": "2026-08-05T10:00:00Z",
        "assets": {
            "social": {
                "status": "ok",
                "variants": [{"variant": "announce", "platform": "instagram", "text": social_text}],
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
                "subject": email_subject,
                "bodyHtml": EMAIL_BODY_HTML,
                "message": None,
            },
        },
    }


def _record(
    run_id: str,
    response: dict[str, Any],
    event_id: str | None = EVENT_ID,
    asset: str | None = None,
) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        correlation_id=f"console-{run_id}",
        created_at="2026-08-05T10:00:00+00:00",
        event_id=event_id,
        event=dict(EVENT),
        options={},
        asset=asset,
        hint=None,
        status_code=200,
        duration_seconds=0.5,
        response=response,
    )


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(labels, "LABELS_PATH", tmp_path / "labels" / "labels.jsonl")
    monkeypatch.setenv("PROMOKIT_CONSOLE_LABELLER", "andy")
    return tmp_path


@pytest.fixture
def console(store: Path) -> TestClient:
    return TestClient(server.create_console_app())


@pytest.fixture
def seeded(store: Path) -> RunRecord:
    """One stored run whose judged assets both differ from the committed baseline."""
    record = _record("r-0001", _kit("Jazz is back at the Old Mill. Book now. #jazz"))
    runs.save(record)
    return record


def _record_with_swap(swapped: bool) -> RunRecord:
    """A run whose social pair is presented the way round the test needs.

    Presentation order is a hash of the comparison id, which is a hash of the candidate text, so
    the only way to cover both orders is to vary the copy until each turns up. Doing it by search
    rather than by hand keeps the test honest if the hash ever changes.
    """
    for attempt in range(200):
        record = _record("r-0001", _kit(f"Jazz is back at the Old Mill. Take {attempt}."))
        [pair] = [p for p in pairs.build_pairs(record) if p.asset == "social"]
        if presentation_swapped(pair.comparison_id) is swapped:
            return record
    raise AssertionError("no candidate text produced the required presentation order")


def _pairs(console: TestClient, **query: str) -> list[dict[str, Any]]:
    response = console.get("/api/compare/pairs", params=query)
    assert response.status_code == 200, response.text
    payload: list[dict[str, Any]] = response.json()
    return payload


# --- what is pairable -------------------------------------------------------------------------


def test_only_the_judged_assets_are_offered(console: TestClient, seeded: RunRecord) -> None:
    # The poster is a template render gated by EV-5's pixel assertions and landing is deterministic
    # assembly; neither has copy for a rubric to have an opinion about (`quality.baseline`).
    payload = _pairs(console, run_id="r-0001")
    assert sorted(pair["asset"] for pair in payload) == ["email", "social"]


def test_the_payload_never_says_which_candidate_is_a(
    console: TestClient, seeded: RunRecord
) -> None:
    """The test that stops a future refactor leaking presentation order.

    Position bias is why the swap exists. A page that could work out which side is the new output
    could show it to the human, and then the label measures loyalty rather than preference.
    """
    for pair in _pairs(console, run_id="r-0001"):
        assert set(pair) == PAIR_KEYS
        assert "candidate_a" not in pair
        assert "swapped" not in pair


def test_first_and_second_are_already_in_presentation_order(
    console: TestClient, seeded: RunRecord
) -> None:
    built = {pair.comparison_id: pair for pair in pairs.build_pairs(seeded)}
    assert built

    for payload in _pairs(console, run_id="r-0001"):
        pair = built[payload["comparison_id"]]
        expected = (pair.candidate_a, pair.candidate_b)
        if presentation_swapped(pair.comparison_id):
            expected = (pair.candidate_b, pair.candidate_a)
        assert (payload["first"], payload["second"]) == expected


def test_both_sides_are_rendered_by_the_layer_2_harness(
    console: TestClient, seeded: RunRecord
) -> None:
    """The human must read the byte-identical string the judge reads.

    The baseline side is the committed text verbatim; if the run side were flattened by a second
    implementation here, an agreement rate between the two would measure the renderings.
    """
    entry = baseline.load(EVENT_ID)
    social = next(pair for pair in _pairs(console, run_id="r-0001") if pair["asset"] == "social")
    assert entry.assets["social"] in (social["first"], social["second"])
    # `quality.generate.render_social` groups a platform's variants under one heading.
    assert "### instagram" in social["first"] or "### instagram" in social["second"]


def test_the_context_is_the_one_ev10_gives_the_judge(
    console: TestClient, seeded: RunRecord
) -> None:
    social = next(pair for pair in _pairs(console, run_id="r-0001") if pair["asset"] == "social")
    assert social["context"] == (
        "The event these were written for:\n"
        f"Title: {EVENT['title']}\n"
        f"Description: {EVENT['description']}\n\n"
        "These are both social copy for that event."
    )


def test_a_byte_identical_pair_is_dropped(console: TestClient, store: Path) -> None:
    # Exactly the state of a re-run with nothing changed. Asking a person to choose between a
    # string and itself teaches nothing and costs attention, as it costs the judge a billed call.
    runs.save(_record("r-0001", _kit("Same copy either way.", email_subject="First")))
    runs.save(_record("r-0002", _kit("Same copy either way.", email_subject="Second")))

    payload = _pairs(console, run_id="r-0001", other="r-0002")
    assert [pair["asset"] for pair in payload] == ["email"]


def test_a_failed_asset_is_not_offered(console: TestClient, store: Path) -> None:
    kit = _kit("Jazz is back.")
    kit["assets"]["social"] = {"status": "error", "message": "provider timed out"}
    runs.save(_record("r-0001", kit))

    assert [pair["asset"] for pair in _pairs(console, run_id="r-0001")] == ["email"]


def test_an_ad_hoc_run_has_nothing_to_compare_against(console: TestClient, store: Path) -> None:
    # No golden id means no baseline, and nothing to say the two sides are about the same event.
    runs.save(_record("r-0001", _kit("Jazz is back."), event_id=None))
    assert _pairs(console, run_id="r-0001") == []


def test_a_run_of_an_event_with_no_baseline_has_no_pairs(console: TestClient, store: Path) -> None:
    runs.save(_record("r-0001", _kit("Jazz is back."), event_id="not-in-the-baseline"))
    assert _pairs(console, run_id="r-0001") == []


def test_a_regenerate_run_pairs_the_single_asset_it_returned(
    console: TestClient, store: Path
) -> None:
    # `POST /promokit/regenerate` answers with one asset rather than a kit, and the record says so.
    regenerated = {
        "status": "ok",
        "variants": [
            {"variant": "announce", "platform": "instagram", "text": "Much more playful!"}
        ],
        "message": None,
    }
    runs.save(_record("r-0001", regenerated, asset="social"))
    assert [pair["asset"] for pair in _pairs(console, run_id="r-0001")] == ["social"]


def test_run_vs_run_builds_pairs_from_both_runs(console: TestClient, store: Path) -> None:
    # The steering case: a plain run against a `regen --hint ...` run — EV-11's human analogue.
    runs.save(_record("r-0001", _kit("Jazz is back at the Old Mill.")))
    runs.save(_record("r-0002", _kit("Bring your dancing shoes!", email_subject="Dance with us")))

    payload = _pairs(console, run_id="r-0001", other="r-0002")
    assert sorted(pair["asset"] for pair in payload) == ["email", "social"]
    for pair in payload:
        assert (pair["source_a"], pair["source_b"]) == ("run:r-0001", "run:r-0002")


def test_run_vs_baseline_names_the_baseline_as_the_other_side(
    console: TestClient, seeded: RunRecord
) -> None:
    for pair in _pairs(console, run_id="r-0001"):
        assert (pair["source_a"], pair["source_b"]) == ("run:r-0001", "baseline")


def test_run_vs_run_refuses_two_different_events(console: TestClient, store: Path) -> None:
    """A pair is two versions of *one* event's copy.

    Nothing stops a URL naming two unrelated runs. Pairing them would store a label whose context
    and ``event_id`` name only the first run's event, and ``make eval-agreement`` would then ask the
    judge to prefer one of two answers to different questions.
    """
    runs.save(_record("r-0001", _kit("Jazz is back at the Old Mill.")))
    runs.save(_record("r-0002", _kit("Poems tonight."), event_id="poetry-slam-minimal"))

    assert _pairs(console, run_id="r-0001", other="r-0002") == []


def test_run_vs_an_ad_hoc_run_has_no_pairs(console: TestClient, store: Path) -> None:
    # An ad-hoc run has no id, so nothing says the two sides are about the same event.
    runs.save(_record("r-0001", _kit("Jazz is back at the Old Mill.")))
    runs.save(_record("r-0002", _kit("Jazz returns."), event_id=None))

    assert _pairs(console, run_id="r-0001", other="r-0002") == []


def test_an_unknown_run_is_a_404(console: TestClient, store: Path) -> None:
    assert console.get("/api/compare/pairs", params={"run_id": "r-9999"}).status_code == 404


# --- recording a label ------------------------------------------------------------------------


@pytest.mark.parametrize("swapped", [False, True])
@pytest.mark.parametrize(("position", "straight"), [("first", "a"), ("second", "b")])
def test_a_position_is_mapped_back_to_a_candidate(
    console: TestClient, store: Path, swapped: bool, position: str, straight: str
) -> None:
    """The regression test for the swap — the one defect here that corrupts everything downstream.

    The client answers in positions because it is shown the pair in an order it must not be able to
    undo. If the server failed to undo it, every swapped pair would record the opposite winner and
    ``make eval-agreement`` would report a confident number built on inverted labels.
    """
    record = _record_with_swap(swapped)
    runs.save(record)
    [pair] = [p for p in pairs.build_pairs(record) if p.asset == "social"]

    response = console.post(
        "/api/labels",
        json={
            "comparison_id": pair.comparison_id,
            "winner_position": position,
            "run_id": "r-0001",
            "reason": "the hook lands sooner",
        },
    )

    assert response.status_code == 200, response.text
    stored = response.json()
    flipped = {"a": "b", "b": "a"}
    assert stored["winner"] == (flipped[straight] if swapped else straight)
    assert stored["swapped"] is swapped


def test_a_tie_is_recorded_unchanged_by_the_swap(console: TestClient, seeded: RunRecord) -> None:
    # Ties are recorded, not avoided: a human forced to pick when they cannot tell injects noise
    # into the very number the agreement report exists to produce.
    pair = _pairs(console, run_id="r-0001")[0]
    stored = console.post(
        "/api/labels",
        json={
            "comparison_id": pair["comparison_id"],
            "winner_position": "tie",
            "run_id": "r-0001",
            "reason": "",
        },
    ).json()
    assert stored["winner"] == "tie"


def test_a_label_stores_both_candidates_verbatim_and_who_said_so(
    console: TestClient, seeded: RunRecord
) -> None:
    """A label pointing at a run is worthless the moment that run is pruned (§5).

    ``make eval-agreement`` also has to hand the judge the exact pair the human saw, so the text
    lives on the label rather than behind a reference to it.
    """
    built = {p.comparison_id: p for p in pairs.build_pairs(seeded)}
    payload = _pairs(console, run_id="r-0001")[0]
    pair = built[payload["comparison_id"]]

    stored = console.post(
        "/api/labels",
        json={
            "comparison_id": pair.comparison_id,
            "winner_position": "first",
            "run_id": "r-0001",
            "reason": "tighter hook",
        },
    ).json()

    assert stored["candidate_a"] == pair.candidate_a
    assert stored["candidate_b"] == pair.candidate_b
    assert stored["context"] == pair.context
    assert (stored["source_a"], stored["source_b"]) == ("run:r-0001", "baseline")
    assert stored["labeller"] == "andy"
    assert stored["labelled_at"]
    assert labels.load_all()[0].comparison_id == pair.comparison_id


def test_a_pair_that_is_not_in_the_run_is_a_404(console: TestClient, seeded: RunRecord) -> None:
    response = console.post(
        "/api/labels",
        json={
            "comparison_id": "human:social:jazz-night-full:deadbeef1234",
            "winner_position": "first",
            "run_id": "r-0001",
        },
    )
    assert response.status_code == 404


def test_an_unusable_position_is_rejected(console: TestClient, seeded: RunRecord) -> None:
    pair = _pairs(console, run_id="r-0001")[0]
    response = console.post(
        "/api/labels",
        json={
            "comparison_id": pair["comparison_id"],
            "winner_position": "left",
            "run_id": "r-0001",
        },
    )
    assert response.status_code == 422


# --- reading the labels back ------------------------------------------------------------------


def test_labels_start_empty(console: TestClient, store: Path) -> None:
    assert console.get("/api/labels").json() == {"count": 0, "labels": []}


def test_a_labelled_pair_is_marked_on_the_next_fetch(
    console: TestClient, seeded: RunRecord
) -> None:
    pair = _pairs(console, run_id="r-0001")[0]
    assert pair["already_labelled"] is False

    console.post(
        "/api/labels",
        json={
            "comparison_id": pair["comparison_id"],
            "winner_position": "first",
            "run_id": "r-0001",
        },
    )

    refreshed = {p["comparison_id"]: p for p in _pairs(console, run_id="r-0001")}
    assert refreshed[pair["comparison_id"]]["already_labelled"] is True


def test_a_re_label_supersedes_in_the_listing(console: TestClient, seeded: RunRecord) -> None:
    pair = _pairs(console, run_id="r-0001")[0]
    for position, reason in (("first", "first thoughts"), ("second", "on reflection")):
        console.post(
            "/api/labels",
            json={
                "comparison_id": pair["comparison_id"],
                "winner_position": position,
                "run_id": "r-0001",
                "reason": reason,
            },
        )

    listing = console.get("/api/labels").json()
    assert listing["count"] == 1
    assert listing["labels"][0]["reason"] == "on reflection"
    # The raw file keeps both, so the change of mind is visible in the diff.
    assert len(labels.load_all()) == 2


def test_labels_are_listed_newest_first(console: TestClient, seeded: RunRecord) -> None:
    payload = _pairs(console, run_id="r-0001")
    assert len(payload) == 2
    for pair in payload:
        console.post(
            "/api/labels",
            json={
                "comparison_id": pair["comparison_id"],
                "winner_position": "first",
                "run_id": "r-0001",
            },
        )

    listing = console.get("/api/labels").json()
    assert listing["count"] == 2
    stamps = [label["labelled_at"] for label in listing["labels"]]
    assert stamps == sorted(stamps, reverse=True)


# --- the rubric -------------------------------------------------------------------------------


def test_the_rubric_is_served_from_the_judge_s_own_copy(console: TestClient, store: Path) -> None:
    # Served rather than copied into the page: the human has to judge on the same criteria as the
    # judge, and a second copy would drift.
    assert console.get("/api/rubric").json() == {"copy_quality": COPY_QUALITY}
