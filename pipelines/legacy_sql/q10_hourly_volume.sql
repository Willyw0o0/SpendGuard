-- Legacy report: transactions by hour of day, UTC (capacity planning, 2023).
SELECT extract(hour FROM occurred_at AT TIME ZONE 'UTC')::int AS hour_of_day,
       count(*) AS txn_count,
       sum(amount) AS total_amount
FROM transactions
GROUP BY 1
ORDER BY 1;
