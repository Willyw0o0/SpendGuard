import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MAX_CHARS, withoutCodeBlocks } from "../src/pages/AssistantPage";
import { mockFetch, renderApp, type FakeCall } from "./helpers";

const QUESTIONS = ["How many transactions were flagged last week?", "What is the total spend by category?"];

function answer(question: string, overrides: Record<string, unknown> = {}) {
  return {
    question,
    text: "There were 42 flagged transactions.\n\n```sql\nSELECT count(*) AS flagged FROM marts.fct_reviews\n```",
    sql: "SELECT count(*) AS flagged FROM marts.fct_reviews WHERE review_status = 'flagged'",
    columns: ["flagged"],
    rows: [[42]],
    truncated: false,
    steps: [{ tool: "run_query", input: {}, is_error: false, summary: "1 rows in 3 ms" }],
    model_calls: 2,
    usage: {},
    outcome: "answered",
    seconds: 1.25,
    mode: "recorded",
    ...overrides,
  };
}

describe("withoutCodeBlocks", () => {
  it("removes the sql block the model appends, keeps the sentence", () => {
    expect(withoutCodeBlocks("Online retail is highest at 4.8%.\n\n```sql\nSELECT 1\n```")).toBe(
      "Online retail is highest at 4.8%.",
    );
    expect(withoutCodeBlocks("No code here.")).toBe("No code here.");
  });
});

describe("AssistantPage", () => {
  it("shows the recorded mode notice and saved questions", async () => {
    mockFetch({ "GET /assistant-api/questions": { body: { mode: "recorded", questions: QUESTIONS } } });
    renderApp("/assistant");
    expect(await screen.findByText(/Recorded mode/)).toHaveTextContent("scripted recordings");
    expect(screen.getByRole("button", { name: QUESTIONS[0] })).toBeInTheDocument();
    expect(screen.getByText("Saved questions (2)")).toBeInTheDocument();
  });

  it("asks a saved question and shows text, SQL, and rows", async () => {
    const { calls } = mockFetch({
      "GET /assistant-api/questions": { body: { mode: "recorded", questions: QUESTIONS } },
      "POST /assistant-api/ask": (call: FakeCall) => ({ body: answer(call.body.question) }),
    });
    renderApp("/assistant");
    await userEvent.click(await screen.findByRole("button", { name: QUESTIONS[0] }));

    const chat = screen.getByLabelText("Conversation");
    expect(await within(chat).findByText("There were 42 flagged transactions.")).toBeInTheDocument();
    expect(within(chat).getByText(QUESTIONS[0])).toHaveClass("question");
    expect(within(chat).getByText(/SELECT count/)).toBeInTheDocument();
    expect(within(chat).getByRole("columnheader", { name: "flagged" })).toBeInTheDocument();
    expect(within(chat).getByRole("cell", { name: "42" })).toBeInTheDocument();
    expect(within(chat).getByText(/1 tool calls · 1.3 s · answered/)).toBeInTheDocument();
    expect(calls[1].body).toEqual({ question: QUESTIONS[0] });
    expect(calls[1].headers.Authorization).toBe("Bearer test-token");
  });

  it("sends a typed question with Enter and clears the box", async () => {
    const { calls } = mockFetch({
      "GET /assistant-api/questions": { body: { mode: "live", questions: [] } },
      "POST /assistant-api/ask": { body: answer("Top merchant?", { rows: Array.from({ length: 12 }, (_, i) => [i]) }) },
    });
    renderApp("/assistant");
    const box = screen.getByLabelText("Question");
    await userEvent.type(box, "Top merchant?{Enter}");
    expect(await screen.findByText("Showing 10 of 12 rows.")).toBeInTheDocument();
    expect(box).toHaveValue("");
    expect(calls[1].body.question).toBe("Top merchant?");
    expect(screen.queryByText(/Recorded mode/)).not.toBeInTheDocument();
  });

  it("shows answers the assistant could not give, and request errors", async () => {
    mockFetch({
      "GET /assistant-api/questions": { body: { mode: "recorded", questions: [] } },
      "POST /assistant-api/ask": [
        { body: answer("x", { outcome: "no_recording", text: "No recording for this question.", sql: null, columns: [], rows: [] }) },
        { status: 403, body: { error: "forbidden", message: "The assistant needs role analyst or admin." } },
      ],
    });
    renderApp("/assistant");
    await userEvent.type(screen.getByLabelText("Question"), "Unknown question{Enter}");
    expect(await screen.findByText("No recording for this question.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Question"), "Again{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("The assistant needs role analyst or admin.");
  });

  it("limits questions to the server maximum and blocks empty ones", async () => {
    mockFetch({ "GET /assistant-api/questions": { body: { mode: "recorded", questions: [] } } });
    renderApp("/assistant");
    const box = screen.getByLabelText("Question");
    expect(box).toHaveAttribute("maxLength", String(MAX_CHARS));
    expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled();
    await userEvent.type(box, "   ");
    expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled();
  });
});
