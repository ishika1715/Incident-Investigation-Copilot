"""Transparent hypothesis scoring.

score = min(correlational support, 30) + corroborating support - contradictions, clamped to 0..100.

* Correlational factors (``temporal``, ``service_identity``) only show co-occurrence; together
  they can add at most CORRELATIONAL_CAP points.
* If a hypothesis has no corroborating support at all, its score is capped at
  TEMPORAL_ONLY_CEILING (below MIN_PLAUSIBLE): timing alone never ranks a hypothesis.
* Status: ``refuted`` when contradictions >= support; ``supported`` when score >= SUPPORTED_MIN
  and contradictions <= 25% of support; otherwise ``proposed``. The engine never sets
  ``confirmed``: only a person can confirm a cause.
"""

from dataclasses import dataclass

from app.engine.model import CORRELATIONAL_BASES, Candidate

CORRELATIONAL_CAP = 30
TEMPORAL_ONLY_CEILING = 30
MIN_PLAUSIBLE = 40
SUPPORTED_MIN = 60
MAX_CONTRADICTION_RATIO_FOR_SUPPORTED = 0.25


@dataclass(frozen=True)
class Score:
    score: int
    confidence: float
    status: str
    support_points: int
    contradiction_points: int
    correlational_points: int
    corroborating_points: int
    correlation_only: bool
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "confidence": self.confidence,
            "status": self.status,
            "support_points": self.support_points,
            "contradiction_points": self.contradiction_points,
            "correlational_points": self.correlational_points,
            "corroborating_points": self.corroborating_points,
            "correlation_only": self.correlation_only,
            "notes": list(self.notes),
        }


def score_candidate(candidate: Candidate) -> Score:
    correlational_raw = sum(f.points for f in candidate.factors if f.points > 0 and f.basis in CORRELATIONAL_BASES)
    corroborating = sum(f.points for f in candidate.factors if f.points > 0 and f.basis not in CORRELATIONAL_BASES)
    contradiction = sum(-f.points for f in candidate.factors if f.points < 0)
    correlational = min(correlational_raw, CORRELATIONAL_CAP)
    support = correlational + corroborating
    notes = []
    if correlational_raw > CORRELATIONAL_CAP:
        notes.append(f"Correlational points capped at {CORRELATIONAL_CAP} (from {correlational_raw}).")

    score = max(0, min(100, support - contradiction))
    correlation_only = support > 0 and corroborating == 0
    if correlation_only:
        score = min(score, TEMPORAL_ONLY_CEILING)
        notes.append(
            "Only timing and service co-occurrence support this hypothesis; temporal proximity is not "
            f"evidence of causation, so the score is capped at {TEMPORAL_ONLY_CEILING}."
        )

    if contradiction and contradiction >= support:
        status = "refuted"
        notes.append("Contradicting evidence outweighs supporting evidence.")
    elif (
        score >= SUPPORTED_MIN
        and not correlation_only
        and contradiction <= MAX_CONTRADICTION_RATIO_FOR_SUPPORTED * support
    ):
        status = "supported"
    else:
        status = "proposed"

    return Score(
        score=score,
        confidence=round(score / 100, 2),
        status=status,
        support_points=support,
        contradiction_points=contradiction,
        correlational_points=correlational,
        corroborating_points=corroborating,
        correlation_only=correlation_only,
        notes=tuple(notes),
    )


def rank_key(candidate: Candidate, score: Score, rule_order: tuple[str, ...]) -> tuple:
    """Deterministic order: score, then corroborating points, then rule order, then key."""
    return (-score.score, -score.corroborating_points, rule_order.index(candidate.rule_id), candidate.key)
