"""Structured investigation report and its Markdown rendering. Output contains no wall-clock values."""

from app.engine import signals
from app.engine.model import EngineInput, iso

TIMELINE_LIMIT = 200

CAVEATS = (
    "Observations restate imported evidence. Hypotheses are inferences produced by documented rules "
    "and must be verified by an engineer; the engine never confirms a root cause.",
    "Events that merely happen close together in time are treated as correlation, never as proof of causation.",
)


def _marker(event) -> str:
    if signals.is_rollback(event):
        return "rollback"
    if signals.is_change(event):
        return "change"
    if event.source_type == "alert" and signals.at_least(event, "warning"):
        return "alert"
    if signals.is_problem(event):
        return "problem"
    if event.source_type == "ticket":
        return "user_report"
    return "info"


def build_timeline(data: EngineInput, events) -> dict:
    detected = data.incident.detected_at
    entries = [
        {
            "event_id": e.id,
            "occurred_at": iso(e.occurred_at),
            "offset_seconds": int((e.occurred_at - detected).total_seconds()),
            "marker": _marker(e),
            "service": e.service,
            "event_type": e.source_type,
            "severity": e.level,
            "message": e.message,
            "correlation_id": e.correlation_id,
        }
        for e in events[:TIMELINE_LIMIT]
    ]
    return {"total_events": len(events), "truncated": len(events) > TIMELINE_LIMIT, "entries": entries}


def build_summary(data: EngineInput, outcome: str, hypotheses: list[dict], reasons: list[str]) -> str:
    ref = data.incident.reference
    if outcome == "insufficient_evidence":
        first = reasons[0] if reasons else "the available signals are inadequate"
        return f"{ref}: insufficient evidence to rank a likely cause. {first}"
    if outcome == "inconclusive":
        first = reasons[0] if reasons else "the available telemetry is substantial but no known hypothesis qualified"
        return f"{ref}: inconclusive. No hypothesis qualified for ranking. {first}"
    top = hypotheses[0]
    text = (
        f"{ref}: leading hypothesis (not confirmed) is '{top['title']}' with score {top['score']}/100 "
        f"({top['status']})."
    )
    runner_up = hypotheses[1] if len(hypotheses) > 1 else None
    if runner_up and top["score"] - runner_up["score"] <= 10:
        text += f" '{runner_up['title']}' scores within 10 points ({runner_up['score']}), so both remain open."
    return text


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict) -> str:
    inc = report["incident"]
    lines = [
        f"# Investigation report: {inc['reference']} {inc['title']}",
        "",
        f"- Severity: {inc['severity']} | Detected: {inc['detected_at']} | Primary service: {inc['primary_service'] or 'unknown'}",
        f"- Outcome: **{report['outcome'].replace('_', ' ')}**",
        f"- Engine {report['engine_version']}, evidence digest `{report['evidence_digest'][:12]}…` ({report['event_count']} events)",
        "",
        "## Summary",
        "",
        report["summary"],
        "",
        *[f"> {c}" for c in report["caveats"]],
        "",
        "## Observations (from evidence)",
        "",
        *[f"- {o['statement']} {_refs_md(o['event_ids'])}".rstrip() for o in report["observations"]],
        "",
        "## Hypotheses (inferred, ranked)",
        "",
    ]
    if not report["hypotheses"]:
        lines.append("No rule produced a hypothesis from this evidence.")
    for h in report["hypotheses"]:
        lines += [
            f"### {h['rank']}. {h['title']}",
            "",
            f"{h['statement']}",
            "",
            f"Score **{h['score']}/100** (confidence {h['confidence']:.2f}, status `{h['status']}`): "
            f"+{h['support_points']} support ({h['correlational_points']} correlational, "
            f"{h['corroborating_points']} corroborating), -{h['contradiction_points']} contradicting.",
            "",
            "| Factor | Points | Basis | Explanation | Evidence |",
            "|---|---:|---|---|---|",
            *[
                f"| {f['code']} | {f['points']:+d} | {f['basis']} | {_md_escape(f['explanation'])} | {_refs_md(f['event_ids'])} |"
                for f in h["factors"]
            ],
            "",
            *[f"- _{n}_" for n in h["notes"]],
        ]
        if h["related_hypotheses"]:
            lines.append(f"- Shares supporting evidence with: {', '.join(h['related_hypotheses'])} (possibly cause and mechanism of one failure chain).")
        lines.append("")
    if report.get("inconclusive"):
        details = report["inconclusive"]
        lines += [
            "## Inconclusive", "",
            f"Problem telemetry: {details['problem_event_count']} warning-or-higher events; "
            f"{details['error_event_count']} error-or-higher events.", "",
            *[f"- {reason}" for reason in details["reasons"]], "",
            "### Top messages", "",
            *[
                f"- {item['service']}: {item['message']} ({item['count']} events; "
                f"{_refs_md(item['event_ids'])})"
                for item in details["top_messages"]
            ],
            "",
        ]
    if report["insufficient_evidence"]:
        lines += ["## Insufficient evidence", "", *[f"- {r}" for r in report["insufficient_evidence"]["reasons"]], ""]
    lines += ["## Missing information", "", *([f"- {m}" for m in report["missing_information"]] or ["- None identified."]), ""]
    lines += ["## Suggested diagnostic checks", "", *[f"{n}. {c}" for n, c in enumerate(report["suggested_checks"], start=1)], ""]
    lines += ["## Correlations", ""]
    lines += [f"- `{g['id']}`: {g['description']}{' _' + g['caveat'] + '_' if g['caveat'] else ''}" for g in report["correlations"]] or ["- None."]
    lines += ["", "## Timeline", "", "| Time (UTC) | Δ detection | Marker | Service | Severity | Message |", "|---|---:|---|---|---|---|"]
    for e in report["timeline"]["entries"]:
        lines.append(
            f"| {e['occurred_at']} | {_offset(e['offset_seconds'])} | {e['marker']} | {e['service'] or '-'} | "
            f"{e['severity']} | {_md_escape(e['message'])} (#{e['event_id']}) |"
        )
    if report["timeline"]["truncated"]:
        lines.append(f"\n_Timeline truncated to the first {TIMELINE_LIMIT} of {report['timeline']['total_events']} events._")
    return "\n".join(lines).rstrip() + "\n"


def _refs_md(event_ids) -> str:
    if not event_ids:
        return ""
    shown = ", ".join(f"#{i}" for i in event_ids[:8])
    return f"({shown}{', …' if len(event_ids) > 8 else ''})"


def _offset(seconds: int) -> str:
    sign = "-" if seconds < 0 else "+"
    seconds = abs(seconds)
    return f"{sign}{seconds // 3600:d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
