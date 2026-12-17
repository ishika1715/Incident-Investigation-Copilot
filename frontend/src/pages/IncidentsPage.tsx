import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { DEFAULT_INCIDENT_FILTERS, listIncidents, type Incident, type IncidentFilters } from "../api/incidents";
import { ApiError } from "../api/types";
import CreateIncidentForm from "../components/CreateIncidentForm";
import IncidentFiltersPanel from "../components/IncidentFilters";
import IncidentTable from "../components/IncidentTable";
import styles from "./IncidentsPage.module.css";

const PAGE_SIZE = 20;

export default function IncidentsPage() {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<IncidentFilters>(DEFAULT_INCIDENT_FILTERS);
  const [page, setPage] = useState(1);
  const [searchText, setSearchText] = useState("");
  const [createdReference, setCreatedReference] = useState<string | null>(null);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);

  useEffect(() => {
    if (filters.q === searchText) return;
    const timeout = window.setTimeout(() => {
      setFilters((current) => current.q === searchText ? current : { ...current, q: searchText });
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timeout);
  }, [filters.q, searchText]);

  const listParams = useMemo(() => ({ ...filters, page, page_size: PAGE_SIZE }), [filters, page]);
  const incidentsQuery = useQuery({
    queryKey: ["incidents", listParams],
    queryFn: () => listIncidents(listParams),
    staleTime: 30_000,
  });

  useEffect(() => {
    if (incidentsQuery.data) setHasLoadedOnce(true);
  }, [incidentsQuery.data]);

  function changeFilters(next: IncidentFilters) {
    if (next.q !== searchText) {
      setSearchText(next.q);
      setCreatedReference(null);
      return;
    }
    setFilters((current) => ({ ...next, q: current.q }));
    setPage(1);
    setCreatedReference(null);
  }

  function clearFilters() {
    setFilters(DEFAULT_INCIDENT_FILTERS);
    setSearchText("");
    setPage(1);
    setCreatedReference(null);
  }

  async function handleCreated(incident: Incident) {
    setCreatedReference(incident.reference);
    setFilters(DEFAULT_INCIDENT_FILTERS);
    setSearchText("");
    setPage(1);
    await queryClient.invalidateQueries({ queryKey: ["incidents"] });
  }

  const response = incidentsQuery.data;
  const waitingToSearch = filters.q !== searchText;
  const visibleResponse = waitingToSearch || incidentsQuery.isPending ? undefined : response;
  const pageCount = visibleResponse?.pages ?? 0;
  const hasListError = !waitingToSearch && incidentsQuery.isError;
  const errorMessage = incidentsQuery.error instanceof ApiError
    ? incidentsQuery.error.message
    : "Incidents could not be loaded. Try again.";

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div>
          <p className={styles.eyebrow}>Incident management</p>
          <h1>Incidents</h1>
          <p className={styles.description}>Search and manage incidents recorded by the investigation API.</p>
        </div>
        <a className={styles.createLink} href="#create-incident">Create incident</a>
      </header>

      {createdReference && (
        <p className={styles.success} role="status">
          Incident <strong>{createdReference}</strong> was created. The form has been reset and the list refreshed.
        </p>
      )}

      <IncidentFiltersPanel
        filters={{ ...filters, q: searchText }}
        onChange={changeFilters}
        onClear={clearFilters}
      />

      <section className={styles.results} aria-labelledby="incident-results-heading">
        <div className={styles.resultsHeader}>
          <div>
            <h2 id="incident-results-heading">Incident records</h2>
            {visibleResponse && <p>{visibleResponse.total} {visibleResponse.total === 1 ? "incident" : "incidents"} found</p>}
          </div>
          {waitingToSearch ? (
            <span className={styles.waiting} role="status">Waiting to search…</span>
          ) : incidentsQuery.isFetching && hasLoadedOnce ? (
            <span className={styles.fetching} role="status">Updating results…</span>
          ) : null}
        </div>

        {!waitingToSearch && incidentsQuery.isPending && <div className={styles.state} role="status">Loading incidents…</div>}
        {hasListError && (
          <div className={styles.errorState} role="alert">
            <p>{errorMessage}</p>
            <button type="button" onClick={() => void incidentsQuery.refetch()}>Try again</button>
          </div>
        )}
        {!incidentsQuery.isPending && !waitingToSearch && !hasListError && visibleResponse?.items.length === 0 && (
          <div className={styles.state}>
            <h3>No incidents found</h3>
            <p>Adjust the filters or create an incident to begin.</p>
          </div>
        )}
        {!incidentsQuery.isPending && !waitingToSearch && !hasListError && !!visibleResponse?.items.length && (
          <IncidentTable incidents={visibleResponse.items} />
        )}

        {visibleResponse && visibleResponse.pages > 1 && (
          <nav className={styles.pagination} aria-label="Incident pages">
            <span>Page {page} of {pageCount}</span>
            <div>
              <button type="button" disabled={page <= 1 || incidentsQuery.isFetching} onClick={() => setPage((value) => Math.max(1, value - 1))}>Previous</button>
              <button type="button" disabled={page >= pageCount || incidentsQuery.isFetching} onClick={() => setPage((value) => Math.min(pageCount, value + 1))}>Next</button>
            </div>
          </nav>
        )}
      </section>

      <div id="create-incident">
        <CreateIncidentForm onCreated={(incident) => void handleCreated(incident)} />
      </div>
    </div>
  );
}
