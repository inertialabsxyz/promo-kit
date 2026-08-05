"""The golden-set loader — the same 18 records the evals and the baseline run over."""

from __future__ import annotations

from pathlib import Path

from devtool import golden


def test_all_eighteen_records_load() -> None:
    records = golden.load_records()
    assert len(records) == 18
    assert all({"id", "event"} <= set(record) for record in records)


def test_known_record_has_its_expected_title() -> None:
    assert golden.record_for("jazz-night-full")["event"]["title"] == "Jazz Night at the Old Mill"


def test_records_by_id_covers_the_ordered_list() -> None:
    assert list(golden.records_by_id()) == golden.event_ids()


def test_path_resolves_relative_to_the_repo_not_the_working_directory() -> None:
    assert golden.GOLDEN_PATH.is_absolute()
    assert golden.GOLDEN_PATH == Path(__file__).resolve().parents[2] / (
        "tests/eval/golden/events.json"
    )
