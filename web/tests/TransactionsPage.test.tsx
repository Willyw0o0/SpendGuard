import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockFetch, renderApp, txn } from "./helpers";

function page(items: unknown[], total = items.length, offset = 0) {
  return { items, total, limit: 25, offset };
}

describe("TransactionsPage", () => {
  it("lists transactions with amount, score, and review status", async () => {
    mockFetch({
      "GET /api/transactions": {
        body: page([
          txn(),
          txn({
            transaction_id: "22222222-2222-4222-8222-222222222222",
            amount: "2400.00",
            category: "gift_cards",
            fraud_score: "0.9100",
            model_alert: true,
            review_status: "pending",
          }),
        ]),
      },
    });
    renderApp("/transactions");
    const rows = await screen.findAllByRole("row");
    expect(rows).toHaveLength(3); // header plus two
    const alert = within(rows[2]);
    expect(alert.getByText("$2,400.00")).toBeInTheDocument();
    expect(alert.getByText("gift cards")).toBeInTheDocument();
    expect(alert.getByText("91.0%")).toHaveClass("danger");
    expect(alert.getByText("pending")).toBeInTheDocument();
    expect(screen.getByText("Showing 1 to 2 of 2")).toBeInTheDocument();
    expect(within(rows[1]).getByRole("link")).toHaveAttribute(
      "href",
      "/transactions/11111111-1111-4111-8111-111111111111",
    );
  });

  it("sends the chosen filters to the API", async () => {
    const { calls } = mockFetch({ "GET /api/transactions": { body: page([txn()]) } });
    renderApp("/transactions");
    await screen.findByText("Showing 1 to 1 of 1");

    await userEvent.selectOptions(screen.getByLabelText("Category"), "crypto");
    await userEvent.selectOptions(screen.getByLabelText("Model alert"), "true");
    await userEvent.type(screen.getByLabelText("Country"), "gb");
    await userEvent.type(screen.getByLabelText("Min amount"), "100");
    await userEvent.type(screen.getByLabelText("From"), "2026-11-01");
    await userEvent.selectOptions(screen.getByLabelText("Sort"), "score");
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(calls).toHaveLength(2));
    const q = calls[1].query;
    expect(q.get("category")).toBe("crypto");
    expect(q.get("model_alert")).toBe("true");
    expect(q.get("country")).toBe("GB");
    expect(q.get("min_amount")).toBe("100");
    expect(q.get("start")).toBe("2026-11-01T00:00:00Z");
    expect(q.get("sort")).toBe("score");
    expect(q.get("offset")).toBe("0");
    expect(q.has("review_status")).toBe(false); // empty filters are left out
  });

  it("pages through results", async () => {
    const items = Array.from({ length: 25 }, (_, i) =>
      txn({ transaction_id: `00000000-0000-4000-8000-${String(i).padStart(12, "0")}` }),
    );
    const { calls } = mockFetch({
      "GET /api/transactions": [{ body: page(items, 30) }, { body: page(items.slice(0, 5), 30, 25) }],
    });
    renderApp("/transactions");
    await screen.findByText("Showing 1 to 25 of 30");
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Showing 26 to 30 of 30");
    expect(calls[1].query.get("offset")).toBe("25");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("reads filters from the URL", async () => {
    const { calls } = mockFetch({ "GET /api/transactions": { body: page([]) } });
    renderApp("/transactions?review_status=flagged&category=travel");
    expect(await screen.findByText("No transactions match these filters.")).toBeInTheDocument();
    expect(calls[0].query.get("review_status")).toBe("flagged");
    expect(screen.getByLabelText("Category")).toHaveValue("travel");
  });

  it("shows API validation errors", async () => {
    mockFetch({
      "GET /api/transactions": {
        status: 400,
        body: { error: "validation_error", message: "min_amount must not exceed max_amount" },
      },
    });
    renderApp("/transactions?min_amount=10&max_amount=1");
    expect(await screen.findByRole("alert")).toHaveTextContent("min_amount must not exceed max_amount");
  });
});
