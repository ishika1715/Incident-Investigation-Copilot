import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import IncidentsPage from "./IncidentsPage";

function page(items: unknown[] = [], total = items.length, currentPage = 1, pages = total ? 1 : 0) {
  return { items, total, page: currentPage, page_size: 20, pages };
}

function incident(overrides: Record<string, unknown> = {}) {
  return {
    id: 4,
    reference: "INC-0004",
    title: "Checkout latency",
    summary: "Elevated response times",
    severity: "sev2",
    status: "investigating",
    primary_service_id: 2,
    primary_service_name: "payments-api",
    detected_at: "2026-12-01T12:00:00Z",
    mitigated_at: null,
    resolved_at: null,
    evidence_count: 0,
    created_at: "2026-12-01T12:00:00Z",
    updated_at: "2026-12-01T12:00:00Z",
    ...overrides,
  };
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}><IncidentsPage /></QueryClientProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("incident management page", () => {
  it("shows loading and then renders returned incident data", async () => {
    let resolveFetch!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { resolveFetch = resolve; })));
    renderPage();

    expect(screen.getByText("Loading incidents…")).toBeInTheDocument();
    resolveFetch(new Response(JSON.stringify(page([incident()])), { status: 200 }));

    expect(await screen.findByText("INC-0004")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "INC-0004" })).toHaveAttribute("href", "/incidents/4");
    expect(screen.getByText("Checkout latency")).toBeInTheDocument();
    expect(screen.getByText("payments-api")).toBeInTheDocument();
    expect(screen.queryByText(/open incidents|events ingested/i)).not.toBeInTheDocument();
  });

  it("shows an empty state when the API returns no incidents", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(page()), { status: 200 })));
    renderPage();

    expect(await screen.findByRole("heading", { name: "No incidents found" })).toBeInTheDocument();
    expect(screen.getByText("0 incidents found")).toBeInTheDocument();
  });

  it("shows API validation errors without hiding their detail", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      detail: "Request validation failed",
      errors: [{ location: "query.detected_from", message: "Input should be a valid datetime" }],
    }), { status: 422 })));
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("Request validation failed");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("sends pagination and verified filter parameters", async () => {
    const fetchMock = vi.fn().mockImplementation(() => new Response(JSON.stringify(page([incident()], 41, 1, 3)), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();

    const statusGroup = screen.getByRole("group", { name: "Status" });
    await user.click(within(statusGroup).getByRole("checkbox", { name: "open" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("status=open"))).toBe(true));
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("page=2"))).toBe(true));
  });

  it("debounces multiple search edits into one final request and resets to page one", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      const params = new URL(String(url), "http://localhost").searchParams;
      const query = params.get("q");
      const requestedPage = Number(params.get("page"));
      return Promise.resolve(new Response(JSON.stringify(page(
        [incident({ title: query ? `Results for ${query}` : `Initial page ${requestedPage}` })],
        41,
        requestedPage,
        3,
      )), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();

    await screen.findByText("Initial page 1");
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Initial page 2")).toBeInTheDocument();

    vi.useFakeTimers();
    const search = screen.getByRole("searchbox", { name: "Search incidents" });
    fireEvent.change(search, { target: { value: "pay" } });
    expect(screen.getByRole("status")).toHaveTextContent("Waiting to search");
    expect(screen.queryByText("Initial page 2")).not.toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    fireEvent.change(search, { target: { value: "payments" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(249); });

    expect(fetchMock.mock.calls.filter(([url]) => new URL(String(url), "http://localhost").searchParams.has("q"))).toHaveLength(0);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
      await Promise.resolve();
    });
    const searchCall = fetchMock.mock.calls.find(([url]) => new URL(String(url), "http://localhost").searchParams.get("q") === "payments");
    expect(searchCall).toBeDefined();
    expect(new URL(String(searchCall?.[0]), "http://localhost").searchParams.get("page")).toBe("1");
    expect(fetchMock.mock.calls.filter(([url]) => new URL(String(url), "http://localhost").searchParams.has("q"))).toHaveLength(1);
    vi.useRealTimers();
  });

  it("hides old rows and totals while waiting and while the new search is loading", async () => {
    let resolveSearch!: (response: Response) => void;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      const params = new URL(String(url), "http://localhost").searchParams;
      if (params.has("q")) return new Promise<Response>((resolve) => { resolveSearch = resolve; });
      return Promise.resolve(new Response(JSON.stringify(page([incident({ title: "Old matching row" })], 7)), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    await screen.findByText("Old matching row");
    expect(screen.getByText("7 incidents found")).toBeInTheDocument();

    vi.useFakeTimers();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search incidents" }), { target: { value: "new query" } });
    expect(screen.getByRole("status")).toHaveTextContent("Waiting to search");
    expect(screen.queryByText("Old matching row")).not.toBeInTheDocument();
    expect(screen.queryByText("7 incidents found")).not.toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    expect(screen.getByText("Updating results…")).toBeInTheDocument();
    expect(screen.queryByText("Old matching row")).not.toBeInTheDocument();
    expect(screen.queryByText("7 incidents found")).not.toBeInTheDocument();

    await act(async () => {
      resolveSearch(new Response(JSON.stringify(page([incident({ title: "New matching row" })], 1)), { status: 200 }));
      await Promise.resolve();
    });
    vi.useRealTimers();
  });

  it("applies non-search filters immediately while preserving the last applied search", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(page([incident()])), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();

    await screen.findByText("Checkout latency");
    await user.type(screen.getByRole("searchbox", { name: "Search incidents" }), "payments");
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => new URL(String(url), "http://localhost").searchParams.get("q") === "payments")).toBe(true));
    const statusGroup = screen.getByRole("group", { name: "Status" });
    await user.click(within(statusGroup).getByRole("checkbox", { name: "open" }));

    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => {
      const params = new URL(String(url), "http://localhost").searchParams;
      return params.get("q") === "payments" && params.get("status") === "open" && params.get("page") === "1";
    })).toBe(true));
  });

  it("clearing filters cancels a pending search and resets the draft", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(page([incident()])), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    await screen.findByText("Checkout latency");

    vi.useFakeTimers();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search incidents" }), { target: { value: "cancel me" } });
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("searchbox", { name: "Search incidents" })).toHaveValue("");
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(fetchMock.mock.calls.some(([url]) => new URL(String(url), "http://localhost").searchParams.get("q") === "cancel me")).toBe(false);
    vi.useRealTimers();
  });

  it("shows the generated reference, resets the form, clears filters, and refreshes after creation", async () => {
    const created = incident({ id: 9, reference: "INC-0009", title: "New checkout issue", status: "open" });
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (init?.method === "POST") return Promise.resolve(new Response(JSON.stringify(created), { status: 201 }));
      const search = new URL(String(url), "http://localhost").searchParams;
      if (search.has("q") || search.has("status") || search.get("page") === "2") {
        return Promise.resolve(new Response(JSON.stringify(page()), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify(page([created])), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();

    const search = screen.getByRole("searchbox", { name: "Search incidents" });
    await user.type(search, "old filter");
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("q=old+filter"))).toBe(true));
    await user.clear(search);
    await user.type(screen.getByLabelText(/Title/), "New checkout issue");
    await user.selectOptions(screen.getByLabelText("Severity *"), "sev2");
    fireEvent.change(screen.getByLabelText("Detected at *"), { target: { value: "2026-12-02T10:15" } });
    await user.click(screen.getByRole("button", { name: "Create incident" }));

    expect(await screen.findByRole("status")).toHaveTextContent("INC-0009");
    expect(screen.getByLabelText(/Title/)).toHaveValue("");
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => {
      const searchParams = new URL(String(url), "http://localhost").searchParams;
      return !searchParams.has("q") && !searchParams.has("status") && searchParams.get("page") === "1";
    })).toBe(true));
    expect(screen.getAllByText("INC-0009")).toHaveLength(2);
  });

  it("validates required fields before making a create request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(page()), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await screen.findByRole("heading", { name: "No incidents found" });
    fireEvent.click(screen.getByRole("button", { name: "Create incident" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Title is required");
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });
});
