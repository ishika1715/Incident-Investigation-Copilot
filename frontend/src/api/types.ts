export interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  version: string;
  environment: string;
  database: "ok" | "unavailable";
  timestamp: string;
}

export type ApiErrorKind = "network" | "http" | "invalid_response";

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | undefined;
  readonly payload: unknown;

  constructor(
    message: string,
    options: { kind: ApiErrorKind; status?: number; payload?: unknown },
  ) {
    super(message);
    this.name = "ApiError";
    this.kind = options.kind;
    this.status = options.status;
    this.payload = options.payload;
  }
}
