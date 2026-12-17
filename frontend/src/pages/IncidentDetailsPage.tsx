import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { getIncident } from "../api/incidentDetails";
import type { Incident } from "../api/incidents";
import { incidentReportsQueryKey } from "../api/reports";
import type { AnalysisResponse } from "../api/analysis";
import { ApiError } from "../api/types";
import EvidenceWorkspace from "../components/EvidenceWorkspace";
import IncidentReports from "../components/IncidentReports";
import InvestigationDashboard from "../components/InvestigationDashboard";
import styles from "./IncidentDetailsPage.module.css";

function formatTimestamp(value: string): string {
  return new Date(value).toLocaleString();
}

function IncidentFields({ incident }: { incident: Incident }) {
  return (
    <dl className={styles.detailsGrid}>
      <div className={styles.detailItem}>
        <dt>Primary service</dt>
        <dd>{incident.primary_service_name ?? "Not assigned"}</dd>
      </div>
      <div className={styles.detailItem}>
        <dt>Detected</dt>
        <dd><time dateTime={incident.detected_at}>{formatTimestamp(incident.detected_at)}</time></dd>
      </div>
      {incident.mitigated_at && (
        <div className={styles.detailItem}>
          <dt>Mitigated</dt>
          <dd><time dateTime={incident.mitigated_at}>{formatTimestamp(incident.mitigated_at)}</time></dd>
        </div>
      )}
      {incident.resolved_at && (
        <div className={styles.detailItem}>
          <dt>Resolved</dt>
          <dd><time dateTime={incident.resolved_at}>{formatTimestamp(incident.resolved_at)}</time></dd>
        </div>
      )}
      <div className={styles.detailItem}>
        <dt>Evidence records</dt>
        <dd>{incident.evidence_count}</dd>
      </div>
      <div className={styles.detailItem}>
        <dt>Created</dt>
        <dd><time dateTime={incident.created_at}>{formatTimestamp(incident.created_at)}</time></dd>
      </div>
      <div className={styles.detailItem}>
        <dt>Last updated</dt>
        <dd><time dateTime={incident.updated_at}>{formatTimestamp(incident.updated_at)}</time></dd>
      </div>
    </dl>
  );
}

export default function IncidentDetailsPage() {
  const queryClient = useQueryClient();
  const { incidentId } = useParams();
  const parsedId = incidentId && /^\d+$/.test(incidentId) ? Number(incidentId) : NaN;
  const validId = Number.isSafeInteger(parsedId) && parsedId > 0;
  const incidentQuery = useQuery({
    queryKey: ["incident", validId ? parsedId : incidentId],
    queryFn: () => getIncident(parsedId),
    enabled: validId,
  });
  const [reportLifecycle, setReportLifecycle] = useState<{
    incidentId: number;
    requestId: number;
    response: AnalysisResponse;
  } | null>(null);
  const [eventNavigation, setEventNavigation] = useState<{
    incidentId: number;
    eventId: number;
    requestId: number;
  } | null>(null);

  async function handleAnalysisSuccess(response: AnalysisResponse) {
    if (response.incident_id !== parsedId) return;
    await queryClient.invalidateQueries({ queryKey: incidentReportsQueryKey(response.incident_id) });
    setReportLifecycle((current) => ({
      incidentId: response.incident_id,
      requestId: (current?.requestId ?? 0) + 1,
      response,
    }));
  }

  function handleEventReferenceClick(eventId: number) {
    if (!validId || !Number.isSafeInteger(eventId) || eventId < 1) return;
    setEventNavigation((current) => ({
      incidentId: parsedId,
      eventId,
      requestId: (current?.requestId ?? 0) + 1,
    }));
  }

  let stateContent = null;
  if (!validId) {
    stateContent = (
      <div className={styles.state} role="alert">
        <h1>Invalid incident ID</h1>
        <p>Incident IDs must be positive whole numbers.</p>
      </div>
    );
  } else if (incidentQuery.isPending) {
    stateContent = <div className={styles.state} role="status">Loading incident…</div>;
  } else if (incidentQuery.isError) {
    const notFound = incidentQuery.error instanceof ApiError && incidentQuery.error.status === 404;
    stateContent = (
      <div className={`${styles.state} ${styles.errorState}`} role="alert">
        <h1>{notFound ? "Incident not found" : "Incident could not be loaded"}</h1>
        <p>{notFound ? "No incident exists with this ID." : incidentQuery.error instanceof Error ? incidentQuery.error.message : "Try again."}</p>
        {!notFound && <button type="button" onClick={() => void incidentQuery.refetch()}>Try again</button>}
      </div>
    );
  }

  const incident = incidentQuery.data;
  return (
    <div className={styles.page}>
      <Link className={styles.backLink} to="/incidents">← Back to incidents</Link>
      {stateContent}
      {incident && (
        <>
          <header className={styles.header}>
            <div>
              <p className={styles.eyebrow}>{incident.reference}</p>
              <h1>{incident.title}</h1>
            </div>
            <div className={styles.badges} aria-label="Incident classification">
              <span className={`${styles.badge} ${styles[incident.severity]}`}>{incident.severity.toUpperCase()}</span>
              <span className={styles.status}>{incident.status.replaceAll("_", " ")}</span>
            </div>
          </header>

          <section className={styles.panel} aria-labelledby="incident-overview-heading">
            <div className={styles.panelHeading}>
              <div>
                <p className={styles.eyebrow}>Incident overview</p>
                <h2 id="incident-overview-heading">Details</h2>
              </div>
            </div>
            <p className={styles.summary}>{incident.summary || "No summary was provided."}</p>
            <IncidentFields incident={incident} />
          </section>
          <InvestigationDashboard
            incidentId={incident.id}
            evidenceCount={incident.evidence_count}
            onAnalysisSuccess={handleAnalysisSuccess}
            onEventReferenceClick={handleEventReferenceClick}
          />
          <IncidentReports incidentId={incident.id} analysisLifecycle={reportLifecycle} />
          <EvidenceWorkspace
            incidentId={incident.id}
            targetEvent={eventNavigation?.incidentId === incident.id
              ? { eventId: eventNavigation.eventId, requestId: eventNavigation.requestId }
              : null}
          />
        </>
      )}
    </div>
  );
}
