-- Legacy report: net spend by category (finance, 2019).
SELECT category,
       count(*) AS txn_count,
       sum(amount) AS net_spend
FROM transactions
GROUP BY category
ORDER BY net_spend DESC;
