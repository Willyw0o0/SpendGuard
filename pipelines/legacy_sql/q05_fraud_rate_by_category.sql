-- Legacy report: fraud rate by category (risk, 2021).
SELECT t.category,
       count(*) AS txn_count,
       sum(CASE WHEN l.is_fraud THEN 1 ELSE 0 END) AS fraud_count,
       sum(CASE WHEN l.is_fraud THEN 1 ELSE 0 END) / count(*) AS fraud_rate
FROM transactions t
JOIN fraud_labels l ON l.transaction_id = t.transaction_id
GROUP BY t.category;
