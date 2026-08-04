"""Record/replay provider — the default offline provider for content-bearing tests.

In **replay mode** (default; used by ``make check`` and ``make test-eval``) a response is looked
up by a deterministic key derived from the request (model + temperature + system + user). It
never touches the network; a missing cassette is a **hard error** — a changed prompt must be
re-recorded, and that failure is the signal, not a silent fallback (requirements §12; the testing
rule "must run offline, must not depend on live responses").

In **record mode** (``PROMOKIT_RECORD=1``) it calls a real provider once and writes the cassette.
Cassettes are committed under ``tests/eval/cassettes/<asset>/`` and give real model output frozen
for bit-reproducibility. Phase 1 ships the machinery; each Phase 2 generator owner records the
actual cassette files for its asset.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from promokit.providers.llm import Completion, JSONSchema, LLMProvider

RECORD_ENV = "PROMOKIT_RECORD"


def record_enabled() -> bool:
    """True when cassette recording is switched on via the env flag."""
    return os.environ.get(RECORD_ENV, "") not in ("", "0", "false", "False")


def cassette_key(model: str, temperature: float, system: str, user: str) -> str:
    """Deterministic, filesystem-safe key for one request. Any change to model, temperature, or
    prompt content yields a new key — so prompt drift surfaces as a missing cassette."""
    payload = "\x00".join([model, repr(temperature), system, user])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CassetteLLMProvider:
    """Replays recorded ``Completion``s from ``cassette_dir``; records them when enabled.

    ``model``/``temperature`` participate in the cassette key so replayed output matches the
    exact request that produced it. ``real_provider`` is only needed in record mode.
    """

    def __init__(
        self,
        cassette_dir: Path,
        model: str,
        temperature: float,
        real_provider: LLMProvider | None = None,
    ) -> None:
        self._dir = Path(cassette_dir)
        self._model = model
        self._temperature = temperature
        self._real = real_provider

    def _path(self, key: str) -> Path:
        return self._dir / f"{key}.json"

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        # ``schema`` is ignored: a replay returns text that already parsed when it was
        # recorded, and the key deliberately does not cover it (see ``cassette_key``).
        key = cassette_key(self._model, self._temperature, system, user)
        path = self._path(key)

        if record_enabled():
            if self._real is None:
                raise RuntimeError(
                    f"{RECORD_ENV} is set but CassetteLLMProvider has no real provider to record"
                )
            completion = await self._real.complete(system, user)
            self._write(path, system, user, completion)
            return completion

        if not path.exists():
            raise FileNotFoundError(
                f"No cassette for this request at {path}. The prompt likely changed — "
                f"re-record with {RECORD_ENV}=1. (Replay never falls back to the network.)"
            )
        return self._read(path)

    def _write(self, path: Path, system: str, user: str, completion: Completion) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "model": self._model,
            "temperature": self._temperature,
            "system": system,
            "user": user,
            "text": completion.text,
            "input_tokens": completion.input_tokens,
            "output_tokens": completion.output_tokens,
        }
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    def _read(self, path: Path) -> Completion:
        record = json.loads(path.read_text(encoding="utf-8"))
        return Completion(
            text=record["text"],
            input_tokens=record["input_tokens"],
            output_tokens=record["output_tokens"],
        )
