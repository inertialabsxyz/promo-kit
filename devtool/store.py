"""Where the console keeps runs and labels — files locally, a database when hosted.

Locally the stores are the files ``runs.py`` and ``labels.py`` already own: readable, diffable and
deletable by hand, which is the point of a dev tool. A hosted console runs in a container whose
disk is discarded whenever it scales to zero, so there the same records go to Postgres instead,
selected by ``PROMOKIT_CONSOLE_DATABASE_URL`` (or the ``DATABASE_URL`` a managed database injects).

Records are stored as the exact JSON the file stores write, so a label exported from the database
is byte-identical to the line ``labels.append`` would have written.
"""

from __future__ import annotations

import importlib
import json
import os
import sqlite3
from collections.abc import Callable
from typing import Any, Literal, Protocol

from devtool import labels, runs
from devtool.models import PreferenceLabel, RunRecord

Dialect = Literal["postgres", "sqlite"]


class Store(Protocol):
    def next_run_id(self, user: str, started_at: str) -> str:
        """Draw the id for a run ``user`` is starting at the ISO timestamp ``started_at``."""
        ...

    def save_run(self, record: RunRecord, user: str) -> None: ...

    def load_run(self, run_id: str) -> RunRecord:
        """Raises ``FileNotFoundError`` for an unknown id, whatever the backing store."""
        ...

    def list_runs(self) -> list[dict[str, Any]]: ...

    def runs_since(self, user: str, since: str) -> int:
        """How many runs ``user`` has started at or after the ISO timestamp ``since``.

        Started, not stored: a run is stored only once the service has answered, and one that is
        still in flight — or that never came back — has spent the provider's money all the same.
        """
        ...

    def append_label(self, label: PreferenceLabel) -> None: ...

    def all_labels(self) -> list[PreferenceLabel]: ...

    def latest_labels(self, labeller: str | None = None) -> dict[str, PreferenceLabel]:
        """The last label per comparison — one labeller's if named, anyone's otherwise."""
        ...


class FileStore:
    """The local stores, unchanged. Every call goes through the module so a test (or a person)
    repointing ``runs.RUNS_DIR`` or ``labels.LABELS_PATH`` is honoured."""

    def next_run_id(self, user: str, started_at: str) -> str:
        return runs.next_run_id()

    def save_run(self, record: RunRecord, user: str) -> None:
        runs.save(record)

    def load_run(self, run_id: str) -> RunRecord:
        return runs.load(run_id)

    def list_runs(self) -> list[dict[str, Any]]:
        return runs.list_summaries()

    def runs_since(self, user: str, since: str) -> int:
        # One person on their own machine: nobody to ration.
        return 0

    def append_label(self, label: PreferenceLabel) -> None:
        labels.append(label)

    def all_labels(self) -> list[PreferenceLabel]:
        return labels.load_all()

    def latest_labels(self, labeller: str | None = None) -> dict[str, PreferenceLabel]:
        latest = labels.latest_by_comparison()
        if labeller is None:
            return latest
        return {
            label.comparison_id: label for label in labels.load_all() if label.labeller == labeller
        }


class _Connection(Protocol):
    def execute(self, sql: str, parameters: Any = ..., /) -> Any: ...

    def commit(self) -> None: ...

    def close(self) -> None: ...


_SERIAL = {"postgres": "BIGSERIAL PRIMARY KEY", "sqlite": "INTEGER PRIMARY KEY AUTOINCREMENT"}


class SqlStore:
    """Runs and labels in a SQL database.

    One short-lived connection per call: the hosted console is a scale-to-zero function with a
    handful of users, so there is no pool worth keeping warm. The SQL is the subset Postgres and
    SQLite share, which is what lets the test suite exercise it offline against SQLite.
    """

    def __init__(self, connect: Callable[[], _Connection], dialect: Dialect) -> None:
        self._connect = connect
        self._dialect = dialect
        self._ready = False

    def _sql(self, statement: str) -> str:
        return statement.replace("?", "%s") if self._dialect == "postgres" else statement

    def _open(self) -> _Connection:
        connection = self._connect()
        if not self._ready:
            serial = _SERIAL[self._dialect]
            try:
                for statement in (
                    f"CREATE TABLE IF NOT EXISTS console_run_ids (id {serial}, "
                    "created_by TEXT NOT NULL, created_at TEXT NOT NULL)",
                    "CREATE TABLE IF NOT EXISTS console_runs ("
                    "run_id TEXT PRIMARY KEY, number BIGINT NOT NULL, created_by TEXT NOT NULL, "
                    "created_at TEXT NOT NULL, record TEXT NOT NULL)",
                    f"CREATE TABLE IF NOT EXISTS console_labels (id {serial}, "
                    "labeller TEXT NOT NULL, comparison_id TEXT NOT NULL, label TEXT NOT NULL)",
                ):
                    connection.execute(statement)
                connection.commit()
            except BaseException:
                # The caller never receives this connection, so nobody else can close it.
                connection.close()
                raise
            self._ready = True
        return connection

    def next_run_id(self, user: str, started_at: str) -> str:
        # Drawn from a sequence rather than derived from what is stored: two testers starting a
        # run in the same moment must not be handed the same id. The row also records who started
        # the run and when, which is what `runs_since` counts.
        connection = self._open()
        try:
            row = connection.execute(
                self._sql(
                    "INSERT INTO console_run_ids (created_by, created_at) VALUES (?, ?) "
                    "RETURNING id"
                ),
                (user, started_at),
            ).fetchone()
            connection.commit()
        finally:
            connection.close()
        return f"r-{int(row[0]):04d}"

    def save_run(self, record: RunRecord, user: str) -> None:
        number = int(record.run_id.removeprefix("r-"))
        connection = self._open()
        try:
            connection.execute(
                self._sql(
                    "INSERT INTO console_runs (run_id, number, created_by, created_at, record) "
                    "VALUES (?, ?, ?, ?, ?)"
                ),
                (record.run_id, number, user, record.created_at, record.to_json()),
            )
            connection.commit()
        finally:
            connection.close()

    def load_run(self, run_id: str) -> RunRecord:
        connection = self._open()
        try:
            row = connection.execute(
                self._sql("SELECT record FROM console_runs WHERE run_id = ?"), (run_id,)
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise FileNotFoundError(run_id)
        return RunRecord.from_json(row[0])

    def list_runs(self) -> list[dict[str, Any]]:
        connection = self._open()
        try:
            rows = connection.execute(
                "SELECT record FROM console_runs ORDER BY number DESC"
            ).fetchall()
        finally:
            connection.close()
        return [
            {field: record[field] for field in runs.SUMMARY_FIELDS}
            for record in (json.loads(row[0]) for row in rows)
        ]

    def runs_since(self, user: str, since: str) -> int:
        # `created_at` is always the console's own UTC ISO timestamp, so comparing the text is
        # comparing the time.
        connection = self._open()
        try:
            row = connection.execute(
                self._sql(
                    "SELECT COUNT(*) FROM console_run_ids WHERE created_by = ? AND created_at >= ?"
                ),
                (user, since),
            ).fetchone()
        finally:
            connection.close()
        return int(row[0])

    def append_label(self, label: PreferenceLabel) -> None:
        connection = self._open()
        try:
            connection.execute(
                self._sql(
                    "INSERT INTO console_labels (labeller, comparison_id, label) VALUES (?, ?, ?)"
                ),
                (label.labeller, label.comparison_id, label.to_json()),
            )
            connection.commit()
        finally:
            connection.close()

    def all_labels(self) -> list[PreferenceLabel]:
        connection = self._open()
        try:
            rows = connection.execute("SELECT label FROM console_labels ORDER BY id").fetchall()
        finally:
            connection.close()
        return [PreferenceLabel.from_json(row[0]) for row in rows]

    def latest_labels(self, labeller: str | None = None) -> dict[str, PreferenceLabel]:
        return {
            label.comparison_id: label
            for label in self.all_labels()
            if labeller is None or label.labeller == labeller
        }


def database_url() -> str | None:
    return os.environ.get("PROMOKIT_CONSOLE_DATABASE_URL") or os.environ.get("DATABASE_URL") or None


def from_env() -> Store:
    url = database_url()
    if url is None:
        return FileStore()
    if url.startswith("sqlite:///"):
        path = url.removeprefix("sqlite:///")
        return SqlStore(lambda: sqlite3.connect(path), "sqlite")
    # Imported by name and only here: psycopg is installed in the console image alone (the
    # `console` extra), so nothing else in the repo may need it to import this module.
    psycopg = importlib.import_module("psycopg")

    def connect() -> _Connection:
        connection: _Connection = psycopg.connect(url)
        return connection

    return SqlStore(connect, "postgres")
