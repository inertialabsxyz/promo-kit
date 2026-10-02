"""The console's two stores (``devtool/store.py``) behind one interface.

``SqlStore`` is exercised against SQLite because the suite must run offline; the SQL it issues is
the subset Postgres shares. What only Postgres can prove — the driver and its placeholder style —
is checked against the hosted deployment, not here.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from devtool.models import PreferenceLabel, RunRecord, comparison_id_for

from devtool import labels, runs, store


def _run(run_id: str, created_at: str = "2026-10-02T10:00:00+00:00") -> RunRecord:
    return RunRecord(
        run_id=run_id,
        correlation_id=f"console-{run_id}",
        created_at=created_at,
        event_id="jazz-night-full",
        event={"title": "Jazz Night", "description": "Live jazz — “all” evening."},
        options={},
        asset=None,
        hint=None,
        status_code=200,
        duration_seconds=0.5,
        response={"assets": {}},
    )


def _start(backend: store.Store, user: str = "ana", at: str = "2026-10-02T10:00:00+00:00") -> str:
    return backend.next_run_id(user, at)


def _label(labeller: str, candidate_a: str = "AAA", winner: str = "a") -> PreferenceLabel:
    return PreferenceLabel(
        comparison_id=comparison_id_for("social", "jazz-night-full", candidate_a, "BBB"),
        asset="social",
        event_id="jazz-night-full",
        context="These are both social copy for that event.",
        candidate_a=candidate_a,
        candidate_b="BBB",
        source_a="run:r-0001",
        source_b="baseline",
        winner=winner,  # type: ignore[arg-type]
        reason="clearer — “much”",
        swapped=False,
        labeller=labeller,
        labelled_at="2026-10-02T10:00:00+00:00",
    )


@pytest.fixture
def sql(tmp_path: Path) -> store.SqlStore:
    path = tmp_path / "console.db"
    return store.SqlStore(lambda: sqlite3.connect(path), "sqlite")


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> store.FileStore:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(labels, "LABELS_PATH", tmp_path / "labels" / "labels.jsonl")
    return store.FileStore()


@pytest.fixture(params=["sql", "files"])
def either(request: pytest.FixtureRequest) -> store.Store:
    backend: store.Store = request.getfixturevalue(request.param)
    return backend


def test_a_saved_run_loads_back_unchanged(either: store.Store) -> None:
    run_id = _start(either)
    assert run_id == "r-0001"
    either.save_run(_run(run_id), "ana")
    assert either.load_run(run_id) == _run(run_id)


def test_an_unknown_run_is_a_missing_file_in_both_stores(either: store.Store) -> None:
    # The server turns exactly this exception into a 404, whichever store is behind it.
    with pytest.raises(FileNotFoundError):
        either.load_run("r-9999")


def test_runs_are_listed_newest_first_without_their_payloads(either: store.Store) -> None:
    for _ in range(3):
        either.save_run(_run(_start(either)), "ana")
    summaries = either.list_runs()
    assert [summary["run_id"] for summary in summaries] == ["r-0003", "r-0002", "r-0001"]
    assert set(summaries[0]) == set(runs.SUMMARY_FIELDS)


def test_sql_run_ids_are_never_reissued(sql: store.SqlStore) -> None:
    # Two testers starting a run in the same moment each draw an id before either saves. Deriving
    # the id from what is stored — as the file store does — would hand both the same one.
    assert [_start(sql, "ana"), _start(sql, "ben")] == ["r-0001", "r-0002"]


def test_sql_counts_a_testers_runs_since_a_moment(sql: store.SqlStore) -> None:
    # Counted when started, stored or not: the daily limit is a spend control, and a run still
    # waiting on the service has already spent.
    _start(sql, "ana", "2026-10-01T23:59:59.999999+00:00")
    _start(sql, "ana", "2026-10-02T00:00:00+00:00")
    _start(sql, "ana", "2026-10-02T09:00:00.123456+00:00")
    _start(sql, "ben", "2026-10-02T09:00:00.123456+00:00")
    assert sql.runs_since("ana", "2026-10-02T00:00:00+00:00") == 2
    assert sql.runs_since("ben", "2026-10-02T00:00:00+00:00") == 1
    assert sql.runs_since("cat", "2026-10-02T00:00:00+00:00") == 0


def test_the_file_store_rations_nobody(files: store.FileStore) -> None:
    files.save_run(_run(_start(files)), "ana")
    assert files.runs_since("ana", "2000-01-01T00:00:00+00:00") == 0


def test_labels_come_back_in_the_order_written(either: store.Store) -> None:
    written = [_label("ana"), _label("ben", winner="b"), _label("ana", candidate_a="CCC")]
    for label in written:
        either.append_label(label)
    assert either.all_labels() == written


def test_a_relabel_supersedes(either: store.Store) -> None:
    either.append_label(_label("ana", winner="a"))
    either.append_label(_label("ana", winner="b"))
    [latest] = either.latest_labels().values()
    assert latest.winner == "b"
    assert len(either.all_labels()) == 2


def test_one_testers_latest_is_not_anothers(either: store.Store) -> None:
    # Same pair, two testers. Each has to see their own judgement — and only their own.
    either.append_label(_label("ana", winner="a"))
    either.append_label(_label("ben", winner="b"))
    [anas] = either.latest_labels("ana").values()
    [bens] = either.latest_labels("ben").values()
    assert (anas.winner, bens.winner) == ("a", "b")
    assert either.latest_labels("cat") == {}


def test_sql_stores_a_label_as_the_bytes_the_file_store_writes(
    sql: store.SqlStore, files: store.FileStore
) -> None:
    # The export is appended to the committed labels.jsonl, which humans read as a diff.
    label = _label("ana")
    sql.append_label(label)
    files.append_label(label)
    [from_sql] = sql.all_labels()
    assert from_sql.to_json() + "\n" == labels.LABELS_PATH.read_text(encoding="utf-8")


def test_the_store_is_chosen_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROMOKIT_CONSOLE_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert isinstance(store.from_env(), store.FileStore)

    monkeypatch.setenv("PROMOKIT_CONSOLE_DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    chosen = store.from_env()
    assert isinstance(chosen, store.SqlStore)
    chosen.save_run(_run(_start(chosen)), "ana")
    assert (tmp_path / "c.db").is_file()


def test_postgres_statements_use_the_drivers_placeholder() -> None:
    # psycopg takes %s where sqlite3 takes ?; a statement that reached Postgres with a ? in it
    # would fail on the first hosted request and nowhere in this suite.
    postgres = store.SqlStore(lambda: sqlite3.connect(":memory:"), "postgres")
    assert postgres._sql("SELECT 1 WHERE a = ? AND b = ?") == "SELECT 1 WHERE a = %s AND b = %s"


def test_a_connection_is_closed_when_creating_the_tables_fails() -> None:
    # One connection per call, against a database with a small connection budget: a failure
    # before the connection is handed to its caller must not leave it open.
    class Refusing:
        closed = False

        def execute(self, sql: str, parameters: object = None, /) -> object:
            raise RuntimeError("permission denied for schema public")

        def commit(self) -> None: ...

        def close(self) -> None:
            self.closed = True

    connection = Refusing()
    refused = store.SqlStore(lambda: connection, "postgres")
    with pytest.raises(RuntimeError):
        refused.list_runs()
    assert connection.closed
