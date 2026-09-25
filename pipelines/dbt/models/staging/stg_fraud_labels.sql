-- One row per labeled transaction.
select
    transaction_id,
    is_fraud,
    fraud_pattern,
    labeled_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'fraud_labels') }}
