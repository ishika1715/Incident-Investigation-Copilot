import type { IncidentFilters as Filters, IncidentSeverity, IncidentStatus } from "../api/incidents";
import styles from "./IncidentFilters.module.css";

const statuses: IncidentStatus[] = ["open", "investigating", "mitigated", "resolved", "closed"];
const severities: IncidentSeverity[] = ["sev1", "sev2", "sev3", "sev4"];

function toggle<T extends string>(values: T[], value: T): T[] {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
}

export function localDateTimeInputValue(iso: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function asUtcIso(value: string): string {
  return value ? new Date(value).toISOString() : "";
}

interface Props {
  filters: Filters;
  onChange: (filters: Filters) => void;
  onClear: () => void;
}

export default function IncidentFilters({ filters, onChange, onClear }: Props) {
  return (
    <section className={styles.panel} aria-labelledby="incident-filters-heading">
      <div className={styles.panelHeader}>
        <h2 id="incident-filters-heading">Search and filter</h2>
        <button className={styles.clearButton} type="button" onClick={onClear}>Clear filters</button>
      </div>
      <div className={styles.fields}>
        <label className={styles.searchField}>
          <span>Search incidents</span>
          <input
            type="search"
            maxLength={200}
            value={filters.q}
            placeholder="Title, summary, or reference"
            onChange={(event) => onChange({ ...filters, q: event.target.value })}
          />
        </label>
        <label>
          <span>Primary service</span>
          <input
            maxLength={100}
            value={filters.service}
            placeholder="Any service"
            onChange={(event) => onChange({ ...filters, service: event.target.value })}
          />
        </label>
        <label>
          <span>Detected from</span>
          <input
            type="datetime-local"
            value={localDateTimeInputValue(filters.detected_from)}
            onChange={(event) => onChange({ ...filters, detected_from: asUtcIso(event.target.value) })}
          />
        </label>
        <label>
          <span>Detected to</span>
          <input
            type="datetime-local"
            value={localDateTimeInputValue(filters.detected_to)}
            onChange={(event) => onChange({ ...filters, detected_to: asUtcIso(event.target.value) })}
          />
        </label>
        <fieldset>
          <legend>Status</legend>
          <div className={styles.checks}>
            {statuses.map((status) => (
              <label key={status} className={styles.check}>
                <input
                  type="checkbox"
                  checked={filters.status.includes(status)}
                  onChange={() => onChange({ ...filters, status: toggle(filters.status, status) })}
                />
                <span>{status.replaceAll("_", " ")}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend>Severity</legend>
          <div className={styles.checks}>
            {severities.map((severity) => (
              <label key={severity} className={styles.check}>
                <input
                  type="checkbox"
                  checked={filters.severity.includes(severity)}
                  onChange={() => onChange({ ...filters, severity: toggle(filters.severity, severity) })}
                />
                <span>{severity.toUpperCase()}</span>
              </label>
            ))}
          </div>
        </fieldset>
      </div>
    </section>
  );
}
