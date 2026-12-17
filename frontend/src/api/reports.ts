import { request, requestText } from "./client";

export type ReportStatus = "draft" | "final";

export interface InvestigationReportSummary {
  id: number;
  incident_id: number;
  version: number;
  status: ReportStatus;
  title: string;
  summary: string | null;
  analysis_run_id: number | null;
  generated_at: string;
}

export interface InvestigationReport extends InvestigationReportSummary {
  root_cause: string | null;
  content_markdown: string;
  finalized_at: string | null;
  structured_content: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export function incidentReportsQueryKey(incidentId: number) {
  return ["incident", incidentId, "reports"] as const;
}

export function listIncidentReports(incidentId: number): Promise<InvestigationReportSummary[]> {
  return request<InvestigationReportSummary[]>(`/incidents/${incidentId}/reports`);
}

export function getIncidentReport(incidentId: number, version: number): Promise<InvestigationReport> {
  return request<InvestigationReport>(`/incidents/${incidentId}/reports/${version}`);
}

export function getIncidentReportMarkdown(incidentId: number, version: number): Promise<string> {
  return requestText(`/incidents/${incidentId}/reports/${version}/markdown`);
}
