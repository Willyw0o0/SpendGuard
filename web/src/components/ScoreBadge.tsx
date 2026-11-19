import { percent } from "../format";

/** The model score as a coloured pill. Red when the model raised an alert. */
export function ScoreBadge({
  score,
  alert,
}: {
  score: string | number | null | undefined;
  alert: boolean | null | undefined;
}) {
  if (score === null || score === undefined) {
    return <span className="badge muted">not scored</span>;
  }
  return (
    <span className={`badge ${alert ? "danger" : "ok"}`} title={alert ? "Model alert" : "Below threshold"}>
      {percent(score)}
    </span>
  );
}
