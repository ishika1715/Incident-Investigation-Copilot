import { request } from "./client";

export type IncidentSeverity = "sev1" | "sev2" | "sev3" | "sev4";
export type IncidentStatus = "open" | "investigating" | "mitigated" | "resolved" | "closed";

export interface Incident {
  id: number;
  reference: string;
  title: string;
  summary: string | null;
  severity: IncidentSeverity;
  status: IncidentStatus;
  primary_service_id: number | null;
  primary_service_name: string | null;
  detected_at: string;
  mitigated_at: string | null;
  resolved_at: string | null;
  evidence_count: number;
  created_at: string;
  updated_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface IncidentFilters {
  status: IncidentStatus[];
  severity: IncidentSeverity[];
  service: string;
  q: string;
  detected_from: string;
  detected_to: string;
}

export interface IncidentListParams extends IncidentFilters {
  page: number;
  page_size: number;
}

export interface IncidentCreate {
  title: string;
  summary?: string | null;
  severity: IncidentSeverity;
  status?: IncidentStatus;
  primary_service?: string | null;
  detected_at: string;
  mitigated_at?: string | null;
  resolved_at?: string | null;
}

export const DEFAULT_INCIDENT_FILTERS: IncidentFilters = {
  status: [],
  severity: [],
  service: "",
  q: "",
  detected_from: "",
  detected_to: "",
};

export function buildIncidentSearchParams(params: IncidentListParams): URLSearchParams {
  const search = new URLSearchParams({
    page: String(params.page),
    page_size: String(params.page_size),
  });
  params.status.forEach((value) => search.append("status", value));
  params.severity.forEach((value) => search.append("severity", value));
  if (params.service.trim()) search.set("service", params.service.trim());
  if (params.q.trim()) search.set("q", params.q.trim());
  if (params.detected_from) search.set("detected_from", params.detected_from);
  if (params.detected_to) search.set("detected_to", params.detected_to);
  return search;
}

export async function listIncidents(params: IncidentListParams): Promise<Page<Incident>> {
  const search = buildIncidentSearchParams(params);
  return request<Page<Incident>>(`/incidents?${search.toString()}`);
}

export async function createIncident(payload: IncidentCreate): Promise<Incident> {
  return request<Incident>("/incidents", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function localDateTimeToIso(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) throw new Error("Enter a valid date and time.");
  return date.toISOString();
}
