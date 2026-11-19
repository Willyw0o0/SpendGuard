// Shapes of the JSON the API and the assistant return.
// Money and scores arrive as strings (the API sends Decimal as text so cents
// are never rounded by a float), so they are typed as string here.

export type Role = "analyst" | "admin";

export interface Session {
  token: string;
  username: string;
  role: Role;
}

export type ReviewStatus = "none" | "pending" | "approved" | "flagged";

export interface Transaction {
  transaction_id: string;
  card_id: string;
  user_id: string;
  merchant_id: string;
  amount: string;
  currency: string;
  category: string;
  country: string;
  device: string;
  txn_type: "purchase" | "refund";
  occurred_at: string;
  review_status: ReviewStatus;
  review_reasons: string[];
  queued_at: string | null;
  reviewed_at: string | null;
  reviewed_by: string | null;
  review_note: string | null;
  fraud_score: string | null;
  model_version: string | null;
  model_alert: boolean | null;
  score_reasons: string[] | null;
  scored_at: string | null;
}

export interface Merchant {
  merchant_id: string;
  name: string;
  category: string;
  country: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/** One reason behind a score. Only "feature" is stored; the rest come from the scorer. */
export interface ScoreReason {
  feature: string;
  description?: string;
  value?: number;
  typical?: number;
  impact?: number;
}

export interface ScoreDetails {
  transaction_id: string;
  fraud_score: string | null;
  model_version: string | null;
  model_alert: boolean | null;
  scored_at: string | null;
  threshold: number | null;
  reasons: ScoreReason[];
  details_from: "stored" | "scorer";
}

export interface AssistantStep {
  tool: string;
  input: Record<string, unknown>;
  is_error: boolean;
  summary: string;
}

export interface AssistantAnswer {
  question: string;
  text: string;
  sql: string | null;
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
  steps: AssistantStep[];
  outcome: string;
  seconds: number;
  mode: string;
}

export interface SavedQuestions {
  mode: string;
  questions: string[];
}
