"""The append-only label store (``prompts/devtool/README.md`` §1 job 2, §5).

The file is committed and read as a diff by humans, and it is the only input to
``make eval-agreement``. So two properties are load-bearing and tested here: a re-label supersedes
rather than overwriting the record of what someone first thought, and a hand-edited or badly merged
file degrades to "skip that line" rather than taking the tool down.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from devtool.models import PreferenceLabel, comparison_id_for

from devtool import labels


def _label(
    candidate_a: str = "AAA",
    candidate_b: str = "BBB",
    winner: str = "a",
    reason: str = "clearer",
    labelled_at: str = "2026-08-05T10:00:00+00:00",
) -> PreferenceLabel:
    comparison_id = comparison_id_for("social", "jazz-night-full", candidate_a, candidate_b)
    return PreferenceLabel(
        comparison_id=comparison_id,
        asset="social",
        event_id="jazz-night-full",
        context="These are both social copy for that event.",
        candidate_a=candidate_a,
        candidate_b=candidate_b,
        source_a="run:r-0001",
        source_b="baseline",
        winner=winner,  # type: ignore[arg-type]
        reason=reason,
        swapped=False,
        labeller="andy",
        labelled_at=labelled_at,
    )


@pytest.fixture(autouse=True)
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "labels" / "labels.jsonl"
    monkeypatch.setattr(labels, "LABELS_PATH", path)
    return path


def test_a_missing_file_reads_as_empty(store: Path) -> None:
    # The state of a fresh clone: `make eval-agreement` must say "nothing to check", not crash.
    assert not store.exists()
    assert labels.load_all() == []
    assert labels.latest_by_comparison() == {}


def test_a_label_round_trips_through_the_file(store: Path) -> None:
    written = _label()
    labels.append(written)

    assert labels.load_all() == [written]
    assert labels.latest_by_comparison() == {written.comparison_id: written}


def test_each_label_is_one_json_object_on_its_own_line(store: Path) -> None:
    labels.append(_label(candidate_a="one"))
    labels.append(_label(candidate_a="two"))

    lines = store.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert store.read_text(encoding="utf-8").endswith("\n")
    assert [json.loads(line)["candidate_a"] for line in lines] == ["one", "two"]


def test_the_serialisation_is_stable_and_keeps_non_ascii_readable(store: Path) -> None:
    """The file is committed and reviewed as a diff.

    Keys that reordered between writes, or an emoji escaped to ``\\ud83c``, would make a real
    change to a label indistinguishable from noise in the review.
    """
    labels.append(_label(candidate_a="🎷 Jazz Night", reason="warmer"))
    labels.append(_label(candidate_a="🎷 Jazz Night", candidate_b="CCC", reason="warmer"))

    first, second = store.read_text(encoding="utf-8").splitlines()
    assert list(json.loads(first)) == list(json.loads(second))
    assert list(json.loads(first)) == [field for field in PreferenceLabel.__annotations__]
    assert "🎷" in first


def test_a_re_label_supersedes_rather_than_overwriting_the_first_answer(store: Path) -> None:
    """Append-only, because a change of mind is evidence too.

    The raw file keeps both answers so the change is visible in the diff; every *reader* goes
    through `latest_by_comparison`, so the last word is the one that counts.
    """
    first = _label(winner="a", reason="first thoughts")
    second = _label(winner="b", reason="on reflection")
    labels.append(first)
    labels.append(second)

    assert labels.load_all() == [first, second]
    latest = labels.latest_by_comparison()
    assert len(latest) == 1
    assert latest[first.comparison_id].winner == "b"
    assert latest[first.comparison_id].reason == "on reflection"


def test_two_different_pairs_are_never_conflated(store: Path) -> None:
    # `comparison_id` is a hash of the candidate text, so collapsing by id can only ever collapse
    # labels of the same pair.
    labels.append(_label(candidate_a="one"))
    labels.append(_label(candidate_a="two"))
    assert len(labels.latest_by_comparison()) == 2


@pytest.mark.parametrize(
    "bad",
    [
        "{not json at all",
        '{"comparison_id": "human:social:x:abc"}',  # a JSON object, but not a label
        "[1, 2, 3]",
        '"a bare string"',
    ],
)
def test_a_malformed_line_is_skipped_with_a_warning_not_a_crash(
    store: Path, bad: str, caplog: pytest.LogCaptureFixture
) -> None:
    """This file lives in git and is hand-editable, so a bad merge must not take the tool down.

    Skipping loudly rather than raising means the console and the agreement report keep working on
    the labels that *are* readable, and the warning says which line to go and fix.
    """
    good = _label()
    labels.append(good)
    with store.open("a", encoding="utf-8") as handle:
        handle.write(bad + "\n")

    with caplog.at_level("WARNING"):
        loaded = labels.load_all()

    assert loaded == [good]
    assert "skipped" in caplog.text
    assert ":2" in caplog.text


def test_blank_lines_are_ignored(store: Path) -> None:
    labels.append(_label())
    with store.open("a", encoding="utf-8") as handle:
        handle.write("\n   \n")
    assert len(labels.load_all()) == 1
