-- One row per card. Only the hash and the last 4 digits exist in the warehouse.
select
    card_id,
    user_id,
    card_number_hash,
    card_last4,
    card_type,
    card_status,
    issued_at,
    updated_at
from {{ ref('stg_cards') }}
