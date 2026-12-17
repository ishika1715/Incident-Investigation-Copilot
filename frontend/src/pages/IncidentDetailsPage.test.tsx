import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";

import IncidentDetailsPage from "./IncidentDetailsPage";

function incident(overrides: Record<string, unknown> = {}) {
  return {
    id: 42,
    reference: "INC-0042",
    title: "Payment processing delays",
    summary: "Elevated latency reported at checkout.",
    severity: "sev1",
    status: "investigating",
    primary_service_id: 3,
    primary_service_name: "payments-api",
    detected_at: "2026-12-01T12:00:00Z",
    mitigated_at: "2026-12-01T12:30:00Z",
    resolved_at: null,
    evidence_count: 12,
    created_at: "2026-12-01T12:01:00Z",
    updated_at: "2026-12-01T12:30:00Z",
    ...overrides,
  };
}

function latestAnalysis() {
  return {
    id: 6,
    incident_id: 42,
    engine_version: "1.2.0",
    evidence_digest: "a".repeat(64),
    result_digest: "b".repeat(64),
    event_count: 12,
    outcome: "hypotheses_ranked",
    created_at: "2026-12-01T12:30:00Z",
    result: {
      engine_version: "1.2.0",
      evidence_digest: "a".repeat(64),
      event_count: 12,
      incident: {
        id: 42, reference: "INC-0042", title: "Payment processing delays", severity: "sev1",
        detected_at: "2026-12-01T12:00:00Z", primary_service: "payments-api", onset_at: null,
        onset_window_start: "2026-12-01T10:00:00Z",
      },
      outcome: "hypotheses_ranked",
      summary: "Analysis summary",
      caveats: [],
      observations: [],
      correlations: [],
      call_edges: [],
      hypotheses: [],
      insufficient_evidence: null,
      inconclusive: null,
      missing_information: [],
      suggested_checks: [],
      timeline: {},
    },
  };
}

function emptyTimeline() {
  return {
    incident_id: 42,
    reference: "INC-0042",
    title: "Payment processing delays",
    detected_at: "2026-12-01T12:00:00Z",
    total_events: 0,
    returned_events: 0,
    truncated: false,
    first_event_at: null,
    last_event_at: null,
    services: [],
    severity_counts: { debug: 0, info: 0, warning: 0, error: 0, critical: 0 },
    event_type_counts: { log: 0, metric: 0, alert: 0, deployment: 0, config_change: 0, ticket: 0, other: 0 },
    entries: [],
  };
}

function report(version: number) {
  return {
    id: 100 + version,
    incident_id: 42,
    version,
    status: version === 1 ? "final" : "draft",
    title: `Investigation report v${version}`,
    summary: `Persisted report content for version ${version}.`,
    root_cause: null,
    content_markdown: `# Report ${version}`,
    generated_at: `2026-12-0${version}T12:00:00Z`,
    finalized_at: null,
    analysis_run_id: version + 10,
    structured_content: { outcome: "hypotheses_ranked", summary: `Analysis result for report ${version}.` },
    created_at: `2026-12-0${version}T12:00:00Z`,
    updated_at: `2026-12-0${version}T12:00:00Z`,
  };
}

function reportSummary(version: number) {
  const { id, incident_id, status, title, summary, analysis_run_id, generated_at } = report(version);
  return { id, incident_id, version, status, title, summary, analysis_run_id, generated_at };
}

function pageResponse(url: string, incidentData = incident()) {
  if (url === "/api/v1/incidents/42") return new Response(JSON.stringify(incidentData), { status: 200 });
  if (url === "/api/v1/incidents/42/reports") return new Response("[]", { status: 200 });
  if (url === "/api/v1/incidents/42/analysis") return new Response(JSON.stringify({ detail: "no analysis has been run" }), { status: 404 });
  if (url.includes("/timeline")) return new Response(JSON.stringify(emptyTimeline()), { status: 200 });
  return new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50, pages: 0 }), { status: 200 });
}

function renderDetails(path = "/incidents/42") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/incidents/:incidentId" element={<IncidentDetailsPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("incident details page", () => {
  it("loads and displays the incident fields returned by the API", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(pageResponse(url)));
    vi.stubGlobal("fetch", fetchMock);
    renderDetails();

    expect(screen.getByRole("status")).toHaveTextContent("Loading incident");
    expect(await screen.findByRole("heading", { name: "Payment processing delays" })).toBeInTheDocument();
    expect(screen.getByText("INC-0042")).toBeInTheDocument();
    expect(screen.getByText("payments-api")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("SEV1")).toBeInTheDocument();
    expect(screen.getByText("investigating")).toBeInTheDocument();
    expect(screen.getByText("Mitigated")).toBeInTheDocument();
    expect(screen.queryByText("Resolved")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42", expect.any(Object));
    expect(await screen.findByRole("heading", { name: "Reports" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports", expect.any(Object));
    const dashboard = screen.getByRole("heading", { name: "Investigation" }).closest("section")!;
    const reports = screen.getByRole("heading", { name: "Reports" }).closest("section")!;
    const evidence = screen.getByRole("heading", { name: "Evidence" }).closest("section")!;
    expect(dashboard.compareDocumentPosition(reports) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(reports.compareDocumentPosition(evidence) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("link", { name: /back to incidents/i })).toHaveAttribute("href", "/incidents");
  });

  it("passes the refreshed evidence count to the dashboard so a page load can identify newer evidence", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/incidents/42") return new Response(JSON.stringify(incident({ evidence_count: 13 })), { status: 200 });
      if (url === "/api/v1/incidents/42/analysis") return new Response(JSON.stringify(latestAnalysis()), { status: 200 });
      if (url === "/api/v1/incidents/42/reports") return new Response("[]", { status: 200 });
      if (url.includes("/timeline")) return new Response(JSON.stringify(emptyTimeline()), { status: 200 });
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetails();

    expect(await screen.findByText("New evidence has been imported since this analysis. Rerun analysis to include the latest evidence.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42", expect.any(Object));
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/analysis", expect.any(Object));
  });

  it("navigates from a dashboard evidence reference to the matching incident event row", async () => {
    const analysisPayload = JSON.parse(JSON.stringify(latestAnalysis())) as { result: { hypotheses: unknown[] } };
    analysisPayload.result.hypotheses = [{
      rank: 1,
      key: "dependency_timeout:payments-db",
      rule_id: "dependency_timeout",
      title: "Database dependency timeout",
      statement: "Database timeouts may explain the failures.",
      subject: "payments-db",
      status: "proposed",
      score: 65,
      confidence: 0.65,
      support_points: 65,
      contradiction_points: 0,
      correlational_points: 0,
      corroborating_points: 0,
      correlation_only: false,
      notes: [],
      factors: [{ code: "timeout_signal", points: 40, basis: "message", relation: "supports", explanation: "Timeout recorded.", event_ids: [31] }],
      evidence_links: [{ event_id: 31, relation: "supports", weight: 1, rationale: "Timeout recorded." }],
      supporting_event_ids: [31],
      contradicting_event_ids: [],
      suggested_checks: [],
      related_hypotheses: [],
    }];
    const targetEvent = {
      id: 31,
      incident_id: 42,
      occurred_at: "2026-12-01T12:10:00Z",
      source_type: "log",
      level: "error",
      service_id: 3,
      service_name: "payments-db",
      message: "Target database timeout record",
      correlation_id: null,
      external_id: null,
      attributes: null,
      provenance: { import_id: 9, filename: "payments.json", record: 5, original_timestamp: null, original_severity: null, original_event_type: null },
      created_at: "2026-12-01T12:11:00Z",
    };
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/incidents/42/analysis") return Promise.resolve(new Response(JSON.stringify(analysisPayload), { status: 200 }));
      if (url.startsWith("/api/v1/incidents/42/events?")) {
        return Promise.resolve(new Response(JSON.stringify({ items: [targetEvent], total: 1, page: 1, page_size: 50, pages: 1 }), { status: 200 }));
      }
      return Promise.resolve(pageResponse(url));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetails();

    await user.click((await screen.findAllByRole("button", { name: "View event 31 in event records" }))[0]);

    const rowText = await screen.findByText("Target database timeout record");
    expect(screen.getByRole("tab", { name: "Event records" })).toHaveAttribute("aria-selected", "true");
    expect(rowText.closest("tr")).toHaveAttribute("aria-current", "location");
    expect(rowText.closest("tr")).toHaveAttribute("id", "incident-42-event-31");
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/events?page=1&page_size=50&order=asc", expect.any(Object));
  });

  it("shows explicit not-found state for HTTP 404", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Incident not found" }), { status: 404 })));
    renderDetails("/incidents/404");
    expect(await screen.findByRole("heading", { name: "Incident not found" })).toBeInTheDocument();
  });

  it("does not request invalid incident IDs", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderDetails("/incidents/not-a-number");
    expect(screen.getByRole("heading", { name: "Invalid incident ID" })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("omits unavailable timestamps and clearly handles nullable summary and service", async () => {
    vi.stubGlobal("fetch", vi.fn().mockImplementation((url: string) => Promise.resolve(pageResponse(url, incident({
      summary: null, primary_service_name: null, mitigated_at: null, resolved_at: null,
    })))));
    renderDetails();

    expect(await screen.findByText("No summary was provided.")).toBeInTheDocument();
    expect(screen.getByText("Not assigned")).toBeInTheDocument();
    expect(screen.queryByText("Mitigated")).not.toBeInTheDocument();
    expect(screen.queryByText("Resolved")).not.toBeInTheDocument();
  });

  it("shows a recoverable error state for non-404 API errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Service unavailable" }), { status: 503 })));
    renderDetails();
    expect(await screen.findByRole("heading", { name: "Incident could not be loaded" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("refreshes and selects the new report after evidence import and analysis while preserving older content", async () => {
    let evidenceImported = false;
    let analysisSubmitted = false;
    let reportVersions = [1];
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url === "/api/v1/incidents/42") return Promise.resolve(pageResponse(url, incident({ evidence_count: evidenceImported ? 13 : 12 })));
      if (url.includes("/imports?") && init?.method === "POST") {
        evidenceImported = true;
        return Promise.resolve(new Response(JSON.stringify({
          evidence_import: {
            id: 31, incident_id: 42, filename: "new-evidence.json", file_format: "json",
            content_sha256: "c".repeat(64), size_bytes: 2, timezone_hint: null, total_records: 1,
            imported_count: 1, duplicate_count: 0, created_at: "2026-12-02T12:00:00Z",
          },
          duplicates: [], duplicates_truncated: false, out_of_order_records: 0,
          earliest_event_at: "2026-12-02T12:00:00Z", latest_event_at: "2026-12-02T12:00:00Z",
          identical_file_previously_imported: false,
        }), { status: 201 }));
      }
      if (url.endsWith("/imports")) return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      if (url === "/api/v1/incidents/42/analysis" && init?.method === "POST") {
        analysisSubmitted = true;
        reportVersions = [1, 2];
        return Promise.resolve(new Response(JSON.stringify({
          ...latestAnalysis(), id: 7, event_count: 13, reused: false, report_version: 2,
        }), { status: 201 }));
      }
      if (url === "/api/v1/incidents/42/analysis") return Promise.resolve(new Response(JSON.stringify(latestAnalysis()), { status: 200 }));
      if (url === "/api/v1/incidents/42/reports") {
        return Promise.resolve(new Response(JSON.stringify(reportVersions.map(reportSummary)), { status: 200 }));
      }
      const detail = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)$/);
      if (detail) return Promise.resolve(new Response(JSON.stringify(report(Number(detail[1]))), { status: 200 }));
      if (url.includes("/timeline")) return Promise.resolve(new Response(JSON.stringify(emptyTimeline()), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50, pages: 0 }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetails();

    const initialReport = await screen.findByRole("article", { name: "Investigation report v1" });
    expect(within(initialReport).getByText("Persisted report content for version 1.")).toBeInTheDocument();
    expect(screen.queryByText(/New evidence has been imported since this analysis/)).not.toBeInTheDocument();
    await user.upload(screen.getByLabelText("Evidence file"), new File(["[]"], "new-evidence.json", { type: "application/json" }));
    await user.click(screen.getByRole("button", { name: "Import evidence" }));
    expect(await screen.findByRole("status", { name: "Import result" })).toBeInTheDocument();
    expect(await screen.findByText(/New evidence has been imported since this analysis/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Rerun analysis" }));

    expect(await screen.findByText("New analysis created. Report version 2.")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Investigation report v2" })).toBeInTheDocument();
    expect(within(screen.getByRole("article", { name: "Investigation report v2" }))
      .getByText("Persisted report content for version 2.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports/2", expect.any(Object));
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/v1/incidents/42/reports")).toHaveLength(3);

    await user.click(screen.getByRole("button", { name: /select report version 1/i }));
    expect(await screen.findByRole("heading", { name: "Investigation report v1" })).toBeInTheDocument();
    expect(within(screen.getByRole("article", { name: "Investigation report v1" }))
      .getByText("Persisted report content for version 1.")).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: "Investigation report v2" })).not.toBeInTheDocument();
    expect(analysisSubmitted).toBe(true);
  });

  it("selects the existing report for reused analysis without duplicating history", async () => {
    const versions = [1, 2];
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url === "/api/v1/incidents/42") return Promise.resolve(pageResponse(url));
      if (url === "/api/v1/incidents/42/analysis" && init?.method === "POST") {
        return Promise.resolve(new Response(JSON.stringify({ ...latestAnalysis(), reused: true, report_version: 1 }), { status: 200 }));
      }
      if (url === "/api/v1/incidents/42/analysis") return Promise.resolve(new Response(JSON.stringify(latestAnalysis()), { status: 200 }));
      if (url === "/api/v1/incidents/42/reports") return Promise.resolve(new Response(JSON.stringify(versions.map(reportSummary)), { status: 200 }));
      const detail = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)$/);
      if (detail) return Promise.resolve(new Response(JSON.stringify(report(Number(detail[1]))), { status: 200 }));
      if (url.includes("/timeline")) return Promise.resolve(new Response(JSON.stringify(emptyTimeline()), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50, pages: 0 }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetails();
    expect(await screen.findByRole("article", { name: "Investigation report v2" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rerun analysis" }));
    expect(await screen.findByText("Existing analysis reused. Report version 1.")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Investigation report v1" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Report versions, newest first" }).querySelectorAll("li")).toHaveLength(2);
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/v1/incidents/42/reports")).toHaveLength(2);
    expect(screen.queryByText(/New analysis created/)).not.toBeInTheDocument();
  });

  it("preserves deliberate historical selection when analysis returns no report version", async () => {
    let reports = [1, 2];
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url === "/api/v1/incidents/42") return Promise.resolve(pageResponse(url));
      if (url === "/api/v1/incidents/42/analysis" && init?.method === "POST") {
        reports = [1, 2, 3];
        return Promise.resolve(new Response(JSON.stringify({ ...latestAnalysis(), reused: false, report_version: null }), { status: 201 }));
      }
      if (url === "/api/v1/incidents/42/analysis") return Promise.resolve(new Response(JSON.stringify(latestAnalysis()), { status: 200 }));
      if (url === "/api/v1/incidents/42/reports") return Promise.resolve(new Response(JSON.stringify(reports.map(reportSummary)), { status: 200 }));
      const detail = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)$/);
      if (detail) return Promise.resolve(new Response(JSON.stringify(report(Number(detail[1]))), { status: 200 }));
      if (url.includes("/timeline")) return Promise.resolve(new Response(JSON.stringify(emptyTimeline()), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50, pages: 0 }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetails();
    expect(await screen.findByRole("article", { name: "Investigation report v2" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /select report version 1/i }));
    const historicalReport = await screen.findByRole("article", { name: "Investigation report v1" });
    expect(within(historicalReport).getByText("Persisted report content for version 1.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rerun analysis" }));
    expect(await screen.findByText("New analysis created.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /select report version 1/i })).toHaveAttribute("aria-pressed", "true");
    expect(within(screen.getByRole("article", { name: "Investigation report v1" }))
      .getByText("Persisted report content for version 1.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /select report version 3/i })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Investigation report v3" })).not.toBeInTheDocument();
  });

  it("follows the newest report after refresh when selection was automatic and no version is returned", async () => {
    let reports = [1, 2];
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url === "/api/v1/incidents/42") return Promise.resolve(pageResponse(url));
      if (url === "/api/v1/incidents/42/analysis" && init?.method === "POST") {
        reports = [1, 2, 3];
        return Promise.resolve(new Response(JSON.stringify({ ...latestAnalysis(), reused: false, report_version: null }), { status: 201 }));
      }
      if (url === "/api/v1/incidents/42/analysis") return Promise.resolve(new Response(JSON.stringify(latestAnalysis()), { status: 200 }));
      if (url === "/api/v1/incidents/42/reports") return Promise.resolve(new Response(JSON.stringify(reports.map(reportSummary)), { status: 200 }));
      const detail = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)$/);
      if (detail) return Promise.resolve(new Response(JSON.stringify(report(Number(detail[1]))), { status: 200 }));
      if (url.includes("/timeline")) return Promise.resolve(new Response(JSON.stringify(emptyTimeline()), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50, pages: 0 }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetails();
    expect(await screen.findByRole("article", { name: "Investigation report v2" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rerun analysis" }));
    expect(await screen.findByText("New analysis created.")).toBeInTheDocument();
    expect(await screen.findByRole("article", { name: "Investigation report v3" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /select report version 3/i })).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps report selection and history intact when analysis fails", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url === "/api/v1/incidents/42") return Promise.resolve(pageResponse(url));
      if (url === "/api/v1/incidents/42/analysis" && init?.method === "POST") {
        return Promise.resolve(new Response(JSON.stringify({ detail: "Analysis unavailable" }), { status: 503 }));
      }
      if (url === "/api/v1/incidents/42/analysis") return Promise.resolve(new Response(JSON.stringify(latestAnalysis()), { status: 200 }));
      if (url === "/api/v1/incidents/42/reports") return Promise.resolve(new Response(JSON.stringify([1, 2].map(reportSummary)), { status: 200 }));
      const detail = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)$/);
      if (detail) return Promise.resolve(new Response(JSON.stringify(report(Number(detail[1]))), { status: 200 }));
      if (url.includes("/timeline")) return Promise.resolve(new Response(JSON.stringify(emptyTimeline()), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50, pages: 0 }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetails();
    expect(await screen.findByRole("article", { name: "Investigation report v2" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /select report version 1/i }));
    const historicalReport = await screen.findByRole("article", { name: "Investigation report v1" });
    expect(within(historicalReport).getByText("Persisted report content for version 1.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rerun analysis" }));
    expect(await screen.findByRole("heading", { name: "Analysis could not be completed" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /select report version 1/i })).toHaveAttribute("aria-pressed", "true");
    expect(within(screen.getByRole("article", { name: "Investigation report v1" }))
      .getByText("Persisted report content for version 1.")).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/v1/incidents/42/reports")).toHaveLength(1);
  });
});
