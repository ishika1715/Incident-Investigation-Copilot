import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";

import { createIncident, localDateTimeToIso, type Incident, type IncidentCreate, type IncidentSeverity, type IncidentStatus } from "../api/incidents";
import { ApiError } from "../api/types";
import styles from "./CreateIncidentForm.module.css";

interface Props {
  onCreated: (incident: Incident) => void;
}

interface Values {
  title: string;
  summary: string;
  severity: IncidentSeverity;
  status: IncidentStatus;
  primary_service: string;
  detected_at: string;
  mitigated_at: string;
  resolved_at: string;
}

const initialValues: Values = {
  title: "",
  summary: "",
  severity: "sev3",
  status: "open",
  primary_service: "",
  detected_at: "",
  mitigated_at: "",
  resolved_at: "",
};

function validationMessages(error: unknown): string[] {
  if (!(error instanceof ApiError)) return ["The incident could not be created. Try again."];
  const payload = error.payload;
  if (typeof payload === "object" && payload !== null && "errors" in payload) {
    const errors = (payload as { errors?: unknown }).errors;
    if (Array.isArray(errors)) {
      const messages = errors.flatMap((item) => {
        if (typeof item !== "object" || item === null || !("message" in item)) return [];
        const message = (item as { message?: unknown }).message;
        return typeof message === "string" ? [message] : [];
      });
      if (messages.length) return messages;
    }
  }
  return [error.message || "The incident could not be created. Try again."];
}

export default function CreateIncidentForm({ onCreated }: Props) {
  const [values, setValues] = useState<Values>(initialValues);
  const [localError, setLocalError] = useState<string | null>(null);
  const mutation = useMutation({ mutationFn: createIncident });

  function update<K extends keyof Values>(key: K, value: Values[K]) {
    setValues((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLocalError(null);
    const title = values.title.trim();
    if (!title || title.length > 200) {
      setLocalError("Title is required and must be 200 characters or fewer.");
      return;
    }
    if (!values.detected_at) {
      setLocalError("Detection time is required.");
      return;
    }
    if (values.primary_service.trim().length > 100) {
      setLocalError("Primary service must be 100 characters or fewer.");
      return;
    }

    try {
      const detectedAt = localDateTimeToIso(values.detected_at);
      const mitigatedAt = values.mitigated_at ? localDateTimeToIso(values.mitigated_at) : null;
      const resolvedAt = values.resolved_at ? localDateTimeToIso(values.resolved_at) : null;
      if (mitigatedAt && new Date(mitigatedAt) < new Date(detectedAt)) {
        setLocalError("Mitigation time must not be earlier than detection time.");
        return;
      }
      if (resolvedAt && new Date(resolvedAt) < new Date(detectedAt)) {
        setLocalError("Resolution time must not be earlier than detection time.");
        return;
      }

      const payload: IncidentCreate = {
        title,
        severity: values.severity,
        status: values.status,
        detected_at: detectedAt,
        summary: values.summary.trim() || null,
        primary_service: values.primary_service.trim() || null,
        mitigated_at: mitigatedAt,
        resolved_at: resolvedAt,
      };
      const created = await mutation.mutateAsync(payload);
      setValues(initialValues);
      setLocalError(null);
      mutation.reset();
      onCreated(created);
    } catch {
      // The mutation retains the structured API error for rendering below.
    }
  }

  const errors = mutation.isError ? validationMessages(mutation.error) : [];

  return (
    <section className={styles.panel} aria-labelledby="create-incident-heading">
      <div className={styles.heading}>
        <div>
          <p className={styles.eyebrow}>New record</p>
          <h2 id="create-incident-heading">Create incident</h2>
        </div>
        <p>Required fields are marked with an asterisk.</p>
      </div>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className={styles.fields}>
          <label className={styles.wide}>
            <span>Title <b aria-hidden="true">*</b></span>
            <input value={values.title} maxLength={200} required onChange={(event) => update("title", event.target.value)} />
          </label>
          <label>
            <span>Severity <b aria-hidden="true">*</b></span>
            <select value={values.severity} onChange={(event) => update("severity", event.target.value as IncidentSeverity)}>
              <option value="sev1">SEV1</option><option value="sev2">SEV2</option>
              <option value="sev3">SEV3</option><option value="sev4">SEV4</option>
            </select>
          </label>
          <label>
            <span>Status</span>
            <select value={values.status} onChange={(event) => update("status", event.target.value as IncidentStatus)}>
              <option value="open">Open</option><option value="investigating">Investigating</option>
              <option value="mitigated">Mitigated</option><option value="resolved">Resolved</option>
              <option value="closed">Closed</option>
            </select>
          </label>
          <label>
            <span>Primary service</span>
            <input value={values.primary_service} maxLength={100} onChange={(event) => update("primary_service", event.target.value)} />
          </label>
          <label>
            <span>Detected at <b aria-hidden="true">*</b></span>
            <input type="datetime-local" required value={values.detected_at} onChange={(event) => update("detected_at", event.target.value)} />
          </label>
          <label className={styles.wide}>
            <span>Summary</span>
            <textarea rows={3} value={values.summary} onChange={(event) => update("summary", event.target.value)} />
          </label>
          <label>
            <span>Mitigated at</span>
            <input type="datetime-local" value={values.mitigated_at} onChange={(event) => update("mitigated_at", event.target.value)} />
          </label>
          <label>
            <span>Resolved at</span>
            <input type="datetime-local" value={values.resolved_at} onChange={(event) => update("resolved_at", event.target.value)} />
          </label>
        </div>
        {localError && <p className={styles.error} role="alert">{localError}</p>}
        {errors.length > 0 && (
          <div className={styles.error} role="alert">
            <p>The server rejected the incident:</p>
            <ul>{errors.map((message, index) => <li key={`${index}-${message}`}>{message}</li>)}</ul>
          </div>
        )}
        <div className={styles.actions}>
          <button className={styles.submit} type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Creating…" : "Create incident"}
          </button>
        </div>
      </form>
    </section>
  );
}
