// Fraud review queue. This page uses GraphQL (POST /api/graphql):
// one query returns the pending transactions with their merchant name and
// card, and a mutation records each approve or flag decision.

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import {
  REVIEW_QUEUE,
  REVIEW_TRANSACTION,
  type QueueItem,
  type ReviewQueueData,
  type ReviewResult,
} from "../api/queries";
import { useClient } from "../auth/AuthContext";
import { ScoreBadge } from "../components/ScoreBadge";
import { ErrorMessage, Loading } from "../components/Status";
import { money, utc, words } from "../format";

export const QUEUE_SIZE = 20;

type Decision = "approve" | "flag";
type Sort = "score" | "oldest";

export function ReviewQueuePage() {
  const client = useClient();
  const [sort, setSort] = useState<Sort>("score");
  const [alertsOnly, setAlertsOnly] = useState(false);
  const [items, setItems] = useState<QueueItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const filter: Record<string, unknown> = { reviewStatus: "pending", sort };
      if (alertsOnly) filter.modelAlert = true;
      const data = await client.graphql<ReviewQueueData>(REVIEW_QUEUE, { filter, limit: QUEUE_SIZE });
      setItems(data.transactions.items);
      setTotal(data.transactions.total);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [client, sort, alertsOnly]);

  useEffect(() => {
    void load();
  }, [load]);

  async function decide(item: QueueItem, decision: Decision) {
    setBusyId(item.transactionId);
    setError(null);
    try {
      const note = notes[item.transactionId]?.trim() || null;
      const data = await client.graphql<ReviewResult>(REVIEW_TRANSACTION, {
        id: item.transactionId,
        decision,
        note,
      });
      if (!data.reviewTransaction) throw new Error("Transaction not found.");
      // Take the row off the list without reloading the whole queue.
      const remaining = items.filter((i) => i.transactionId !== item.transactionId);
      setItems(remaining);
      setTotal((t) => Math.max(0, t - 1));
      setMessage(
        `${decision === "approve" ? "Approved" : "Flagged"} ${money(item.amount, item.currency)} at ${item.merchant?.name ?? "merchant"}.`,
      );
      if (remaining.length === 0 && total > 1) void load(); // fetch the next batch
    } catch (err) {
      setError(err);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section>
      <h1>Review queue</h1>
      <div className="toolbar">
        <label>
          Sort
          <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            <option value="score">Highest model score first</option>
            <option value="oldest">Oldest first</option>
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={alertsOnly} onChange={(e) => setAlertsOnly(e.target.checked)} />
          Model alerts only
        </label>
        <span className="muted">{loading ? "" : `${total.toLocaleString("en-US")} pending`}</span>
      </div>
      <p className="status-line" role="status" aria-live="polite">
        {message}
      </p>
      <ErrorMessage error={error} />
      {loading && <Loading what="the review queue" />}
      {!loading && items.length === 0 && !error && <p className="muted">Nothing to review. The queue is empty.</p>}

      <ul className="queue">
        {items.map((item) => (
          <li key={item.transactionId} className="card queue-item" aria-label={`Transaction ${item.transactionId}`}>
            <div className="queue-main">
              <div className="queue-head">
                <strong>{money(item.amount, item.currency)}</strong>
                <span>{item.merchant?.name ?? "Unknown merchant"}</span>
                <ScoreBadge score={item.fraudScore} alert={item.modelAlert} />
              </div>
              <div className="muted small">
                {utc(item.occurredAt)} · {words(item.category)} · {item.country} · {words(item.device)}
                {item.card && ` · ${item.card.cardType} ending ${item.card.cardLast4}`}
              </div>
              <div className="tags">
                {item.reviewReasons.map((r) => (
                  <span key={r} className="tag rule" title="Rule that queued this transaction">
                    {words(r)}
                  </span>
                ))}
                {(item.scoreReasons ?? []).map((r) => (
                  <span key={r} className="tag model" title="Top model reason">
                    {words(r)}
                  </span>
                ))}
              </div>
              <Link className="small" to={`/transactions/${item.transactionId}`}>
                Score details
              </Link>
            </div>
            <div className="queue-actions">
              <input
                aria-label="Note"
                placeholder="Note (optional)"
                maxLength={500}
                value={notes[item.transactionId] ?? ""}
                onChange={(e) => setNotes({ ...notes, [item.transactionId]: e.target.value })}
              />
              <div className="buttons">
                <button
                  type="button"
                  className="approve"
                  disabled={busyId !== null}
                  onClick={() => decide(item, "approve")}
                >
                  Approve
                </button>
                <button
                  type="button"
                  className="flag"
                  disabled={busyId !== null}
                  onClick={() => decide(item, "flag")}
                >
                  Flag
                </button>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
