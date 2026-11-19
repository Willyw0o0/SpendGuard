// Model score details for one transaction. Uses two REST calls:
// GET /transactions/{id} for the facts and GET /transactions/{id}/score for
// the score, threshold, and the reasons with their values. The merchant name
// comes from GET /merchants/{id}; the page still works if that call fails.

import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { ScoreDetails, Transaction } from "../api/types";
import { useClient } from "../auth/AuthContext";
import { ScoreBadge } from "../components/ScoreBadge";
import { ErrorMessage, Loading } from "../components/Status";
import { money, percent, utc, words } from "../format";

export function ScoreDetailsPage() {
  const { id = "" } = useParams();
  const client = useClient();
  const navigate = useNavigate();
  const [txn, setTxn] = useState<Transaction | null>(null);
  const [score, setScore] = useState<ScoreDetails | null>(null);
  const [merchantName, setMerchantName] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let current = true;
    setTxn(null);
    setScore(null);
    setMerchantName(null);
    setError(null);
    Promise.all([client.getTransaction(id), client.getScore(id)])
      .then(([t, s]) => {
        if (!current) return;
        setTxn(t);
        setScore(s);
        client
          .getMerchant(t.merchant_id)
          .then((m) => current && setMerchantName(m.name))
          .catch(() => undefined); // keep showing the merchant id
      })
      .catch((err) => current && setError(err));
    return () => {
      current = false;
    };
  }, [client, id]);

  if (error) {
    return (
      <section>
        <ErrorMessage error={error} />
        <Link to="/transactions">Back to transactions</Link>
      </section>
    );
  }
  if (!txn || !score) return <Loading what="score details" />;

  const scored = score.fraud_score !== null;
  const value = Number(score.fraud_score ?? 0);

  return (
    <section>
      <button type="button" className="link" onClick={() => navigate(-1)}>
        Back
      </button>
      <h1>
        {money(txn.amount, txn.currency)} at {merchantName ?? txn.merchant_id}
      </h1>
      <dl className="facts card">
        <dt>Transaction</dt>
        <dd className="mono">{txn.transaction_id}</dd>
        <dt>Time</dt>
        <dd>{utc(txn.occurred_at)}</dd>
        <dt>Merchant</dt>
        <dd>{txn.merchant_id}</dd>
        <dt>Category</dt>
        <dd>{words(txn.category)}</dd>
        <dt>Country</dt>
        <dd>{txn.country}</dd>
        <dt>Device</dt>
        <dd>{words(txn.device)}</dd>
        <dt>Card</dt>
        <dd>{txn.card_id}</dd>
        <dt>Review</dt>
        <dd>
          <span className={`status ${txn.review_status}`}>{txn.review_status}</span>
          {txn.review_reasons.length > 0 && ` (rules: ${txn.review_reasons.map(words).join(", ")})`}
          {txn.reviewed_by && ` by ${txn.reviewed_by}`}
          {txn.review_note && `: "${txn.review_note}"`}
        </dd>
      </dl>

      <h2>Model score</h2>
      {!scored ? (
        <p className="card">
          This transaction has no fraud score. Refunds are not scored, and purchases stored while
          the scorer was down have no score.
        </p>
      ) : (
        <div className="card">
          <div className="score-head">
            <ScoreBadge score={score.fraud_score} alert={score.model_alert} />
            <span>{score.model_alert ? "The model raised an alert." : "Below the alert threshold."}</span>
          </div>
          {/* A bar from 0 to 100% with a marker at the alert threshold. */}
          <div
            className="meter"
            role="meter"
            aria-label="Fraud score"
            aria-valuemin={0}
            aria-valuemax={1}
            aria-valuenow={value}
          >
            <div className={`meter-fill ${score.model_alert ? "danger" : "ok"}`} style={{ width: `${value * 100}%` }} />
            {score.threshold !== null && (
              <div className="meter-mark" style={{ left: `${score.threshold * 100}%` }} title="Alert threshold" />
            )}
          </div>
          <p className="muted small">
            Model {score.model_version} · scored {utc(score.scored_at)}
            {score.threshold !== null && ` · alert threshold ${percent(score.threshold)}`}
          </p>

          <h3>Why this score</h3>
          {score.reasons.length === 0 ? (
            <p className="muted">No single feature moved the score by more than one point.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Feature</th>
                  <th>Meaning</th>
                  <th className="num">This purchase</th>
                  <th className="num">Typical</th>
                  <th className="num">Score impact</th>
                </tr>
              </thead>
              <tbody>
                {score.reasons.map((r) => (
                  <tr key={r.feature}>
                    <td className="mono">{r.feature}</td>
                    <td>{r.description ?? ""}</td>
                    <td className="num">{r.value ?? ""}</td>
                    <td className="num">{r.typical ?? ""}</td>
                    <td className="num">{r.impact !== undefined ? `+${percent(r.impact)}` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {score.details_from === "stored" && (
            <p className="muted small">
              The scorer did not answer, so only the stored reason names are shown.
            </p>
          )}
          <p className="muted small">
            Impact is how much the score drops when this feature is set to its typical value.
          </p>
        </div>
      )}
    </section>
  );
}
