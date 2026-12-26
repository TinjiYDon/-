/** Browser API client — paths must match backend OpenAPI / PR checklist. */

const JSON_HEADERS = { "Content-Type": "application/json" };

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

export async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const TOKEN_KEY = "zhixue.web.access_token";

export function getAccessToken(): string {
  return sessionStorage.getItem(TOKEN_KEY) ?? "";
}

export function setAccessToken(token: string) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

function authHeaders() {
  const token = getAccessToken();
  return token ? { ...JSON_HEADERS, Authorization: `Bearer ${token}` } : JSON_HEADERS;
}

export async function requestApi<T>(path: string, options?: RequestInit): Promise<T> {
  return parse<T>(await fetch(`/api/v1${path}`, { ...options, headers: authHeaders() }));
}

export function loginWithCode(code: string) {
  return requestApi<{ access_token: string }>("/auth/login", {
    method: "POST", body: JSON.stringify({ code }),
  });
}

export async function fetchHealth(): Promise<unknown> {
  const res = await fetch("/health");
  return parse(res);
}

export async function fetchCourses(): Promise<Array<{ id: string; title: string }>> {
  const res = await fetch("/api/v1/courses");
  return parse(res);
}

export interface TimelineCue {
  t_start: number;
  t_end: number;
  text: string;
}

export interface TimelineSlide {
  page: number;
  t_start: number;
  title: string;
  image_url?: string | null;
}

export interface TimelineResponse {
  course_id: string;
  status: string;
  duration_sec: number;
  cues: TimelineCue[];
  slides: TimelineSlide[];
  message?: string | null;
}

export interface AskResponse {
  course_id: string;
  answer: string;
  sources: string[];
}

export async function fetchTimeline(courseId: string): Promise<TimelineResponse> {
  const res = await fetch(`/api/v1/courses/${encodeURIComponent(courseId)}/timeline`);
  return parse(res);
}

export async function loadTimelineFromFixture(courseId: string): Promise<TimelineResponse> {
  const res = await fetch(
    `/api/v1/courses/${encodeURIComponent(courseId)}/timeline/from-fixture`,
    { method: "POST", headers: authHeaders() },
  );
  return parse(res);
}

export async function askCourse(courseId: string, question: string): Promise<AskResponse> {
  const res = await fetch(`/api/v1/courses/${encodeURIComponent(courseId)}/ask`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ question }),
  });
  return parse(res);
}
