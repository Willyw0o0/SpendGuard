// Chat panel for the SQL assistant (POST /assistant-api/ask).
// Each answer shows the text, the SQL that ran, and the first rows, so an
// analyst can check the query instead of trusting the sentence.

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { AssistantAnswer } from "../api/types";
import { useClient } from "../auth/AuthContext";
import { ErrorMessage } from "../components/Status";

export const MAX_CHARS = 500; // same limit as the assistant server
const ROWS_SHOWN = 10;

interface Turn {
  id: number;
  question: string;
  answer?: AssistantAnswer;
  error?: unknown;
}

/** The prompt asks the model to end with its SQL in a ```sql block. The page
 * shows the SQL under its own toggle, so remove code blocks from the text. */
export function withoutCodeBlocks(text: string): string {
  return text.replace(/```[a-z]*\s[\s\S]*?```/gi, "").trim();
}

function Answer({ answer }: { answer: AssistantAnswer }) {
  const ok = answer.outcome === "answered";
  return (
    <div className={`answer ${ok ? "" : "warn"}`}>
      <p>{answer.sql ? withoutCodeBlocks(answer.text) : answer.text}</p>
      {answer.sql && (
        <details>
          <summary>SQL</summary>
          <pre>{answer.sql}</pre>
        </details>
      )}
      {answer.columns.length > 0 && answer.rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {answer.columns.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {answer.rows.slice(0, ROWS_SHOWN).map((row, i) => (
                <tr key={i}>
                  {row.map((cell, j) => (
                    <td key={j}>{cell === null ? "" : String(cell)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {answer.rows.length > ROWS_SHOWN && (
            <p className="muted small">
              Showing {ROWS_SHOWN} of {answer.rows.length}
              {answer.truncated ? "+" : ""} rows.
            </p>
          )}
        </div>
      )}
      <p className="muted small">
        {answer.steps.length} tool calls · {answer.seconds.toFixed(1)} s · {answer.outcome}
      </p>
    </div>
  );
}

export function AssistantPage() {
  const client = useClient();
  const [mode, setMode] = useState("");
  const [saved, setSaved] = useState<string[]>([]);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState<unknown>(null);
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    client
      .savedQuestions()
      .then((r) => {
        setMode(r.mode);
        setSaved(r.questions);
      })
      .catch(setLoadError);
  }, [client]);

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [turns]);

  async function ask(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    const id = nextId.current++;
    setTurns((t) => [...t, { id, question: text }]);
    setDraft("");
    setBusy(true);
    try {
      const answer = await client.ask(text);
      setTurns((t) => t.map((turn) => (turn.id === id ? { ...turn, answer } : turn)));
    } catch (error) {
      setTurns((t) => t.map((turn) => (turn.id === id ? { ...turn, error } : turn)));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(draft);
  }

  return (
    <section className="assistant">
      <h1>Assistant</h1>
      <p className="muted">Ask about spend, fraud, reviews, or the model. It answers from the warehouse marts.</p>
      {mode === "recorded" && (
        <p className="notice">
          Recorded mode: answers are replayed from saved, scripted recordings, not live model calls.
          Pick one of the saved questions below.
        </p>
      )}
      <ErrorMessage error={loadError} />

      {saved.length > 0 && (
        <details className="saved" open={turns.length === 0}>
          <summary>Saved questions ({saved.length})</summary>
          <ul className="chips">
            {saved.map((q) => (
              <li key={q}>
                <button type="button" className="chip" disabled={busy} onClick={() => ask(q)}>
                  {q}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="chat" aria-label="Conversation">
        {turns.map((turn) => (
          <div key={turn.id} className="turn">
            <p className="question">{turn.question}</p>
            {turn.answer && <Answer answer={turn.answer} />}
            {turn.error !== undefined && <ErrorMessage error={turn.error} />}
            {!turn.answer && turn.error === undefined && (
              <p className="muted" role="status">
                Thinking...
              </p>
            )}
          </div>
        ))}
        <div ref={bottom} />
      </div>

      <form className="ask" onSubmit={submit}>
        <textarea
          aria-label="Question"
          placeholder="Which merchant category had the most flagged reviews last week?"
          value={draft}
          maxLength={MAX_CHARS}
          rows={2}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            // Enter sends, Shift+Enter adds a new line.
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void ask(draft);
            }
          }}
        />
        <div className="ask-row">
          <span className="muted small">
            {draft.length}/{MAX_CHARS}
          </span>
          <button type="submit" className="primary" disabled={busy || !draft.trim()}>
            {busy ? "Asking..." : "Ask"}
          </button>
        </div>
      </form>
    </section>
  );
}
