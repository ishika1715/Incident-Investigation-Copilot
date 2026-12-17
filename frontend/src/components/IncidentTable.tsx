import type { Incident } from "../api/incidents";
import { Link } from "react-router";
import styles from "./IncidentTable.module.css";

interface Props {
  incidents: Incident[];
}

export default function IncidentTable({ incidents }: Props) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Incident</th>
            <th scope="col">Severity</th>
            <th scope="col">Status</th>
            <th scope="col">Primary service</th>
            <th scope="col">Detected</th>
            <th scope="col">Evidence</th>
          </tr>
        </thead>
        <tbody>
          {incidents.map((incident) => (
            <tr key={incident.id}>
              <td>
                <Link className={styles.referenceLink} to={`/incidents/${incident.id}`}>
                  {incident.reference}
                </Link>
                <span className={styles.title}>{incident.title}</span>
                {incident.summary && <span className={styles.summary}>{incident.summary}</span>}
              </td>
              <td><span className={`${styles.severity} ${styles[incident.severity]}`}>{incident.severity.toUpperCase()}</span></td>
              <td><span className={styles.status}>{incident.status.replaceAll("_", " ")}</span></td>
              <td>{incident.primary_service_name ?? <span className={styles.muted}>—</span>}</td>
              <td><time dateTime={incident.detected_at}>{new Date(incident.detected_at).toLocaleString()}</time></td>
              <td>{incident.evidence_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
