-- Legacy report: daily transaction volume (finance, 2019).
-- The old reporting server ran in US Eastern time, so "day" meant an Eastern day.
SELECT date(occurred_at AT TIME ZONE 'America/New_York') AS date_day,
       count(*) AS txn_count,
       sum(amount) AS total_amount
FROM transactions
GROUP BY 1
ORDER BY 1;
