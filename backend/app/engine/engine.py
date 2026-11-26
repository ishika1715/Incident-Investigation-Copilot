"""Orchestrates the engine: ``analyze(EngineInput) -> dict`` (JSON-serialisable and deterministic)."""

import hashlib
import json
import re
from datetime import timedelta

from app.engine import ENGINE_VERSION, signals
from app.engine.correlation import correlate
from app.engine.linking import link_evidence
from app.engine.model import EngineInput, iso
from app.engine.observations import build_observations
from app.engine.report import CAVEATS, build_summary, build_timeline, render_markdown
from app.engine.rules import RULE_ORDER, RULES, Context
from app.engine.scoring import MIN_PLAUSIBLE, rank_key, score_candidate

INSUFFICIENT = "insufficient_evidence"
INCONCLUSIVE = "inconclusive"
RANKED = "hypotheses_ranked"


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def evidence_digest(data: EngineInput) -> str:
    """Hash of every input the engine reads; unchanged evidence -> unchanged digest."""
    inc = data.incident
    payload = {
        "incident": [inc.id, inc.reference, inc.title, inc.severity, iso(inc.detected_at), inc.primary_service],
        "events": [
            [e.id, iso(e.occurred_at), e.source_type, e.level, e.message, e.service, e.correlation_id,
             e.external_id, e.original_event_type, e.attributes]
            for e in sorted(data.events, key=lambda e: e.id)
        ],
    }
    return sha256(canonical_json(payload))


def _sorted_events(data: EngineInput):
    return tuple(sorted(data.events, key=lambda e: (e.occurred_at, e.id)))


def _insufficiency_reasons(data: EngineInput, events, ranked) -> list[str]:
    reasons = []
    problems = [e for e in events if signals.is_problem(e)]
    primary = data.incident.primary_service
    if not events:
        reasons.append("No evidence has been imported for this incident.")
    elif not problems:
        reasons.append(f"None of the {len(events)} events is a warning-or-higher log, metric or alert.")
    if ranked:
        top = ranked[0]
        reasons.append(
            f"The strongest hypothesis ('{top['title']}') scored {top['score']}/100, below the {MIN_PLAUSIBLE} needed to rank it."
        )
    elif events:
        reasons.append("No rule (deployment regression, dependency timeout, retry amplification) found matching signals.")
    if events and not any(e.correlation_id for e in events):
        reasons.append("No events carry request/trace ids, so failures cannot be linked across services.")
    if events and not any(signals.is_change(e) for e in events):
        reasons.append("No deployment or configuration-change records cover the incident.")
    if primary and not any(e.service == primary and signals.is_problem(e) for e in events):
        reasons.append(f"The primary service {primary} has no warning-or-higher telemetry.")
    tickets = [e for e in events if e.source_type == "ticket"]
    if events and len(tickets) * 2 >= len(events):
        reasons.append(f"{len(tickets)} of {len(events)} events are user/support reports, which describe symptoms, not causes.")
    return reasons


def _inconclusive_details(events, hypotheses) -> dict:
    """Explain why no hypothesis qualified and summarize all qualifying telemetry."""
    problems = [event for event in events if signals.is_problem(event)]
    errors = [event for event in problems if signals.is_error(event)]
    services = sorted({event.service or "(no service)" for event in problems})
    if len(services) == 1:
        reasons = [f"{len(problems)} warning-or-higher events from {services[0]}."]
    else:
        reasons = [f"{len(problems)} warning-or-higher events across {', '.join(services)}."]

    for hypothesis in hypotheses:
        title = hypothesis["title"]
        score = hypothesis["score"]
        if hypothesis["status"] == "refuted":
            reasons.append(f"Hypothesis '{title}' was excluded because it was refuted (score {score}/100).")
        elif score < MIN_PLAUSIBLE:
            reasons.append(
                f"Hypothesis '{title}' did not meet the {MIN_PLAUSIBLE}/100 ranking threshold (score {score}/100)."
            )
    if not hypotheses:
        reasons.append("No known hypothesis pattern matched the available evidence.")

    groups: dict[tuple[str, str], dict] = {}
    for event in problems:
        service = event.service or "(no service)"
        normalized = re.sub(r"\d+", "#", " ".join(event.message.split())).casefold()
        key = (service, normalized)
        if key not in groups:
            groups[key] = {"service": service, "message": event.message, "event_ids": []}
        groups[key]["event_ids"].append(event.id)
    top_messages = [
        {**group, "count": len(group["event_ids"])}
        for (_, normalized), group in sorted(
            groups.items(), key=lambda item: (-len(item[1]["event_ids"]), item[0][0], item[0][1])
        )
    ]
    return {
        "reasons": reasons,
        "problem_event_count": len(problems),
        "error_event_count": len(errors),
        "top_messages": top_messages,
    }


def _missing_information(data: EngineInput, events, candidates, onset) -> list[str]:
    missing: list[str] = []
    primary = data.incident.primary_service
    detected = data.incident.detected_at
    if not any(signals.is_change(e) for e in events):
        missing.append("Deployment and configuration-change history for the affected services.")
    if not any(e.correlation_id for e in events):
        missing.append("Request/trace ids that link failures across services.")
    if primary and not any(e.service == primary and e.source_type == "metric" for e in events):
        missing.append(f"Error-rate and latency metrics for {primary}.")
    baseline_anchor = onset or detected
    if not any(e.occurred_at < baseline_anchor and e.source_type in ("metric", "log") for e in events):
        missing.append("A baseline: metrics or logs from before the incident began.")
    if events and not any(signals.is_recovery(e) and e.occurred_at > detected for e in events):
        missing.append("Evidence showing whether and when the affected services recovered.")
    if any(e.source_type == "ticket" and not e.service for e in events):
        missing.append("Which service, endpoint or region the user reports refer to, with timestamps or request ids.")
    for candidate in candidates:
        missing.extend(candidate.missing)
    return list(dict.fromkeys(missing))


def _general_checks(data: EngineInput, events) -> list[str]:
    inc = data.incident
    target = inc.primary_service or "the affected service"
    checks = [
        f"Collect application logs and error/latency metrics for {target} from one hour before to one hour after {iso(inc.detected_at)}.",
        "List deployments, feature-flag and configuration changes in the two hours before detection.",
        f"Check dependencies of {target} (databases, caches, identity providers, network) for errors in the same window.",
    ]
    if any(e.source_type == "ticket" for e in events):
        checks.append("Ask reporters for exact times, request ids, client/network details or screenshots.")
    return checks


def analyze(data: EngineInput) -> dict:
    events = _sorted_events(data)
    known = tuple(sorted({e.service for e in events if e.service} | ({data.incident.primary_service} - {None})))
    correlations = correlate(events, known)
    problems = [e for e in events if signals.is_problem(e)]
    onset_window_start = data.incident.detected_at - timedelta(hours=2)
    onset_problems = [
        event for event in problems
        if onset_window_start <= event.occurred_at <= data.incident.detected_at
    ]
    excluded_onset_problems = [event for event in problems if event.occurred_at < onset_window_start]
    ctx = Context(
        incident=data.incident,
        events=events,
        known_services=known,
        correlations=correlations,
        onset=onset_problems[0].occurred_at if onset_problems else None,
    )

    candidates = [candidate for rule in RULES for candidate in rule(ctx)]
    scored = sorted(((c, score_candidate(c)) for c in candidates), key=lambda cs: rank_key(cs[0], cs[1], RULE_ORDER))

    hypotheses = []
    for rank, (candidate, score) in enumerate(scored, start=1):
        links = link_evidence(candidate)
        hypotheses.append({
            "rank": rank,
            "key": candidate.key,
            "rule_id": candidate.rule_id,
            "title": candidate.title,
            "statement": candidate.statement,
            "subject": candidate.subject,
            **score.to_dict(),
            "factors": [
                {"code": f.code, "points": f.points, "basis": f.basis, "relation": f.relation,
                 "explanation": f.explanation, "event_ids": list(f.event_ids)}
                for f in candidate.factors
            ],
            "evidence_links": [link.to_dict() for link in links],
            "supporting_event_ids": [l.event_id for l in links if l.relation == "supports"],
            "contradicting_event_ids": [l.event_id for l in links if l.relation == "contradicts"],
            "suggested_checks": list(candidate.checks),
            "related_hypotheses": [],
        })

    plausible = [h for h in hypotheses if h["score"] >= MIN_PLAUSIBLE and h["status"] != "refuted"]
    for h in plausible:
        mine = set(h["supporting_event_ids"])
        h["related_hypotheses"] = [
            other["key"] for other in plausible if other is not h and mine & set(other["supporting_event_ids"])
        ]

    problem_events = [event for event in events if signals.is_problem(event)]
    error_events = [event for event in problem_events if signals.is_error(event)]
    if plausible:
        outcome = RANKED
    elif len(problem_events) >= 3 and error_events:
        outcome = INCONCLUSIVE
    else:
        outcome = INSUFFICIENT

    inconclusive = _inconclusive_details(events, hypotheses) if outcome == INCONCLUSIVE else None
    reasons = (
        inconclusive["reasons"] if inconclusive else
        _insufficiency_reasons(data, events, hypotheses) if outcome == INSUFFICIENT else []
    )
    checks: list[str] = []
    for h in (plausible or hypotheses)[:3]:
        checks.extend(h["suggested_checks"])
    if outcome in (INSUFFICIENT, INCONCLUSIVE):
        checks.extend(_general_checks(data, events))

    inc = data.incident
    report = {
        "engine_version": ENGINE_VERSION,
        "evidence_digest": evidence_digest(data),
        "event_count": len(events),
        "incident": {
            "id": inc.id,
            "reference": inc.reference,
            "title": inc.title,
            "severity": inc.severity,
            "detected_at": iso(inc.detected_at),
            "primary_service": inc.primary_service,
            "onset_at": iso(ctx.onset) if ctx.onset else None,
            "onset_window_start": iso(onset_window_start),
        },
        "outcome": outcome,
        "summary": build_summary(data, outcome, hypotheses, reasons),
        "caveats": list(CAVEATS),
        "observations": [
            o.to_dict() for o in build_observations(
                data, events, correlations, excluded_onset_problems, onset_window_start
            )
        ],
        "correlations": [g.to_dict() for g in correlations.groups],
        "call_edges": [e.to_dict() for e in correlations.edges],
        "hypotheses": hypotheses,
        "insufficient_evidence": {"reasons": reasons} if outcome == INSUFFICIENT else None,
        "inconclusive": inconclusive,
        "missing_information": _missing_information(data, events, candidates, ctx.onset)
        + (["No warning-or-higher telemetry within 2 hours before detection."] if not ctx.onset else []),
        "suggested_checks": list(dict.fromkeys(checks)),
        "timeline": build_timeline(data, events),
    }
    report["markdown"] = render_markdown(report)
    return report


def result_digest(result: dict) -> str:
    return sha256(canonical_json(result))
