import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent } from "react";

import { getIncidentTimeline, listIncidentEvents, listIncidentImports, uploadEvidenceFile, type EvidenceEvent, type EvidenceEventPageParams, type EvidenceImport, type EvidenceSeverity, type EvidenceEventType, type ImportSummary } from "../api/evidence";
import { ApiError } from "../api/types";
import styles from "./EvidenceWorkspace.module.css";

const EVENT_PAGE_SIZE = 50;
const EVIDENCE_TABS = ["timeline", "records", "imports"] as const;
type EvidenceTab = (typeof EVIDENCE_TABS)[number];
const SEVERITIES: EvidenceSeverity[] = ["debug", "info", "warning", "error", "critical"];
const EVENT_TYPES: EvidenceEventType[] = ["log", "metric", "alert", "deployment", "config_change", "ticket", "other"];
const EMPTY_EVENT_FILTERS: EventFilterDraft = {
  service: "",
  severity: [],
  min_severity: "",
  event_type: [],
  correlation_id: "",
  start: "",
  end: "",
  q: "",
};

interface EventFilterDraft {
  service: string;
  severity: EvidenceSeverity[];
  min_severity: EvidenceSeverity | "";
  event_type: EvidenceEventType[];
  correlation_id: string;
  start: string;
  end: string;
  q: string;
}

type AppliedEventFilters = Omit<EvidenceEventPageParams, "page" | "page_size" | "order">;

interface EventNavigationTarget {
  eventId: number;
  requestId: number;
}

function eventQueryKey(incidentId: number, page: number, filters: AppliedEventFilters) {
  return ["incident", incidentId, "events", page, EVENT_PAGE_SIZE, filters] as const;
}

function localDateTimeToIso(value: string): string | undefined {
  if (!value) return undefined;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) throw new Error("Enter a valid start and end time.");
  return date.toISOString();
}

function formatTimestamp(value: string): string {
  return new Date(value).toLocaleString();
}

function OptionalValue({ value }: { value: string | null }) {
  return value ? <span>{value}</span> : <span className={styles.muted}>—</span>;
}

function RequestError({ error, retry }: { error: unknown; retry: () => void }) {
  const notFound = error instanceof ApiError && error.status === 404;
  return (
    <div className={`${styles.state} ${styles.error}`} role="alert">
      <h3>{notFound ? "Incident not found" : "Evidence could not be loaded"}</h3>
      <p>{notFound ? "The requested incident no longer exists." : error instanceof Error ? error.message : "Try again."}</p>
      {!notFound && <button type="button" onClick={retry}>Try again</button>}
    </div>
  );
}

function CountSummary({ title, counts, labels }: {
  title: string;
  counts: Record<string, number>;
  labels: string[];
}) {
  const populated = labels.filter((label) => counts[label] > 0);
  if (populated.length === 0) return null;
  return (
    <div className={styles.countGroup}>
      <span className={styles.countLabel}>{title}</span>
      <ul>
        {populated.map((label) => <li key={label}>{label.replaceAll("_", " ")} <strong>{counts[label]}</strong></li>)}
      </ul>
    </div>
  );
}

function severityClass(severity: EvidenceSeverity): string {
  return styles[`severity_${severity}`] ?? "";
}

function TimelinePanel({ incidentId }: { incidentId: number }) {
  const timeline = useQuery({
    queryKey: ["incident", incidentId, "timeline"],
    queryFn: () => getIncidentTimeline(incidentId),
  });

  return (
    <section className={styles.panel} aria-labelledby="evidence-timeline-heading">
      <div className={styles.sectionHeader}>
        <div><p className={styles.eyebrow}>Chronological view</p><h2 id="evidence-timeline-heading">Evidence timeline</h2></div>
        {timeline.data && <div className={styles.eventTotals}>{timeline.data.total_events} total · {timeline.data.returned_events} returned</div>}
      </div>
      {timeline.isPending && <div className={styles.state} role="status">Loading timeline…</div>}
      {timeline.isError && <RequestError error={timeline.error} retry={() => void timeline.refetch()} />}
      {timeline.data && (
        <>
          {timeline.data.truncated && (
            <p className={styles.warning} role="status">
              Showing {timeline.data.returned_events} of {timeline.data.total_events} timeline events. Use the event records below to page through the full result.
            </p>
          )}
          <div className={styles.summaries}>
            {timeline.data.services.length > 0 && (
              <div className={styles.countGroup}><span className={styles.countLabel}>Services</span><ul>{timeline.data.services.map((service) => <li key={service}>{service}</li>)}</ul></div>
            )}
            <CountSummary title="Severity" counts={timeline.data.severity_counts} labels={SEVERITIES} />
            <CountSummary title="Event type" counts={timeline.data.event_type_counts} labels={EVENT_TYPES} />
          </div>
          {timeline.data.entries.length === 0 ? (
            <div className={styles.state}>No timeline events are available for this incident.</div>
          ) : (
            <ol className={styles.timeline}>
              {timeline.data.entries.map((entry) => (
                <li key={entry.event_id} className={styles.timelineEntry}>
                  <span className={styles.timelineMarker} aria-hidden="true" />
                  <div className={styles.timelineContent}>
                    <div className={styles.eventMeta}>
                      <time dateTime={entry.occurred_at}>{formatTimestamp(entry.occurred_at)}</time>
                      <span className={styles.eventType}>{entry.event_type.replaceAll("_", " ")}</span>
                      <span className={`${styles.severity} ${severityClass(entry.severity)}`}>{entry.severity}</span>
                      {entry.service && <span className={styles.service}>{entry.service}</span>}
                    </div>
                    <p className={styles.message}>{entry.message}</p>
                    {entry.correlation_id && <p className={styles.identifier}>Correlation ID: <code>{entry.correlation_id}</code></p>}
                  </div>
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </section>
  );
}

function EventRecordsPanel({ incidentId, target }: { incidentId: number; target: EventNavigationTarget | null }) {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [draft, setDraft] = useState<EventFilterDraft>({ ...EMPTY_EVENT_FILTERS });
  const [appliedFilters, setAppliedFilters] = useState<AppliedEventFilters>({});
  const [filterError, setFilterError] = useState<string | null>(null);
  const [completedNavigationRequest, setCompletedNavigationRequest] = useState<number | null>(null);
  const targetId = target?.eventId ?? null;
  const validTargetId = targetId !== null && Number.isSafeInteger(targetId) && targetId > 0;
  const targetLocation = useQuery({
    queryKey: ["incident", incidentId, "event-location", target?.requestId, targetId],
    enabled: target !== null,
    queryFn: async () => {
      if (!validTargetId || targetId === null) return null;
      for (let candidatePage = 1; ; candidatePage += 1) {
        const filters: AppliedEventFilters = {};
        const result = await queryClient.fetchQuery({
          queryKey: eventQueryKey(incidentId, candidatePage, filters),
          queryFn: () => listIncidentEvents(incidentId, {
            page: candidatePage,
            page_size: EVENT_PAGE_SIZE,
            order: "asc",
          }),
          staleTime: 30_000,
        });
        const found = result.items.find((item) => item.id === targetId);
        if (found) return { page: candidatePage };
        if (candidatePage >= result.pages || result.items.length === 0) return null;
      }
    },
  });

  useEffect(() => {
    if (!target) return;
    setPage(1);
    setDraft({ ...EMPTY_EVENT_FILTERS });
    setAppliedFilters({});
    setFilterError(null);
    setCompletedNavigationRequest(null);
  }, [target?.requestId, target?.eventId]);

  useEffect(() => {
    if (!target || (!targetLocation.isError && targetLocation.data === undefined)) return;
    setPage(targetLocation.data?.page ?? 1);
    setCompletedNavigationRequest(target.requestId);
  }, [target?.requestId, targetLocation.data, targetLocation.isError]);

  const navigationPending = Boolean(target && validTargetId && completedNavigationRequest !== target.requestId);
  const requestPage = navigationPending ? (targetLocation.data?.page ?? 1) : page;
  const requestFilters = navigationPending ? {} : appliedFilters;

  const events = useQuery({
    queryKey: eventQueryKey(incidentId, requestPage, requestFilters),
    queryFn: () => listIncidentEvents(incidentId, {
      page: requestPage,
      page_size: EVENT_PAGE_SIZE,
      order: "asc",
      ...requestFilters,
    }),
    placeholderData: (previousData, previousQuery) => {
      const previousKey = previousQuery?.queryKey;
      const sameIncidentAndFilters = Array.isArray(previousKey)
        && previousKey[0] === "incident"
        && previousKey[1] === incidentId
        && previousKey[2] === "events"
        && previousKey[4] === EVENT_PAGE_SIZE
        && JSON.stringify(previousKey[5]) === JSON.stringify(requestFilters);
      return sameIncidentAndFilters ? previousData : undefined;
    },
  });
  const targetNavigationSettled = !target || !validTargetId || targetLocation.isError
    || targetLocation.data === null || completedNavigationRequest === target.requestId
    || (targetLocation.data !== undefined && events.data?.page === targetLocation.data.page);

  useEffect(() => {
    if (!targetId || !targetLocation.data || !events.data?.items.some((item) => item.id === targetId)) return;
    const row = document.getElementById(`incident-${incidentId}-event-${targetId}`);
    row?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    row?.focus({ preventScroll: true });
  }, [incidentId, targetId, targetLocation.data, events.data]);

  function updateDraft<K extends keyof EventFilterDraft>(key: K, value: EventFilterDraft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setFilterError(null);
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      const start = localDateTimeToIso(draft.start);
      const end = localDateTimeToIso(draft.end);
      if (start && end && Date.parse(start) > Date.parse(end)) {
        setFilterError("Start time must be earlier than or equal to end time.");
        return;
      }
      const next: AppliedEventFilters = {};
      const service = draft.service.trim();
      const correlationId = draft.correlation_id.trim();
      const query = draft.q.trim();
      if (service) next.service = service;
      if (draft.severity.length) next.severity = [...draft.severity];
      if (draft.min_severity) next.min_severity = draft.min_severity;
      if (draft.event_type.length) next.event_type = [...draft.event_type];
      if (correlationId) next.correlation_id = correlationId;
      if (start) next.start = start;
      if (end) next.end = end;
      if (query) next.q = query;
      setFilterError(null);
      setPage(1);
      setAppliedFilters(next);
    } catch (error) {
      setFilterError(error instanceof Error ? error.message : "Enter valid start and end times.");
    }
  }

  function clearFilters() {
    setDraft({ ...EMPTY_EVENT_FILTERS });
    setAppliedFilters({});
    setFilterError(null);
    setPage(1);
  }

  function toggleValue<T extends string>(values: T[], value: T): T[] {
    return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
  }

  return (
    <section className={styles.panel} aria-labelledby="event-records-heading">
      <div className={styles.sectionHeader}>
        <div><p className={styles.eyebrow}>Source records</p><h2 id="event-records-heading">Event records</h2></div>
        {events.data && <div className={styles.eventTotals}>{events.data.total} records</div>}
      </div>
      <form className={styles.eventFilters} onSubmit={applyFilters} aria-label="Filter event records">
        <div className={styles.filterGrid}>
          <label className={styles.filterField}>
            <span>Service</span>
            <input aria-label="Service" maxLength={100} value={draft.service} onChange={(event) => updateDraft("service", event.target.value)} />
          </label>
          <label className={styles.filterField}>
            <span>Minimum severity</span>
            <select
              aria-label="Minimum severity"
              value={draft.min_severity}
              onChange={(event) => {
                const value = event.target.value as EvidenceSeverity | "";
                setDraft((current) => ({ ...current, min_severity: value, severity: value ? [] : current.severity }));
                setFilterError(null);
              }}
            >
              <option value="">Any severity</option>
              {SEVERITIES.map((severity) => <option key={severity} value={severity}>{severity}</option>)}
            </select>
          </label>
          <label className={styles.filterField}>
            <span>Correlation ID</span>
            <input aria-label="Correlation ID" maxLength={128} value={draft.correlation_id} onChange={(event) => updateDraft("correlation_id", event.target.value)} />
          </label>
          <label className={styles.filterField}>
            <span>Message contains</span>
            <input aria-label="Message contains" maxLength={200} value={draft.q} onChange={(event) => updateDraft("q", event.target.value)} />
          </label>
          <label className={styles.filterField}>
            <span>Start time</span>
            <input aria-label="Start time" type="datetime-local" value={draft.start} onChange={(event) => updateDraft("start", event.target.value)} />
          </label>
          <label className={styles.filterField}>
            <span>End time</span>
            <input aria-label="End time" type="datetime-local" value={draft.end} onChange={(event) => updateDraft("end", event.target.value)} />
          </label>
        </div>
        <fieldset className={styles.filterChoices}>
          <legend>Exact severity</legend>
          {SEVERITIES.map((severity) => (
            <label key={severity}>
              <input
                type="checkbox"
                checked={draft.severity.includes(severity)}
                disabled={Boolean(draft.min_severity)}
                onChange={() => {
                  setDraft((current) => ({ ...current, severity: toggleValue(current.severity, severity), min_severity: "" }));
                  setFilterError(null);
                }}
              />
              {severity}
            </label>
          ))}
        </fieldset>
        <fieldset className={styles.filterChoices}>
          <legend>Event type</legend>
          {EVENT_TYPES.map((eventType) => (
            <label key={eventType}>
              <input
                type="checkbox"
                checked={draft.event_type.includes(eventType)}
                onChange={() => updateDraft("event_type", toggleValue(draft.event_type, eventType))}
              />
              {eventType.replaceAll("_", " ")}
            </label>
          ))}
        </fieldset>
        <div className={styles.filterActions}>
          <button className={styles.applyFilters} type="submit" disabled={events.isFetching}>Apply filters</button>
          <button className={styles.clearFilters} type="button" onClick={clearFilters} disabled={events.isFetching}>Clear filters</button>
        </div>
        {filterError && <p className={styles.filterError} role="alert">{filterError}</p>}
      </form>
      {target && !validTargetId && <div className={styles.state} role="status">Event reference is invalid and cannot be opened.</div>}
      {targetLocation.isPending && target && validTargetId && (
        <div className={styles.state} role="status">Finding event #{targetId} in this incident…</div>
      )}
      {targetLocation.isError && target && (
        <div className={`${styles.state} ${styles.error}`} role="alert">
          <p>Event reference #{targetId} could not be loaded.</p>
          <p>{targetLocation.error instanceof Error ? targetLocation.error.message : "Try again."}</p>
          <button type="button" onClick={() => void targetLocation.refetch()}>Try again</button>
        </div>
      )}
      {targetLocation.data === null && target && validTargetId && !targetLocation.isFetching && (
        <div className={styles.state} role="status">Event #{targetId} is not available for this incident.</div>
      )}
      {target && validTargetId && !targetNavigationSettled && !targetLocation.isPending && (
        <div className={styles.state} role="status">Opening the page containing event #{targetId}…</div>
      )}
      {targetNavigationSettled && events.isPending && <div className={styles.state} role="status">Loading event records…</div>}
      {targetNavigationSettled && events.isError && <RequestError error={events.error} retry={() => void events.refetch()} />}
      {targetNavigationSettled && events.data && events.data.items.length === 0 && (
        <div className={styles.state}>{Object.keys(appliedFilters).length > 0 ? "No event records match these filters." : "No event records are available for this incident."}</div>
      )}
      {targetNavigationSettled && events.data && events.data.items.length > 0 && (
        <>
          {events.isFetching && <p className={styles.updating} role="status">Updating records…</p>}
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead><tr>
              <th scope="col">Event ID</th><th scope="col">Timestamp</th><th scope="col">Level</th><th scope="col">Type</th>
                <th scope="col">Service</th><th scope="col">Message</th><th scope="col">Correlation ID</th>
                <th scope="col">External ID</th><th scope="col">Source</th>
              </tr></thead>
              <tbody>{events.data.items.map((event) => (
                <EventRow key={event.id} event={event} incidentId={incidentId} highlighted={targetId === event.id && !!targetLocation.data} />
              ))}</tbody>
            </table>
          </div>
          {events.data.pages > 1 && (
            <nav className={styles.pagination} aria-label="Event record pages">
              <span>Page {events.data.page} of {events.data.pages} · {events.data.total} records</span>
              <div>
                <button type="button" disabled={events.data.page <= 1 || events.isFetching} onClick={() => setPage((current) => Math.max(1, current - 1))}>Previous</button>
                <button type="button" disabled={events.data.page >= events.data.pages || events.isFetching} onClick={() => setPage((current) => Math.min(events.data!.pages, current + 1))}>Next</button>
              </div>
            </nav>
          )}
        </>
      )}
    </section>
  );
}

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  const units = ["KB", "MB", "GB"];
  let value = size / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(2)} ${units[unit]}`;
}

function ImportCard({ evidenceImport }: { evidenceImport: EvidenceImport }) {
  return (
    <article className={styles.importCard} aria-labelledby={`import-${evidenceImport.id}-filename`}>
      <div className={styles.importHeading}>
        <div>
          <h3 id={`import-${evidenceImport.id}-filename`}>{evidenceImport.filename}</h3>
          <p>{evidenceImport.file_format.toUpperCase()} · <time dateTime={evidenceImport.created_at}>{formatTimestamp(evidenceImport.created_at)}</time></p>
        </div>
        <span className={styles.fileSize}>{formatBytes(evidenceImport.size_bytes)}</span>
      </div>
      <dl className={styles.importStats}>
        <div><dt>Total records</dt><dd>{evidenceImport.total_records}</dd></div>
        <div><dt>Imported</dt><dd>{evidenceImport.imported_count}</dd></div>
        <div><dt>Duplicates</dt><dd>{evidenceImport.duplicate_count}</dd></div>
        <div><dt>Timezone hint</dt><dd>{evidenceImport.timezone_hint ?? "Not provided"}</dd></div>
      </dl>
    </article>
  );
}

function ImportHistoryPanel({ incidentId }: { incidentId: number }) {
  const imports = useQuery({
    queryKey: ["incident", incidentId, "imports"],
    queryFn: () => listIncidentImports(incidentId),
  });
  const newestFirst = imports.data
    ? [...imports.data].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id)
    : undefined;

  return (
    <section className={styles.panel} aria-labelledby="import-history-heading">
      <div className={styles.sectionHeader}>
        <div><p className={styles.eyebrow}>Evidence sources</p><h2 id="import-history-heading">Import history</h2></div>
        {newestFirst && <div className={styles.eventTotals}>{newestFirst.length} {newestFirst.length === 1 ? "import" : "imports"}</div>}
      </div>
      {imports.isPending && <div className={styles.state} role="status">Loading import history…</div>}
      {imports.isError && <RequestError error={imports.error} retry={() => void imports.refetch()} />}
      {newestFirst && newestFirst.length === 0 && (
        <div className={styles.state}>No evidence files have been imported for this incident.</div>
      )}
      {newestFirst && newestFirst.length > 0 && (
        <div className={styles.importList}>
          {newestFirst.map((item) => <ImportCard key={item.id} evidenceImport={item} />)}
        </div>
      )}
    </section>
  );
}

function validationErrors(error: ApiError): Array<{ record: number | null; field: string | null; message: string }> {
  if (typeof error.payload !== "object" || error.payload === null || !("errors" in error.payload)) return [];
  const errors = error.payload.errors;
  if (!Array.isArray(errors)) return [];
  return errors.filter((item): item is { record: number | null; field: string | null; message: string } =>
    typeof item === "object" && item !== null && "message" in item && typeof item.message === "string",
  );
}

function OptionalTimestamp({ value }: { value: string | null }) {
  return value
    ? <time dateTime={value}>{formatTimestamp(value)}</time>
    : <span>Not available</span>;
}

function ImportResult({ result }: { result: ImportSummary }) {
  const imported = result.evidence_import;
  return (
    <section className={styles.importResult} aria-label="Import result" role="status">
      <h3>Evidence import completed</h3>
      <dl className={styles.importStats}>
        <div><dt>Total records</dt><dd>{imported.total_records}</dd></div>
        <div><dt>Imported</dt><dd>{imported.imported_count}</dd></div>
        <div><dt>Duplicates</dt><dd>{imported.duplicate_count}</dd></div>
        <div><dt>Out of order</dt><dd>{result.out_of_order_records}</dd></div>
      </dl>
      <p className={styles.resultDetail}>Event time range: <OptionalTimestamp value={result.earliest_event_at} /> – <OptionalTimestamp value={result.latest_event_at} /></p>
      <p className={styles.resultDetail}>Identical file bytes previously imported: {result.identical_file_previously_imported ? "Yes" : "No"}</p>
      {result.duplicates.length > 0 && (
        <div className={styles.duplicateDetails}>
          <h4>Duplicate details</h4>
          <ul>
            {result.duplicates.map((duplicate, index) => (
              <li key={`${duplicate.record}-${duplicate.reason}-${index}`}>
                Record {duplicate.record}: {duplicate.reason.replaceAll("_", " ")}
                {duplicate.duplicate_of_record !== null && ` (duplicate of record ${duplicate.duplicate_of_record})`}
                {duplicate.duplicate_of_event_id !== null && ` (existing event ${duplicate.duplicate_of_event_id})`}
              </li>
            ))}
          </ul>
        </div>
      )}
      {result.duplicates_truncated && (
        <p className={styles.warning} role="note">The server returned only part of the duplicate details. The duplicate count above is the full count.</p>
      )}
    </section>
  );
}

function UploadError({ error }: { error: unknown }) {
  const apiError = error instanceof ApiError ? error : null;
  const status = apiError?.status;
  const title = status === 404 ? "Incident not found"
    : status === 413 ? "Upload exceeds the server limit"
      : status === 415 ? "Unsupported upload format"
        : status === 422 ? "File rejected"
          : "Upload failed";
  const details = apiError ? validationErrors(apiError) : [];

  return (
    <div className={`${styles.state} ${styles.error}`} role="alert">
      <h3>{title}</h3>
      <p>{error instanceof Error ? error.message : "The evidence file could not be imported."}</p>
      {status === 422 && (
        <p>The import is atomic: the entire file was rejected, and no partial records were imported.</p>
      )}
      {details.length > 0 && (
        <ul className={styles.validationList}>
          {details.map((item, index) => (
            <li key={`${item.record}-${item.field}-${index}`}>
              {item.record !== null && `Record ${item.record}`}{item.field && ` · ${item.field}`}{item.record !== null || item.field ? ": " : ""}{item.message}
            </li>
          ))}
        </ul>
      )}
      {typeof apiError?.payload === "object" && apiError.payload !== null && "error_count" in apiError.payload &&
        typeof apiError.payload.error_count === "number" && apiError.payload.error_count > details.length && (
          <p>{apiError.payload.error_count - details.length} additional validation errors were not included in the response details.</p>
        )}
    </div>
  );
}

function EvidenceUpload({ incidentId }: { incidentId: number }) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [timezone, setTimezone] = useState("");
  const [fileError, setFileError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: ({ selectedFile, timezoneHint }: { selectedFile: File; timezoneHint: string }) =>
      uploadEvidenceFile(incidentId, selectedFile, timezoneHint),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["incident", incidentId, "timeline"] }),
        queryClient.invalidateQueries({ queryKey: ["incident", incidentId, "events"] }),
        queryClient.invalidateQueries({ queryKey: ["incident", incidentId, "imports"] }),
        queryClient.invalidateQueries({ queryKey: ["incident", incidentId] }),
      ]);
    },
  });

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0] ?? null;
    mutation.reset();
    if (selected && !/\.(json|csv)$/i.test(selected.name)) {
      setFile(null);
      setFileError("Choose a file with a .json or .csv extension.");
      event.target.value = "";
      return;
    }
    setFile(selected);
    setFileError(null);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || mutation.isPending) return;
    mutation.mutate({ selectedFile: file, timezoneHint: timezone });
  }

  return (
    <section className={styles.uploadPanel} aria-labelledby="evidence-upload-heading">
      <div className={styles.uploadIntro}>
        <div><p className={styles.eyebrow}>Add source records</p><h3 id="evidence-upload-heading">Import evidence file</h3></div>
        <p>JSON or CSV is sent as a raw file body. Imports are atomic: if any record is invalid, the whole file is rejected with no partial import.</p>
      </div>
      <form className={styles.uploadForm} onSubmit={submit}>
        <label className={styles.fileField}>
          <span>Evidence file</span>
          <input type="file" accept=".json,.csv,application/json,text/csv" onChange={handleFileChange} disabled={mutation.isPending} />
        </label>
        <label className={styles.timezoneField}>
          <span>Timezone hint <small>(optional)</small></span>
          <input
            type="text"
            maxLength={64}
            placeholder="e.g. Asia/Kolkata"
            value={timezone}
            onChange={(event) => setTimezone(event.target.value)}
            disabled={mutation.isPending}
          />
        </label>
        <button className={styles.uploadButton} type="submit" disabled={!file || !!fileError || mutation.isPending}>
          {mutation.isPending ? "Uploading and validating…" : "Import evidence"}
        </button>
      </form>
      {fileError && <p className={styles.fileError} role="alert">{fileError}</p>}
      {mutation.isPending && <p className={styles.uploading} role="status">Uploading the selected file and validating all records…</p>}
      {mutation.isError && <UploadError error={mutation.error} />}
      {mutation.isSuccess && <ImportResult result={mutation.data} />}
    </section>
  );
}

function EventRow({ event, incidentId, highlighted }: { event: EvidenceEvent; incidentId: number; highlighted: boolean }) {
  const hasProvenance = event.provenance.import_id !== null || event.provenance.filename !== null || event.provenance.record !== null;
  return (
    <tr
      id={`incident-${incidentId}-event-${event.id}`}
      tabIndex={highlighted ? -1 : undefined}
      aria-current={highlighted ? "location" : undefined}
      className={highlighted ? styles.targetEventRow : undefined}
    >
      <td><code className={styles.eventId}>#{event.id}</code></td>
      <td><time dateTime={event.occurred_at}>{formatTimestamp(event.occurred_at)}</time></td>
      <td><span className={`${styles.severity} ${severityClass(event.level)}`}>{event.level}</span></td>
      <td>{event.source_type.replaceAll("_", " ")}</td>
      <td><OptionalValue value={event.service_name} /></td>
      <td className={styles.messageCell}>{event.message}</td>
      <td><OptionalValue value={event.correlation_id} /></td>
      <td><OptionalValue value={event.external_id} /></td>
      <td>
        {hasProvenance ? (
          <span className={styles.provenance}>
            <span>{event.provenance.filename ?? "Imported file"}</span>
            {event.provenance.record !== null && <small>Record {event.provenance.record}</small>}
          </span>
        ) : <span className={styles.muted}>No import provenance</span>}
      </td>
    </tr>
  );
}

export default function EvidenceWorkspace({ incidentId, targetEvent }: {
  incidentId: number;
  targetEvent?: EventNavigationTarget | null;
}) {
  const [activeTab, setActiveTab] = useState<EvidenceTab>("timeline");
  const workspaceId = useId();
  const tabRefs = useRef<Record<EvidenceTab, HTMLButtonElement | null>>({ timeline: null, records: null, imports: null });

  useEffect(() => {
    if (!targetEvent) return;
    setActiveTab("records");
    document.getElementById(`evidence-workspace-${incidentId}`)?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [incidentId, targetEvent?.requestId]);

  function selectAndFocus(tab: EvidenceTab) {
    setActiveTab(tab);
    tabRefs.current[tab]?.focus();
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const currentIndex = EVIDENCE_TABS.indexOf(activeTab);
    let nextTab: EvidenceTab | undefined;
    if (event.key === "ArrowRight") nextTab = EVIDENCE_TABS[(currentIndex + 1) % EVIDENCE_TABS.length];
    if (event.key === "ArrowLeft") nextTab = EVIDENCE_TABS[(currentIndex - 1 + EVIDENCE_TABS.length) % EVIDENCE_TABS.length];
    if (event.key === "Home") nextTab = EVIDENCE_TABS[0];
    if (event.key === "End") nextTab = EVIDENCE_TABS[EVIDENCE_TABS.length - 1];
    if (nextTab) {
      event.preventDefault();
      selectAndFocus(nextTab);
    }
  }

  return (
    <section id={`evidence-workspace-${incidentId}`} className={styles.workspace} aria-labelledby="evidence-workspace-heading">
      <div className={styles.workspaceHeader}>
        <div><p className={styles.eyebrow}>Investigation inputs</p><h2 id="evidence-workspace-heading">Evidence</h2></div>
        <div className={styles.tabs} role="tablist" aria-label="Evidence view">
          {EVIDENCE_TABS.map((tab) => {
            const label = tab === "timeline" ? "Timeline" : tab === "records" ? "Event records" : "Import history";
            const tabId = `${workspaceId}-${tab}-tab`;
            return (
              <button
                key={tab}
                ref={(element) => { tabRefs.current[tab] = element; }}
                id={tabId}
                type="button"
                role="tab"
                aria-selected={activeTab === tab}
                aria-controls={`${workspaceId}-${tab}-panel`}
                tabIndex={activeTab === tab ? 0 : -1}
                onClick={() => setActiveTab(tab)}
                onKeyDown={handleTabKeyDown}
              >{label}</button>
            );
          })}
        </div>
      </div>
      <EvidenceUpload incidentId={incidentId} />
      {EVIDENCE_TABS.map((tab) => (
        <div
          key={tab}
          id={`${workspaceId}-${tab}-panel`}
          role="tabpanel"
          aria-labelledby={`${workspaceId}-${tab}-tab`}
          tabIndex={0}
          hidden={activeTab !== tab}
        >
          {activeTab === tab && tab === "timeline" && <TimelinePanel incidentId={incidentId} />}
          {activeTab === tab && tab === "records" && <EventRecordsPanel incidentId={incidentId} target={targetEvent ?? null} />}
          {activeTab === tab && tab === "imports" && <ImportHistoryPanel incidentId={incidentId} />}
        </div>
      ))}
    </section>
  );
}
