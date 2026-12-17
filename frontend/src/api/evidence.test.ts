import { afterEach, describe, expect, it, vi } from "vitest";

import { getIncidentTimeline, listIncidentEvents, listIncidentImports, uploadEvidenceFile } from "./evidence";

afterEach(() => vi.unstubAllGlobals());

describe("incident evidence API", () => {
  it("requests the incident timeline with its limit", async () => {
    const response = { incident_id: 17, entries: [] };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(getIncidentTimeline(17, 250)).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/17/timeline?limit=250", expect.any(Object));
  });

  it("requests paginated event records in the requested order", async () => {
    const response = { items: [], total: 0, page: 2, page_size: 25, pages: 0 };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listIncidentEvents(17, { page: 2, page_size: 25, order: "desc" })).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/17/events?page=2&page_size=25&order=desc",
      expect.any(Object),
    );
  });

  it("serializes supported event filters, including repeated values, and omits blanks", async () => {
    const response = { items: [], total: 0, page: 1, page_size: 50, pages: 0 };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listIncidentEvents(17, {
      page: 1,
      page_size: 50,
      order: "asc",
      service: " payments-api ",
      severity: ["error", "critical"],
      event_type: ["log", "alert"],
      correlation_id: " trace-7 ",
      start: "2026-12-01T10:00:00.000Z",
      end: "2026-12-01T11:00:00.000Z",
      q: " timeout ",
    })).resolves.toEqual(response);

    const [url] = fetchMock.mock.calls[0] as [string];
    const search = new URL(url, "http://localhost").searchParams;
    expect(url.startsWith("/api/v1/incidents/17/events?")).toBe(true);
    expect(search.getAll("severity")).toEqual(["error", "critical"]);
    expect(search.getAll("event_type")).toEqual(["log", "alert"]);
    expect(search.get("service")).toBe("payments-api");
    expect(search.get("correlation_id")).toBe("trace-7");
    expect(search.get("start")).toBe("2026-12-01T10:00:00.000Z");
    expect(search.get("end")).toBe("2026-12-01T11:00:00.000Z");
    expect(search.get("q")).toBe("timeout");
    expect(search.get("min_severity")).toBeNull();
  });

  it("serializes minimum severity without empty optional filters", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await listIncidentEvents(17, { page: 1, page_size: 50, min_severity: "warning" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/17/events?page=1&page_size=50&order=asc&min_severity=warning",
      expect.any(Object),
    );
  });

  it("requests import history for the selected incident", async () => {
    const response = [{ id: 31, incident_id: 17, filename: "events.json", file_format: "json" }];
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listIncidentImports(17)).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/17/imports", expect.any(Object));
  });

  it("uploads JSON as the raw File body with filename and timezone query parameters", async () => {
    const response = { evidence_import: { id: 31 }, duplicates: [], duplicates_truncated: false };
    const file = new File(["[]"], "trace data.json", { type: "application/json" });
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(uploadEvidenceFile(17, file, " Asia/Kolkata ")).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/17/imports?filename=trace+data.json&timezone=Asia%2FKolkata",
      expect.objectContaining({ method: "POST", body: file, headers: expect.objectContaining({ "Content-Type": "application/json" }) }),
    );
    const requestOptions = fetchMock.mock.calls[0][1] as RequestInit;
    expect(requestOptions.body).toBe(file);
    expect(requestOptions.body).not.toBeInstanceOf(FormData);
  });

  it("uploads CSV with text/csv and omits an empty timezone parameter", async () => {
    const response = { evidence_import: { id: 32 }, duplicates: [], duplicates_truncated: false };
    const file = new File(["timestamp,event_type,severity,message"], "events.CSV", { type: "text/csv" });
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(uploadEvidenceFile(18, file, "  ")).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/18/imports?filename=events.CSV",
      expect.objectContaining({ method: "POST", body: file, headers: expect.objectContaining({ "Content-Type": "text/csv" }) }),
    );
  });

  it("rejects unsupported file extensions without making a request", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    await expect(uploadEvidenceFile(17, new File(["data"], "events.txt"))).rejects.toThrow("Choose a .json or .csv file");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
