import { afterEach, describe, expect, it, vi } from "vitest";

import { buildIncidentSearchParams, createIncident, listIncidents, type IncidentListParams } from "./incidents";

afterEach(() => vi.unstubAllGlobals());

const params: IncidentListParams = {
  page: 2,
  page_size: 20,
  status: ["open", "investigating"],
  severity: ["sev1", "sev3"],
  service: " payments-api ",
  q: "timeout",
  detected_from: "2026-12-01T00:00:00.000Z",
  detected_to: "2026-12-02T00:00:00.000Z",
};

describe("incident API", () => {
  it("serializes only supported filters and preserves repeated status/severity values", () => {
    const search = buildIncidentSearchParams(params);
    expect(search.getAll("status")).toEqual(["open", "investigating"]);
    expect(search.getAll("severity")).toEqual(["sev1", "sev3"]);
    expect(search.get("page")).toBe("2");
    expect(search.get("page_size")).toBe("20");
    expect(search.get("service")).toBe("payments-api");
    expect(search.get("q")).toBe("timeout");
    expect(search.get("detected_from")).toBe(params.detected_from);
    expect(search.get("detected_to")).toBe(params.detected_to);
  });

  it("requests the paginated incident response", async () => {
    const page = { items: [], total: 0, page: 2, page_size: 20, pages: 0 };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(page), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listIncidents(params)).resolves.toEqual(page);
    const requestedUrl = fetchMock.mock.calls[0][0] as string;
    expect(requestedUrl).toContain("/api/v1/incidents?page=2&page_size=20");
    expect(requestedUrl).toContain("status=open&status=investigating");
    expect(requestedUrl).toContain("severity=sev1&severity=sev3");
  });

  it("posts an incident and returns the server-assigned reference", async () => {
    const created = { id: 7, reference: "INC-0007", title: "Checkout issue" };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(created), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    const payload = {
      title: "Checkout issue",
      severity: "sev2" as const,
      detected_at: "2026-12-02T10:00:00.000Z",
    };

    await expect(createIncident(payload)).resolves.toEqual(created);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents", expect.objectContaining({
      method: "POST",
      body: JSON.stringify(payload),
    }));
  });
});
