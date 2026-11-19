// Test helpers: a fake fetch and a way to render the whole app at a URL.
//
// The fake fetch answers by "METHOD path" so each test lists the calls it
// expects. Any other call fails the test loudly instead of hanging.

import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { App } from "../src/App";
import type { Session } from "../src/api/types";
import { AuthProvider } from "../src/auth/AuthContext";

export const SESSION: Session = { token: "test-token", username: "analyst", role: "analyst" };

export interface FakeCall {
  method: string;
  url: string;
  path: string;
  query: URLSearchParams;
  headers: Record<string, string>;
  body: any;
}

type Answer = { status?: number; body: unknown } | ((call: FakeCall) => { status?: number; body: unknown });

/** Replace global fetch. Keys are "GET /api/transactions" (path without query string). */
export function mockFetch(routes: Record<string, Answer | Answer[]>) {
  const calls: FakeCall[] = [];
  const used: Record<string, number> = {};
  const fn = jest.fn(async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost");
    const call: FakeCall = {
      method: (init.method ?? "GET").toUpperCase(),
      url: input,
      path: url.pathname,
      query: url.searchParams,
      headers: (init.headers ?? {}) as Record<string, string>,
      body: init.body ? JSON.parse(String(init.body)) : null,
    };
    calls.push(call);
    const key = `${call.method} ${call.path}`;
    let answer = routes[key];
    if (answer === undefined) throw new Error(`Unexpected fetch: ${key}`);
    // A list answers in order, then repeats its last entry.
    if (Array.isArray(answer)) {
      const i = Math.min(used[key] ?? 0, answer.length - 1);
      used[key] = (used[key] ?? 0) + 1;
      answer = answer[i];
    }
    const { status = 200, body } = typeof answer === "function" ? answer(call) : answer;
    return {
      ok: status >= 200 && status < 300,
      status,
      json: async () => body,
    } as Response;
  });
  globalThis.fetch = fn as unknown as typeof fetch;
  return { fn, calls };
}

/** Render the real routes at a URL, logged in unless session is null. */
export function renderApp(path: string, session: Session | null = SESSION) {
  return render(
    <AuthProvider initialSession={session}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </AuthProvider>,
  );
}

export function txn(overrides: Record<string, unknown> = {}) {
  return {
    transaction_id: "11111111-1111-4111-8111-111111111111",
    card_id: "card_001",
    user_id: "usr_001",
    merchant_id: "mer_001",
    amount: "125.50",
    currency: "USD",
    category: "electronics",
    country: "US",
    device: "web_desktop",
    txn_type: "purchase",
    occurred_at: "2026-11-02T14:05:00+00:00",
    review_status: "none",
    review_reasons: [],
    queued_at: null,
    reviewed_at: null,
    reviewed_by: null,
    review_note: null,
    fraud_score: "0.1200",
    model_version: "rf-v1",
    model_alert: false,
    score_reasons: [],
    scored_at: "2026-11-02T14:05:01+00:00",
    ...overrides,
  };
}
