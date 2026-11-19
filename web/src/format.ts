// Display helpers. Times are shown in UTC because every SpendGuard timestamp
// is stored in UTC and analysts compare them with warehouse queries.

export function money(amount: string | number, currency = "USD"): string {
  const value = Number(amount);
  if (Number.isNaN(value)) return String(amount);
  return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(value);
}

export function utc(ts: string | null | undefined): string {
  if (!ts) return "";
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return ts;
  return `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** 0.8123 -> "81.2%". */
export function percent(score: string | number | null | undefined): string {
  if (score === null || score === undefined || score === "") return "";
  return `${(Number(score) * 100).toFixed(1)}%`;
}

/** "card_txns_10m" -> "card txns 10m". */
export function words(name: string): string {
  return name.replace(/_/g, " ");
}

export function shortId(id: string): string {
  return id.slice(0, 8);
}
