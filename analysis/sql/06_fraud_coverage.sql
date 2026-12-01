-- Analyze: the queue's purpose is catching fraud. How much fraud do the rules
-- send to review, and how much fraud never enters the queue at all?
-- Purchases only: refunds are never reviewed.
select
    count(*) filter (where is_fraud) as fraud_purchases,
    count(*) filter (where is_fraud and is_rule_flagged) as fraud_queued,
    count(*) filter (where is_fraud and not is_rule_flagged) as fraud_never_queued,
    round(sum(amount) filter (where is_fraud), 2) as fraud_amount,
    round(sum(amount) filter (where is_fraud and not is_rule_flagged), 2) as fraud_amount_never_queued,
    count(*) filter (where is_rule_flagged) as queued,
    round(
        avg(case when is_fraud then 1.0 else 0.0 end) filter (where is_rule_flagged), 3
    ) as queue_precision,
    -- Fraud dollar hours: each fraud dollar times the hours it waited for a decision.
    round(
        sum(amount * extract(epoch from (reviewed_at - queued_at)) / 3600.0)
            filter (where is_fraud and reviewed_at is not null),
        0
    ) as fraud_dollar_hours
from marts.fct_transactions
where txn_type = 'purchase'
