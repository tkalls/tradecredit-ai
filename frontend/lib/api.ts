// The JSON the API speaks, matched by hand to backend/app/api/schemas.py.

export type State =
  | "RECEIVED"
  | "PARSING"
  | "EXTRACTING"
  | "NEEDS_REVIEW_EXTRACTION"
  | "SCORING"
  | "DECIDING"
  | "NEEDS_REVIEW_DECISION"
  | "DECIDED"
  | "FAILED";

export type Outcome = "FUND" | "REFER" | "DECLINE";

export type Money = { amount: string; currency: string };

export type Summary = {
  id: string;
  state: State;
  applicant_name: string | null;
  requested: Money | null;
  outcome: Outcome | null;
  updated_at: string | null;
};

export type Transition = { from: State; to: State; actor: string; reason: string; at: string };

export type Box = { x0: number; y0: number; x1: number; y1: number };

export type Place = { document: string; page: number; quote: string; boxes: Box[] };

export type Kind = "text" | "int" | "date" | "money";

export type Field = {
  name: string;
  label: string;
  kind: Kind;
  value: string | null;
  currency: string | null;
  verdict: string; // checks get added on the backend, so words.ts has an answer for a new one
  needs_review: boolean;
  place: Place | null;
  corrected: { actor: string; reason: string; at: string } | null;
};

export type Alert = { verdict: string; message: string; place: Place | null };

export type HardStop = {
  rule: string;
  outcome: Outcome;
  clause: string;
  reason: string;
  fields: string[];
};

export type Factor = {
  name: string;
  label: string;
  value: string | null;
  points: number;
  max_points: number;
  clause: string;
  reason: string;
  fields: string[];
};

export type Score = {
  outcome: Outcome;
  score: number;
  hard_stops: HardStop[];
  factors: Factor[];
  missing: string[];
  version: string;
  scored_on: string;
};

export type Reason = {
  text: string;
  clause: string;
  clause_title: string;
  clause_text: string;
  fields: string[];
};

export type Decision = {
  proposed: Outcome;
  final: Outcome | null;
  reasons: Reason[];
  memo: string;
  override: { outcome: Outcome; actor: string; reason: string; at: string } | null;
};

export type Detail = {
  id: string;
  state: State;
  version: number;
  history: Transition[];
  documents: { name: string; pages: number }[];
  fields: Field[];
  alerts: Alert[];
  score: Score | null;
  decision: Decision | null;
};

export type Correction = { field: string; value: string | null; currency: string | null };

export type ExtractionReview = { version: number; reason: string; corrections: Correction[] };

export type OfficerDecision = { version: number; reason: string; outcome: "FUND" | "DECLINE" };

export class ApiError extends Error {
  readonly status: number; // 0: nothing answered

  constructor(status: number) {
    super(`The API answered ${status}`);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init).catch(() => {
    throw new ApiError(0);
  });
  if (!response.ok) throw new ApiError(response.status);
  return response.json() as Promise<T>;
}

function act(path: string, officer: string, body: unknown): Promise<unknown> {
  return call(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Officer": officer },
    body: JSON.stringify(body),
  });
}

const at = (id: string) => `/applications/${encodeURIComponent(id)}`;

export const api = {
  list: () => call<{ items: Summary[] }>("/applications"),
  detail: (id: string) => call<Detail>(at(id)),
  upload: (files: File[]) => {
    const body = new FormData();
    for (const file of files) body.append("files", file);
    return call<{ application_id: string }>("/applications", { method: "POST", body });
  },
  review: (id: string, officer: string, body: ExtractionReview) =>
    act(`${at(id)}/extraction-review`, officer, body),
  decide: (id: string, officer: string, body: OfficerDecision) =>
    act(`${at(id)}/decision`, officer, body),
};

export const pageImage = (id: string, document: string, page: number) =>
  `/api${at(id)}/documents/${encodeURIComponent(document)}/pages/${page}`;
