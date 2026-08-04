"""Capture the committed Layer 2 baseline (requirements §12).

**Free and offline by default.** The baseline is the judged assets for every golden event under
the *currently accepted* prompts — and the repo already holds a recording of exactly that: the
Layer 1 cassettes. So this replays them rather than paying to regenerate what is already committed.
Replay is deterministic, so the baseline is a reproducible function of committed state, and anyone
can rebuild it from a checkout with no key.

**Capture the baseline BEFORE re-recording cassettes.** That ordering is the whole correctness
condition. A prompt change misses every cassette (the key is a hash of the prompt), so the change
forces a re-record — and once the cassettes hold the *new* output, replaying them yields the new
output, not the old. Re-record first and the baseline becomes the thing under test, so the gate
compares it to itself and passes vacuously. Sequence: capture baseline → change prompt →
re-record → judge.

    make eval-baseline                 # all golden events
    make eval-baseline EVENTS=jazz-night-full
    make eval-baseline EVENTS=--live   # regenerate live instead of replaying

``--live`` regenerates against the real provider instead of the cassettes. **Billed.** Only needed
if the cassettes are stale relative to the prompts — which on a green ``main`` they never are,
since a stale cassette fails ``make test-eval``.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from conftest import CASSETTE_ROOT, KitCassetteProvider
from promokit.config import Settings
from promokit.providers.llm import LLMProvider
from quality.baseline import JUDGED_ASSETS, BaselineEntry, save
from quality.generate import current_prompt_fingerprint, generate_many, live_provider, load_golden

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "eval" / "golden" / "events.json"


def replay_provider(settings: Settings) -> LLMProvider:
    """The committed cassettes, as a provider. Never touches the network."""
    return KitCassetteProvider(
        root=CASSETTE_ROOT, model=settings.model, temperature=settings.temperature
    )


async def main(argv: list[str]) -> int:
    live = "--live" in argv
    only = [arg for arg in argv if not arg.startswith("--")]

    records = load_golden(GOLDEN_PATH)
    if only:
        records = [r for r in records if r["id"] in set(only)]
        if not records:
            print(f"no golden events matched {only}", file=sys.stderr)
            return 1

    settings = Settings()
    fingerprint = current_prompt_fingerprint()
    source = "the live provider (BILLED)" if live else "committed cassettes (offline, free)"
    print(
        f"Capturing baseline for {len(records)} event(s) from {source}\n"
        f"  model={settings.model} prompts={fingerprint}",
        file=sys.stderr,
    )

    provider = live_provider(settings) if live else replay_provider(settings)
    generated = await generate_many(records, provider)

    for event_id in sorted(generated):
        entry = BaselineEntry(
            event_id=event_id,
            model=settings.model,
            prompt_fingerprint=fingerprint,
            assets={a: generated[event_id][a] for a in JUDGED_ASSETS if a in generated[event_id]},
        )
        print(f"  wrote {save(entry).name}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
