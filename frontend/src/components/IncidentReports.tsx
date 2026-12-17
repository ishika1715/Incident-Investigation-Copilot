import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { getIncidentReport, incidentReportsQueryKey, listIncidentReports, type InvestigationReportSummary } from "../api/reports";
import type { AnalysisResponse } from "../api/analysis";
import { ApiError } from "../api/types";
import IncidentReportDocument from "./IncidentReportDocument";
import styles from "./IncidentReports.module.css";

function formatTimestamp(value: string): string {
  return new Date(value).toLocaleString();
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : "The report history could not be loaded.";
}

function ReportOption({
  report,
  selected,
  onSelect,
}: {
  report: InvestigationReportSummary;
  selected: boolean;
  onSelect: (version: number) => void;
}) {
  return (
    <li>
      <button
        className={`${styles.reportOption} ${selected ? styles.selected : ""}`}
        type="button"
        aria-pressed={selected}
        aria-label={`Select report version ${report.version}: ${report.title}, ${report.status}`}
        onClick={() => onSelect(report.version)}
      >
        <div className={styles.optionHeading}>
          <div className={styles.titleGroup}>
            <span className={styles.version}>v{report.version}</span>
            <span className={styles.title}>{report.title}</span>
          </div>
          <span className={`${styles.status} ${report.status === "final" ? styles.final : styles.draft}`}>
            {report.status}
          </span>
        </div>
        <time className={styles.generatedAt} dateTime={report.generated_at}>
          Generated {formatTimestamp(report.generated_at)}
        </time>
        {report.summary !== null && report.summary.trim() !== "" && (
          <span className={styles.summary}>{report.summary}</span>
        )}
        {report.analysis_run_id !== null && (
          <span className={styles.analysisReference}>Analysis run #{report.analysis_run_id}</span>
        )}
      </button>
    </li>
  );
}

function SelectedReport({ incidentId, version }: { incidentId: number; version: number }) {
  const reportQuery = useQuery({
    queryKey: ["incident", incidentId, "report", version],
    queryFn: () => getIncidentReport(incidentId, version),
  });

  if (reportQuery.isPending) {
    return <div className={styles.detailState} role="status">Loading report version {version}…</div>;
  }
  if (reportQuery.isError) {
    const notFound = reportQuery.error instanceof ApiError && reportQuery.error.status === 404;
    return (
      <div className={`${styles.detailState} ${styles.error}`} role="alert">
        <p>{notFound ? `Report version ${version} could not be found.` : `Report version ${version} could not be loaded.`}</p>
        <p>{errorMessage(reportQuery.error)}</p>
        <button type="button" onClick={() => void reportQuery.refetch()}>Retry report</button>
      </div>
    );
  }

  const report = reportQuery.data;
  if (!report || report.incident_id !== incidentId || report.version !== version) {
    return <div className={styles.detailState} role="status">Loading report version {version}…</div>;
  }
  return <IncidentReportDocument key={`${incidentId}-${version}`} incidentId={incidentId} report={report} />;
}

export default function IncidentReports({
  incidentId,
  analysisLifecycle,
}: {
  incidentId: number;
  analysisLifecycle?: { incidentId: number; requestId: number; response: AnalysisResponse } | null;
}) {
  const reportsQuery = useQuery({
    queryKey: incidentReportsQueryKey(incidentId),
    queryFn: () => listIncidentReports(incidentId),
  });
  const reports = reportsQuery.data;
  const newestFirst = reports
    ? [...reports].sort((a, b) => b.version - a.version || b.id - a.id)
    : [];
  const newestVersion = newestFirst[0]?.version ?? null;
  const [selection, setSelection] = useState<{
    incidentId: number;
    version: number | null;
    userSelected: boolean;
  }>(
    { incidentId, version: null, userSelected: false },
  );
  const selectedVersion = selection.incidentId === incidentId ? selection.version : null;
  const availableVersions = new Set(newestFirst.map((report) => report.version));
  const selectedExists = selectedVersion !== null && availableVersions.has(selectedVersion);
  const lifecycleVersion = analysisLifecycle?.incidentId === incidentId
    ? analysisLifecycle.response.report_version
    : null;
  const selectedByLifecycle = lifecycleVersion !== null && selectedVersion === lifecycleVersion;

  useEffect(() => {
    if (!reports) return;
    setSelection((current) => {
      const isLifecycleVersion = analysisLifecycle?.incidentId === incidentId
        && analysisLifecycle.response.report_version !== null
        && analysisLifecycle.response.report_version === current.version;
      if (
        current.incidentId !== incidentId
        || current.version === null
        || (!availableVersions.has(current.version) && !isLifecycleVersion)
        || (!current.userSelected && current.version !== newestVersion && !isLifecycleVersion)
      ) {
        return { incidentId, version: newestVersion, userSelected: false };
      }
      return current;
    });
  }, [incidentId, reports, newestVersion, analysisLifecycle?.incidentId, analysisLifecycle?.response.report_version]);

  useEffect(() => {
    if (analysisLifecycle?.incidentId !== incidentId || analysisLifecycle.response.report_version === null) return;
    setSelection({ incidentId, version: analysisLifecycle.response.report_version, userSelected: false });
  }, [incidentId, analysisLifecycle?.requestId, analysisLifecycle?.incidentId, analysisLifecycle?.response.report_version]);

  return (
    <section className={styles.section} aria-labelledby="incident-reports-heading">
      <header className={styles.header}>
        <div>
          <p className={styles.eyebrow}>Versioned investigation records</p>
          <h2 id="incident-reports-heading">Reports</h2>
          <p className={styles.description}>Persisted report history for this incident.</p>
        </div>
        {reports && <span className={styles.count}>{reports.length} {reports.length === 1 ? "report" : "reports"}</span>}
      </header>

      {reportsQuery.isPending && <div className={styles.state} role="status">Loading report history…</div>}

      {reportsQuery.isError && (
        <div className={`${styles.state} ${styles.error}`} role="alert">
          <p>Report history could not be loaded.</p>
          <p>{errorMessage(reportsQuery.error)}</p>
          <button type="button" onClick={() => void reportsQuery.refetch()}>Retry</button>
        </div>
      )}

      {reports && reports.length === 0 && (
        <div className={styles.state}>No reports have been generated for this incident.</div>
      )}

      {newestFirst.length > 0 && (
        <>
          {selectedExists && selectedVersion !== newestVersion && (
            <p className={styles.newerNotice} role="status">
              Newer report version v{newestVersion} is available. Your selected version remains v{selectedVersion}.
            </p>
          )}
          <ol className={styles.reportList} aria-label="Report versions, newest first">
            {newestFirst.map((report) => (
              <ReportOption
                key={`${report.incident_id}-${report.version}`}
                report={report}
                selected={selectedVersion === report.version && selection.incidentId === incidentId}
                onSelect={(version) => setSelection({ incidentId, version, userSelected: true })}
              />
            ))}
          </ol>
          {(selectedExists || selectedByLifecycle) && selectedVersion !== null && (
            <SelectedReport incidentId={incidentId} version={selectedVersion} />
          )}
        </>
      )}
    </section>
  );
}
