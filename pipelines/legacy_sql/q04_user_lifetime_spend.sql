-- Legacy report: lifetime spend per cardholder (marketing, 2020).
SELECT user_id,
       count(*) AS txn_count,
       sum(CASE WHEN txn_type = 'refund' THEN -amount ELSE amount END) AS net_spend
FROM transactions
GROUP BY user_id;
