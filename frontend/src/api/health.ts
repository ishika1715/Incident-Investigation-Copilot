import { ApiError, type HealthResponse } from "./types";
import { request } from "./client";

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== "object" || value === null) return false;
  const health = value as Record<string, unknown>;
  return (
    (health.status === "ok" || health.status === "degraded") &&
    typeof health.app_name === "string" &&
    typeof health.version === "string" &&
    typeof health.environment === "string" &&
    (health.database === "ok" || health.database === "unavailable") &&
    typeof health.timestamp === "string" &&
    Number.isFinite(Date.parse(health.timestamp))
  );
}

function assertHealthyResponse(value: unknown, status: number): HealthResponse {
  if (!isHealthResponse(value)) {
    throw new ApiError("The server returned an unexpected health response.", {
      kind: "invalid_response",
      status,
      payload: value,
    });
  }

  const healthy = status === 200 && value.status === "ok" && value.database === "ok";
  const degraded = status === 503 && value.status === "degraded" && value.database === "unavailable";
  if (!healthy && !degraded) {
    throw new ApiError("The server returned an unexpected health status.", {
      kind: "invalid_response",
      status,
      payload: value,
    });
  }
  return value;
}

export async function getHealth(): Promise<HealthResponse> {
  try {
    const response = await request<unknown>("/health");
    return assertHealthyResponse(response, 200);
  } catch (error) {
    if (error instanceof ApiError && error.kind === "http" && error.status === 503) {
      return assertHealthyResponse(error.payload, 503);
    }
    throw error;
  }
}
