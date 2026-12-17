import { useQuery } from "@tanstack/react-query";

import { getHealth } from "../api/health";
import { ApiError } from "../api/types";
import styles from "./BackendHealth.module.css";

export default function BackendHealth() {
  const health = useQuery({
    queryKey: ["backend-health"],
    queryFn: getHealth,
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });

  if (health.isPending) {
    return <section className={styles.card} aria-live="polite"><p className={styles.pending}>Checking backend connection…</p></section>;
  }

  if (health.isError) {
    const invalid = health.error instanceof ApiError && health.error.kind === "invalid_response";
    return (
      <section className={styles.card} aria-live="polite">
        <div className={styles.headingRow}>
          <h2 className={styles.title}>Backend status</h2>
          <span className={`${styles.badge} ${styles.unreachable}`}>
            <span className={styles.statusDot} />
            {invalid ? "Unexpected response" : "Unreachable"}
          </span>
        </div>
        <p className={styles.description}>
          {invalid
            ? "The health endpoint returned a response that does not match its documented contract."
            : "The health endpoint could not be reached. Check that the FastAPI server is running."}
        </p>
        <button className={styles.retryButton} type="button" onClick={() => void health.refetch()}>
          Try again
        </button>
      </section>
    );
  }

  const degraded = health.data.status === "degraded";
  return (
    <section className={styles.card} aria-live="polite">
      <div className={styles.headingRow}>
        <div>
          <p className={styles.eyebrow}>Live connection</p>
          <h2 className={styles.title}>{health.data.app_name}</h2>
        </div>
        <span className={`${styles.badge} ${degraded ? styles.degraded : styles.healthy}`}>
          <span className={styles.statusDot} />
          {degraded ? "Degraded" : "Healthy"}
        </span>
      </div>
      <p className={styles.description}>
        {degraded
          ? "The API is responding, but its database is unavailable."
          : "The API and database are responding."}
      </p>
      <dl className={styles.details}>
        <div><dt>Database</dt><dd>{degraded ? "Unavailable" : "Connected"}</dd></div>
        <div><dt>API version</dt><dd>{health.data.version}</dd></div>
        <div><dt>Environment</dt><dd>{health.data.environment}</dd></div>
        <div><dt>Last checked</dt><dd>{new Date(health.data.timestamp).toLocaleTimeString()}</dd></div>
      </dl>
    </section>
  );
}
