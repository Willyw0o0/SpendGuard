-- Printed at the end of `make demo` to show data landed in Postgres.
\echo ''
\echo '== Transactions by review status =='
SELECT review_status, count(*) AS transactions, sum(amount) AS total_amount
FROM transactions GROUP BY 1 ORDER BY 2 DESC;

\echo '== Ground truth fraud by pattern =='
SELECT coalesce(fraud_pattern, 'legit') AS pattern, count(*) AS transactions
FROM fraud_labels GROUP BY 1 ORDER BY 2 DESC;

\echo '== How well the simple rules catch fraud =='
SELECT
    count(*) FILTER (WHERE l.is_fraud AND t.review_status <> 'none') AS fraud_caught,
    count(*) FILTER (WHERE l.is_fraud) AS fraud_total,
    count(*) FILTER (WHERE NOT l.is_fraud AND t.review_status <> 'none') AS false_alarms
FROM transactions t JOIN fraud_labels l USING (transaction_id);
