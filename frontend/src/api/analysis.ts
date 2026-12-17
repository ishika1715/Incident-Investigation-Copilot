import { request } from "./client";

export type AnalysisOutcome = "hypotheses_ranked" | "inconclusive" | "insufficient_evidence";

export interface AnalysisObservation {
  id: string;
  kind: string;
  statement: string;
  event_ids: number[];
}

export interface AnalysisCorrelation {
  id: string;
  kind: string;
  basis: string[];
  event_ids: number[];
  services: string[];
  start: string | null;
  end: string | null;
  description: string;
  caveat: string | null;
}

export interface AnalysisCallEdge {
  caller: string;
  callee: string;
  basis: "message_mention" | "trace_order";
  event_ids: number[];
}

export interface AnalysisIncidentContext {
  id: number;
  reference: string;
  title: string;
  severity: string;
  detected_at: string;
  primary_service: string | null;
  onset_at: string | null;
  onset_window_start: string;
}

export type HypothesisStatus = "proposed" | "supported" | "refuted";
export type HypothesisEvidenceRelation = "supports" | "contradicts" | "neutral";

export interface HypothesisFactor {
  code: string;
  points: number;
  basis: string;
  relation: "supports" | "contradicts";
  explanation: string;
  event_ids: number[];
}

export interface HypothesisEvidenceLink {
  event_id: number;
  relation: HypothesisEvidenceRelation;
  weight: number;
  rationale: string;
}

export interface AnalysisHypothesis {
  rank: number;
  key: string;
  rule_id: string;
  title: string;
  statement: string;
  subject: string | null;
  status: HypothesisStatus;
  score: number;
  confidence: number;
  support_points: number;
  contradiction_points: number;
  correlational_points: number;
  corroborating_points: number;
  correlation_only: boolean;
  notes: string[];
  factors: HypothesisFactor[];
  evidence_links: HypothesisEvidenceLink[];
  supporting_event_ids: number[];
  contradicting_event_ids: number[];
  suggested_checks: string[];
  related_hypotheses: string[];
}

export interface AnalysisResult {
  engine_version: string;
  evidence_digest: string;
  event_count: number;
  incident: AnalysisIncidentContext;
  outcome: AnalysisOutcome;
  summary: string;
  caveats: string[];
  observations?: AnalysisObservation[];
  correlations?: AnalysisCorrelation[];
  call_edges?: AnalysisCallEdge[];
  hypotheses: AnalysisHypothesis[];
  insufficient_evidence: { reasons: string[] } | null;
  inconclusive: Record<string, unknown> | null;
  missing_information?: string[];
  suggested_checks?: string[];
  timeline: Record<string, unknown>;
}

export interface AnalysisRunRead {
  id: number;
  incident_id: number;
  engine_version: string;
  evidence_digest: string;
  result_digest: string;
  event_count: number;
  outcome: AnalysisOutcome;
  result: AnalysisResult;
  created_at: string;
}

export interface AnalysisResponse extends AnalysisRunRead {
  reused: boolean;
  report_version: number | null;
}

export function getLatestAnalysis(incidentId: number): Promise<AnalysisRunRead> {
  return request<AnalysisRunRead>(`/incidents/${incidentId}/analysis`);
}

export function runIncidentAnalysis(incidentId: number): Promise<AnalysisResponse> {
  return request<AnalysisResponse>(`/incidents/${incidentId}/analysis`, { method: "POST" });
}
