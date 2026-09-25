-- Daily review queue metrics, plus how well the rules match the true labels.
--   precision = share of queued transactions that were fraud
--   recall    = share of fraud transactions that were queued
with facts as (
    select * from {{ ref('fct_transactions') }}
    where txn_type = 'purchase'
),

daily as (
    select
        date_day,
        count(*) as txn_count,
        sum(case when is_rule_flagged then 1 else 0 end) as queued_count,
        sum(case when review_status in ('approved', 'flagged') then 1 else 0 end) as reviewed_count,
        sum(case when review_status = 'pending' then 1 else 0 end) as open_count,
        sum(case when review_status = 'approved' then 1 else 0 end) as approved_count,
        sum(case when review_status = 'flagged' then 1 else 0 end) as flagged_count,
        avg(review_minutes) as avg_review_minutes,
        sum(case when is_fraud then 1 else 0 end) as fraud_count,
        sum(case when is_fraud and is_rule_flagged then 1 else 0 end) as true_positives,
        sum(case when not is_fraud and is_rule_flagged then 1 else 0 end) as false_positives,
        sum(case when is_fraud and not is_rule_flagged then 1 else 0 end) as missed_fraud
    from facts
    group by date_day
)

select
    date_day,
    txn_count,
    queued_count,
    reviewed_count,
    open_count,
    approved_count,
    flagged_count,
    round(cast(avg_review_minutes as numeric), 1) as avg_review_minutes,
    fraud_count,
    true_positives,
    false_positives,
    missed_fraud,
    round(cast(true_positives as numeric) / nullif(queued_count, 0), 4) as rule_precision,
    round(cast(true_positives as numeric) / nullif(fraud_count, 0), 4) as rule_recall
from daily
