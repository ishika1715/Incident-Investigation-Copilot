import { afterEach, describe, expect, it, vi } from "vitest";

import { request, requestText } from "./client";
import { ApiError } from "./types";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("typed API request", () => {
  it("uses the versioned API path and returns parsed JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(request<{ status: string }>("/health")).resolves.toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/health",
      expect.objectContaining({ headers: { Accept: "application/json" } }),
    );
  });

  it("retains structured details from HTTP errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "database unavailable" }), { status: 503 }),
    ));

    await expect(request("/health")).rejects.toMatchObject({
      name: "ApiError",
      kind: "http",
      status: 503,
      payload: { detail: "database unavailable" },
      message: "database unavailable",
    });
  });

  it("classifies malformed JSON as an invalid response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("not-json", { status: 200 })));

    await expect(request("/health")).rejects.toMatchObject({
      name: "ApiError",
      kind: "invalid_response",
      status: 200,
    });
  });

  it("wraps network failures in the shared API error type", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));

    await expect(request("/health")).rejects.toBeInstanceOf(ApiError);
    await expect(request("/health")).rejects.toMatchObject({ kind: "network" });
  });

  it("returns raw text and retains shared HTTP errors", async () => {
    const text = "# Report\n\nBody";
    const fetchMock = vi.fn().mockResolvedValue(new Response(text, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(requestText("/incidents/42/reports/1/markdown")).resolves.toBe(text);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/42/reports/1/markdown", expect.objectContaining({
      headers: { Accept: "text/markdown" },
    }));

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "report not found" }), { status: 404 }),
    ));
    await expect(requestText("/incidents/42/reports/1/markdown")).rejects.toMatchObject({
      kind: "http", status: 404, message: "report not found",
    });
  });
});
