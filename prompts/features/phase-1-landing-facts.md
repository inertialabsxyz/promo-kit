# Run 2 — Phase 1: Reader-visible landing facts

**Branch:** `feat/landing-facts`
**Depends on:** current `main`
**Runs in parallel with:** nothing

**Prompt:**

You are fixing a gap in promo-kit's **landing** asset: the generator already knows the event's date,
venue and price, emits all three into the JSON-LD for crawlers, and then drops every one of them
from the body copy a human reads. Read **requirements FR-4** (landing: meta title, meta description,
body copy, schema.org `Event` JSON-LD), **EV-1** (structured, individually addressable output),
**EV-3** (landing structured data), **EV-8/D2** (facts appear verbatim; nothing invented), and
**§12** (determinism) in `docs/promo-kit-requirements.md`. Also read **architecture §7** ("Landing").

Your scope is one generator module, its two eval files, its unit tests, and a short spec
subsection. No new module, no schema change, no new config.

### The problem

`LandingGenerator.generate` (`src/promokit/generators/landing.py:148`) builds four things. Two of
them are thinner than FR-4 needs.

**1. The body drops the facts.** `build_body_html(title, description)` (line 86) takes exactly two
arguments and emits exactly `<h1>{title}</h1>` plus a `<p>` per description block. For the golden
set's `jazz-night-full` the entire reader-visible page is:

```html
<h1>Jazz Night at the Old Mill</h1>
<p>An intimate evening of live jazz featuring the Riverside Quartet, with a bar and small
plates available all night.</p>
```

Meanwhile `build_event_jsonld` (line 96), fed from the same `EventIn`, emits `startDate`
`2026-08-01T19:00:00+01:00`, `location` "The Old Mill, Riverside Hall", and `offers.price` "£15".
Google is told when, where and how much. **The visitor reading the page is not.** That is backwards
for a page whose entire job is to sell a ticket, and it is not a copywriting problem — the facts are
already validated on `EventIn`, so surfacing them invents nothing and needs no LLM.

The golden set shows the scale: **15 of 18 events carry at least one of `eventDate` / `venue` /
`price`** (15 dates, 13 venues, 13 prices, 12 with all three), and today not one of those values
reaches the body.

**2. The search snippet carries no selling copy.** `build_meta_description(title, category,
event_date)` (line 67) assembles `"{title} — {Category} event on {date}."` and never reads
`event.description`. For `jazz-night-full` the snippet competing for the click in a search result
is:

> Jazz Night at the Old Mill — Music event on 1 August 2026.

The title tag already shows the title, so the snippet spends its opening words repeating it and its
remaining budget on a generic template. The one genuinely persuasive sentence promo-kit was handed
— "An intimate evening of live jazz featuring the Riverside Quartet" — never appears.

### Context (what you can rely on)

- `src/promokit/generators/landing.py` — yours. Every function in it is pure except
  `LandingGenerator.generate` and `_maybe_polish`.
  - `_human_date` (line 38) already reformats an ISO 8601 string to `1 August 2026` and falls back
    to the raw string when `datetime.fromisoformat` refuses it. **This is your precedent for
    reformatting a fact without inventing one** — reuse the same fallback discipline.
  - `_truncate` (line 49) trims on a word boundary and appends `…`. Word-boundary trimming is what
    keeps a truncated snippet from splitting `£1,500` into `£1,5`; do not replace it with a naive
    slice.
  - `_META_TITLE_MAX` = 60, `_META_DESCRIPTION_MAX` = 160.
  - `build_body_html` HTML-escapes every interpolated value via `html.escape`. Anything you add to
    the body carries untrusted host input and must be escaped the same way.
- `src/promokit/schemas.py` (**frozen**) — read only. `EventIn` has `title`, `description` (both
  required) and optional `imageUrl`, `category`, `eventDate`, `venue`, `price`. `LandingAsset` has
  `status`, `metaTitle`, `metaDescription`, `bodyHtml`, `jsonLd`, `message`. **The facts go inside
  `bodyHtml`; you are not adding an asset field.** The response contract does not change, so no
  devtool, no client, and no host integration has to change with you.
- `src/promokit/config.py` (**frozen**) — read only. This phase adds **no** setting. Reader-visible
  facts are the base rendering path, always on, not an optional step to gate.
- **The base path uses no LLM and must stay that way.** `PROMOKIT_LANDING_POLISH` (line 24) is off
  by default and gates only the optional body-copy rewrite. `tests/eval/cassettes/landing/` is
  **empty**, so the polish test in `tests/eval/test_ev3_landing.py:76` skips — that is the one
  skip in the `make test-eval` baseline, and it must stay a skip.
- `_POLISH_SYSTEM` (line 30) and `_build_polish_prompt` (line 133) — **do not change either.** They
  are the accepted prompt for the optional path; leaving them byte-identical is what keeps this
  change out of Layer 2 (`.claude/rules/testing.md`) entirely.

### Your Task

**1. Reader-visible facts in the body — `build_body_html`.**

Widen the signature to accept the facts it is currently blind to, keyword-only so the existing
two-positional-argument call sites read unchanged:

```python
def build_body_html(
    title: str,
    description: str,
    *,
    event_date: str | None = None,
    venue: str | None = None,
    price: str | None = None,
) -> str:
```

After the description paragraphs, emit a definition list of the facts that are **actually present** —
`<dl>` with a `<dt>`/`<dd>` pair per fact, in the order **date, venue, price**. Omit the whole `<dl>`
when none of the three is supplied, exactly as `build_event_jsonld` omits absent properties. Every
value is HTML-escaped. A missing fact produces no row, no placeholder, and no "TBC" — inventing a
value here would breach D2 as surely as inventing one in the JSON-LD.

**Venue and price pass through verbatim.** Only the date is reformatted, and only for readability.

**The date needs its time, and must not grow one.** `_human_date` deliberately drops the time
component, which is right for a 160-character snippet and wrong for the page a ticket-buyer reads:
`2026-08-01T19:00:00+01:00` should render as `1 August 2026, 7:00pm`. Add a separate helper for the
body and leave `_human_date` alone — the snippet keeps using it.

The trap: `datetime.fromisoformat("2026-08-01")` succeeds and yields midnight, so formatting the
parsed value unconditionally prints `12:00am` for a date-only input — a time the host never supplied.
**Decide whether a time exists from the input string (does it carry a `T` time component), not from
the parsed `datetime`.** Keep `_human_date`'s fallback: an unparseable string passes through raw
rather than raising. Say all of this in the docstring; it is the single most likely bug in the
change.

**2. A snippet that sells — `build_meta_description`.**

Lead with the event's own hook instead of repeating the title:

```python
def build_meta_description(
    title: str,
    description: str,
    category: str | None = None,
    event_date: str | None = None,
) -> str:
```

Take the description's **first sentence** (fall back to the whole description when there is no
sentence boundary), then append the existing category/date detail, then `_truncate` to
`_META_DESCRIPTION_MAX`. The title no longer appears — the `<title>` tag already carries it, and
the snippet's 160 characters are better spent on the hook.

**Drop the detail rather than truncating into it.** If the hook alone already fills the budget,
append nothing and truncate the hook: a snippet ending `"… — Music event on 1 Augu…"` reads as a
broken fact, which is worse than no fact. Keep `title` as a parameter — it stays the sensible
fallback if a caller ever has no usable description — but do not put it in the output.

**3. Wire both through the generator.** In `generate` (line 148), pass `event.eventDate`,
`event.venue` and `event.price` to `build_body_html`, and `event.description` to
`build_meta_description`.

**Then fix the same call inside `_maybe_polish` (line 185).** It rebuilds the body from the polished
prose via `build_body_html(event.title, polished)` — with a widened signature that call silently
drops the facts block, so switching `PROMOKIT_LANDING_POLISH` on would *remove* information from the
page. Pass the same three facts. This is the second most likely bug in the change and no default-off
test will catch it; test it explicitly (task 5).

**4. Requirements — `docs/promo-kit-requirements.md`.** FR-4 names "body copy" without saying what
it must contain, which is how the gap survived review. Add a **short** subsection under FR-4 —
mirror the shape of **FR-3a**, which records the poster's artwork decision the same way — stating
that the body copy must surface, for a human reader, the same supplied facts the JSON-LD carries
(date, venue, price), that absent facts appear nowhere rather than as placeholders, and that the
meta description leads with the event's own description rather than a generic template. Record the
outcome, not the implementation: no `<dl>`, no function names, no date format in the spec.

**5. Tests.**

`tests/unit/test_landing.py`:

- The three existing meta-description tests (lines 77–89) assert the old shape and **will fail**.
  Updating them is correct here because the phase asks for exactly this behaviour change — but say
  so in the commit message, and change only the assertions the new contract actually moves.
- New, for the facts block: all three facts present renders all three, in order; each subset renders
  only what was supplied; none supplied renders no `<dl>` at all; a venue containing `&` or `<` comes
  out escaped; `2026-08-01T19:00:00+01:00` renders both the date and `7:00pm`; a date-only
  `2026-08-01` renders the date and **no time**; an unparseable date string passes through raw.
- New, for the snippet: the description's first sentence leads; the category/date detail follows; a
  description longer than the budget truncates without a trailing partial fact; the title does not
  appear.
- New, for the polish path: with `PROMOKIT_LANDING_POLISH` set and a stub provider returning fixed
  prose, the returned `bodyHtml` still carries the venue and price. This is the regression test for
  the `_maybe_polish` trap, and nothing else in the suite covers it.

`tests/eval/test_ev3_landing.py` (**EV-3**) — the existing JSON-LD assertions must stay green
**unchanged**. Extend `test_landing_meta_and_body_present` (or add one test beside it) to assert
over the whole golden set that whenever an event supplies a venue or a price, that exact string
appears in the body's reader-visible text — and when it does not, no such row exists. Note what that
assertion is worth: against today's `main` it fails for 13 of the 18 golden events.

`tests/eval/test_ev8_grounding.py` (**EV-8**) — `test_ev8_landing_is_grounded_verbatim` (line 89)
already asserts the title and description survive verbatim into the body. Extend it in both
directions the file's docstring describes: venue and price appear **verbatim** in the body when
supplied, and are absent when not.

**Mind `_assert_invents_nothing` (line 75)** — it strips tags, then requires every money amount,
four-digit year and ISO date left in `metaDescription` and `bodyHtml` to appear in the supplied
facts. Your reformatted date must keep its year traceable (`1 August 2026` → `2026`, which is in the
corpus via the ISO string), and your truncation must never emit a money amount the corpus lacks.
`_human_date` already clears this bar; match it.

`tests/eval/test_ev1_structure.py` and the integration suites — expected to pass unchanged, but
**verify rather than assume**. EV-1 feeds `bodyHtml` through an `HTMLParser` (line 68), so a
malformed `<dl>` fails there and nowhere else.

### Do Not Touch

- `src/promokit/schemas.py`, `config.py`, `app.py`, `brandvoice.py`, `browser.py`,
  `generators/base.py` — **frozen**; read only. No new asset field, no new setting. If you believe
  the facts need their own `LandingAsset` field, **stop and flag it** rather than editing the schema.
- `_POLISH_SYSTEM` and `_build_polish_prompt` in `landing.py` — the optional path's prompt is
  accepted and stays byte-identical. You are changing what deterministic code assembles *around* the
  polished prose, not what the model is asked for.
- `src/promokit/generators/{social,email,poster,artwork}.py`, `templates/**` — different assets. The
  landing asset renders no template and no HTML page; it returns fragments the host pastes into its
  own event page.
- `src/promokit/orchestrator.py`, `providers/**` — not your domain. The landing base path is
  LLM-free and stays that way.
- `tests/eval/golden/events.json` — **frozen**. Your assertions must hold against the golden set as
  it stands; do not add or edit an event to make one pass.
- `tests/quality/**` and `tests/eval/cassettes/**` — you change no prompt, so you invalidate no
  cassette and move no Layer 2 baseline. `PROMOKIT_RECORD=1` must never appear in this phase. The
  empty `cassettes/landing/` directory stays empty.
- `build_event_jsonld` — out of scope. `endDate`, `performer`, `organizer` and `eventStatus` are
  real gaps in the structured data, but they are not this phase's gap; the JSON-LD already carries
  every fact `EventIn` supplies.

**Explicitly out of scope: a call-to-action or ticket link.** The landing body has no "book now"
because `EventIn` has no `ticketUrl` — adding one is an **FR-1 input-schema** change against a
frozen module, not an FR-4 body-copy change. If it comes up, flag it as a follow-up phase; do not
smuggle it in.

Also out of scope: a full HTML page or `<head>` fragment, any CSS or styling, hosting or serving the
page, and putting an LLM anywhere in the base path.

### Verification

The gate baselines on current `main` — confirm them yourself before you start, and expect them to
move only by the tests you add:

```bash
make check
# → 414 passed

make test-eval
# → 187 passed, 1 skipped   (the skip is the unrecorded landing polish cassette; it stays a skip)
```

Then, after the change:

```bash
uv run pytest tests/unit/test_landing.py -q
# → passes; facts block presence/absence/order/escaping, date-with-time vs date-only,
#   snippet leads with the description, polish path keeps the facts

uv run pytest tests/eval/test_ev3_landing.py -q
# → passes; JSON-LD assertions unchanged, plus venue/price visible in the body for all
#   13 golden events that supply them

uv run pytest tests/eval/test_ev8_grounding.py -q
# → passes; venue and price verbatim in the body, absent when unsupplied, nothing invented

uv run pytest tests/eval/test_ev1_structure.py -q
# → passes unchanged; bodyHtml still parses as HTML
```

**This is a change to something a person reads — read the output.** A green EV-3 proves the venue
string is present, not that the page reads well:

```bash
uv run python - <<'PY'
import asyncio, json, pathlib
from promokit.generators.landing import LandingGenerator
from promokit.schemas import EventIn, Options

golden = json.loads(pathlib.Path("tests/eval/golden/events.json").read_text())
async def main():
    for rec in golden[:6]:
        a = await LandingGenerator().generate(EventIn(**rec["event"]), Options())
        print(f"--- {rec['id']}\n{a.metaDescription}\n{a.bodyHtml}\n")
asyncio.run(main())
PY
```

Check three things by eye: the snippet reads like a sentence a human would click and stays under
160 characters; the facts block reads naturally for an event with all three facts **and** for one
with only a date; and no event shows a time, price or venue the input did not supply. Then re-run
the script and diff the output — identical bytes across two processes is §12 determinism, and the
landing base path has no excuse for anything else.
