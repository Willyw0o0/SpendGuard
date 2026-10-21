-- Queries behind the executive dashboard (Tableau Public or Power BI).
--
-- Each query starts with a "-- name:" line. extract.py runs every query as the
-- read only bi_reader login and writes <name>.csv to dashboards/tableau/extract/.
-- Power BI Desktop can run the same SQL directly against Postgres instead.
--
-- Rules: marts only, no PII columns, one row per grain named in the comment.

-- name: exec_daily_category
-- One row per day and category. Drives the KPI tiles, spend trend, and fraud by category.
SELECT date_day,
       category,
       txn_count,
       purchase_count,
       refund_count,
       gross_spend,
       refund_amount,
       net_spend,
       fraud_count,
       fraud_amount
FROM marts.mart_spend_by_category
ORDER BY date_day, category;

-- name: exec_merchants
-- One row per merchant, all time. Drives the top merchants table.
SELECT merchant_name,
       merchant_category,
       merchant_country,
       is_high_risk_category,
       risk_tier,
       txn_count,
       total_amount,
       fraud_count,
       fraud_amount,
       fraud_rate,
       review_rate
FROM marts.mart_merchant_risk
ORDER BY total_amount DESC;

-- name: exec_review_daily
-- One row per day. Rule quality: how many items the rules queued and how many were fraud.
SELECT date_day,
       txn_count,
       queued_count,
       reviewed_count,
       open_count,
       flagged_count,
       fraud_count,
       true_positives,
       false_positives,
       missed_fraud
FROM marts.mart_fraud_review
ORDER BY date_day;

-- name: exec_backlog_daily
-- One row per day. Review queue added, resolved, and backlog at end of day.
SELECT date_day,
       added,
       resolved,
       backlog_end_of_day
FROM marts.ph_review_backlog_daily
ORDER BY date_day;

-- name: exec_resolution_daily
-- One row per queue day. Hours from queued to decision.
SELECT queued_date,
       reviewed_count,
       median_hours,
       p90_hours,
       within_24h_share
FROM marts.ph_review_resolution_daily
ORDER BY queued_date;
