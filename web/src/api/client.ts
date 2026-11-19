// One small fetch wrapper for the API, GraphQL, and the assistant.
//
// The browser calls /api/... and /assistant-api/... on its own origin. nginx (in
// Docker) or the Vite dev server forwards those to the real services, so the
// API needs no CORS rules and the token never goes to another site.

import type {
  AssistantAnswer,
  Merchant,
  Page,
  Role,
  SavedQuestions,
  ScoreDetails,
  Transaction,
} from "./types";

export const API_BASE = "/api";
export const ASSISTANT_BASE = "/assistant-api";

/** An error the UI can show. status 0 means the request never got an answer. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface LoginResult {
  access_token: string;
  role: Role;
  expires_in: number;
}

/** Filters for GET /transactions. Empty values are left out of the query string. */
export type TransactionQuery = Record<string, string | number | boolean | undefined>;

export function toQueryString(query: TransactionQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

async function send<T>(
  url: string,
  init: RequestInit,
  token: string | null,
  onUnauthorized?: () => void,
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  let res: Response;
  try {
    res = await fetch(url, { ...init, headers });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach the server. Is the stack running?");
  }

  // Every SpendGuard error body is {"error": code, "message": text}.
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const err = (body ?? {}) as { error?: string; message?: string };
    // An expired token: drop the session so the app shows the login page.
    if (res.status === 401 && token && onUnauthorized) onUnauthorized();
    throw new ApiError(
      res.status,
      err.error ?? "http_error",
      err.message ?? `Request failed with status ${res.status}.`,
    );
  }
  return body as T;
}

/** Login does not need a token, so it lives outside the client. */
export function login(username: string, password: string): Promise<LoginResult> {
  return send<LoginResult>(
    `${API_BASE}/auth/login`,
    { method: "POST", body: JSON.stringify({ username, password }) },
    null,
  );
}

interface GraphQLResponse<T> {
  data?: T;
  errors?: { message: string }[];
}

/** Every call the pages make, bound to one session's token. */
export function createClient(token: string, onUnauthorized?: () => void) {
  const get = <T>(url: string) => send<T>(url, { method: "GET" }, token, onUnauthorized);
  const post = <T>(url: string, body: unknown) =>
    send<T>(url, { method: "POST", body: JSON.stringify(body) }, token, onUnauthorized);

  return {
    listTransactions: (query: TransactionQuery) =>
      get<Page<Transaction>>(`${API_BASE}/transactions${toQueryString(query)}`),
    getTransaction: (id: string) =>
      get<Transaction>(`${API_BASE}/transactions/${encodeURIComponent(id)}`),
    getMerchant: (id: string) =>
      get<Merchant>(`${API_BASE}/merchants/${encodeURIComponent(id)}`),
    getScore: (id: string) =>
      get<ScoreDetails>(`${API_BASE}/transactions/${encodeURIComponent(id)}/score`),

    /** POST /graphql. GraphQL returns 200 even for errors, so check "errors" too. */
    graphql: async <T>(query: string, variables: Record<string, unknown> = {}): Promise<T> => {
      const res = await post<GraphQLResponse<T>>(`${API_BASE}/graphql`, { query, variables });
      if (res.errors?.length) {
        throw new ApiError(200, "graphql_error", res.errors.map((e) => e.message).join("; "));
      }
      if (!res.data) throw new ApiError(200, "graphql_error", "GraphQL returned no data.");
      return res.data;
    },

    savedQuestions: () => get<SavedQuestions>(`${ASSISTANT_BASE}/questions`),
    ask: (question: string) => post<AssistantAnswer>(`${ASSISTANT_BASE}/ask`, { question }),
  };
}

export type Client = ReturnType<typeof createClient>;
