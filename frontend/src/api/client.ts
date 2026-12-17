import { ApiError } from "./types";

const API_BASE_URL = "/api/v1";

function errorMessage(payload: unknown, fallback: string): string {
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    const detail = payload.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
  }
  return fallback;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetchApiResponse(path, init, "application/json");

  const body = await response.text();
  let payload: unknown;
  try {
    payload = body ? JSON.parse(body) : undefined;
  } catch {
    throw new ApiError("The server returned an invalid response.", {
      kind: "invalid_response",
      status: response.status,
    });
  }

  if (!response.ok) throwHttpError(response, payload);

  if (payload === undefined) {
    throw new ApiError("The server returned an empty response.", {
      kind: "invalid_response",
      status: response.status,
    });
  }

  return payload as T;
}

async function fetchApiResponse(path: string, init: RequestInit | undefined, accept: string): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: { Accept: accept, ...init?.headers },
    });
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : "Network request failed";
    throw new ApiError(message, { kind: "network" });
  }
}

function throwHttpError(response: Response, payload: unknown): never {
  throw new ApiError(errorMessage(payload, `Request failed with HTTP ${response.status}.`), {
    kind: "http",
    status: response.status,
    payload,
  });
}

/** Reads a successful API response as raw text while preserving shared network and HTTP errors. */
export async function requestText(path: string, init?: RequestInit): Promise<string> {
  const response = await fetchApiResponse(path, init, "text/markdown");
  const body = await response.text();
  if (!response.ok) {
    let payload: unknown;
    try { payload = body ? JSON.parse(body) : undefined; } catch { payload = undefined; }
    throwHttpError(response, payload);
  }
  return body;
}

export { API_BASE_URL };
