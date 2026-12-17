import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import BackendHealth from "./BackendHealth";

function renderHealth() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <BackendHealth />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("backend health indicator", () => {
  it("shows healthy only for the documented HTTP 200 response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      status: "ok",
      app_name: "Investigation API",
      version: "0.1.0",
      environment: "development",
      database: "ok",
      timestamp: "2026-12-02T10:00:00Z",
    }), { status: 200, headers: { "Content-Type": "application/json" } })));

    renderHealth();

    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText("Investigation API")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("shows degraded for the documented structured HTTP 503 response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      status: "degraded",
      app_name: "Investigation API",
      version: "0.1.0",
      environment: "development",
      database: "unavailable",
      timestamp: "2026-12-02T10:00:00Z",
    }), { status: 503, headers: { "Content-Type": "application/json" } })));

    renderHealth();

    expect(await screen.findByText("Degraded")).toBeInTheDocument();
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    expect(screen.getByText("The API is responding, but its database is unavailable.")).toBeInTheDocument();
  });

  it("shows unreachable for network failures", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network down")));

    renderHealth();

    expect(await screen.findByText("Unreachable")).toBeInTheDocument();
    expect(screen.getByText("The health endpoint could not be reached. Check that the FastAPI server is running.")).toBeInTheDocument();
  });

  it("shows an unexpected-response state for a mismatched status/body", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      status: "ok",
      app_name: "Investigation API",
      version: "0.1.0",
      environment: "development",
      database: "unavailable",
      timestamp: "2026-12-02T10:00:00Z",
    }), { status: 200 })));

    renderHealth();

    expect(await screen.findByText("Unexpected response")).toBeInTheDocument();
  });
});
