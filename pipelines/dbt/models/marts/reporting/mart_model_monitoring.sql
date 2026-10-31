-- Daily health of the fraud model next to today's rules, on live purchases.
-- One row per day that has at least one scored purchase.
--   unscored_count > 0 means the scorer was down or slow (the consumer fails open).
--   Labels arrive with the data here. A real issuer learns fraud weeks later
--   from chargebacks, so precision and recall for recent days would lag.
with purchases as (
    select * from {{ ref('fct_transactions') }}
    where txn_type = 'purchase'
),

daily as (
    select
        date_day,
        max(model_version) as model_version,
        count(*) as purchase_count,
        sum(case when fraud_score is not null then 1 else 0 end) as scored_count,
        sum(case when fraud_score is null then 1 else 0 end) as unscored_count,
        avg(fraud_score) as avg_score,
        sum(case when model_alert then 1 else 0 end) as model_alerts,
        sum(case when is_rule_flagged then 1 else 0 end) as rule_alerts,
        sum(case when is_fraud then 1 else 0 end) as fraud_count,
        sum(case when is_fraud and model_alert then 1 else 0 end) as model_true_positives,
        sum(case when is_fraud and is_rule_flagged then 1 else 0 end) as rule_true_positives
    from purchases
    group by date_day
)

select
    date_day,
    model_version,
    purchase_count,
    scored_count,
    unscored_count,
    round(cast(avg_score as numeric), 4) as avg_score,
    model_alerts,
    rule_alerts,
    fraud_count,
    model_true_positives,
    rule_true_positives,
    round(cast(model_true_positives as numeric) / nullif(model_alerts, 0), 4) as model_precision,
    round(cast(model_true_positives as numeric) / nullif(fraud_count, 0), 4) as model_recall,
    round(cast(rule_true_positives as numeric) / nullif(rule_alerts, 0), 4) as rule_precision,
    round(cast(rule_true_positives as numeric) / nullif(fraud_count, 0), 4) as rule_recall
from daily
where scored_count > 0
