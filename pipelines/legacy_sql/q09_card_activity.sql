-- Legacy report: activity per card (card ops, 2022).
SELECT card_id,
       count(*) AS txn_count,
       sum(amount) AS total_amount,
       max(occurred_at) AS last_txn_at
FROM transactions
GROUP BY card_id;
