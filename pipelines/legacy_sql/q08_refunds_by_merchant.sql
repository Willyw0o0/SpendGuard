-- Legacy report: refunds per merchant (merchant team, 2022).
SELECT merchant_id,
       count(*) AS refund_count,
       sum(amount) AS refund_amount
FROM transactions
WHERE txn_type = 'refund'
GROUP BY merchant_id;
