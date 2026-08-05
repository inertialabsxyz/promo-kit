"""The batch driver, exercised end to end against a fake client — no network, no LLM.

The pure parts (argument parsing, target resolution, the report) are called directly; everything
that would talk to the service goes through ``cli.build_client``, the seam the module publishes
for exactly this.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from devtool.client import ConsoleResponse

from devtool import cli, golden, runs

KIT_ASSETS = {name: {"status": "ok"} for name in ("social", "poster", "landing", "email")}
KIT_BODY: dict[str, Any] = {"generatedAt": "2026-08-05T10:00:00Z", "assets": KIT_ASSETS}


def kit_with_error(asset: str, message: str = "provider timed out") -> dict[str, Any]:
    assets = {name: dict(value) for name, value in KIT_ASSETS.items()}
    assets[asset] = {"status": "error", "message": message}
    return {"generatedAt": "2026-08-05T10:00:00Z", "assets": assets}


class FakeClient:
    """Answers with a fixed body, recording the calls and the peak number in flight."""

    def __init__(self, status_code: int = 200, body: Any = None) -> None:
        self.status_code = status_code
        self.body = KIT_BODY if body is None else body
        self.calls: list[tuple[str, dict[str, Any], str]] = []
        self.in_flight = 0
        self.peak_in_flight = 0
        self.closed = False
        # Holding the first event back proves the report is ordered by the golden set rather
        # than by completion.
        self.slow_first = False

    async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        return await self._record("promokit", payload, correlation_id)

    async def regenerate(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        return await self._record("regenerate", payload, correlation_id)

    async def aclose(self) -> None:
        self.closed = True

    async def _record(
        self, name: str, payload: dict[str, Any], correlation_id: str
    ) -> ConsoleResponse:
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            slow = self.slow_first and correlation_id == "console-r-0001"
            await asyncio.sleep(0.05 if slow else 0.0)
            self.calls.append((name, payload, correlation_id))
            return ConsoleResponse(
                status_code=self.status_code, body=self.body, duration_seconds=1.5
            )
        finally:
            self.in_flight -= 1


class UnreachableClient(FakeClient):
    """A service that is not running — the most common failure of a dev tool."""

    async def _record(
        self, name: str, payload: dict[str, Any], correlation_id: str
    ) -> ConsoleResponse:
        raise httpx.ConnectError("[Errno 61] Connection refused")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient()
    monkeypatch.setattr(cli, "build_client", lambda: client)
    return client


def stored_records(store: Path) -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(store.glob("r-*.json"))]


# --- Argument parsing -------------------------------------------------------------------------


def test_parser_accepts_each_subcommands_valid_forms() -> None:
    parser = cli.build_parser()

    run = parser.parse_args(["run", "--event-id", "jazz-night-full", "--json"])
    assert (run.command, run.event_id, run.as_json) == ("run", "jazz-night-full", True)
    assert run.concurrency == cli.DEFAULT_CONCURRENCY

    sweep = parser.parse_args(["run", "--all", "--concurrency", "2"])
    assert (sweep.all, sweep.concurrency) == (True, 2)

    regen = parser.parse_args(
        ["regen", "--event-id", "jazz-night-full", "--asset", "social", "--hint", "playful"]
    )
    assert (regen.asset, regen.hint) == ("social", "playful")

    assert parser.parse_args(["show", "--list"]).list_runs is True
    assert parser.parse_args(["show", "r-0001"]).run_id == "r-0001"


def test_missing_subcommand_is_a_usage_error_not_a_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main([]) == 1
    assert "devtool.cli: error:" in capsys.readouterr().err


def test_run_without_a_selector_names_all_three(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run"]) == 1
    message = capsys.readouterr().err
    assert "--event-id" in message and "--all" in message and "--file" in message
    assert "got none" in message


def test_run_with_several_selectors_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "--all", "--event-id", "jazz-night-full"]) == 1
    message = capsys.readouterr().err
    assert "exactly one of" in message
    assert "got --event-id, --all" in message


def test_unknown_golden_id_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "--event-id", "no-such-event"]) == 1
    assert "no such golden event: no-such-event" in capsys.readouterr().err


def test_unknown_asset_is_rejected_by_the_parser(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["regen", "--event-id", "jazz-night-full", "--asset", "banner"]) == 1
    assert "--asset" in capsys.readouterr().err


def test_zero_concurrency_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "--all", "--concurrency", "0"]) == 1
    assert "--concurrency must be at least 1" in capsys.readouterr().err


# --- Targets ----------------------------------------------------------------------------------


def test_file_target_accepts_a_bare_event(tmp_path: Path) -> None:
    path = tmp_path / "event.json"
    path.write_text(json.dumps({"title": "Jazz", "description": "Live jazz"}), encoding="utf-8")

    target = cli.load_file_target(path)
    assert target.event_id is None
    assert target.event["title"] == "Jazz"
    assert target.options == {}


def test_file_target_accepts_a_full_record(tmp_path: Path) -> None:
    path = tmp_path / "record.json"
    path.write_text(
        json.dumps({"id": "adhoc-1", "event": {"title": "Jazz"}, "options": {"platforms": ["x"]}}),
        encoding="utf-8",
    )

    target = cli.load_file_target(path)
    assert (target.event_id, target.options) == ("adhoc-1", {"platforms": ["x"]})


def test_unreadable_file_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["run", "--file", str(tmp_path / "missing.json")]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_malformed_file_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    assert cli.main(["run", "--file", str(path)]) == 1
    assert "is not valid JSON" in capsys.readouterr().err


# --- run --------------------------------------------------------------------------------------


def test_run_event_id_stores_exactly_one_record(store: Path, fake_client: FakeClient) -> None:
    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 0

    records = stored_records(store)
    assert len(records) == 1
    record = records[0]
    assert record["run_id"] == "r-0001"
    assert record["correlation_id"] == "console-r-0001"
    assert record["event_id"] == "jazz-night-full"
    assert record["event"]["title"] == "Jazz Night at the Old Mill"
    assert record["asset"] is None and record["hint"] is None
    assert record["response"] == KIT_BODY

    name, payload, correlation_id = fake_client.calls[0]
    assert (name, correlation_id) == ("promokit", "console-r-0001")
    assert payload["event"]["title"] == "Jazz Night at the Old Mill"
    assert fake_client.closed


def test_run_all_sweeps_the_whole_golden_set(store: Path, fake_client: FakeClient) -> None:
    assert cli.main(["run", "--all"]) == 0

    records = stored_records(store)
    assert len(records) == 18
    assert [record["run_id"] for record in records[:2]] == ["r-0001", "r-0002"]
    assert all(record["correlation_id"] == f"console-{record['run_id']}" for record in records)


@pytest.mark.parametrize("concurrency", [1, 2, 4])
def test_run_all_never_exceeds_the_concurrency_limit(
    store: Path, fake_client: FakeClient, concurrency: int
) -> None:
    assert cli.main(["run", "--all", "--concurrency", str(concurrency)]) == 0
    # Exactly the limit, not merely under it: `<=` alone would also pass if the sweep had
    # silently gone serial, and `>` is what a dropped semaphore looks like (18 in flight).
    assert fake_client.peak_in_flight == concurrency
    assert len(fake_client.calls) == 18


def test_summary_is_in_golden_order_whatever_order_the_service_answers_in(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client.slow_first = True
    assert cli.main(["run", "--all", "--concurrency", "4"]) == 0

    printed = [line.split()[0] for line in capsys.readouterr().out.splitlines()[:18]]
    assert printed == golden.event_ids()
    # The fake answered the first event last, so completion order really did differ.
    assert fake_client.calls[0][2] != "console-r-0001"


def test_run_appends_to_an_existing_store(store: Path, fake_client: FakeClient) -> None:
    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 0
    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 0
    assert [record["run_id"] for record in stored_records(store)] == ["r-0001", "r-0002"]


def test_run_from_a_file_records_no_golden_id(
    store: Path, fake_client: FakeClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "event.json"
    path.write_text(json.dumps({"title": "Jazz", "description": "Live"}), encoding="utf-8")

    assert cli.main(["run", "--file", str(path)]) == 0
    assert stored_records(store)[0]["event_id"] is None
    assert "(ad-hoc)" in capsys.readouterr().out


# --- exit codes -------------------------------------------------------------------------------


def test_exit_code_is_zero_when_every_asset_is_ok(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 0
    out = capsys.readouterr().out
    assert "social:ok poster:ok landing:ok email:ok" in out
    assert '0 of 4 assets returned "error"' in out


def test_exit_code_is_one_when_an_asset_errors(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client.body = kit_with_error("poster", "render timed out")

    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 1

    out = capsys.readouterr().out
    assert "poster:error" in out
    assert "render timed out" in out
    assert '1 of 4 assets returned "error"' in out
    # Fail-soft is the service's specified behaviour (FR-9): the run is still stored.
    assert stored_records(store)[0]["response"]["assets"]["poster"]["status"] == "error"


def test_non_2xx_prints_the_status_and_the_details_and_exits_one(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client.status_code = 400
    fake_client.body = {
        "error": "validation_error",
        "details": [{"loc": ["body", "event", "title"], "msg": "field required"}],
    }

    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 1

    out = capsys.readouterr().out
    assert "HTTP 400" in out
    assert "validation_error" in out
    assert "field required" in out


def test_a_response_missing_an_asset_slot_reports_it_rather_than_crashing(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    # Contract drift is what the console exists to surface (the client logs it rather than
    # raising), so a missing slot must come out as a printed diagnosis and exit 1.
    fake_client.body = {"assets": {name: {"status": "ok"} for name in ("social", "poster")}}

    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 1

    out = capsys.readouterr().out
    assert "landing:error" in out and "email:error" in out
    assert "email returned error — no message" in out


def test_unreachable_service_reports_the_base_url_and_exits_one(
    store: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PROMOKIT_CONSOLE_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(cli, "build_client", UnreachableClient)

    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 1

    error = capsys.readouterr().err
    assert "cannot reach http://127.0.0.1:8000" in error
    assert "Connection refused" in error


# --- --json -----------------------------------------------------------------------------------


def test_json_mode_emits_only_json_on_stdout(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["run", "--event-id", "jazz-night-full", "--json"]) == 0

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert [record["correlation_id"] for record in payload] == ["console-r-0001"]
    assert payload[0]["response"] == KIT_BODY
    # The human summary is still printed — on stderr, where it cannot corrupt the pipe.
    assert "social:ok" in captured.err


def test_json_mode_stays_parseable_when_an_asset_errors(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client.body = kit_with_error("email")
    assert cli.main(["run", "--all", "--json"]) == 1

    captured = capsys.readouterr()
    assert len(json.loads(captured.out)) == 18
    assert "email returned error" in captured.err


# --- regen ------------------------------------------------------------------------------------


def test_regen_stores_the_asset_and_the_hint(store: Path, fake_client: FakeClient) -> None:
    fake_client.body = {"status": "ok", "variants": []}

    assert (
        cli.main(
            [
                "regen",
                "--event-id",
                "jazz-night-full",
                "--asset",
                "social",
                "--hint",
                "much more playful",
            ]
        )
        == 0
    )

    record = stored_records(store)[0]
    assert record["asset"] == "social"
    assert record["hint"] == "much more playful"
    assert record["correlation_id"] == "console-r-0001"

    name, payload, _ = fake_client.calls[0]
    assert name == "regenerate"
    assert payload["asset"] == "social"
    assert payload["options"]["tweakHint"] == "much more playful"


def test_regen_exit_code_follows_the_single_asset_status(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client.body = {"status": "error", "message": "provider refused"}

    assert cli.main(["regen", "--event-id", "jazz-night-full", "--asset", "email"]) == 1

    out = capsys.readouterr().out
    assert "email:error" in out
    assert "provider refused" in out


def test_regen_without_a_hint_sends_no_tweak_hint(store: Path, fake_client: FakeClient) -> None:
    fake_client.body = {"status": "ok", "variants": []}
    assert cli.main(["regen", "--event-id", "jazz-night-full", "--asset", "social"]) == 0

    _, payload, _ = fake_client.calls[0]
    assert "tweakHint" not in payload["options"]
    assert stored_records(store)[0]["hint"] is None


# --- show -------------------------------------------------------------------------------------


def test_show_reads_the_store_without_a_client(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 0
    assert cli.main(["run", "--event-id", "all-day-market"]) == 0
    capsys.readouterr()
    before = len(fake_client.calls)

    assert cli.main(["show", "--list"]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in listed] == ["r-0002", "r-0001"]

    assert cli.main(["show", "r-0001"]) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["run_id"] == "r-0001"
    assert record["response"] == KIT_BODY

    assert len(fake_client.calls) == before


def test_show_list_on_an_empty_store(store: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["show", "--list"]) == 0
    assert "no runs recorded yet" in capsys.readouterr().out


def test_show_list_as_json(
    store: Path, fake_client: FakeClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["run", "--event-id", "jazz-night-full"]) == 0
    capsys.readouterr()

    assert cli.main(["show", "--list", "--json"]) == 0
    summaries = json.loads(capsys.readouterr().out)
    assert [summary["run_id"] for summary in summaries] == ["r-0001"]


def test_show_needs_exactly_one_of_list_or_a_run_id(
    store: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["show"]) == 1
    assert "either --list or one run id" in capsys.readouterr().err

    assert cli.main(["show", "--list", "r-0001"]) == 1
    assert "either --list or one run id" in capsys.readouterr().err


def test_show_unknown_run_is_a_usage_error(store: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["show", "r-9999"]) == 1
    assert "no such run: r-9999" in capsys.readouterr().err


# --- scope ------------------------------------------------------------------------------------


def test_cli_adds_no_phase_3_subcommand() -> None:
    # `label` / `compare` / `judge` belong to Phase 3; this command must not grow them.
    for forbidden in ("label", "compare", "judge"):
        assert cli.main([forbidden]) == 1
