import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import IncidentReports from "./IncidentReports";

function structured(overrides: Record<string, unknown> = {}) {
  return {
    engine_version: "1.2.0",
    evidence_digest: "a".repeat(64),
    event_count: 2,
    incident: {
      id: 42, reference: "INC-0042", title: "Payment processing delays", severity: "sev1",
      detected_at: "2026-12-01T12:00:00Z", primary_service: "payments-api", onset_at: "2026-12-01T11:55:00Z",
    },
    outcome: "hypotheses_ranked",
    summary: "A stored analysis summary.",
    caveats: ["Hypotheses require engineer verification."],
    observations: [{ id: "obs-001", kind: "service_problems", statement: "payments-api logged two errors.", event_ids: [17, 18] }],
    correlations: [{
      id: "trace:req-abc", kind: "trace", basis: ["explicit_id"], event_ids: [17, 18],
      services: ["payments-api", "checkout"], start: "2026-12-01T11:58:00Z", end: "2026-12-01T11:59:00Z",
      description: "Request req-abc links two events.", caveat: null,
    }],
    call_edges: [{ caller: "checkout", callee: "payments-api", basis: "trace_order", event_ids: [17, 18] }],
    hypotheses: [{
      rank: 1, key: "dependency_timeout:db", rule_id: "dependency_timeout", title: "Database timeout",
      statement: "The database may be unavailable.", subject: "payments-db", status: "supported", score: 72,
      confidence: 0.72, support_points: 80, contradiction_points: 8, correlational_points: 20,
      corroborating_points: 60, correlation_only: false, notes: ["Verify database telemetry."],
      factors: [{ code: "timeouts_name_dependency", points: 20, basis: "explicit_link", relation: "supports",
        explanation: "Timeout records name the database.", event_ids: [17] }],
      evidence_links: [{ event_id: 17, relation: "supports", weight: 1, rationale: "Names payments-db." }],
      supporting_event_ids: [17], contradicting_event_ids: [18],
      suggested_checks: ["Review database saturation."], related_hypotheses: ["deployment_regression:api"],
    }],
    insufficient_evidence: null,
    inconclusive: null,
    missing_information: ["Database metrics before detection."],
    suggested_checks: ["Compare database error rates."],
    timeline: { total_events: 205, truncated: true, entries: [{
      event_id: 17, occurred_at: "2026-12-01T11:58:00Z", offset_seconds: -120,
      marker: "problem", service: "payments-api", event_type: "log", severity: "error",
      message: "Timeout acquiring connection", correlation_id: "req-abc",
    }] },
    ...overrides,
  };
}

function reportDetail(version: number, overrides: Record<string, unknown> = {}) {
  return {
    id: 100 + version, incident_id: 42, version, status: version === 1 ? "final" : "draft",
    title: `Investigation report v${version}`, summary: `Stored summary v${version}`, root_cause: null,
    content_markdown: `# Report version ${version}`, generated_at: `2026-12-0${version}T12:00:00Z`,
    finalized_at: null, analysis_run_id: 10 + version, structured_content: structured(),
    created_at: `2026-12-0${version}T12:00:00Z`, updated_at: `2026-12-0${version}T12:00:00Z`,
    ...overrides,
  };
}

function summaryOf(detail: ReturnType<typeof reportDetail>) {
  const { id, incident_id, version, status, title, summary, analysis_run_id, generated_at } = detail;
  return { id, incident_id, version, status, title, summary, analysis_run_id, generated_at };
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function reportsFetchMock(
  versions: number[],
  options: { detail?: (version: number) => Response | Promise<Response>; markdown?: (version: number) => Response | Promise<Response> } = {},
) {
  const details = new Map(versions.map((version) => [version, reportDetail(version)]));
  return vi.fn().mockImplementation((url: string) => {
    if (url === "/api/v1/incidents/42/reports") return Promise.resolve(jsonResponse(versions.map((version) => summaryOf(details.get(version)!))));
    const markdownMatch = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)\/markdown$/);
    if (markdownMatch) {
      const version = Number(markdownMatch[1]);
      return Promise.resolve(options.markdown ? options.markdown(version) : new Response(`# Markdown v${version}`, { status: 200 }));
    }
    const detailMatch = url.match(/^\/api\/v1\/incidents\/42\/reports\/(\d+)$/);
    if (detailMatch) {
      const version = Number(detailMatch[1]);
      if (options.detail) return Promise.resolve(options.detail(version));
      const detail = details.get(version);
      return Promise.resolve(detail ? jsonResponse(detail) : jsonResponse({ detail: "Report not found" }, 404));
    }
    return Promise.resolve(jsonResponse({ detail: "Not found" }, 404));
  });
}

function renderReports(incidentId = 42, queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, gcTime: 0 } },
})) {
  const view = render(<QueryClientProvider client={queryClient}><IncidentReports incidentId={incidentId} /></QueryClientProvider>);
  return { ...view, queryClient };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("incident reports history and viewer", () => {
  it("requests history for the incident and shows loading", async () => {
    let resolveResponse!: (response: Response) => void;
    const fetchMock = vi.fn().mockReturnValue(new Promise<Response>((resolve) => { resolveResponse = resolve; }));
    vi.stubGlobal("fetch", fetchMock);
    renderReports();
    expect(screen.getByRole("status")).toHaveTextContent("Loading report history");
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports", expect.any(Object));
    await act(async () => resolveResponse(jsonResponse([])));
    expect(await screen.findByText("No reports have been generated for this incident.")).toBeInTheDocument();
  });

  it("orders ascending API history newest-first and selects the newest persisted version", async () => {
    const fetchMock = reportsFetchMock([1, 2, 3]);
    vi.stubGlobal("fetch", fetchMock);
    renderReports();
    const newest = await screen.findByRole("button", { name: /select report version 3/i });
    await waitFor(() => expect(newest).toHaveAttribute("aria-pressed", "true"));
    const buttons = screen.getByRole("list", { name: "Report versions, newest first" }).querySelectorAll("button");
    expect(Array.from(buttons).map((button) => button.getAttribute("aria-label"))).toEqual([
      expect.stringContaining("version 3"), expect.stringContaining("version 2"), expect.stringContaining("version 1"),
    ]);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports/3", expect.any(Object));
    expect(await screen.findByRole("heading", { name: "Investigation report v3" })).toBeInTheDocument();
  });

  it("shows a detail loading state and never leaves the previous version document visible", async () => {
    let resolveOlder!: (response: Response) => void;
    const fetchMock = reportsFetchMock([1, 2], {
      detail: (version) => version === 1
        ? new Promise<Response>((resolve) => { resolveOlder = resolve; })
        : jsonResponse(reportDetail(2, { summary: "Version two only.", structured_content: structured() })),
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderReports();
    expect(await screen.findByText("Version two only.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /select report version 1/i }));
    expect(screen.getAllByRole("status").find((element) => element.textContent?.includes("Loading report version 1")))
      .toBeInTheDocument();
    expect(screen.queryByText("Version two only.")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports/1", expect.any(Object));
    await act(async () => resolveOlder(jsonResponse(reportDetail(1, { structured_content: structured({ summary: "Version one only." }) }))));
    expect(await screen.findByRole("heading", { name: "Investigation report v1" })).toBeInTheDocument();
  });

  it("handles detail 404 and retries other detail errors", async () => {
    const fetchMock = reportsFetchMock([1], {
      detail: vi.fn()
        .mockResolvedValueOnce(jsonResponse({ detail: "report version 1 not found" }, 404))
        .mockResolvedValueOnce(jsonResponse({ detail: "temporary failure" }, 503))
        .mockResolvedValueOnce(jsonResponse(reportDetail(1))),
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderReports();
    expect(await screen.findByText("Report version 1 could not be found.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry report" }));
    expect(await screen.findByText("Report version 1 could not be loaded.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry report" }));
    expect(await screen.findByRole("heading", { name: "Investigation report v1" })).toBeInTheDocument();
    expect(screen.getAllByText("Stored summary v1")).toHaveLength(2);
  });

  it("renders report metadata and the available structured report sections", async () => {
    vi.stubGlobal("fetch", reportsFetchMock([2]));
    renderReports();
    expect(await screen.findByRole("heading", { name: "Investigation report v2" })).toBeInTheDocument();
    expect(screen.getByText("Report ID").parentElement).toHaveTextContent("102");
    expect(screen.getByText("Analysis run").parentElement).toHaveTextContent("#12");
    expect(screen.getByText("INC-0042 · sev1 · payments-api")).toBeInTheDocument();
    expect(screen.getByText("hypotheses ranked")).toBeInTheDocument();
    expect(screen.getByText("1.2.0")).toBeInTheDocument();
    expect(screen.getByText("a".repeat(64))).toBeInTheDocument();
    expect(screen.getByText("Evidence-based observations")).toBeInTheDocument();
    expect(screen.getByText("payments-api logged two errors.")).toBeInTheDocument();
    expect(screen.getByText("Request req-abc links two events.")).toBeInTheDocument();
    expect(screen.getByText("trace order")).toBeInTheDocument();
    expect(screen.getByText("Inferred service relationships")).toBeInTheDocument();
    expect(screen.getByText("These relationships are inferred from evidence and do not prove causation.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Database timeout/ })).toBeInTheDocument();
    expect(screen.getByText("72/100")).toBeInTheDocument();
    expect(screen.getByText("0.72")).toBeInTheDocument();
    expect(screen.getByText("Contradiction points").parentElement).toHaveTextContent("8");
    expect(screen.getByText("Timeout records name the database.")).toBeInTheDocument();
    expect(screen.getByText("Names payments-db.")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Supporting evidence references" })).toHaveTextContent("Event #17");
    expect(screen.getAllByText("Recommendations for engineer review; these checks have not been executed.")).toHaveLength(2);
    expect(screen.getByText(/timeline is truncated/i)).toHaveTextContent("1 displayed entries from 205 total events");
    expect(screen.getByText("Timeout acquiring connection")).toBeInTheDocument();
  });

  it("renders inconclusive counts and reasons without treating them as hypotheses", async () => {
    const details = reportDetail(1, { structured_content: structured({
      outcome: "inconclusive", hypotheses: [],
      inconclusive: { problem_event_count: 4, error_event_count: 2, reasons: ["No hypothesis qualified."], top_messages: [] },
    }) });
    vi.stubGlobal("fetch", reportsFetchMock([1], { detail: () => jsonResponse(details) }));
    renderReports();
    expect(await screen.findByText("inconclusive")).toBeInTheDocument();
    expect(screen.getByText("Problem events").parentElement).toHaveTextContent("4");
    expect(screen.getByText("Error events").parentElement).toHaveTextContent("2");
    expect(screen.getByText("No hypothesis qualified.")).toBeInTheDocument();
  });

  it("renders insufficient-evidence reasons", async () => {
    const details = reportDetail(1, { structured_content: structured({
      outcome: "insufficient_evidence", hypotheses: [], insufficient_evidence: { reasons: ["No evidence was imported."] },
      inconclusive: null,
    }) });
    vi.stubGlobal("fetch", reportsFetchMock([1], { detail: () => jsonResponse(details) }));
    renderReports();
    expect(await screen.findByText("insufficient evidence")).toBeInTheDocument();
    expect(screen.getByText("No evidence was imported.")).toBeInTheDocument();
  });

  it("handles nullable report values and absent optional structured sections", async () => {
    const details = reportDetail(1, {
      summary: null, root_cause: null, analysis_run_id: null, finalized_at: null, structured_content: {
        outcome: "insufficient_evidence", summary: "Stored result remains readable.",
      },
    });
    vi.stubGlobal("fetch", reportsFetchMock([1], { detail: () => jsonResponse(details) }));
    renderReports();
    expect(await screen.findByText("Stored result remains readable.")).toBeInTheDocument();
    expect(screen.queryByText("Recorded root cause")).not.toBeInTheDocument();
    expect(screen.queryByText("Analysis run")).not.toBeInTheDocument();
    expect(screen.queryByText("Evidence-based observations")).not.toBeInTheDocument();
    expect(screen.queryByText("Evidence timeline")).not.toBeInTheDocument();
  });

  it("switches to the selected version's raw Markdown without interpreting HTML", async () => {
    const raw = "# Historical report\n\n<script>alert('x')</script>\n" + "very-long-line-".repeat(100);
    const fetchMock = reportsFetchMock([1, 2], { markdown: (version) => new Response(`Version ${version}\n${raw}`, { status: 200 }) });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderReports();
    await screen.findByRole("heading", { name: "Investigation report v2" });
    await user.click(screen.getByRole("button", { name: "Original Markdown" }));
    const markdown = await screen.findByLabelText("Original generated Markdown");
    expect(markdown).toHaveTextContent("Version 2");
    expect(markdown.querySelector("script")).toBeNull();
    expect(markdown.querySelector("img")).toBeNull();
    expect(markdown.textContent).toContain("<script>alert('x')</script>");
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports/2/markdown", expect.any(Object));
    expect(markdown.querySelector("pre")?.className).toMatch(/markdown/);
  });

  it("keeps report history and selected data isolated when the incident changes", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/incidents/42/reports") return Promise.resolve(jsonResponse([summaryOf(reportDetail(1))]));
      if (url === "/api/v1/incidents/43/reports") return Promise.resolve(jsonResponse([{
        ...summaryOf(reportDetail(4)), incident_id: 43, title: "INC-0043 report",
      }]));
      if (url === "/api/v1/incidents/42/reports/1") return Promise.resolve(jsonResponse(reportDetail(1)));
      if (url === "/api/v1/incidents/43/reports/4") return Promise.resolve(jsonResponse(reportDetail(4, {
        incident_id: 43, title: "INC-0043 report", structured_content: structured({ incident: { reference: "INC-0043" } }),
      })));
      return Promise.resolve(jsonResponse({ detail: "Not found" }, 404));
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const view = renderReports(42, queryClient);
    expect(await screen.findByText("Stored summary v1")).toBeInTheDocument();
    view.rerender(<QueryClientProvider client={queryClient}><IncidentReports incidentId={43} /></QueryClientProvider>);
    expect(await screen.findByRole("heading", { name: "INC-0043 report" })).toBeInTheDocument();
    expect(screen.queryByText("Stored summary v1")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/43/reports/4", expect.any(Object));
  });
});
