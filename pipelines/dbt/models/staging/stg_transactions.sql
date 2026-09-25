-- One row per transaction. Adds signed_amount (refunds negative) and the UTC date.
select
    transaction_id,
    card_id,
    user_id,
    merchant_id,
    amount,
    case when txn_type = 'refund' then -amount else amount end as signed_amount,
    currency,
    category,
    upper(country) as txn_country,
    device,
    txn_type,
    original_transaction_id,
    occurred_at,
    cast(occurred_at as date) as date_day,
    review_status,
    -- Comma separated list from the loader. Empty string means no rule fired.
    nullif(review_reasons, '') as review_reasons,
    queued_at,
    reviewed_at,
    reviewed_by,
    review_note,
    fraud_score,
    created_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'transactions') }}
