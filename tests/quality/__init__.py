"""Layer 2 quality evals — rubric-based LLM-as-judge (requirements §12).

Layer 1 (`tests/eval/test_ev*.py`) asserts the *contract*: lengths, required fields, facts present.
It cannot see whether the copy is any good, and it is structurally unable to — every Layer 1 check
is a deterministic assertion over replayed cassettes. Layer 2 is the instrument for the questions
that have no code-checkable answer: is this copy clear, does it carry a call to action, do three
cadences actually differ from one another, does a steering hint move the output where it was
asked to go.

**The judging is what cannot run offline — the generation mostly can.** It is worth separating the
two, because conflating them costs real money:

* **The baseline is free.** It is the judged assets under the *accepted* prompts, and the repo
  already records exactly that in the Layer 1 cassettes. ``make eval-baseline`` replays them; it
  needs no key and is byte-reproducible from a checkout.
* **Candidates are usually free too.** A prompt change misses every cassette (the key is a hash of
  the prompt), which forces a re-record for Layer 1 anyway — and that record pass *is* the live
  generation. Replaying the re-recorded cassettes gets the new output at no extra cost.
* **The judge call is irreducibly live.** It reads a (baseline, candidate) pair no cassette
  contains, and recording its verdict would mean replaying an opinion about output already judged.

So Layer 2 is billed, but the bill is the judging. It lives outside ``tests/eval/`` deliberately:
``make test-eval`` runs ``pytest tests/eval``, so a Layer 2 module under that tree would fire live
judge calls inside the offline CI gate. It is in neither ``make check`` nor ``make test-eval``, and
the live tests refuse to run unless ``PROMOKIT_QUALITY=1`` is set, so a whole-tree ``pytest``
cannot bill anyone by accident.

The judge is **content, not control** (the project's own principle): it emits a preference and a
reason, and deterministic code in `gate.py` owns the threshold, the aggregation and the pass/fail.
Handing the gate itself to a nondeterministic process would defeat the point of having one.

Scope of this first cut: **EV-10** (copy quality) and **EV-11** (regeneration steering). **EV-9**
(brand-voice fit) is not implemented — it scores output against the host's supplied example posts,
and the golden set has none, because nobody has yet chosen the culture centre's best posts. That
is an adoption-stage decision for the centre, not an engineering gap; see
``docs/production-checklist.md``.
"""
