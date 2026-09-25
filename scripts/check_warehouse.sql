-- Warehouse consistency checks. Fails (non-zero exit) if any check fails.
-- Run after the pipeline, and again after a rerun, to prove loads are idempotent.
\set ON_ERROR_STOP on
DO $$
DECLARE
    raw_n bigint; fct_n bigint; fct_distinct bigint; app_mismatch bigint;
    raw_sum numeric; fct_sum numeric; mart_sum numeric;
BEGIN
    SELECT count(*), sum(amount) INTO raw_n, raw_sum FROM raw.transactions;
    SELECT count(*), count(DISTINCT transaction_id), sum(amount) INTO fct_n, fct_distinct, fct_sum
    FROM marts.fct_transactions;
    SELECT sum(txn_count) INTO mart_sum FROM marts.mart_spend_by_category;

    IF fct_n <> fct_distinct THEN
        RAISE EXCEPTION 'duplicate transactions in fct_transactions: % rows, % distinct', fct_n, fct_distinct;
    END IF;
    IF fct_n <> raw_n THEN
        RAISE EXCEPTION 'fct_transactions has % rows but raw has %', fct_n, raw_n;
    END IF;
    IF fct_sum <> raw_sum THEN
        RAISE EXCEPTION 'amount totals differ: fct % vs raw %', fct_sum, raw_sum;
    END IF;
    IF mart_sum <> fct_n THEN
        RAISE EXCEPTION 'mart_spend_by_category counts % transactions, fct has %', mart_sum, fct_n;
    END IF;
    RAISE NOTICE 'OK: % transactions, $% total, no duplicates, marts match facts', fct_n, fct_sum;
END $$;

\echo '== Warehouse: daily spend (marts.mart_spend_by_category) =='
SELECT date_day, sum(txn_count) AS transactions, sum(net_spend) AS net_spend, sum(fraud_count) AS fraud
FROM marts.mart_spend_by_category GROUP BY 1 ORDER BY 1;

\echo '== Warehouse: riskiest merchants (marts.mart_merchant_risk) =='
SELECT merchant_name, merchant_category, txn_count, fraud_rate, risk_tier
FROM marts.mart_merchant_risk WHERE risk_tier <> 'insufficient_data'
ORDER BY fraud_rate DESC, txn_count DESC LIMIT 5;

\echo '== Warehouse: rule performance (marts.mart_fraud_review) =='
SELECT sum(queued_count) AS queued, sum(true_positives) AS caught_fraud, sum(fraud_count) AS all_fraud,
       round(sum(true_positives)::numeric / nullif(sum(queued_count), 0), 3) AS precision,
       round(sum(true_positives)::numeric / nullif(sum(fraud_count), 0), 3) AS recall
FROM marts.mart_fraud_review;
