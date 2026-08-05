"""The on-disk run store."""

from __future__ import annotations

from pathlib import Path

from devtool.models import RunRecord

from devtool import runs


def record(run_id: str, created_at: str = "2026-08-05T10:00:00+00:00") -> RunRecord:
    return RunRecord(
        run_id=run_id,
        correlation_id=f"console-{run_id}",
        created_at=created_at,
        event_id="jazz-night-full",
        event={"title": "Jazz Night", "description": "Live jazz"},
        options={},
        asset=None,
        hint=None,
        status_code=200,
        duration_seconds=1.25,
        response={"assets": {}},
    )


def test_first_id_is_zero_padded(tmp_path: Path) -> None:
    assert runs.next_run_id(tmp_path) == "r-0001"


def test_first_id_survives_a_missing_directory(tmp_path: Path) -> None:
    # The first run on a fresh clone: `devtool/runs/` is git-ignored, so it does not exist yet.
    assert runs.next_run_id(tmp_path / "never-written") == "r-0001"


def test_ids_are_monotonic(tmp_path: Path) -> None:
    for expected in ("r-0001", "r-0002", "r-0003"):
        assert runs.next_run_id(tmp_path) == expected
        runs.save(record(expected), tmp_path)


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    original = record("r-0001")
    runs.save(original, tmp_path)
    assert runs.load("r-0001", tmp_path) == original


def test_save_creates_a_missing_directory(tmp_path: Path) -> None:
    store = tmp_path / "not-there-yet"
    runs.save(record("r-0001"), store)
    assert (store / "r-0001.json").is_file()


def test_empty_store_lists_nothing(tmp_path: Path) -> None:
    assert runs.list_summaries(tmp_path) == []


def test_missing_store_lists_nothing(tmp_path: Path) -> None:
    assert runs.list_summaries(tmp_path / "never-written") == []


def test_summaries_are_newest_first_and_carry_no_payload(tmp_path: Path) -> None:
    for run_id in ("r-0001", "r-0002", "r-0003"):
        runs.save(record(run_id), tmp_path)

    summaries = runs.list_summaries(tmp_path)
    assert [summary["run_id"] for summary in summaries] == ["r-0003", "r-0002", "r-0001"]
    assert "response" not in summaries[0]
    assert summaries[0]["correlation_id"] == "console-r-0003"


def test_summaries_stay_newest_first_past_four_digits(tmp_path: Path) -> None:
    # String order would put "r-0999" above "r-10000"; the id is ordered as a number.
    for run_id in ("r-0999", "r-10000"):
        runs.save(record(run_id), tmp_path)

    assert [summary["run_id"] for summary in runs.list_summaries(tmp_path)] == ["r-10000", "r-0999"]


def test_default_directory_is_the_package_run_store() -> None:
    assert runs.RUNS_DIR.name == "runs"
    assert runs.RUNS_DIR.parent.name == "devtool"
