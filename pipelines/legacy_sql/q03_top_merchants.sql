-- Legacy report: top 20 merchants by purchase volume (merchant team, 2020).
SELECT m.name AS merchant_name,
       count(*) AS txn_count,
       sum(t.amount) AS total_amount
FROM transactions t
JOIN merchants m ON m.merchant_id = t.merchant_id
WHERE t.txn_type = 'purchase'
GROUP BY m.name
ORDER BY total_amount DESC
LIMIT 20;
