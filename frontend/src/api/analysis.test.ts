import { afterEach, describe, expect, it, vi } from "vitest";

import { getLatestAnalysis, runIncidentAnalysis } from "./analysis";

afterEach(() => vi.unstubAllGlobals());

const run = {
  id: 6,
  incident_id: 42,
  engine_version: "1.2.0",
  evidence_digest: "a".repeat(64),
  result_digest: "b".repeat(64),
  event_count: 12,
  outcome: "hypotheses_ranked" as const,
  result: {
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
    caveats: [],
    observations: [],
    correlations: [],
    call_edges: [],
    hypotheses: [],
    insufficient_evidence: null,
    inconclusive: null,
    missing_information: [],
    suggested_checks: [],
    timeline: { total_events: 12, truncated: false, entries: [] },
  },
  created_at: "2026-12-01T12:30:00Z",
};

describe("incident analysis API", () => {
  it("gets the latest analysis for the incident", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(run), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(getLatestAnalysis(42)).resolves.toEqual(run);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/analysis", expect.any(Object));
    expect(fetchMock.mock.calls[0][1]).not.toHaveProperty("method");
  });

  it("posts an analysis request without a body or query parameters", async () => {
    const response = { ...run, reused: false, report_version: 2 };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(runIncidentAnalysis(42)).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/42/analysis",
      expect.objectContaining({ method: "POST" }),
    );
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.body).toBeUndefined();
  });
});
