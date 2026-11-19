// Transaction explorer. Uses the REST endpoint GET /transactions.
// Filters live in the URL query string, so the back button and shared links
// keep them, and the details page can link back to the same view.

import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import type { Page, Transaction } from "../api/types";
import { useClient } from "../auth/AuthContext";
import { ScoreBadge } from "../components/ScoreBadge";
import { ErrorMessage, Loading } from "../components/Status";
import { money, utc, words } from "../format";

export const PAGE_SIZE = 25;

// Same list as services/api/spendguard_api/constants.py CATEGORIES.
export const CATEGORIES = [
  "grocery",
  "restaurants",
  "gas",
  "online_retail",
  "travel",
  "electronics",
  "entertainment",
  "utilities",
  "health",
  "gift_cards",
  "crypto",
  "wire_transfer",
  "gambling",
];

// The form fields. Each one is also a query string key.
const FIELDS = [
  "category",
  "review_status",
  "txn_type",
  "model_alert",
  "country",
  "min_amount",
  "max_amount",
  "start",
  "end",
  "sort",
] as const;
type Field = (typeof FIELDS)[number];
type Filters = Record<Field, string>;

function filtersFrom(params: URLSearchParams): Filters {
  return Object.fromEntries(FIELDS.map((f) => [f, params.get(f) ?? ""])) as Filters;
}

/** Turns form values into API query values. Dates become whole UTC days. */
export function apiQuery(filters: Filters, offset: number) {
  return {
    ...filters,
    country: filters.country.toUpperCase(),
    start: filters.start ? `${filters.start}T00:00:00Z` : "",
    end: filters.end ? `${filters.end}T23:59:59Z` : "",
    limit: PAGE_SIZE,
    offset,
  };
}

export function TransactionsPage() {
  const client = useClient();
  const [params, setParams] = useSearchParams();
  const applied = filtersFrom(params);
  const offset = Number(params.get("offset") ?? 0) || 0;
  const key = params.toString(); // refetch whenever the query string changes

  const [form, setForm] = useState<Filters>(applied);
  // The page remembers which query string it answers, so results from the
  // previous filters are never shown under new ones.
  const [loaded, setLoaded] = useState<{ key: string; page: Page<Transaction> } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);

  // Keep the form in step with the URL (for example after the back button).
  useEffect(() => setForm(filtersFrom(new URLSearchParams(key))), [key]);

  useEffect(() => {
    let current = true; // ignore answers that arrive after a newer request
    const query = new URLSearchParams(key);
    setLoading(true);
    setError(null);
    client
      .listTransactions(apiQuery(filtersFrom(query), Number(query.get("offset") ?? 0) || 0))
      .then((result) => current && setLoaded({ key, page: result }))
      .catch((err) => current && setError(err))
      .finally(() => current && setLoading(false));
    return () => {
      current = false;
    };
  }, [client, key]);

  function update(field: Field, value: string) {
    setForm((prev) => ({ ...prev, [field]: value }));
  }

  function apply(event: FormEvent) {
    event.preventDefault();
    const next = new URLSearchParams();
    for (const f of FIELDS) if (form[f]) next.set(f, form[f]);
    setParams(next); // offset resets to the first page
  }

  function reset() {
    setForm(filtersFrom(new URLSearchParams()));
    setParams(new URLSearchParams());
  }

  function goTo(nextOffset: number) {
    const next = new URLSearchParams(params);
    if (nextOffset > 0) next.set("offset", String(nextOffset));
    else next.delete("offset");
    setParams(next);
  }

  const page = loaded?.key === key ? loaded.page : null;
  const first = page && page.total > 0 ? offset + 1 : 0;
  const last = page ? Math.min(offset + page.items.length, page.total) : 0;

  return (
    <section>
      <h1>Transactions</h1>
      <form className="filters card" onSubmit={apply} aria-label="Filters">
        <label>
          Category
          <select value={form.category} onChange={(e) => update("category", e.target.value)}>
            <option value="">All</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {words(c)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Review status
          <select value={form.review_status} onChange={(e) => update("review_status", e.target.value)}>
            <option value="">All</option>
            <option value="none">Not queued</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="flagged">Flagged</option>
          </select>
        </label>
        <label>
          Type
          <select value={form.txn_type} onChange={(e) => update("txn_type", e.target.value)}>
            <option value="">All</option>
            <option value="purchase">Purchase</option>
            <option value="refund">Refund</option>
          </select>
        </label>
        <label>
          Model alert
          <select value={form.model_alert} onChange={(e) => update("model_alert", e.target.value)}>
            <option value="">Any</option>
            <option value="true">Alerts only</option>
            <option value="false">No alert</option>
          </select>
        </label>
        <label>
          Country
          <input
            value={form.country}
            maxLength={2}
            placeholder="US"
            onChange={(e) => update("country", e.target.value)}
          />
        </label>
        <label>
          Min amount
          <input
            type="number"
            min="0"
            step="0.01"
            value={form.min_amount}
            onChange={(e) => update("min_amount", e.target.value)}
          />
        </label>
        <label>
          Max amount
          <input
            type="number"
            min="0"
            step="0.01"
            value={form.max_amount}
            onChange={(e) => update("max_amount", e.target.value)}
          />
        </label>
        <label>
          From
          <input type="date" value={form.start} onChange={(e) => update("start", e.target.value)} />
        </label>
        <label>
          To
          <input type="date" value={form.end} onChange={(e) => update("end", e.target.value)} />
        </label>
        <label>
          Sort
          <select value={form.sort} onChange={(e) => update("sort", e.target.value)}>
            <option value="">Newest first</option>
            <option value="oldest">Oldest first</option>
            <option value="score">Highest score first</option>
          </select>
        </label>
        <div className="filter-actions">
          <button type="submit" className="primary">
            Apply
          </button>
          <button type="button" onClick={reset}>
            Clear
          </button>
        </div>
      </form>

      <ErrorMessage error={error} />
      {loading && <Loading what="transactions" />}
      {page && !error && (
        <>
          <p className="muted" aria-live="polite">
            {page.total === 0 ? "No transactions match these filters." : `Showing ${first} to ${last} of ${page.total.toLocaleString("en-US")}`}
          </p>
          {page.items.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th className="num">Amount</th>
                    <th>Merchant</th>
                    <th>Category</th>
                    <th>Country</th>
                    <th>Type</th>
                    <th>Score</th>
                    <th>Review</th>
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((t) => (
                    <tr key={t.transaction_id}>
                      <td>
                        <Link to={`/transactions/${t.transaction_id}`}>{utc(t.occurred_at)}</Link>
                      </td>
                      <td className="num">{money(t.amount, t.currency)}</td>
                      <td>{t.merchant_id}</td>
                      <td>{words(t.category)}</td>
                      <td>{t.country}</td>
                      <td>{t.txn_type}</td>
                      <td>
                        <ScoreBadge score={t.fraud_score} alert={t.model_alert} />
                      </td>
                      <td>
                        <span className={`status ${t.review_status}`}>{t.review_status}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="pager">
            <button type="button" disabled={offset === 0} onClick={() => goTo(Math.max(0, offset - PAGE_SIZE))}>
              Previous
            </button>
            <button type="button" disabled={last >= page.total} onClick={() => goTo(offset + PAGE_SIZE)}>
              Next
            </button>
          </div>
        </>
      )}
    </section>
  );
}
