import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import InvestigationDashboard from "./InvestigationDashboard";

function analysis(overrides: Record<string, unknown> = {}) {
  return {
    id: 6,
    incident_id: 42,
    engine_version: "1.2.0",
    evidence_digest: "a".repeat(64),
    result_digest: "b".repeat(64),
    event_count: 12,
    outcome: "hypotheses_ranked",
    result: engineResult(),
    created_at: "2026-12-01T12:30:00Z",
    ...overrides,
  };
}

function engineResult(overrides: Record<string, unknown> = {}) {
  return {
    engine_version: "1.2.0",
    evidence_digest: "a".repeat(64),
    event_count: 12,
    incident: {
      id: 42,
      reference: "INC-0042",
      title: "Payment processing delays",
      severity: "sev1",
      detected_at: "2026-12-01T12:00:00Z",
      primary_service: "payments-api",
      onset_at: "2026-12-01T11:50:00Z",
      onset_window_start: "2026-12-01T10:00:00Z",
    },
    outcome: "hypotheses_ranked",
    summary: "INC-0042 analysis summary",
    caveats: ["Correlations do not establish causation."],
    observations: [
      { id: "obs-001", kind: "evidence_summary", statement: "12 events were imported for this incident.", event_ids: [] },
      { id: "obs-002", kind: "excluded_from_onset", statement: "2 older events were excluded from onset detection.", event_ids: [11, 12] },
    ],
    correlations: [
      { id: "trace:req-1", kind: "trace", basis: ["explicit_id"], event_ids: [21, 22], services: ["checkout-web", "payments-api"], start: "2026-12-01T11:49:00Z", end: "2026-12-01T11:50:00Z", description: "Request req-1 links 2 events across checkout-web, payments-api.", caveat: null },
      { id: "burst:payments-api:log:1", kind: "service_burst", basis: ["service_identity", "event_type", "temporal_proximity"], event_ids: [23, 24], services: [], start: null, end: null, description: "2 warning-or-higher log events from payments-api were grouped by time.", caveat: "Grouped by time only; co-occurrence does not show that one event caused another." },
      { id: "change:25", kind: "change_window", basis: ["service_identity", "temporal_proximity"], event_ids: [25, 26], services: ["payments-api"], start: "2026-12-01T11:45:00Z", end: "2026-12-01T11:55:00Z", description: "2 warning-or-higher events followed a change on payments-api.", caveat: null },
    ],
    call_edges: [
      { caller: "checkout-web", callee: "payments-api", basis: "trace_order", event_ids: [21, 22] },
      { caller: "payments-api", callee: "payments-db", basis: "message_mention", event_ids: [27] },
    ],
    hypotheses: [],
    insufficient_evidence: null,
    inconclusive: null,
    missing_information: ["Request/trace ids for affected requests."],
    suggested_checks: ["Compare payment-api errors before and after the change.", "Review database connection pool telemetry."],
    timeline: { total_events: 12, truncated: false, entries: [] },
    ...overrides,
  };
}

function hypothesis(overrides: Record<string, unknown> = {}) {
  return {
    rank: 1,
    key: "deployment_regression:payments-api",
    rule_id: "deployment_regression",
    title: "Deployment regression",
    statement: "The payments-api deployment may have increased errors.",
    subject: "payments-api",
    score: 68,
    confidence: 0.68,
    status: "proposed",
    support_points: 80,
    contradiction_points: 12,
    correlational_points: 20,
    corroborating_points: 60,
    correlation_only: false,
    notes: ["Correlational points capped at 20 (from 30)."],
    factors: [
      { code: "errors_after_deployment", points: 40, basis: "service_identity", relation: "supports", explanation: "Error events increased after the deployment.", event_ids: [31, 32] },
      { code: "healthy_dependency", points: -12, basis: "contradictory_evidence", relation: "contradicts", explanation: "The dependency remained healthy during the affected interval.", event_ids: [33] },
    ],
    evidence_links: [
      { event_id: 31, relation: "supports", weight: 1, rationale: "errors_after_deployment (+40): Error events increased after the deployment." },
      { event_id: 33, relation: "contradicts", weight: 0.48, rationale: "healthy_dependency (-12): The dependency remained healthy during the affected interval." },
    ],
    supporting_event_ids: [31],
    contradicting_event_ids: [33],
    suggested_checks: ["Compare error rates."],
    related_hypotheses: [],
    ...overrides,
  };
}

function renderDashboard(evidenceCount?: number | null, onEventReferenceClick?: (eventId: number) => void) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={queryClient}><InvestigationDashboard incidentId={42} evidenceCount={evidenceCount} onEventReferenceClick={onEventReferenceClick} /></QueryClientProvider>);
}

function jsonResponse(payload: unknown, status = 200) {
  return new Response(JSON.stringify(payload), { status });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Investigation Dashboard run lifecycle", () => {
  it("shows an initial loading state while requesting the latest run", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    renderDashboard();
    expect(screen.getByRole("status")).toHaveTextContent("Loading latest analysis");
  });

  it("treats the analysis-specific 404 as an empty state and still allows a run", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: "no analysis has been run" }, 404));
    vi.stubGlobal("fetch", fetchMock);
    renderDashboard();

    expect(await screen.findByRole("heading", { name: "No analysis yet" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run analysis" })).toBeEnabled();
    expect(screen.getByText(/zero evidence events/i)).toBeInTheDocument();
  });

  it("renders the latest analysis outcome and run metadata", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(analysis()));
    vi.stubGlobal("fetch", fetchMock);
    renderDashboard();

    expect(await screen.findByText("Hypotheses ranked")).toBeInTheDocument();
    expect(screen.getByText("1.2.0")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("#6")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rerun analysis" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/analysis", expect.any(Object));
  });

  it("shows the freshness notice only when the current evidence count exceeds the analyzed count", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({ event_count: 12 }))));
    const { unmount } = renderDashboard(13);
    expect(await screen.findByText("New evidence has been imported since this analysis. Rerun analysis to include the latest evidence.")).toBeInTheDocument();

    unmount();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({ event_count: 12 }))));
    renderDashboard(12);
    expect(await screen.findByText("Hypotheses ranked")).toBeInTheDocument();
    expect(screen.queryByText(/New evidence has been imported since this analysis/)).not.toBeInTheDocument();
  });

  it("does not infer analysis freshness when the current evidence count is unavailable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({ event_count: 12 }))));
    renderDashboard(null);
    expect(await screen.findByText("Hypotheses ranked")).toBeInTheDocument();
    expect(screen.queryByText(/New evidence has been imported since this analysis/)).not.toBeInTheDocument();
  });

  it("renders hypothesis identity, score breakdown, factors, and linked evidence from the analysis response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({
      result: engineResult({ hypotheses: [hypothesis()] }),
    }))));
    renderDashboard();

    expect(await screen.findByRole("heading", { name: "Hypotheses and evidence" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Deployment regression" })).toBeInTheDocument();
    expect(screen.getByText("The payments-api deployment may have increased errors.")).toBeInTheDocument();
    expect(screen.getByText("#1")).toBeInTheDocument();
    expect(screen.getByText("68/100")).toBeInTheDocument();
    expect(screen.getByText("68%")).toBeInTheDocument();
    expect(screen.getByText("Subject").parentElement).toHaveTextContent("payments-api");
    expect(screen.getByText("Rule").parentElement).toHaveTextContent("deployment_regression");
    expect(screen.getByText("Correlational").parentElement).toHaveTextContent("20");
    expect(screen.getByText("Corroborating").parentElement).toHaveTextContent("60");
    expect(screen.getByText("Correlation only").parentElement).toHaveTextContent("No");
    expect(screen.getByText("Correlational points capped at 20 (from 30).")).toBeInTheDocument();
    expect(screen.getByText("errors_after_deployment")).toBeInTheDocument();
    expect(screen.getByText("+40")).toBeInTheDocument();
    expect(screen.getByText("service identity")).toBeInTheDocument();
    expect(screen.getAllByText("supports")).toHaveLength(2);
    expect(screen.getByText("Event #32")).toBeInTheDocument();
    expect(screen.getAllByText("Event #31")).toHaveLength(2);
    expect(screen.getAllByText("contradicts")).toHaveLength(2);
    expect(screen.getByText("Weight 0.48")).toBeInTheDocument();
  });

  it("makes evidence-link and scoring-factor event references actionable", async () => {
    const result = engineResult({ hypotheses: [hypothesis()] });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({ result }))));
    const onNavigate = vi.fn();
    const user = userEvent.setup();
    renderDashboard(undefined, onNavigate);

    const references = await screen.findAllByRole("button", { name: "View event 31 in event records" });
    expect(references.length).toBeGreaterThanOrEqual(2);
    await user.click(references[0]);
    expect(onNavigate).toHaveBeenCalledWith(31);
  });

  it("handles hypotheses without an optional subject and with empty factors and links", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({
      result: engineResult({ hypotheses: [hypothesis({ subject: null, factors: [], evidence_links: [] })] }),
    }))));
    renderDashboard();

    expect(await screen.findByText("deployment_regression")).toBeInTheDocument();
    expect(screen.getByText("No scoring factors were returned.")).toBeInTheDocument();
    expect(screen.getByText("No linked evidence was returned.")).toBeInTheDocument();
    expect(screen.queryByText("Subject")).not.toBeInTheDocument();
  });

  it("renders an explicit empty state when the analysis contains no hypotheses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis())));
    renderDashboard();

    expect(await screen.findByText("No hypotheses were returned for this analysis.")).toBeInTheDocument();
  });

  it.each([
    ["hypotheses_ranked", "Hypotheses ranked"],
    ["inconclusive", "Inconclusive"],
    ["insufficient_evidence", "Insufficient evidence"],
  ])("renders %s as a completed outcome", async (outcome, label) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({ outcome }))));
    renderDashboard();
    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(screen.queryByText(/running/i)).not.toBeInTheDocument();
  });

  it("shows new-run feedback and the report version returned by POST", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "no analysis has been run" }, 404))
      .mockResolvedValueOnce(jsonResponse({ ...analysis({ event_count: 0, outcome: "insufficient_evidence" }), reused: false, report_version: 4 }, 201));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDashboard();
    await user.click(await screen.findByRole("button", { name: "Run analysis" }));

    expect(await screen.findByRole("status")).toHaveTextContent("New analysis created. Report version 4.");
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument();
    expect(screen.getByText("Evidence events").parentElement).toHaveTextContent("0");
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/v1/incidents/42/analysis", expect.objectContaining({ method: "POST" }));
  });

  it("distinguishes a reused run and omits a missing report version", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "no analysis has been run" }, 404))
      .mockResolvedValueOnce(jsonResponse({ ...analysis(), reused: true, report_version: null }, 200));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDashboard();
    await user.click(await screen.findByRole("button", { name: "Run analysis" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Existing analysis reused.");
    expect(screen.getByText("Existing analysis reused.")).not.toHaveTextContent("Report version");
  });

  it("shows pending feedback and prevents duplicate POST submissions", async () => {
    let finishPost!: (response: Response) => void;
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      if (init?.method === "POST") return new Promise<Response>((resolve) => { finishPost = resolve; });
      return Promise.resolve(jsonResponse({ detail: "no analysis has been run" }, 404));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDashboard();
    const button = await screen.findByRole("button", { name: "Run analysis" });
    await user.click(button);

    expect(await screen.findByRole("status")).toHaveTextContent("evaluating the incident evidence");
    expect(screen.getByRole("button", { name: "Running analysis…" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Running analysis…" }));
    expect(fetchMock.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === "POST")).toHaveLength(1);

    finishPost(jsonResponse({ ...analysis(), reused: false, report_version: 1 }, 201));
    expect(await screen.findByText("New analysis created. Report version 1.")).toBeInTheDocument();
  });

  it("keeps non-404 GET errors recoverable instead of showing the empty state", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "Analysis service unavailable" }, 503))
      .mockResolvedValueOnce(jsonResponse(analysis()));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDashboard();

    expect(await screen.findByRole("heading", { name: "Latest analysis could not be loaded" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "No analysis yet" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry loading" }));
    expect(await screen.findByText("Hypotheses ranked")).toBeInTheDocument();
  });

  it("offers retry after a run error", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "no analysis has been run" }, 404))
      .mockResolvedValueOnce(jsonResponse({ detail: "Analysis service unavailable" }, 503))
      .mockResolvedValueOnce(jsonResponse({ ...analysis(), reused: false, report_version: 1 }, 201));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDashboard();
    await user.click(await screen.findByRole("button", { name: "Run analysis" }));

    expect(await screen.findByRole("heading", { name: "Analysis could not be completed" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("New analysis created. Report version 1.")).toBeInTheDocument();
  });

  it("renders multiple evidence-based observations and their event references", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis())));
    renderDashboard();

    expect(await screen.findByRole("heading", { name: "Observations" })).toBeInTheDocument();
    expect(screen.getByText("12 events were imported for this incident.")).toBeInTheDocument();
    expect(screen.getByText("2 older events were excluded from onset detection.")).toBeInTheDocument();
    expect(screen.getByText("evidence summary")).toBeInTheDocument();
    expect(screen.getByText("excluded from onset")).toBeInTheDocument();
    expect(screen.getByText("Event #11")).toBeInTheDocument();
    expect(screen.getByText("Event #12")).toBeInTheDocument();
    expect(screen.getByText(/not confirmed causal explanations/)).toBeInTheDocument();
  });

  it("handles empty observations, nullable onset metadata, missing correlation fields, and empty service relationships", async () => {
    const emptyResult = engineResult({
      incident: { ...engineResult().incident, onset_at: null, onset_window_start: null },
      observations: [],
      correlations: [{
        id: "burst:unknown", kind: "service_burst", basis: [], event_ids: [], services: [],
        start: null, end: null, description: "A grouped signal has incomplete optional context.", caveat: null,
      }],
      call_edges: [],
      missing_information: [],
      suggested_checks: [],
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis({ result: emptyResult }))));
    renderDashboard();

    expect(await screen.findByText("No observations were returned for this analysis.")).toBeInTheDocument();
    expect(screen.getByText("Detected onset").parentElement).toHaveTextContent("Not available");
    expect(screen.getByText("Search window start").parentElement).toHaveTextContent("Not available");
    expect(screen.getByText("Services").parentElement).toHaveTextContent("Not specified");
    expect(screen.getByText("No service relationships were returned for this analysis.")).toBeInTheDocument();
    expect(screen.getByText("No missing-information items were returned.")).toBeInTheDocument();
    expect(screen.getByText("No suggested checks were returned.")).toBeInTheDocument();
  });

  it("distinguishes correlation kinds, renders optional times and services, and keeps caveats visible", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis())));
    renderDashboard();

    expect(await screen.findByRole("heading", { name: "Correlation analysis" })).toBeInTheDocument();
    expect(screen.getByText("Trace relationship")).toBeInTheDocument();
    expect(screen.getByText("Service burst")).toBeInTheDocument();
    expect(screen.getByText("Change window")).toBeInTheDocument();
    expect(screen.getByText("Grouped by time only; co-occurrence does not show that one event caused another.")).toBeInTheDocument();
    expect(screen.getByText("Request req-1 links 2 events across checkout-web, payments-api.")).toBeInTheDocument();
    expect(screen.getByText("Event #25")).toBeInTheDocument();
    expect(screen.getByText("Event #26")).toBeInTheDocument();
    expect(document.querySelector('time[datetime="2026-12-01T11:49:00Z"]')).toBeInTheDocument();
    expect(document.querySelector('time[datetime="2026-12-01T11:55:00Z"]')).toBeInTheDocument();
    expect(screen.getByText("message mention")).toBeInTheDocument();
    expect(screen.getByText("trace order")).toBeInTheDocument();
  });

  it("renders multiple inferred service relationships with their evidence IDs", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis())));
    renderDashboard();

    expect(await screen.findByRole("heading", { name: "Service relationships" })).toBeInTheDocument();
    expect(screen.getByText("These are inferred service relationships, not confirmed causal dependencies.")).toBeInTheDocument();
    expect(screen.getByText("checkout-web")).toBeInTheDocument();
    expect(screen.getByText("payments-db")).toBeInTheDocument();
    expect(screen.getAllByText("Event #21")).toHaveLength(2);
    expect(screen.getByText("Event #27")).toBeInTheDocument();
  });

  it("shows missing information and suggested checks without implying the checks ran", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(analysis())));
    renderDashboard();

    expect(await screen.findByText("Information gaps identified by the investigation engine.")).toBeInTheDocument();
    expect(screen.getByText("Request/trace ids for affected requests.")).toBeInTheDocument();
    expect(screen.getByText("Compare payment-api errors before and after the change.")).toBeInTheDocument();
    expect(screen.getByText("Review database connection pool telemetry.")).toBeInTheDocument();
    expect(screen.getByText("These are recommendations; the engine has not executed them.")).toBeInTheDocument();
  });

  it("updates observation and correlation sections immediately after a successful rerun", async () => {
    const initial = analysis();
    const updatedResult = engineResult({
      observations: [{ id: "obs-new", kind: "alert", statement: "New alert observation from rerun.", event_ids: [99] }],
      correlations: [],
      call_edges: [],
      hypotheses: [hypothesis({ title: "Updated deployment hypothesis", statement: "Updated after rerun." })],
    });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse(initial))
      .mockResolvedValueOnce(jsonResponse({ ...analysis({ id: 7, event_count: 13, result: { ...updatedResult, event_count: 13 } }), reused: false, report_version: 2 }, 201));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDashboard(13);

    expect(await screen.findByText("12 events were imported for this incident.")).toBeInTheDocument();
    expect(screen.getByText(/New evidence has been imported since this analysis/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Rerun analysis" }));
    expect(await screen.findByText("New alert observation from rerun.")).toBeInTheDocument();
    expect(screen.queryByText("12 events were imported for this incident.")).not.toBeInTheDocument();
    expect(screen.getByText("Event #99")).toBeInTheDocument();
    expect(screen.getByText("No correlation groups were returned for this analysis.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Updated deployment hypothesis" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Deployment regression" })).not.toBeInTheDocument();
    expect(screen.queryByText(/New evidence has been imported since this analysis/)).not.toBeInTheDocument();
  });
});
