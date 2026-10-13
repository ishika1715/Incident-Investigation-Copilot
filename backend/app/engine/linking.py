"""Evidence linking: turn scoring factors into per-event supporting/contradicting references."""

from collections import defaultdict
from dataclasses import dataclass

from app.engine.model import Candidate

FULL_WEIGHT_POINTS = 25


@dataclass(frozen=True)
class EvidenceLink:
    event_id: int
    relation: str  # supports | contradicts | neutral
    weight: float  # 0..1, |net points referencing this event| / 25, capped
    rationale: str

    def to_dict(self) -> dict:
        return {"event_id": self.event_id, "relation": self.relation, "weight": self.weight, "rationale": self.rationale}


def link_evidence(candidate: Candidate) -> list[EvidenceLink]:
    supports: dict[int, int] = defaultdict(int)
    contradicts: dict[int, int] = defaultdict(int)
    reasons: dict[int, list[str]] = defaultdict(list)
    for factor in candidate.factors:
        for event_id in factor.event_ids:
            if factor.points > 0:
                supports[event_id] += factor.points
            else:
                contradicts[event_id] += -factor.points
            reasons[event_id].append(f"{factor.code} ({factor.points:+d}): {factor.explanation}")

    links = []
    for event_id in sorted(reasons):
        net = supports[event_id] - contradicts[event_id]
        relation = "supports" if net > 0 else "contradicts" if net < 0 else "neutral"
        links.append(EvidenceLink(
            event_id=event_id,
            relation=relation,
            weight=round(min(1.0, abs(net) / FULL_WEIGHT_POINTS), 2),
            rationale=" | ".join(reasons[event_id]),
        ))
    return links
