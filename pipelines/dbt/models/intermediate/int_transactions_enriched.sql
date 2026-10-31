-- Transactions joined to their label, merchant, and cardholder.
-- Shared by the fact table and the marts so the join logic lives in one place.
with txns as (
    select * from {{ ref('stg_transactions') }}
),

labels as (
    select * from {{ ref('stg_fraud_labels') }}
),

merchants as (
    select * from {{ ref('stg_merchants') }}
),

users as (
    select user_id, home_country from {{ ref('stg_users') }}
)

select
    t.transaction_id,
    t.date_day,
    t.occurred_at,
    t.card_id,
    t.user_id,
    t.merchant_id,
    t.category,
    m.is_high_risk_category,
    t.txn_country,
    u.home_country,
    t.txn_country <> u.home_country as is_foreign,
    t.device,
    t.txn_type,
    t.original_transaction_id,
    t.amount,
    t.signed_amount,
    t.review_status,
    t.review_reasons,
    t.queued_at is not null as is_rule_flagged,
    t.queued_at,
    t.reviewed_at,
    t.reviewed_by,
    {{ dbt.datediff('t.queued_at', 't.reviewed_at', 'minute') }} as review_minutes,
    t.fraud_score,
    t.model_version,
    t.model_alert,
    t.score_reasons,
    t.scored_at,
    coalesce(l.is_fraud, false) as is_fraud,
    l.fraud_pattern,
    t.updated_at,
    t._loaded_at as txn_loaded_at,
    l._loaded_at as label_loaded_at
from txns as t
left join labels as l on t.transaction_id = l.transaction_id
left join merchants as m on t.merchant_id = m.merchant_id
left join users as u on t.user_id = u.user_id
