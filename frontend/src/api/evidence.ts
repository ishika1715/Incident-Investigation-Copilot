import { request } from "./client";

export type EvidenceEventType = "log" | "metric" | "alert" | "deployment" | "config_change" | "ticket" | "other";
export type EvidenceSeverity = "debug" | "info" | "warning" | "error" | "critical";

export interface TimelineEntry {
  event_id: number;
  occurred_at: string;
  offset_seconds: number;
  event_type: EvidenceEventType;
  severity: EvidenceSeverity;
  service: string | null;
  message: string;
  correlation_id: string | null;
  external_id: string | null;
}

export interface IncidentTimeline {
  incident_id: number;
  reference: string;
  title: string;
  detected_at: string;
  total_events: number;
  returned_events: number;
  truncated: boolean;
  first_event_at: string | null;
  last_event_at: string | null;
  services: string[];
  severity_counts: Record<EvidenceSeverity, number>;
  event_type_counts: Record<EvidenceEventType, number>;
  entries: TimelineEntry[];
}

export interface EventProvenance {
  import_id: number | null;
  filename: string | null;
  record: number | null;
  original_timestamp: string | null;
  original_severity: string | null;
  original_event_type: string | null;
}

export interface EvidenceEvent {
  id: number;
  incident_id: number;
  occurred_at: string;
  source_type: EvidenceEventType;
  level: EvidenceSeverity;
  service_id: number | null;
  service_name: string | null;
  message: string;
  correlation_id: string | null;
  external_id: string | null;
  attributes: Record<string, unknown> | null;
  provenance: EventProvenance;
  created_at: string;
}

export interface EvidenceEventPage {
  items: EvidenceEvent[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface EvidenceEventPageParams {
  page: number;
  page_size: number;
  order?: "asc" | "desc";
  service?: string;
  severity?: EvidenceSeverity[];
  min_severity?: EvidenceSeverity;
  event_type?: EvidenceEventType[];
  correlation_id?: string;
  start?: string;
  end?: string;
  q?: string;
}

export interface EvidenceImport {
  id: number;
  incident_id: number;
  filename: string;
  file_format: "json" | "csv";
  content_sha256: string;
  size_bytes: number;
  timezone_hint: string | null;
  total_records: number;
  imported_count: number;
  duplicate_count: number;
  created_at: string;
}

export interface DuplicateRecord {
  record: number;
  reason: "duplicate_in_file" | "already_imported" | string;
  duplicate_of_record: number | null;
  duplicate_of_event_id: number | null;
}

export interface ImportSummary {
  evidence_import: EvidenceImport;
  duplicates: DuplicateRecord[];
  duplicates_truncated: boolean;
  out_of_order_records: number;
  earliest_event_at: string | null;
  latest_event_at: string | null;
  identical_file_previously_imported: boolean;
}

export function getIncidentTimeline(incidentId: number, limit = 1000): Promise<IncidentTimeline> {
  const search = new URLSearchParams({ limit: String(limit) });
  return request<IncidentTimeline>(`/incidents/${incidentId}/timeline?${search.toString()}`);
}

export function listIncidentEvents(
  incidentId: number,
  params: EvidenceEventPageParams,
): Promise<EvidenceEventPage> {
  const search = new URLSearchParams({
    page: String(params.page),
    page_size: String(params.page_size),
    order: params.order ?? "asc",
  });
  const service = params.service?.trim();
  const correlationId = params.correlation_id?.trim();
  const query = params.q?.trim();
  if (service) search.set("service", service);
  params.severity?.forEach((value) => search.append("severity", value));
  if (params.min_severity) search.set("min_severity", params.min_severity);
  params.event_type?.forEach((value) => search.append("event_type", value));
  if (correlationId) search.set("correlation_id", correlationId);
  if (params.start) search.set("start", params.start);
  if (params.end) search.set("end", params.end);
  if (query) search.set("q", query);
  return request<EvidenceEventPage>(`/incidents/${incidentId}/events?${search.toString()}`);
}

export function listIncidentImports(incidentId: number): Promise<EvidenceImport[]> {
  return request<EvidenceImport[]>(`/incidents/${incidentId}/imports`);
}

export async function uploadEvidenceFile(
  incidentId: number,
  file: File,
  timezone?: string,
): Promise<ImportSummary> {
  const extension = file.name.split(".").pop()?.toLowerCase();
  const contentType = extension === "json"
    ? "application/json"
    : extension === "csv"
      ? "text/csv"
      : undefined;
  if (!contentType) throw new TypeError("Choose a .json or .csv file.");

  const search = new URLSearchParams({ filename: file.name });
  const timezoneHint = timezone?.trim();
  if (timezoneHint) search.set("timezone", timezoneHint);

  return request<ImportSummary>(`/incidents/${incidentId}/imports?${search.toString()}`, {
    method: "POST",
    headers: { "Content-Type": contentType },
    body: file,
  });
}
