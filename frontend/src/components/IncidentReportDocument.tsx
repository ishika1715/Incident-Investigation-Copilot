import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { getIncidentReportMarkdown, type InvestigationReport } from "../api/reports";
import styles from "./IncidentReportDocument.module.css";

type JsonRecord = Record<string, unknown>;
type ViewMode = "structured" | "markdown";

function asRecord(value: unknown): JsonRecord | null {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value as JsonRecord : null;
}

function asRecords(value: unknown): JsonRecord[] {
  return Array.isArray(value) ? value.map(asRecord).filter((item): item is JsonRecord => item !== null) : [];
}

function asStrings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string" && item.length > 0) : [];
}

function asNumbers(value: unknown): number[] {
  return Array.isArray(value) ? value.filter((item): item is number => typeof item === "number" && Number.isFinite(item)) : [];
}

function stringField(source: JsonRecord, key: string): string | null {
  return typeof source[key] === "string" ? source[key] as string : null;
}

function numberField(source: JsonRecord, key: string): number | null {
  return typeof source[key] === "number" && Number.isFinite(source[key]) ? source[key] as number : null;
}

function formatTimestamp(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className={styles.documentSection}><h4>{title}</h4>{children}</section>;
}

function DataGrid({ fields }: { fields: Array<[string, ReactNode]> }) {
  const populated = fields.filter(([, value]) => value !== null && value !== undefined && value !== "");
  if (populated.length === 0) return null;
  return <dl className={styles.dataGrid}>{populated.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

function EventReferences({ ids, label }: { ids: number[]; label: string }) {
  if (ids.length === 0) return null;
  return (
    <ul className={styles.eventRefs} aria-label={label}>
      {ids.map((id) => <li key={id}>Event #{id}</li>)}
    </ul>
  );
}

function StringList({ values, ordered = false }: { values: string[]; ordered?: boolean }) {
  if (values.length === 0) return null;
  const List = ordered ? "ol" : "ul";
  return <List className={styles.textList}>{values.map((value, index) => <li key={`${index}-${value}`}>{value}</li>)}</List>;
}

function InconclusiveSection({ value }: { value: unknown }) {
  const details = asRecord(value);
  if (!details) return null;
  const reasons = asStrings(details.reasons);
  const topMessages = asRecords(details.top_messages);
  return (
    <Section title="Inconclusive evidence">
      <DataGrid fields={[
        ["Problem events", numberField(details, "problem_event_count")],
        ["Error events", numberField(details, "error_event_count")],
      ]} />
      <StringList values={reasons} />
      {topMessages.length > 0 && (
        <ul className={styles.cardList}>
          {topMessages.map((item, index) => (
            <li key={`${stringField(item, "service") ?? "service"}-${index}`}>
              <strong>{stringField(item, "service")}</strong>
              {stringField(item, "message") && <p>{stringField(item, "message")}</p>}
              <DataGrid fields={[["Occurrences", numberField(item, "count")]]} />
              <EventReferences ids={asNumbers(item.event_ids)} label="Top-message evidence references" />
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Observations({ value }: { value: unknown }) {
  const items = asRecords(value);
  if (!Array.isArray(value)) return null;
  return (
    <Section title="Evidence-based observations">
      {items.length === 0 ? <p className={styles.muted}>No observations were recorded in this report.</p> : (
        <ul className={styles.cardList}>{items.map((item, index) => (
          <li key={stringField(item, "id") ?? index}>
            {stringField(item, "kind") && <span className={styles.tag}>{stringField(item, "kind")?.replaceAll("_", " ")}</span>}
            <p>{stringField(item, "statement")}</p>
            <EventReferences ids={asNumbers(item.event_ids)} label="Observation evidence references" />
          </li>
        ))}</ul>
      )}
    </Section>
  );
}

function Correlations({ value }: { value: unknown }) {
  const items = asRecords(value);
  if (!Array.isArray(value)) return null;
  return (
    <Section title="Correlations">
      {items.length === 0 ? <p className={styles.muted}>No correlation groups were recorded.</p> : (
        <ul className={styles.cardList}>{items.map((item, index) => (
          <li key={stringField(item, "id") ?? index}>
            {stringField(item, "id") && <span className={styles.tag}>{stringField(item, "id")}</span>}
            <p>{stringField(item, "description")}</p>
            <DataGrid fields={[
              ["Services", asStrings(item.services).join(" · ")],
              ["Basis", asStrings(item.basis).map((basis) => basis.replaceAll("_", " ")).join(", ")],
              ["Start", stringField(item, "start")],
              ["End", stringField(item, "end")],
            ]} />
            <EventReferences ids={asNumbers(item.event_ids)} label="Correlation evidence references" />
            {stringField(item, "caveat") && <p className={styles.caveat}>{stringField(item, "caveat")}</p>}
          </li>
        ))}</ul>
      )}
    </Section>
  );
}

function CallEdges({ value }: { value: unknown }) {
  const items = asRecords(value);
  if (!Array.isArray(value)) return null;
  return (
    <Section title="Inferred service relationships">
      <p className={styles.disclaimer}>These relationships are inferred from evidence and do not prove causation.</p>
      {items.length === 0 ? <p className={styles.muted}>No inferred service relationships were recorded.</p> : (
        <ul className={styles.cardList}>{items.map((item, index) => (
          <li key={`${stringField(item, "caller")}-${stringField(item, "callee")}-${index}`}>
            <p className={styles.relationship}>{stringField(item, "caller")} <span aria-label="to">→</span> {stringField(item, "callee")}</p>
            <DataGrid fields={[["Inference basis", stringField(item, "basis")?.replaceAll("_", " ")]]} />
            <EventReferences ids={asNumbers(item.event_ids)} label="Inferred relationship evidence references" />
          </li>
        ))}</ul>
      )}
    </Section>
  );
}

function Hypotheses({ value }: { value: unknown }) {
  const items = asRecords(value);
  if (!Array.isArray(value)) return null;
  return (
    <Section title="Ranked hypotheses">
      {items.length === 0 ? <p className={styles.muted}>No hypotheses were recorded in this report.</p> : (
        <ol className={styles.hypothesisList}>{items.map((item, index) => {
          const title = stringField(item, "title");
          const factors = asRecords(item.factors);
          const links = asRecords(item.evidence_links);
          return (
            <li className={styles.hypothesis} key={stringField(item, "key") ?? index}>
              <h5>{numberField(item, "rank") !== null ? `#${numberField(item, "rank")} ` : ""}{title ?? "Hypothesis"}</h5>
              {stringField(item, "statement") && <p>{stringField(item, "statement")}</p>}
              <DataGrid fields={[
                ["Score", numberField(item, "score") === null ? null : `${numberField(item, "score")}/100`],
                ["Confidence", numberField(item, "confidence")?.toFixed(2) ?? null],
                ["Status", stringField(item, "status")],
                ["Subject", stringField(item, "subject")],
                ["Rule", stringField(item, "rule_id")],
                ["Support points", numberField(item, "support_points")],
                ["Contradiction points", numberField(item, "contradiction_points")],
                ["Correlational points", numberField(item, "correlational_points")],
                ["Corroborating points", numberField(item, "corroborating_points")],
                ["Correlation only", typeof item.correlation_only === "boolean" ? (item.correlation_only ? "Yes" : "No") : null],
              ]} />
              <EventReferences ids={asNumbers(item.supporting_event_ids)} label="Supporting evidence references" />
              <EventReferences ids={asNumbers(item.contradicting_event_ids)} label="Contradicting evidence references" />
              {factors.length > 0 && <div className={styles.subsection}><h6>Score factors</h6><ul className={styles.cardList}>{factors.map((factor, factorIndex) => (
                <li key={`${stringField(factor, "code")}-${factorIndex}`}>
                  <DataGrid fields={[
                    ["Factor", stringField(factor, "code")],
                    ["Points", numberField(factor, "points") === null ? null : `${numberField(factor, "points")! > 0 ? "+" : ""}${numberField(factor, "points")}`],
                    ["Basis", stringField(factor, "basis")],
                    ["Relation", stringField(factor, "relation")],
                  ]} />
                  {stringField(factor, "explanation") && <p>{stringField(factor, "explanation")}</p>}
                  <EventReferences ids={asNumbers(factor.event_ids)} label="Score-factor evidence references" />
                </li>
              ))}</ul></div>}
              {links.length > 0 && <div className={styles.subsection}><h6>Evidence links</h6><ul className={styles.cardList}>{links.map((link, linkIndex) => (
                <li key={`${numberField(link, "event_id")}-${linkIndex}`}>
                  <DataGrid fields={[
                    ["Event", numberField(link, "event_id") === null ? null : `#${numberField(link, "event_id")}`],
                    ["Relation", stringField(link, "relation")],
                    ["Weight", numberField(link, "weight")?.toFixed(2) ?? null],
                  ]} />
                  {stringField(link, "rationale") && <p>{stringField(link, "rationale")}</p>}
                </li>
              ))}</ul></div>}
              {asStrings(item.notes).length > 0 && <div className={styles.subsection}><h6>Score notes</h6><StringList values={asStrings(item.notes)} /></div>}
              {asStrings(item.related_hypotheses).length > 0 && <div className={styles.subsection}><h6>Related hypotheses</h6><StringList values={asStrings(item.related_hypotheses)} /></div>}
              {asStrings(item.suggested_checks).length > 0 && <div className={styles.subsection}><h6>Suggested checks</h6><p className={styles.disclaimer}>Recommendations for engineer review; these checks have not been executed.</p><StringList values={asStrings(item.suggested_checks)} ordered /></div>}
            </li>
          );
        })}</ol>
      )}
    </Section>
  );
}

function Timeline({ value }: { value: unknown }) {
  const timeline = asRecord(value);
  if (!timeline) return null;
  const entries = asRecords(timeline.entries);
  const truncated = timeline.truncated === true;
  return (
    <Section title="Evidence timeline">
      {truncated && <p className={styles.warning} role="note">This report timeline is truncated: it contains {numberField(timeline, "entries") ?? entries.length} displayed entries from {numberField(timeline, "total_events") ?? "more"} total events.</p>}
      {entries.length === 0 ? <p className={styles.muted}>No timeline entries were recorded.</p> : (
        <ol className={styles.timeline}>{entries.map((entry, index) => {
          const time = stringField(entry, "occurred_at");
          return <li key={`${numberField(entry, "event_id") ?? index}-${time ?? "time"}`}>
            <DataGrid fields={[
              ["Time", time ? <time dateTime={time}>{formatTimestamp(time)}</time> : null],
              ["Offset from detection", numberField(entry, "offset_seconds") === null ? null : `${numberField(entry, "offset_seconds")} sec`],
              ["Marker", stringField(entry, "marker")],
              ["Service", stringField(entry, "service")],
              ["Severity", stringField(entry, "severity")],
              ["Event type", stringField(entry, "event_type")],
              ["Correlation ID", stringField(entry, "correlation_id")],
              ["Event ID", numberField(entry, "event_id") === null ? null : `#${numberField(entry, "event_id")}`],
            ]} />
            {stringField(entry, "message") && <p>{stringField(entry, "message")}</p>}
          </li>;
        })}</ol>
      )}
    </Section>
  );
}

function StructuredReport({ report }: { report: InvestigationReport }) {
  const content = asRecord(report.structured_content);
  if (!content) return <p className={styles.muted}>Structured report data is not available for this version.</p>;
  const incident = asRecord(content.incident);
  const outcome = stringField(content, "outcome");
  const summary = report.summary ?? stringField(content, "summary");
  const insufficient = asRecord(content.insufficient_evidence);

  return (
    <div className={styles.structured}>
      {incident && <Section title="Incident context"><DataGrid fields={[
        ["Reference", stringField(incident, "reference")],
        ["Title", stringField(incident, "title")],
        ["Severity", stringField(incident, "severity")],
        ["Primary service", stringField(incident, "primary_service")],
        ["Detected", stringField(incident, "detected_at")],
        ["Onset", stringField(incident, "onset_at")],
      ]} /></Section>}
      <Section title="Investigation overview">
        <DataGrid fields={[
          ["Outcome", outcome?.replaceAll("_", " ") ?? null],
          ["Engine version", stringField(content, "engine_version")],
          ["Evidence digest", stringField(content, "evidence_digest")],
          ["Event count", numberField(content, "event_count")],
        ]} />
        {summary && <p className={styles.summary}>{summary}</p>}
        {asStrings(content.caveats).length > 0 && <StringList values={asStrings(content.caveats)} />}
        {report.root_cause && <div className={styles.recordedRootCause}><strong>Recorded root cause</strong><p>{report.root_cause}</p></div>}
      </Section>
      <Observations value={content.observations} />
      <Correlations value={content.correlations} />
      <CallEdges value={content.call_edges} />
      <Hypotheses value={content.hypotheses} />
      {insufficient && <Section title="Insufficient evidence"><StringList values={asStrings(insufficient.reasons)} /></Section>}
      <InconclusiveSection value={content.inconclusive} />
      {Array.isArray(content.missing_information) && <Section title="Missing information"><StringList values={asStrings(content.missing_information)} /></Section>}
      {Array.isArray(content.suggested_checks) && <Section title="Suggested diagnostic checks"><p className={styles.disclaimer}>Recommendations for engineer review; these checks have not been executed.</p><StringList values={asStrings(content.suggested_checks)} ordered /></Section>}
      <Timeline value={content.timeline} />
    </div>
  );
}

function markdownError(error: unknown): string {
  return error instanceof Error ? error.message : "The Markdown document could not be loaded.";
}

export default function IncidentReportDocument({ report, incidentId }: { report: InvestigationReport; incidentId: number }) {
  const [mode, setMode] = useState<ViewMode>("structured");
  const markdownQuery = useQuery({
    queryKey: ["incident", incidentId, "report", report.version, "markdown"],
    queryFn: () => getIncidentReportMarkdown(incidentId, report.version),
    enabled: mode === "markdown",
  });
  const structured = asRecord(report.structured_content);
  const incident = structured ? asRecord(structured.incident) : null;

  return (
    <article className={styles.document} aria-labelledby="report-document-title">
      <header className={styles.documentHeader}>
        <div>
          <p className={styles.eyebrow}>Persisted incident report</p>
          <h3 id="report-document-title">{report.title}</h3>
          <div className={styles.reportBadges}>
            <span>Version {report.version}</span><span>{report.status}</span>
          </div>
        </div>
        <DataGrid fields={[
          ["Report ID", report.id],
          ["Analysis run", report.analysis_run_id === null ? null : `#${report.analysis_run_id}`],
          ["Generated", <time dateTime={report.generated_at}>{formatTimestamp(report.generated_at)}</time>],
        ]} />
      </header>

      <div className={styles.viewControls} role="group" aria-label="Report document format">
        <button type="button" aria-pressed={mode === "structured"} onClick={() => setMode("structured")}>Structured report</button>
        <button type="button" aria-pressed={mode === "markdown"} onClick={() => setMode("markdown")}>Original Markdown</button>
      </div>

      {incident && <p className={styles.contextLine}>{[stringField(incident, "reference"), stringField(incident, "severity"), stringField(incident, "primary_service")].filter(Boolean).join(" · ")}</p>}

      {mode === "structured" ? <StructuredReport report={report} /> : (
        <section className={styles.markdownSection} aria-label="Original generated Markdown">
          {markdownQuery.isPending && <p className={styles.muted} role="status">Loading original Markdown…</p>}
          {markdownQuery.isError && <div className={styles.markdownError} role="alert"><p>{markdownError(markdownQuery.error)}</p><button type="button" onClick={() => void markdownQuery.refetch()}>Retry Markdown</button></div>}
          {markdownQuery.data !== undefined && <pre className={styles.markdown}>{markdownQuery.data}</pre>}
        </section>
      )}
    </article>
  );
}
