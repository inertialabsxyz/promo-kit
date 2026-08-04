"""Layer 2 quality evals — rubric-based LLM-as-judge (requirements §12).

Layer 1 (`tests/eval/test_ev*.py`) asserts the *contract*: lengths, required fields, facts present.
It cannot see whether the copy is any good, and it is structurally unable to — every Layer 1 check
is a deterministic assertion over replayed cassettes. Layer 2 is the instrument for the questions
that have no code-checkable answer: is this copy clear, does it carry a call to action, do three
cadences actually differ from one another, does a steering hint move the output where it was
asked to go.

**This layer cannot run offline, and that is structural.** A cassette key is
``SHA-256(model, temperature, system, user)``, so changing a prompt misses every key — and the
judge's whole job is to read output that no cassette contains. Layer 2 is therefore live, billed,
and run deliberately (``make test-quality``), in the same category as the container smoke test.
It lives outside ``tests/eval/`` deliberately: ``make test-eval`` runs ``pytest tests/eval``, so
a Layer 2 module under that tree would fire live billed judge calls inside the offline CI gate.
It is in neither ``make check`` nor ``make test-eval``, whose defining property is that they run
offline. The live tests additionally refuse to run unless ``PROMOKIT_QUALITY=1`` is set, so a
whole-tree ``pytest`` cannot bill anyone by accident.

The judge is **content, not control** (the project's own principle): it emits a preference and a
reason, and deterministic code in `gate.py` owns the threshold, the aggregation and the pass/fail.
Handing the gate itself to a nondeterministic process would defeat the point of having one.

Scope of this first cut: **EV-10** (copy quality) and **EV-11** (regeneration steering). **EV-9**
(brand-voice fit) is not implemented — it scores output against the host's supplied example posts,
and the golden set has none, because nobody has yet chosen the culture centre's best posts. That
is an adoption-stage decision for the centre, not an engineering gap; see
``docs/production-checklist.md``.
"""
