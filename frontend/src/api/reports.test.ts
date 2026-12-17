import { afterEach, describe, expect, it, vi } from "vitest";

import { getIncidentReport, getIncidentReportMarkdown, listIncidentReports, type InvestigationReport } from "./reports";
import { ApiError } from "./types";

afterEach(() => vi.unstubAllGlobals());

const report: InvestigationReport = {
  id: 12, incident_id: 42, version: 3, status: "draft", title: "INC-0042 report v3",
  summary: null, analysis_run_id: null, generated_at: "2026-12-01T12:30:00Z",
  root_cause: null, content_markdown: "# Investigation report", finalized_at: null,
  structured_content: null, created_at: "2026-12-01T12:30:00Z", updated_at: "2026-12-01T12:30:00Z",
};

describe("incident reports API", () => {
  it("lists report history and accepts an empty history", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([report]), { status: 200 }))
      .mockResolvedValueOnce(new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(listIncidentReports(42)).resolves.toEqual([report]);
    await expect(listIncidentReports(42)).resolves.toEqual([]);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/incidents/42/reports");
  });

  it("fetches a report by incident and version and preserves nullable fields", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(report), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(getIncidentReport(42, 3)).resolves.toEqual(report);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/incidents/42/reports/3");
    expect(report.root_cause).toBeNull();
    expect(report.finalized_at).toBeNull();
    expect(report.structured_content).toBeNull();
  });

  it("fetches Markdown as raw text from the versioned endpoint", async () => {
    const markdown = "# INC-0042 report\n\nText remains unparsed.";
    const fetchMock = vi.fn().mockResolvedValue(new Response(markdown, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(getIncidentReportMarkdown(42, 3)).resolves.toBe(markdown);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/incidents/42/reports/3/markdown");
  });

  it("uses centralized HTTP error handling", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "report version 3 not found" }), { status: 404 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "report version 3 not found" }), { status: 404 })));
    await expect(getIncidentReport(42, 3)).rejects.toBeInstanceOf(ApiError);
    await expect(getIncidentReportMarkdown(42, 3)).rejects.toMatchObject({
      kind: "http", status: 404, message: "report version 3 not found",
    });
  });

  it("rejects malformed JSON using the shared invalid-response behavior", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{", { status: 200 })));
    await expect(listIncidentReports(42)).rejects.toMatchObject({ kind: "invalid_response", status: 200 });
  });
});
