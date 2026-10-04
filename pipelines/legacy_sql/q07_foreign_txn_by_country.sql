-- Legacy report: spend outside the cardholder's home country (risk, 2021).
SELECT t.country AS txn_country,
       count(*) AS txn_count,
       sum(t.amount) AS total_amount
FROM transactions t
JOIN users u ON u.user_id = t.user_id
WHERE t.country <> u.home_country
GROUP BY t.country;
