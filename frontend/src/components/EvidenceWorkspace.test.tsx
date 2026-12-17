import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import EvidenceWorkspace from "./EvidenceWorkspace";

function timeline(overrides: Record<string, unknown> = {}) {
  return {
    incident_id: 17,
    reference: "INC-0017",
    title: "Checkout latency",
    detected_at: "2026-12-01T12:00:00Z",
    total_events: 2,
    returned_events: 2,
    truncated: false,
    first_event_at: "2026-12-01T11:59:00Z",
    last_event_at: "2026-12-01T12:01:00Z",
    services: ["payments-api"],
    severity_counts: { debug: 0, info: 0, warning: 1, error: 1, critical: 0 },
    event_type_counts: { log: 1, metric: 0, alert: 1, deployment: 0, config_change: 0, ticket: 0, other: 0 },
    entries: [{
      event_id: 2,
      occurred_at: "2026-12-01T12:00:10Z",
      offset_seconds: 10,
      event_type: "log",
      severity: "error",
      service: "payments-api",
      message: "Database connection timed out",
      correlation_id: "trace-abc",
      external_id: null,
    }],
    ...overrides,
  };
}

function event(overrides: Record<string, unknown> = {}) {
  return {
    id: 2,
    incident_id: 17,
    occurred_at: "2026-12-01T12:00:10Z",
    source_type: "log",
    level: "error",
    service_id: 3,
    service_name: "payments-api",
    message: "Database connection timed out",
    correlation_id: "trace-abc",
    external_id: "evt-22",
    attributes: null,
    provenance: {
      import_id: 8,
      filename: "payments.json",
      record: 4,
      original_timestamp: "2026-12-01T12:00:10Z",
      original_severity: "ERR",
      original_event_type: "Log",
    },
    created_at: "2026-12-01T12:02:00Z",
    ...overrides,
  };
}

function eventPage(items: unknown[], page = 1, pages = 1, total = items.length) {
  return { items, total, page, page_size: 50, pages };
}

function evidenceImport(overrides: Record<string, unknown> = {}) {
  return {
    id: 31,
    incident_id: 17,
    filename: "events.json",
    file_format: "json",
    content_sha256: "a".repeat(64),
    size_bytes: 1536,
    timezone_hint: "Asia/Kolkata",
    total_records: 12,
    imported_count: 9,
    duplicate_count: 3,
    created_at: "2026-12-01T12:00:00Z",
    ...overrides,
  };
}

function importSummary() {
  return {
    evidence_import: evidenceImport(),
    duplicates: [
      { record: 6, reason: "duplicate_in_file", duplicate_of_record: 2, duplicate_of_event_id: null },
      { record: 10, reason: "already_imported", duplicate_of_record: null, duplicate_of_event_id: 501 },
    ],
    duplicates_truncated: true,
    out_of_order_records: 2,
    earliest_event_at: "2026-12-01T11:00:00Z",
    latest_event_at: "2026-12-01T12:00:00Z",
    identical_file_previously_imported: true,
  };
}

function renderWorkspace(
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } }),
  props: { incidentId?: number; targetEvent?: { eventId: number; requestId: number } | null } = {},
) {
  return render(
    <QueryClientProvider client={queryClient}>
      <EvidenceWorkspace incidentId={props.incidentId ?? 17} targetEvent={props.targetEvent} />
    </QueryClientProvider>,
  );
}

function routeResponse(url: string, timelineData: unknown, eventData: unknown) {
  return new Response(JSON.stringify(url.includes("/timeline") ? timelineData : eventData), { status: 200 });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("incident evidence workspace", () => {
  it("renders the returned timeline and useful summary information", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(routeResponse(url, timeline(), eventPage([]))));
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();

    expect(screen.getByRole("status")).toHaveTextContent("Loading timeline");
    expect(await screen.findByText("Database connection timed out")).toBeInTheDocument();
    expect(screen.getByText("2 total · 2 returned")).toBeInTheDocument();
    expect(screen.getAllByText("payments-api").length).toBeGreaterThan(0);
    expect(screen.getByText("trace-abc")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/17/timeline?limit=1000", expect.any(Object));
  });

  it("associates each evidence tab with its panel and supports accessible tab keyboard navigation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockImplementation((url: string) => Promise.resolve(
      url.endsWith("/imports")
        ? new Response(JSON.stringify([]), { status: 200 })
        : routeResponse(url, timeline(), eventPage([])),
    )));
    const user = userEvent.setup();
    renderWorkspace();

    const tablist = screen.getByRole("tablist", { name: "Evidence view" });
    const timelineTab = within(tablist).getByRole("tab", { name: "Timeline" });
    const recordsTab = within(tablist).getByRole("tab", { name: "Event records" });
    const importsTab = within(tablist).getByRole("tab", { name: "Import history" });
    const tabs = [timelineTab, recordsTab, importsTab];
    expect(new Set(tabs.map((tab) => tab.id)).size).toBe(3);
    for (const tab of tabs) {
      const panelId = tab.getAttribute("aria-controls");
      expect(panelId).toBeTruthy();
      const panel = document.getElementById(panelId!);
      expect(panel).toHaveAttribute("role", "tabpanel");
      expect(panel).toHaveAttribute("aria-labelledby", tab.id);
    }
    expect(timelineTab).toHaveAttribute("aria-selected", "true");
    expect(timelineTab).toHaveAttribute("tabindex", "0");
    expect(recordsTab).toHaveAttribute("tabindex", "-1");
    expect(importsTab).toHaveAttribute("tabindex", "-1");
    expect(document.getElementById(timelineTab.getAttribute("aria-controls")!)).not.toHaveAttribute("hidden");
    expect(document.getElementById(recordsTab.getAttribute("aria-controls")!)).toHaveAttribute("hidden");

    timelineTab.focus();
    await user.keyboard("{ArrowRight}");
    expect(recordsTab).toHaveFocus();
    expect(recordsTab).toHaveAttribute("aria-selected", "true");
    expect(recordsTab).toHaveAttribute("tabindex", "0");
    expect(timelineTab).toHaveAttribute("tabindex", "-1");

    await user.keyboard("{ArrowRight}");
    expect(importsTab).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(timelineTab).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(importsTab).toHaveFocus();
    await user.keyboard("{Home}");
    expect(timelineTab).toHaveFocus();
    await user.keyboard("{End}");
    expect(importsTab).toHaveFocus();
    expect(document.getElementById(importsTab.getAttribute("aria-controls")!)).not.toHaveAttribute("hidden");
  });

  it("warns when the timeline response is truncated", async () => {
    const truncated = timeline({ total_events: 1200, returned_events: 1000, truncated: true });
    vi.stubGlobal("fetch", vi.fn().mockImplementation((url: string) => Promise.resolve(routeResponse(url, truncated, eventPage([])))));
    renderWorkspace();
    expect(await screen.findByText(/Showing 1000 of 1200 timeline events/)).toBeInTheDocument();
  });

  it("shows event provenance, optional identifiers, and null provenance accurately", async () => {
    const records = [event(), event({
      id: 3,
      source_type: "metric",
      level: "info",
      service_name: null,
      message: "Queue depth measured",
      correlation_id: null,
      external_id: null,
      provenance: { import_id: null, filename: null, record: null, original_timestamp: null, original_severity: null, original_event_type: null },
    })];
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(routeResponse(url, timeline(), eventPage(records))));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Event records" }));

    expect(await screen.findByText("Queue depth measured")).toBeInTheDocument();
    expect(screen.getByText("payments.json")).toBeInTheDocument();
    expect(screen.getByText("Record 4")).toBeInTheDocument();
    expect(screen.getByText("No import provenance")).toBeInTheDocument();
    expect(screen.getByText("evt-22")).toBeInTheDocument();
    expect(screen.getByText("#2")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/17/events?page=1&page_size=50&order=asc", expect.any(Object));
  });

  it("paginates by server page metadata and disables controls at both boundaries", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/timeline")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      const page = new URL(url, "http://localhost").searchParams.get("page");
      return Promise.resolve(routeResponse(url, timeline(), page === "2" ? eventPage([event({ id: 3, message: "Final partial page" })], 2, 2, 51) : eventPage([event()], 1, 2, 51)));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Event records" }));

    expect(await screen.findByText("Page 1 of 2 · 51 records")).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Event record pages" })).getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.click(within(screen.getByRole("navigation", { name: "Event record pages" })).getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Final partial page")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 2 · 51 records")).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Event record pages" })).getByRole("button", { name: "Next" })).toBeDisabled();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("events?page=2&page_size=50"))).toBe(true);
  });

  it("finds a referenced event on a later page, opens Event Records, and highlights the exact event ID", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/timeline")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      const page = new URL(url, "http://localhost").searchParams.get("page");
      return Promise.resolve(routeResponse(url, timeline(), page === "2"
        ? eventPage([event({ id: 51, message: "Target event from page two" })], 2, 2, 51)
        : eventPage([event({ id: 1, message: "First page event" })], 1, 2, 51)));
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace(undefined, { targetEvent: { eventId: 51, requestId: 1 } });

    const targetRow = await screen.findByText("Target event from page two");
    expect(screen.getByRole("tab", { name: "Event records" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Page 2 of 2 · 51 records")).toBeInTheDocument();
    expect(targetRow.closest("tr")).toHaveAttribute("aria-current", "location");
    expect(targetRow.closest("tr")).toHaveAttribute("id", "incident-17-event-51");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/17/events?page=2&page_size=50&order=asc",
      expect.any(Object),
    );
  });

  it("clears applied filters before locating a referenced event", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/timeline")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      const search = new URL(url, "http://localhost").searchParams;
      if (search.has("service")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      return Promise.resolve(routeResponse(url, timeline(), search.get("page") === "2"
        ? eventPage([event({ id: 71, message: "Visible despite old filter" })], 2, 2, 51)
        : eventPage([event()], 1, 2, 51)));
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const view = renderWorkspace(queryClient);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Event records" }));
    await screen.findByText("Database connection timed out");
    await user.type(screen.getByRole("textbox", { name: "Service" }), "missing-service");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    await screen.findByText("No event records match these filters.");

    view.rerender(
      <QueryClientProvider client={queryClient}>
        <EvidenceWorkspace incidentId={17} targetEvent={{ eventId: 71, requestId: 1 }} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Visible despite old filter")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/17/events?page=2&page_size=50&order=asc",
      expect.any(Object),
    );
  });

  it("handles invalid and unavailable references without selecting another event", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      url.includes("/timeline")
        ? routeResponse(url, timeline(), eventPage([]))
        : routeResponse(url, timeline(), eventPage([event({ id: 2 })])),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const view = renderWorkspace(undefined, { targetEvent: { eventId: 0, requestId: 1 } });
    expect(await screen.findByText("Event reference is invalid and cannot be opened.")).toBeInTheDocument();

    view.rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
        <EvidenceWorkspace incidentId={17} targetEvent={{ eventId: 999, requestId: 2 }} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Event #999 is not available for this incident.")).toBeInTheDocument();
    expect(document.querySelector('[aria-current="location"]')).not.toBeInTheDocument();
  });

  it("keeps event navigation isolated when the incident changes", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/timeline")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      const incidentId = Number(new URL(url, "http://localhost").pathname.split("/")[4]);
      const items = incidentId === 18 ? [event({ id: 8, incident_id: 18, message: "Incident eighteen target" })] : [];
      return Promise.resolve(routeResponse(url, timeline(), eventPage(items)));
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const view = renderWorkspace(queryClient, { incidentId: 17, targetEvent: { eventId: 8, requestId: 1 } });
    expect(await screen.findByText("Event #8 is not available for this incident.")).toBeInTheDocument();

    view.rerender(
      <QueryClientProvider client={queryClient}>
        <EvidenceWorkspace incidentId={18} targetEvent={{ eventId: 8, requestId: 2 }} />
      </QueryClientProvider>,
    );
    const row = await screen.findByText("Incident eighteen target");
    expect(row.closest("tr")).toHaveAttribute("id", "incident-18-event-8");
    expect(fetchMock.mock.calls.some(([url]) => String(url).startsWith("/api/v1/incidents/18/events?"))).toBe(true);
  });

  it("keeps filter edits local until Apply, serializes filters, and applies them from page one", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/timeline")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      const params = new URL(url, "http://localhost").searchParams;
      const isFiltered = params.has("service");
      return Promise.resolve(routeResponse(url, timeline(), isFiltered
        ? eventPage([event({ id: 90, message: "Filtered result" })])
        : eventPage([event()], Number(params.get("page")), 2, 51)));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Event records" }));
    expect(await screen.findByText("Page 1 of 2 · 51 records")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Page 2 of 2 · 51 records")).toBeInTheDocument();
    const eventCallsBeforeEdit = fetchMock.mock.calls.filter(([url]) => String(url).includes("/events?")).length;

    await user.type(screen.getByLabelText("Service"), "payments-api");
    await user.click(screen.getByLabelText("error"));
    await user.click(screen.getByLabelText("alert", { selector: "input[type=checkbox]" }));
    await user.type(screen.getByLabelText("Correlation ID"), "trace-7");
    await user.type(screen.getByLabelText("Message contains"), "timeout");
    fireEvent.change(screen.getByLabelText("Start time"), { target: { value: "2026-12-01T10:00" } });
    fireEvent.change(screen.getByLabelText("End time"), { target: { value: "2026-12-01T11:00" } });
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("/events?")).length).toBe(eventCallsBeforeEdit);

    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(await screen.findByText("Filtered result")).toBeInTheDocument();
    const filteredCall = fetchMock.mock.calls
      .map(([url]) => String(url))
      .find((url) => url.includes("service=payments-api"));
    expect(filteredCall).toBeDefined();
    const params = new URL(filteredCall!, "http://localhost").searchParams;
    expect(params.get("page")).toBe("1");
    expect(params.get("page_size")).toBe("50");
    expect(params.get("order")).toBe("asc");
    expect(params.get("service")).toBe("payments-api");
    expect(params.getAll("severity")).toEqual(["error"]);
    expect(params.getAll("event_type")).toEqual(["alert"]);
    expect(params.get("correlation_id")).toBe("trace-7");
    expect(params.get("q")).toBe("timeout");
    expect(Date.parse(params.get("start") ?? "NaN")).not.toBeNaN();
    expect(Date.parse(params.get("end") ?? "NaN")).not.toBeNaN();
    expect(new Date(params.get("start")!).toISOString()).toBe(params.get("start"));
    expect(new Date(params.get("end")!).toISOString()).toBe(params.get("end"));
  });

  it("makes exact and minimum severity mutually exclusive and validates the time range before requesting", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      url.includes("/timeline") ? routeResponse(url, timeline(), eventPage([])) : routeResponse(url, timeline(), eventPage([event()])),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Event records" }));
    await screen.findByText("Database connection timed out");

    const exactError = screen.getByLabelText("error");
    await user.click(exactError);
    await user.selectOptions(screen.getByLabelText("Minimum severity"), "critical");
    expect(exactError).not.toBeChecked();
    expect(exactError).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Minimum severity"), "");
    expect(exactError).toBeEnabled();

    fireEvent.change(screen.getByLabelText("Start time"), { target: { value: "2026-12-01T12:00" } });
    fireEvent.change(screen.getByLabelText("End time"), { target: { value: "2026-12-01T11:00" } });
    const callsBeforeApply = fetchMock.mock.calls.length;
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Start time must be earlier than or equal to end time");
    expect(fetchMock).toHaveBeenCalledTimes(callsBeforeApply);
  });

  it("does not show old rows while a newly applied filter request is pending and clears filters", async () => {
    let resolveFiltered!: (response: Response) => void;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/timeline")) return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
      const params = new URL(url, "http://localhost").searchParams;
      if (params.get("service") === "checkout-web" && params.get("page") === "1") {
        return new Promise<Response>((resolve) => { resolveFiltered = resolve; });
      }
      if (params.has("service")) {
        return Promise.resolve(routeResponse(url, timeline(), eventPage([event({ id: 93, message: "Filtered page two" })], 2, 2, 51)));
      }
      return Promise.resolve(routeResponse(url, timeline(), eventPage([event({ message: "Unfiltered row" })], Number(params.get("page")), 1, 1)));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Event records" }));
    expect(await screen.findByText("Unfiltered row")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Service"), "checkout-web");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(screen.getByRole("status")).toHaveTextContent("Loading event records");
    expect(screen.queryByText("Unfiltered row")).not.toBeInTheDocument();
    resolveFiltered(routeResponse("", timeline(), eventPage([event({ id: 92, message: "Filtered row" })], 1, 2, 51)));
    expect(await screen.findByText("Filtered row")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Filtered page two")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 2 · 51 records")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByText("Unfiltered row")).toBeInTheDocument();
    const lastEventRequest = fetchMock.mock.calls.map(([url]) => String(url)).filter((url) => url.includes("/events?")).at(-1)!;
    const params = new URL(lastEventRequest, "http://localhost").searchParams;
    expect(params.get("page")).toBe("1");
    expect(params.has("service")).toBe(false);
  });

  it("shows empty timeline and event states without interpreting errors as empty data", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(routeResponse(url, timeline({ total_events: 0, returned_events: 0, entries: [], services: [] }), eventPage([]))));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    expect(await screen.findByText("No timeline events are available for this incident.")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Event records" }));
    expect(await screen.findByText("No event records are available for this incident.")).toBeInTheDocument();
  });

  it("shows a recoverable timeline API error with retry", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Service unavailable" }), { status: 503 })));
    renderWorkspace();
    expect(await screen.findByRole("alert")).toHaveTextContent("Service unavailable");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("identifies an incident-level 404 from the evidence endpoint", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "incident 17 not found" }), { status: 404 })));
    renderWorkspace();
    expect(await screen.findByRole("heading", { name: "Incident not found" })).toBeInTheDocument();
  });

  it("renders import metadata and sorts history newest-first", async () => {
    const imports = [
      evidenceImport({ id: 31, filename: "older.csv", file_format: "csv", created_at: "2026-11-30T12:00:00Z" }),
      evidenceImport({ id: 32, filename: "newer.json", created_at: "2026-12-02T12:00:00Z" }),
    ];
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      new Response(JSON.stringify(url.endsWith("/imports") ? imports : timeline()), { status: 200 }),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Import history" }));

    const headings = (await screen.findAllByRole("heading", { level: 3 }))
      .filter((heading) => heading.closest("article") !== null);
    expect(headings.map((heading) => heading.textContent)).toEqual(["newer.json", "older.csv"]);
    const newestCard = headings[0].closest("article");
    expect(newestCard).not.toBeNull();
    expect(newestCard).toHaveTextContent(/JSON/);
    expect(within(newestCard as HTMLElement).getByText("9")).toBeInTheDocument();
    expect(within(newestCard as HTMLElement).getByText("3")).toBeInTheDocument();
    expect(within(newestCard as HTMLElement).getByText("1.50 KB")).toBeInTheDocument();
    expect(within(newestCard as HTMLElement).getByText("Asia/Kolkata")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/incidents/17/imports", expect.any(Object));
  });

  it("handles an empty import history and unavailable timezone hints", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      new Response(JSON.stringify(url.endsWith("/imports") ? [evidenceImport({ timezone_hint: null })] : timeline()), { status: 200 }),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Import history" }));
    expect(await screen.findByText("Not provided")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();

    cleanup();
    const emptyClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    vi.stubGlobal("fetch", vi.fn().mockImplementation((url: string) => Promise.resolve(
      new Response(JSON.stringify(url.endsWith("/imports") ? [] : timeline()), { status: 200 }),
    )));
    render(<QueryClientProvider client={emptyClient}><EvidenceWorkspace incidentId={17} /></QueryClientProvider>);
    await user.click(screen.getByRole("tab", { name: "Import history" }));
    expect(await screen.findByText("No evidence files have been imported for this incident.")).toBeInTheDocument();
  });

  it("shows import-history loading and supports retry after an API error", async () => {
    let resolveImports!: (response: Response) => void;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.endsWith("/imports")) return new Promise<Response>((resolve) => { resolveImports = resolve; });
      return Promise.resolve(new Response(JSON.stringify(timeline()), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(screen.getByRole("tab", { name: "Import history" }));
    expect(screen.getByRole("status")).toHaveTextContent("Loading import history");
    resolveImports(new Response(JSON.stringify({ detail: "Import history unavailable" }), { status: 503 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Import history unavailable");

    fetchMock.mockImplementation((url: string) => Promise.resolve(
      new Response(JSON.stringify(url.endsWith("/imports") ? [evidenceImport()] : timeline()), { status: 200 }),
    ));
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "events.json" })).toBeInTheDocument();
  });

  it("shows the actual upload summary and invalidates evidence and incident queries", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      url.includes("/imports?")
        ? new Response(JSON.stringify(importSummary()), { status: 201 })
        : routeResponse(url, timeline(), eventPage([])),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const user = userEvent.setup();
    renderWorkspace(queryClient);

    const file = new File(["[]"], "evidence.json", { type: "application/json" });
    await user.upload(screen.getByLabelText("Evidence file"), file);
    await user.type(screen.getByLabelText(/Timezone hint/), "Asia/Kolkata");
    await user.click(screen.getByRole("button", { name: "Import evidence" }));

    const result = await screen.findByRole("status", { name: "Import result" });
    expect(within(result).getByText("Evidence import completed")).toBeInTheDocument();
    expect(within(result).getByText("Out of order").parentElement).toHaveTextContent("2");
    expect(within(result).getByText("Identical file bytes previously imported: Yes")).toBeInTheDocument();
    expect(within(result).getByText(/Record 6: duplicate in file \(duplicate of record 2\)/)).toBeInTheDocument();
    expect(within(result).getByText(/Record 10: already imported \(existing event 501\)/)).toBeInTheDocument();
    expect(within(result).getByText(/only part of the duplicate details/)).toBeInTheDocument();
    expect(within(result).getByText("Total records").parentElement).toHaveTextContent("12");
    expect(within(result).getByText("Imported").parentElement).toHaveTextContent("9");
    expect(within(result).getByText("Duplicates").parentElement).toHaveTextContent("3");
    expect(result.querySelector('time[datetime="2026-12-01T11:00:00Z"]')).toBeInTheDocument();
    expect(result.querySelector('time[datetime="2026-12-01T12:00:00Z"]')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/incidents/17/imports?filename=evidence.json&timezone=Asia%2FKolkata",
      expect.objectContaining({ method: "POST", body: file, headers: expect.objectContaining({ "Content-Type": "application/json" }) }),
    );
    await waitFor(() => {
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["incident", 17, "timeline"] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["incident", 17, "events"] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["incident", 17, "imports"] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["incident", 17] });
    });
  });

  it("shows uploading state and prevents a second submission", async () => {
    let finishUpload!: (response: Response) => void;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/imports?")) return new Promise<Response>((resolve) => { finishUpload = resolve; });
      return Promise.resolve(routeResponse(url, timeline(), eventPage([])));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();

    await user.upload(screen.getByLabelText("Evidence file"), new File(["[]"], "evidence.json"));
    const button = screen.getByRole("button", { name: "Import evidence" });
    await user.click(button);
    expect(await screen.findByRole("status")).toHaveTextContent("Uploading the selected file");
    expect(screen.getByRole("button", { name: "Uploading and validating…" })).toBeDisabled();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("/imports?")).length).toBe(1);
    finishUpload(new Response(JSON.stringify(importSummary()), { status: 201 }));
    expect(await screen.findByRole("status", { name: "Import result" })).toBeInTheDocument();
  });

  it("rejects unsupported extensions before submission", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();
    const input = screen.getByLabelText("Evidence file");
    fireEvent.change(input, { target: { files: [new File(["data"], "events.txt")] } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose a file with a .json or .csv extension");
    expect(screen.getByRole("button", { name: "Import evidence" })).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/imports?"), expect.anything());
  });

  it("shows record-level validation details and confirms rejected files are atomic", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      url.includes("/imports?")
        ? new Response(JSON.stringify({
          detail: "Evidence validation failed",
          error_count: 1,
          errors: [{ record: 2, field: "timestamp", message: "timestamp needs a UTC offset" }],
        }), { status: 422 })
        : routeResponse(url, timeline(), eventPage([])),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.upload(screen.getByLabelText("Evidence file"), new File(["[]"], "evidence.json"));
    await user.click(screen.getByRole("button", { name: "Import evidence" }));

    const error = await screen.findByRole("alert");
    expect(within(error).getByRole("heading", { name: "File rejected" })).toBeInTheDocument();
    expect(error).toHaveTextContent("timestamp needs a UTC offset");
    expect(error).toHaveTextContent("the entire file was rejected, and no partial records were imported");
  });

  it.each([
    [404, "Incident not found"],
    [413, "Upload exceeds the server limit"],
    [415, "Unsupported upload format"],
  ])("shows a clear message for upload HTTP %i", async (status, title) => {
    const fetchMock = vi.fn().mockImplementation((url: string) => Promise.resolve(
      url.includes("/imports?")
        ? new Response(JSON.stringify({ detail: `Server rejected upload (${status})` }), { status })
        : routeResponse(url, timeline(), eventPage([])),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderWorkspace();
    await user.upload(screen.getByLabelText("Evidence file"), new File(["[]"], "evidence.json"));
    await user.click(screen.getByRole("button", { name: "Import evidence" }));

    const error = await screen.findByRole("alert");
    expect(within(error).getByRole("heading", { name: title })).toBeInTheDocument();
    expect(error).toHaveTextContent(`Server rejected upload (${status})`);
  });
});
