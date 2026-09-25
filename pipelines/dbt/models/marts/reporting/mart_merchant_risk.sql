-- Fraud exposure per merchant, with a simple risk tier.
with facts as (
    select * from {{ ref('fct_transactions') }}
    where txn_type = 'purchase'
),

per_merchant as (
    select
        merchant_id,
        count(*) as txn_count,
        sum(amount) as total_amount,
        round(avg(amount), 2) as avg_amount,
        sum(case when is_fraud then 1 else 0 end) as fraud_count,
        sum(case when is_fraud then amount else 0 end) as fraud_amount,
        sum(case when is_rule_flagged then 1 else 0 end) as queued_count,
        sum(case when review_status = 'flagged' then 1 else 0 end) as analyst_flagged_count,
        count(distinct card_id) as distinct_cards
    from facts
    group by merchant_id
)

select
    m.merchant_id,
    m.merchant_name,
    m.merchant_category,
    m.merchant_country,
    m.is_high_risk_category,
    p.txn_count,
    p.total_amount,
    p.avg_amount,
    p.fraud_count,
    p.fraud_amount,
    round(cast(p.fraud_count as numeric) / p.txn_count, 4) as fraud_rate,
    round(cast(p.queued_count as numeric) / p.txn_count, 4) as review_rate,
    p.analyst_flagged_count,
    p.distinct_cards,
    case
        when p.txn_count < {{ var('merchant_min_txns') }} then 'insufficient_data'
        when cast(p.fraud_count as numeric) / p.txn_count >= 0.10 then 'high'
        when cast(p.fraud_count as numeric) / p.txn_count >= 0.02 then 'medium'
        else 'low'
    end as risk_tier
from per_merchant as p
inner join {{ ref('dim_merchants') }} as m on p.merchant_id = m.merchant_id
