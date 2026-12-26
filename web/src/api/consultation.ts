import { requestApi } from "./client";

export type Variant = "overturn" | "uphold" | "pending";
type Status = "ready" | "processing" | "completed" | "needs_review" | "failed";

export interface CaseSnapshot {
  variant: Variant;
  execution_mode?: "demo" | "model";
  question: { id: string; stem: string };
  answer: string;
  rubric: Record<string, string> | null;
  initial_grade: {
    id: string; score: number; max_score: number; deduction?: string; reason?: string; source: string;
  };
  learner_state: Record<string, string>;
  materials: { id: string; locator: string; text: string }[];
}

interface StateChange {
  before: Record<string, string>;
  after: Record<string, string>;
  active_grade_id: string | null;
  withdrawn_ids: string[];
  evidence_refs: string[];
}

interface Consultation {
  session_id: string;
  status: Status;
  initial_state: CaseSnapshot;
}

export interface Summary extends Consultation {
  verdict: Variant | null;
  state_change: StateChange | null;
  evidence_refs: string[];
  unresolved: string[];
}

export interface ReviewEvent {
  seq: number;
  kind: "challenge" | "decision" | "receipt" | "state_change" | "model_call" | "error";
  author: string;
  content: string;
  refs: string[];
  payload: Record<string, unknown>;
  created_at: string;
}

const sessionPath = (id: string) => `/consultations/${encodeURIComponent(id)}`;

export function createConsultation(course: string, variant: Variant) {
  return requestApi<Consultation>(`/courses/${encodeURIComponent(course)}/consultations`, {
    method: "POST",
    body: JSON.stringify({ case_id: "c4", variant, mode: "review", goal: "复核判分依据" }),
  });
}

export function submitChallenge(id: string, requestId: string, content: string) {
  return requestApi<{ seq: number }>(`${sessionPath(id)}/events`, {
    method: "POST",
    body: JSON.stringify({ request_id: requestId, kind: "challenge", content }),
  });
}

export function getEvents(id: string, after: number, signal?: AbortSignal) {
  return requestApi<ReviewEvent[]>(`${sessionPath(id)}/events?after=${after}`, { signal });
}

export function getSummary(id: string, signal?: AbortSignal) {
  return requestApi<Summary>(`${sessionPath(id)}/summary`, { signal });
}
