import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";

afterEach(() => vi.unstubAllGlobals());

describe("frontend foundation", () => {
  it("renders the shell and live system-status page without placeholder metrics", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      status: "ok",
      app_name: "Investigation API",
      version: "0.1.0",
      environment: "test",
      database: "ok",
      timestamp: "2026-12-02T10:00:00Z",
    }), { status: 200, headers: { "Content-Type": "application/json" } })));

    render(<App />);

    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Incidents" })).toHaveAttribute("href", "/incidents");
    expect(screen.getByRole("heading", { name: "System status" })).toBeInTheDocument();
    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(screen.queryByText(/incidents open|events ingested|hypotheses/i)).not.toBeInTheDocument();
  });
});
