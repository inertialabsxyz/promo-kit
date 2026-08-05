"""The promo-kit dev console — a developer-facing client for driving the HTTP API by hand.

Deliberately outside ``src/``: ``pyproject.toml`` finds packages under ``src`` only, so this one
is excluded from the wheel, and ``.dockerignore`` keeps it out of the image. It talks to the
service over the documented HTTP API and imports nothing from it but ``promokit.schemas``
(enforced by ``tests/devtool/test_boundary.py``).
"""
