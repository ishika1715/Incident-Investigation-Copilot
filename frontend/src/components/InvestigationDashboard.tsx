import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getLatestAnalysis,
  runIncidentAnalysis,
  type AnalysisCallEdge,
  type AnalysisCorrelation,
  type AnalysisHypothesis,
  type AnalysisObservation,
  type AnalysisOutcome,
  type AnalysisResponse,
} from "../api/analysis";
import { ApiError } from "../api/types";
import styles from "./InvestigationDashboard.module.css";

const outcomeLabels: Record<AnalysisOutcome, string> = {
  hypotheses_ranked: "Hypotheses ranked",
  inconclusive: "Inconclusive",
  insufficient_evidence: "Insufficient evidence",
};

function formatTimestamp(value: string): string {
  return new Date(value).toLocaleString();
}

function RunMetadata({ analysis }: { analysis: { id: number; engine_version: string; event_count: number; created_at: string } }) {
  return (
    <dl className={styles.metadata}>
      <div><dt>Run</dt><dd>#{analysis.id}</dd></div>
      <div><dt>Engine</dt><dd>{analysis.engine_version}</dd></div>
      <div><dt>Evidence events</dt><dd>{analysis.event_count}</dd></div>
      <div><dt>Analyzed</dt><dd><time dateTime={analysis.created_at}>{formatTimestamp(analysis.created_at)}</time></dd></div>
    </dl>
  );
}

function describeApiError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : "The analysis request failed. Try again.";
}

function EventReferences({ eventIds, onNavigate }: { eventIds: number[]; onNavigate?: (eventId: number) => void }) {
  if (eventIds.length === 0) return <p className={styles.noReferences}>No event references returned.</p>;
  return (
    <ul className={styles.eventReferences} aria-label="Associated evidence event IDs">
      {eventIds.map((eventId) => (
        <li key={eventId}>
          {onNavigate
            ? <button type="button" className={styles.eventReferenceButton} aria-label={`View event ${eventId} in event records`} onClick={() => onNavigate(eventId)}>Event #{eventId}</button>
            : <>Event #{eventId}</>}
        </li>
      ))}
    </ul>
  );
}

function HypothesisSection({ hypotheses, onNavigate }: { hypotheses: AnalysisHypothesis[]; onNavigate?: (eventId: number) => void }) {
  return (
    <section className={styles.detailSection} aria-labelledby="analysis-hypotheses-heading">
      <div className={styles.sectionHeading}>
        <div><p className={styles.sectionEyebrow}>Ranked investigation leads</p><h3 id="analysis-hypotheses-heading">Hypotheses and evidence</h3></div>
        <span className={styles.sectionCount}>{hypotheses.length}</span>
      </div>
      <p className={styles.sectionDescription}>Scores summarize the engine’s documented rules and evidence links. A hypothesis is an investigation lead, not a confirmed cause.</p>
      {hypotheses.length === 0 ? (
        <p className={styles.emptyDetail}>No hypotheses were returned for this analysis.</p>
      ) : (
        <ol className={styles.hypothesisList}>
          {hypotheses.map((hypothesis) => (
            <li className={styles.hypothesis} key={hypothesis.key}>
              <div className={styles.hypothesisHeader}>
                <div className={styles.hypothesisTitle}>
                  <span className={styles.rank}>#{hypothesis.rank}</span>
                  <div><h4>{hypothesis.title}</h4><p>{hypothesis.statement}</p></div>
                </div>
                <div className={styles.hypothesisBadges}>
                  <span className={`${styles.hypothesisStatus} ${styles[hypothesis.status]}`}>{hypothesis.status}</span>
                  <span className={styles.scoreBadge}>{hypothesis.score}/100</span>
                </div>
              </div>

              <dl className={styles.hypothesisMeta}>
                <div><dt>Engine confidence</dt><dd>{Math.round(hypothesis.confidence * 100)}%</dd></div>
                {hypothesis.subject && <div><dt>Subject</dt><dd>{hypothesis.subject}</dd></div>}
                {hypothesis.rule_id && <div><dt>Rule</dt><dd>{hypothesis.rule_id}</dd></div>}
              </dl>

              <div className={styles.scoreBreakdown} aria-label={`Score breakdown for ${hypothesis.title}`}>
                <div><span>Support</span><strong>+{hypothesis.support_points}</strong></div>
                <div><span>Contradiction</span><strong>−{hypothesis.contradiction_points}</strong></div>
                <div><span>Correlational</span><strong>{hypothesis.correlational_points}</strong></div>
                <div><span>Corroborating</span><strong>{hypothesis.corroborating_points}</strong></div>
                <div><span>Correlation only</span><strong>{hypothesis.correlation_only ? "Yes" : "No"}</strong></div>
              </div>

              {hypothesis.notes.length > 0 && (
                <div className={styles.hypothesisNotes}>
                  <h5>Score notes</h5>
                  <ul className={styles.textList}>{hypothesis.notes.map((note, index) => <li key={`${note}-${index}`}>{note}</li>)}</ul>
                </div>
              )}

              <div className={styles.hypothesisDetailGrid}>
                <section className={styles.hypothesisSubsection} aria-label={`Scoring factors for ${hypothesis.title}`}>
                  <h5>Explanation factors</h5>
                  {hypothesis.factors.length === 0 ? <p className={styles.emptyDetail}>No scoring factors were returned.</p> : (
                    <ul className={styles.factorList}>
                      {hypothesis.factors.map((factor, index) => (
                        <li className={styles.factor} key={`${factor.code}-${index}`}>
                          <div className={styles.factorHeader}>
                            <span className={styles.factorCode}>{factor.code}</span>
                            <strong className={factor.points < 0 ? styles.negativePoints : styles.positivePoints}>{factor.points > 0 ? "+" : ""}{factor.points}</strong>
                          </div>
                          <p>{factor.explanation}</p>
                          <dl className={styles.factorMeta}>
                            <div><dt>Basis</dt><dd>{factor.basis.replaceAll("_", " ")}</dd></div>
                            <div><dt>Relation</dt><dd>{factor.relation}</dd></div>
                          </dl>
                          <EventReferences eventIds={factor.event_ids ?? []} onNavigate={onNavigate} />
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className={styles.hypothesisSubsection} aria-label={`Evidence links for ${hypothesis.title}`}>
                  <h5>Evidence references</h5>
                  {hypothesis.evidence_links.length === 0 ? <p className={styles.emptyDetail}>No linked evidence was returned.</p> : (
                    <ul className={styles.evidenceLinkList}>
                      {hypothesis.evidence_links.map((link) => (
                        <li className={styles.evidenceLink} key={link.event_id}>
                          <div className={styles.evidenceLinkHeader}>
                          {onNavigate
                            ? <button type="button" className={styles.eventReferenceButton} aria-label={`View event ${link.event_id} in event records`} onClick={() => onNavigate(link.event_id)}>Event #{link.event_id}</button>
                            : <strong>Event #{link.event_id}</strong>}
                            <span className={`${styles.relation} ${styles[`relation_${link.relation}`]}`}>{link.relation}</span>
                          </div>
                          <p>{link.rationale}</p>
                          <span className={styles.linkWeight}>Weight {link.weight.toFixed(2)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function ObservationSection({ observations, onNavigate }: { observations: AnalysisObservation[]; onNavigate?: (eventId: number) => void }) {
  return (
    <section className={styles.detailSection} aria-labelledby="analysis-observations-heading">
      <div className={styles.sectionHeading}>
        <div><p className={styles.sectionEyebrow}>Evidence-based</p><h3 id="analysis-observations-heading">Observations</h3></div>
        <span className={styles.sectionCount}>{observations.length}</span>
      </div>
      <p className={styles.sectionDescription}>These statements summarize imported evidence; they are not confirmed causal explanations.</p>
      {observations.length === 0 ? (
        <p className={styles.emptyDetail}>No observations were returned for this analysis.</p>
      ) : (
        <ul className={styles.observationList}>
          {observations.map((observation) => (
            <li className={styles.observation} key={observation.id}>
              <span className={styles.kindTag}>{observation.kind.replaceAll("_", " ")}</span>
              <p>{observation.statement}</p>
              <EventReferences eventIds={observation.event_ids ?? []} onNavigate={onNavigate} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const correlationKindLabels: Record<string, string> = {
  trace: "Trace relationship",
  service_burst: "Service burst",
  change_window: "Change window",
};

function CorrelationSection({ correlations, onNavigate }: { correlations: AnalysisCorrelation[]; onNavigate?: (eventId: number) => void }) {
  return (
    <section className={styles.detailSection} aria-labelledby="analysis-correlations-heading">
      <div className={styles.sectionHeading}>
        <div><p className={styles.sectionEyebrow}>Evidence relationships</p><h3 id="analysis-correlations-heading">Correlation analysis</h3></div>
        <span className={styles.sectionCount}>{correlations.length}</span>
      </div>
      <p className={styles.sectionDescription}>Correlations describe shared identifiers, service groupings, or timing. They do not establish causation.</p>
      {correlations.length === 0 ? (
        <p className={styles.emptyDetail}>No correlation groups were returned for this analysis.</p>
      ) : (
        <ul className={styles.correlationList}>
          {correlations.map((correlation) => (
            <li className={styles.correlation} key={correlation.id}>
              <div className={styles.correlationHeading}>
                <span className={styles.kindTag}>{correlationKindLabels[correlation.kind] ?? correlation.kind.replaceAll("_", " ")}</span>
                {correlation.services.length > 0 && <span className={styles.services}>{correlation.services.join(" · ")}</span>}
              </div>
              <p>{correlation.description}</p>
              <dl className={styles.correlationMeta}>
                <div><dt>Basis</dt><dd>{correlation.basis.length > 0 ? correlation.basis.map((basis) => basis.replaceAll("_", " ")).join(", ") : "Not provided"}</dd></div>
                {correlation.start && <div><dt>Start</dt><dd><time dateTime={correlation.start}>{formatTimestamp(correlation.start)}</time></dd></div>}
                {correlation.end && <div><dt>End</dt><dd><time dateTime={correlation.end}>{formatTimestamp(correlation.end)}</time></dd></div>}
                {correlation.services.length === 0 && <div><dt>Services</dt><dd>Not specified</dd></div>}
              </dl>
              <EventReferences eventIds={correlation.event_ids ?? []} onNavigate={onNavigate} />
              {correlation.caveat && <p className={styles.caveat}>{correlation.caveat}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ServiceRelationshipsSection({ callEdges, onNavigate }: { callEdges: AnalysisCallEdge[]; onNavigate?: (eventId: number) => void }) {
  return (
    <section className={styles.detailSection} aria-labelledby="service-relationships-heading">
      <div className={styles.sectionHeading}>
        <div><p className={styles.sectionEyebrow}>Inferred from evidence</p><h3 id="service-relationships-heading">Service relationships</h3></div>
        <span className={styles.sectionCount}>{callEdges.length}</span>
      </div>
      <p className={styles.sectionDescription}>These are inferred service relationships, not confirmed causal dependencies.</p>
      {callEdges.length === 0 ? (
        <p className={styles.emptyDetail}>No service relationships were returned for this analysis.</p>
      ) : (
        <ul className={styles.edgeList}>
          {callEdges.map((edge, index) => (
            <li className={styles.edge} key={`${edge.caller}-${edge.callee}-${edge.basis}-${index}`}>
              <span className={styles.edgeService}>{edge.caller || "Unspecified caller"}</span>
              <span className={styles.edgeArrow} aria-label="inferred relationship">→</span>
              <span className={styles.edgeService}>{edge.callee || "Unspecified callee"}</span>
              <span className={styles.kindTag}>{edge.basis.replaceAll("_", " ")}</span>
              <EventReferences eventIds={edge.event_ids ?? []} onNavigate={onNavigate} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function InformationSection({ missingInformation, suggestedChecks }: { missingInformation: string[]; suggestedChecks: string[] }) {
  return (
    <div className={styles.informationGrid}>
      <section className={styles.detailSection} aria-labelledby="missing-information-heading">
        <div className={styles.sectionHeading}><div><p className={styles.sectionEyebrow}>Evidence gaps</p><h3 id="missing-information-heading">Missing information</h3></div></div>
        <p className={styles.sectionDescription}>Information gaps identified by the investigation engine.</p>
        {missingInformation.length === 0
          ? <p className={styles.emptyDetail}>No missing-information items were returned.</p>
          : <ul className={styles.textList}>{missingInformation.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>}
      </section>
      <section className={styles.detailSection} aria-labelledby="suggested-checks-heading">
        <div className={styles.sectionHeading}><div><p className={styles.sectionEyebrow}>For engineer review</p><h3 id="suggested-checks-heading">Suggested checks</h3></div></div>
        <p className={styles.sectionDescription}>These are recommendations; the engine has not executed them.</p>
        {suggestedChecks.length === 0
          ? <p className={styles.emptyDetail}>No suggested checks were returned.</p>
          : <ol className={styles.textList}>{suggestedChecks.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ol>}
      </section>
    </div>
  );
}

function OnsetSection({ onsetAt, windowStart }: { onsetAt: string | null; windowStart: string | null }) {
  return (
    <section className={styles.onsetSection} aria-labelledby="onset-context-heading">
      <div><p className={styles.sectionEyebrow}>Bounded onset detection</p><h3 id="onset-context-heading">Onset context</h3></div>
      <dl className={styles.onsetMetadata}>
        <div><dt>Detected onset</dt><dd>{onsetAt ? <time dateTime={onsetAt}>{formatTimestamp(onsetAt)}</time> : "Not available"}</dd></div>
        <div><dt>Search window start</dt><dd>{windowStart ? <time dateTime={windowStart}>{formatTimestamp(windowStart)}</time> : "Not available"}</dd></div>
      </dl>
    </section>
  );
}

export default function InvestigationDashboard({
  incidentId,
  evidenceCount,
  onAnalysisSuccess,
  onEventReferenceClick,
}: {
  incidentId: number;
  evidenceCount?: number | null;
  onAnalysisSuccess?: (response: AnalysisResponse) => void | Promise<void>;
  onEventReferenceClick?: (eventId: number) => void;
}) {
  const queryClient = useQueryClient();
  const analysisKey = ["incident", incidentId, "analysis"] as const;
  const [runFeedback, setRunFeedback] = useState<Pick<AnalysisResponse, "reused" | "report_version"> | null>(null);
  const analysisQuery = useQuery({
    queryKey: analysisKey,
    queryFn: async () => {
      try {
        return await getLatestAnalysis(incidentId);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
  });
  const runMutation = useMutation({
    mutationFn: () => runIncidentAnalysis(incidentId),
    onSuccess: async (response) => {
      queryClient.setQueryData(analysisKey, response);
      setRunFeedback({ reused: response.reused, report_version: response.report_version });
      await onAnalysisSuccess?.(response);
    },
  });

  const analysis = analysisQuery.data;
  const isNotRun = analysis === null;
  const isUnavailable = analysisQuery.isError;
  const hasUnanalyzedEvidence = Boolean(
    analysis && typeof evidenceCount === "number" && Number.isFinite(evidenceCount)
      && evidenceCount > analysis.event_count,
  );

  return (
    <section className={styles.dashboard} aria-labelledby="investigation-heading">
      <header className={styles.header}>
        <div>
          <p className={styles.eyebrow}>Deterministic analysis</p>
          <h2 id="investigation-heading">Investigation</h2>
          <p className={styles.description}>Correlates imported evidence and evaluates documented investigation rules. Results are leads for review, not confirmed causes.</p>
        </div>
        <button
          className={styles.runButton}
          type="button"
          onClick={() => {
            setRunFeedback(null);
            runMutation.mutate();
          }}
          disabled={analysisQuery.isPending || runMutation.isPending}
        >
          {runMutation.isPending ? "Running analysis…" : analysis && !isNotRun ? "Rerun analysis" : "Run analysis"}
        </button>
      </header>

      {analysisQuery.isPending && <div className={styles.state} role="status">Loading latest analysis…</div>}
      {isNotRun && !analysisQuery.isPending && (
        <div className={styles.state}>
          <h3>No analysis yet</h3>
          <p>Run the investigation engine to evaluate the evidence currently imported for this incident. Analysis is available even when there are zero evidence events.</p>
        </div>
      )}
      {isUnavailable && (
        <div className={`${styles.state} ${styles.error}`} role="alert">
          <h3>Latest analysis could not be loaded</h3>
          <p>{describeApiError(analysisQuery.error)}</p>
          <button type="button" onClick={() => void analysisQuery.refetch()}>Retry loading</button>
        </div>
      )}
      {runMutation.isPending && <p className={styles.pending} role="status">The deterministic investigation engine is evaluating the incident evidence…</p>}
      {runMutation.isError && (
        <div className={`${styles.state} ${styles.error}`} role="alert">
          <h3>Analysis could not be completed</h3>
          <p>{describeApiError(runMutation.error)}</p>
          <button type="button" onClick={() => runMutation.mutate()}>Try again</button>
        </div>
      )}
      {runFeedback && (
        <p className={styles.success} role="status">
          {runFeedback.reused ? "Existing analysis reused." : "New analysis created."}
          {runFeedback.report_version !== null && ` Report version ${runFeedback.report_version}.`}
        </p>
      )}
      {analysis && !isNotRun && (
        <>
          <div className={styles.result}>
            <div className={styles.outcomeRow}>
              <span className={styles.outcomeLabel}>Latest outcome</span>
              <span className={`${styles.outcome} ${styles[analysis.outcome]}`}>{outcomeLabels[analysis.outcome]}</span>
            </div>
            <RunMetadata analysis={analysis} />
          </div>
          {hasUnanalyzedEvidence && (
            <p className={styles.freshnessNotice} role="status">
              New evidence has been imported since this analysis. Rerun analysis to include the latest evidence.
            </p>
          )}
          <OnsetSection onsetAt={analysis.result.incident?.onset_at ?? null} windowStart={analysis.result.incident?.onset_window_start ?? null} />
          <HypothesisSection hypotheses={analysis.result.hypotheses ?? []} onNavigate={onEventReferenceClick} />
          <ObservationSection observations={analysis.result.observations ?? []} onNavigate={onEventReferenceClick} />
          <CorrelationSection correlations={analysis.result.correlations ?? []} onNavigate={onEventReferenceClick} />
          <ServiceRelationshipsSection callEdges={analysis.result.call_edges ?? []} onNavigate={onEventReferenceClick} />
          <InformationSection
            missingInformation={analysis.result.missing_information ?? []}
            suggestedChecks={analysis.result.suggested_checks ?? []}
          />
        </>
      )}
    </section>
  );
}
