import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockFetch, renderApp, txn } from "./helpers";

const ID = "11111111-1111-4111-8111-111111111111";

function score(overrides: Record<string, unknown> = {}) {
  return {
    transaction_id: ID,
    fraud_score: "0.8123",
    model_version: "rf-v1",
    model_alert: true,
    scored_at: "2026-11-02T14:05:01+00:00",
    threshold: 0.4368,
    reasons: [
      {
        feature: "speed_kmh",
        description: "Speed from previous purchase in km/h",
        value: 4800,
        typical: 0,
        impact: 0.31,
      },
      { feature: "is_foreign", description: "Purchase outside home country", value: 1, typical: 0, impact: 0.12 },
    ],
    details_from: "scorer",
    ...overrides,
  };
}

describe("ScoreDetailsPage", () => {
  it("shows the score, threshold, and each reason with values", async () => {
    const { calls } = mockFetch({
      [`GET /api/transactions/${ID}`]: { body: txn({ fraud_score: "0.8123", model_alert: true }) },
      [`GET /api/transactions/${ID}/score`]: { body: score() },
      "GET /api/merchants/mer_001": { body: { merchant_id: "mer_001", name: "Gift Hub", category: "gift_cards", country: "US" } },
    });
    renderApp(`/transactions/${ID}`);

    expect(await screen.findByRole("heading", { name: "$125.50 at Gift Hub" })).toBeInTheDocument();
    expect(screen.getByText("The model raised an alert.")).toBeInTheDocument();
    expect(screen.getByText("81.2%")).toHaveClass("danger");
    expect(screen.getByRole("meter", { name: "Fraud score" })).toHaveAttribute("aria-valuenow", "0.8123");
    expect(screen.getByText(/alert threshold 43.7%/)).toBeInTheDocument();
    expect(screen.getByText("Speed from previous purchase in km/h")).toBeInTheDocument();
    expect(screen.getByText("4800")).toBeInTheDocument();
    expect(screen.getByText("+31.0%")).toBeInTheDocument();
    expect(screen.queryByText(/only the stored reason names/)).not.toBeInTheDocument();
    expect(calls.map((c) => c.path).sort()).toEqual([
      "/api/merchants/mer_001",
      `/api/transactions/${ID}`,
      `/api/transactions/${ID}/score`,
    ]);
  });

  it("falls back to stored reason names when the scorer is down", async () => {
    mockFetch({
      "GET /api/merchants/mer_001": { status: 404, body: { error: "not_found" } },
      [`GET /api/transactions/${ID}`]: { body: txn() },
      [`GET /api/transactions/${ID}/score`]: {
        body: score({ threshold: null, details_from: "stored", reasons: [{ feature: "is_foreign" }] }),
      },
    });
    renderApp(`/transactions/${ID}`);
    expect(await screen.findByText("is_foreign")).toBeInTheDocument();
    expect(screen.getByText(/only the stored reason names/)).toBeInTheDocument();
    expect(screen.queryByText(/alert threshold/)).not.toBeInTheDocument();
    // The merchant lookup failed, so the heading keeps the merchant id.
    expect(screen.getByRole("heading", { name: "$125.50 at mer_001" })).toBeInTheDocument();
  });

  it("explains a transaction without a score", async () => {
    mockFetch({
      "GET /api/merchants/mer_001": { status: 404, body: { error: "not_found" } },
      [`GET /api/transactions/${ID}`]: { body: txn({ txn_type: "refund", fraud_score: null }) },
      [`GET /api/transactions/${ID}/score`]: {
        body: score({ fraud_score: null, model_alert: null, model_version: null, threshold: null, reasons: [], details_from: "stored" }),
      },
    });
    renderApp(`/transactions/${ID}`);
    expect(await screen.findByText(/has no fraud score/)).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });

  it("shows review details for a reviewed transaction", async () => {
    mockFetch({
      "GET /api/merchants/mer_001": { status: 404, body: { error: "not_found" } },
      [`GET /api/transactions/${ID}`]: {
        body: txn({ review_status: "flagged", review_reasons: ["high_amount"], reviewed_by: "analyst", review_note: "Stolen card" }),
      },
      [`GET /api/transactions/${ID}/score`]: { body: score() },
    });
    renderApp(`/transactions/${ID}`);
    expect(await screen.findByText(/rules: high amount/)).toHaveTextContent('by analyst: "Stolen card"');
  });

  it("shows a not found error with a way back", async () => {
    mockFetch({
      [`GET /api/transactions/${ID}`]: { status: 404, body: { error: "not_found", message: "Transaction not found." } },
      [`GET /api/transactions/${ID}/score`]: { status: 404, body: { error: "not_found", message: "Transaction not found." } },
    });
    renderApp(`/transactions/${ID}`);
    expect(await screen.findByRole("alert")).toHaveTextContent("Transaction not found.");
    expect(screen.getByRole("link", { name: "Back to transactions" })).toBeInTheDocument();
  });

  it("is reachable from the explorer", async () => {
    mockFetch({
      "GET /api/merchants/mer_001": { status: 404, body: { error: "not_found" } },
      "GET /api/transactions": { body: { items: [txn()], total: 1, limit: 25, offset: 0 } },
      [`GET /api/transactions/${ID}`]: { body: txn() },
      [`GET /api/transactions/${ID}/score`]: { body: score({ model_alert: false, fraud_score: "0.1200", reasons: [] }) },
    });
    renderApp("/transactions");
    await userEvent.click(await screen.findByRole("link", { name: "2026-11-02 14:05 UTC" }));
    expect(await screen.findByText("Below the alert threshold.")).toBeInTheDocument();
    expect(screen.getByText(/No single feature moved the score/)).toBeInTheDocument();
  });
});
