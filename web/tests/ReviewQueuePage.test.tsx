import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockFetch, renderApp, type FakeCall } from "./helpers";

function item(id: string, overrides: Record<string, unknown> = {}) {
  return {
    transactionId: id,
    amount: "980.00",
    currency: "USD",
    category: "gift_cards",
    country: "NG",
    device: "web_mobile",
    occurredAt: "2026-11-02T03:10:00+00:00",
    queuedAt: "2026-11-02T03:10:01+00:00",
    reviewReasons: ["high_risk_category", "foreign_country"],
    fraudScore: "0.9400",
    modelAlert: true,
    scoreReasons: ["is_foreign", "card_txns_10m"],
    merchant: { name: "Gift Hub" },
    card: { cardLast4: "4242", cardType: "credit" },
    ...overrides,
  };
}

const A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

/** One GraphQL handler: queue queries get the queue, mutations echo the decision. */
function graphql(queue: unknown[], total = queue.length) {
  return (call: FakeCall) => {
    if (call.body.query.includes("mutation")) {
      const status = call.body.variables.decision === "approve" ? "approved" : "flagged";
      return { body: { data: { reviewTransaction: { transactionId: call.body.variables.id, reviewStatus: status } } } };
    }
    return { body: { data: { transactions: { total, items: queue } } } };
  };
}

describe("ReviewQueuePage (GraphQL)", () => {
  it("loads pending transactions by highest score with merchant and card", async () => {
    const { calls } = mockFetch({ "POST /api/graphql": graphql([item(A), item(B, { fraudScore: "0.5000", modelAlert: false })]) });
    renderApp("/review");

    const first = await screen.findByRole("listitem", { name: `Transaction ${A}` });
    expect(within(first).getByText("Gift Hub")).toBeInTheDocument();
    expect(within(first).getByText("94.0%")).toHaveClass("danger");
    expect(within(first).getByText(/credit ending 4242/)).toBeInTheDocument();
    expect(within(first).getByText("high risk category")).toBeInTheDocument();
    expect(within(first).getByText("is foreign")).toBeInTheDocument();
    expect(screen.getByText("2 pending")).toBeInTheDocument();

    const { query, variables } = calls[0].body;
    expect(query).toContain("transactions(filter: $filter");
    expect(query).toContain("merchant { name }");
    expect(variables).toEqual({ filter: { reviewStatus: "pending", sort: "score" }, limit: 20 });
    expect(calls[0].headers.Authorization).toBe("Bearer test-token");
  });

  it("approves with a note and removes the row", async () => {
    const { calls } = mockFetch({ "POST /api/graphql": graphql([item(A), item(B)]) });
    renderApp("/review");
    const row = await screen.findByRole("listitem", { name: `Transaction ${A}` });

    await userEvent.type(within(row).getByLabelText("Note"), "Customer confirmed");
    await userEvent.click(within(row).getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(screen.queryByRole("listitem", { name: `Transaction ${A}` })).not.toBeInTheDocument());
    expect(screen.getByRole("status")).toHaveTextContent("Approved $980.00 at Gift Hub.");
    expect(screen.getByText("1 pending")).toBeInTheDocument();
    const mutation = calls.find((c) => c.body.query.includes("mutation"))!;
    expect(mutation.body.query).toContain("reviewTransaction(transactionId: $id");
    expect(mutation.body.variables).toEqual({ id: A, decision: "approve", note: "Customer confirmed" });
  });

  it("flags without a note", async () => {
    const { calls } = mockFetch({ "POST /api/graphql": graphql([item(A), item(B)]) });
    renderApp("/review");
    const row = await screen.findByRole("listitem", { name: `Transaction ${B}` });
    await userEvent.click(within(row).getByRole("button", { name: "Flag" }));
    expect(await screen.findByText("Flagged $980.00 at Gift Hub.")).toBeInTheDocument();
    expect(calls[1].body.variables).toEqual({ id: B, decision: "flag", note: null });
  });

  it("filters to model alerts and sorts by oldest", async () => {
    const { calls } = mockFetch({ "POST /api/graphql": graphql([]) });
    renderApp("/review");
    expect(await screen.findByText("Nothing to review. The queue is empty.")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Model alerts only"));
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1].body.variables.filter).toEqual({ reviewStatus: "pending", sort: "score", modelAlert: true });
    await userEvent.selectOptions(screen.getByLabelText("Sort"), "oldest");
    await waitFor(() => expect(calls).toHaveLength(3));
    expect(calls[2].body.variables.filter.sort).toBe("oldest");
  });

  it("shows GraphQL errors and keeps the row", async () => {
    mockFetch({
      "POST /api/graphql": (call: FakeCall) =>
        call.body.query.includes("mutation")
          ? { body: { data: null, errors: [{ message: "decision must be 'approve' or 'flag'" }] } }
          : { body: { data: { transactions: { total: 1, items: [item(A)] } } } },
    });
    renderApp("/review");
    const row = await screen.findByRole("listitem", { name: `Transaction ${A}` });
    await userEvent.click(within(row).getByRole("button", { name: "Flag" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("decision must be 'approve' or 'flag'");
    expect(screen.getByRole("listitem", { name: `Transaction ${A}` })).toBeInTheDocument();
  });

  it("loads the next batch when the visible queue is cleared", async () => {
    const { calls } = mockFetch({
      "POST /api/graphql": (call: FakeCall) => {
        if (call.body.query.includes("mutation")) {
          return { body: { data: { reviewTransaction: { transactionId: A, reviewStatus: "approved" } } } };
        }
        const queries = calls.filter((c) => !c.body.query.includes("mutation")).length;
        const items = queries === 1 ? [item(A)] : [item(B)];
        return { body: { data: { transactions: { total: queries === 1 ? 2 : 1, items } } } };
      },
    });
    renderApp("/review");
    const row = await screen.findByRole("listitem", { name: `Transaction ${A}` });
    await userEvent.click(within(row).getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("listitem", { name: `Transaction ${B}` })).toBeInTheDocument();
  });
});
