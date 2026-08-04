"""Generate the committed Layer 2 baseline (requirements §12).

**Live and billed.** One full generation of the judged assets for every golden event — roughly
three provider calls per event. Run it deliberately, via ``make eval-baseline``.

Run this when a change has been *reviewed and accepted*, to record the new accepted state. Never
run it while trying to evaluate a change: regenerating the baseline from the code under test makes
the comparison compare a thing to itself and the gate passes vacuously.

    uv run python tests/quality/make_baseline.py [event-id ...]
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from promokit.config import Settings
from quality.baseline import JUDGED_ASSETS, BaselineEntry, save
from quality.generate import current_prompt_fingerprint, generate_many, live_provider, load_golden

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "eval" / "golden" / "events.json"


async def main(only: list[str]) -> int:
    records = load_golden(GOLDEN_PATH)
    if only:
        records = [r for r in records if r["id"] in set(only)]
        if not records:
            print(f"no golden events matched {only}", file=sys.stderr)
            return 1

    settings = Settings()
    fingerprint = current_prompt_fingerprint()
    print(
        f"Generating baseline for {len(records)} event(s) "
        f"with model={settings.model} prompts={fingerprint}\n"
        "This makes live, billed provider calls.",
        file=sys.stderr,
    )

    generated = await generate_many(records, live_provider(settings))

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
