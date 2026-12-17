import { request } from "./client";
import type { Incident } from "./incidents";

export function getIncident(incidentId: number): Promise<Incident> {
  return request<Incident>(`/incidents/${incidentId}`);
}
