"""Deterministic, rule-based investigation engine (no LLMs, no network, no randomness).

Pipeline: signals -> correlation -> observations -> rules (hypotheses) -> scoring -> linking -> report.
The engine works on plain dataclasses, so it is unit-testable without a database.
Bump ENGINE_VERSION whenever a rule, weight, threshold or output format changes.
"""

ENGINE_VERSION = "1.0.0"
