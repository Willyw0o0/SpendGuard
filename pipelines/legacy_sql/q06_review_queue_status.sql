-- Legacy report: review queue by status (fraud ops, 2021).
SELECT review_status,
       count(*) AS txn_count,
       sum(amount) AS total_amount
FROM transactions
GROUP BY review_status;
