import { requestApi } from "./client";

export interface Material { id: string; topic: string; page: number; source: string; text: string }
export interface Sample { course: string; label: string; material: Material; stem: string; options: Record<string,string> }
export interface ImportRef { run_id: string; artifact_id: string; version: number }
export interface Receipt {
  run_id: string;
  result: { role: string; status: string; message: string; evidence_refs: string[];
    payload: { verdict?: string; details: Record<string,unknown> } };
  artifacts: { artifact_id: string; version: number; kind: string; data: Record<string,unknown> }[];
  usage: { calls: number; source: string; input_tokens: number|null; output_tokens: number|null };
}
export interface Trace {
  record_id: string; claim: string; relation: string; status: string;
  source_refs: string[]; event_refs: string[]; versions: Omit<ImportRef,"run_id">[];
}
const enc = encodeURIComponent;
export const samples = () => requestApi<Sample[]>("/learning/samples");
export const run = (course: string, role: string, action: string, params: object, refs: string[], id: string) =>
  requestApi<Receipt>(`/courses/${enc(course)}/agents/${enc(role)}/runs`, {
    method: "POST", body: JSON.stringify({ request_id: id, input: {action, params}, refs }),
  });
export const trace = (sid: string, record: string) =>
  requestApi<Trace>(`/consultations/${enc(sid)}/trace/${enc(record)}`);
